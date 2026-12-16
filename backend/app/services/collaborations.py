"""Collaborations between a brand and a creator: negotiation, contract, escrow funding, deliverables,
payout release, cancellation, disputes and reviews.

State machine (409 on any other transition):

    negotiating --(both accept contract)--> awaiting_funding --(payment captured)--> active
    active <--> in_review (deliverable submitted / revision requested) --(all approved)--> completed
    negotiating | awaiting_funding --(either party)--> cancelled
    active (no submission yet) --(either party, full refund)--> cancelled
    active | in_review --(dispute)--> disputed --(resolution)--> cancelled | completed | previous status

Money (ledger, all keys deterministic):
  * capture  `payment-captured:{payment.id}`: Dr gateway_clearing (fee + brand fee);
             Cr campaign_escrow[brand owner] fee; Cr revenue:campaign_fees brand fee
  * refund   `refund:{refund.id}`: reverses escrow and brand fee proportionally (cumulative, exact on full)
  * release  `collab-release:{collab.id}`: Dr campaign_escrow released amount; Cr earnings_pending[creator]
             net of creator fee (meta.available_at = now + payout.hold_days); Cr revenue:marketplace_fees
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.business import BrandProfile, CreatorProfile
from app.db.models.identity import User
from app.db.models.ledger import LedgerTransaction
from app.db.models.marketplace import (
    Campaign,
    CampaignApplication,
    CampaignInvitation,
    Collaboration,
    CollaborationContract,
    CollaborationDeliverable,
    CollaborationOffer,
    CollaborationReview,
)
from app.db.models.moderation import Dispute
from app.db.models.payments import Payment, Refund
from app.schemas.common import PaginationParams
from app.schemas.marketplace import DeliverableSubmit, DisputeOpen, OfferCreate, ReviewCreate
from app.services import earnings, ledger, payments, tenancy
from app.services.audit import audit
from app.services.creators import table_exists
from app.services.notifications import notify
from app.services.platform_settings import apply_bps, get_setting
from app.services.registries import DISPUTE_RESOLUTIONS, DisputeSubject, register_dispute_subject

log = get_logger(__name__)

Side = Literal["brand", "creator"]

# Fees of these collaborations count against the campaign budget.
COMMITTED_STATUSES = ("awaiting_funding", "active", "in_review", "completed", "disputed")
FUNDED_STATUSES = ("active", "in_review", "disputed")
LIVE_STATUSES = ("negotiating", "awaiting_funding", "active", "in_review", "disputed")
SUBJECT = "collaboration"
PURPOSE = "campaign_funding"


def _rupees(paise: int) -> str:
    return f"₹{paise / 100:,.2f}"


# ---------------------------------------------------------------- lookups & authorisation
async def committed_fee(session: AsyncSession, campaign_id: int, *, exclude_id: int | None = None) -> int:
    stmt = select(func.coalesce(func.sum(Collaboration.agreed_fee_paise), 0)).where(
        Collaboration.campaign_id == campaign_id, Collaboration.status.in_(COMMITTED_STATUSES)
    )
    if exclude_id is not None:
        stmt = stmt.where(Collaboration.id != exclude_id)
    return int((await session.execute(stmt)).scalar_one())


async def _get(session: AsyncSession, collab_id: int, *, lock: bool = False) -> Collaboration:
    stmt = select(Collaboration).where(Collaboration.id == collab_id)
    if lock:
        stmt = stmt.with_for_update()
    collab = (await session.execute(stmt)).scalar_one_or_none()
    if collab is None:
        raise NotFound("Collaboration not found")
    return collab


async def _side(
    session: AsyncSession, collab: Collaboration, actor_id: int, perms: set[str], *, min_role: str = "manager"
) -> Side:
    """Which party `actor_id` acts for. The creator always acts as creator (never as the brand)."""
    if actor_id == collab.creator_id:
        if "campaigns:apply" not in perms:
            raise Forbidden("You do not have permission to manage collaborations")
        return "creator"
    if "campaigns:manage" not in perms:
        raise Forbidden("You do not have permission to manage collaborations")
    await tenancy.require_brand_access(session, actor_id, collab.brand_id, min_role=min_role)
    return "brand"


async def _brand(session: AsyncSession, brand_id: int) -> BrandProfile:
    brand = await session.get(BrandProfile, brand_id)
    if brand is None:
        raise NotFound("Brand not found")
    return brand


async def _campaign(session: AsyncSession, campaign_id: int, *, lock: bool = False) -> Campaign:
    stmt = select(Campaign).where(Campaign.id == campaign_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one()


def _transition_error(collab: Collaboration, action: str) -> Conflict:
    return Conflict(f"Cannot {action} a collaboration that is {collab.status.replace('_', ' ')}",
                    code="invalid_transition", details={"status": collab.status})


async def _notify_other(
    session: AsyncSession, collab: Collaboration, actor_side: Side | None, actor_id: int | None, *, title: str,
    body: str | None = None, type: str = "collaboration_update",
) -> None:
    data = {"collaboration_id": collab.id, "campaign_id": collab.campaign_id}
    if actor_side != "creator":
        await notify(session, user_id=collab.creator_id, type=type, title=title, body=body, data=data,
                     actor_id=actor_id)
    if actor_side != "brand":
        brand = await _brand(session, collab.brand_id)
        await notify(session, user_id=brand.owner_user_id, type=type, title=title, body=body, data=data,
                     actor_id=actor_id)


# ---------------------------------------------------------------- creation (from application / invitation)
async def start_collaboration(
    session: AsyncSession, *, campaign: Campaign, creator_id: int, fee_paise: int, side: Side, proposer_id: int | None,
    application_id: int | None = None, invitation_id: int | None = None,
) -> Collaboration:
    live = (
        await session.execute(
            select(Collaboration.id).where(Collaboration.campaign_id == campaign.id,
                                           Collaboration.creator_id == creator_id,
                                           Collaboration.status != "cancelled")
        )
    ).first()
    if live is not None:
        raise Conflict("This creator already has a collaboration on this campaign", code="collaboration_exists")
    collab = Collaboration(
        campaign_id=campaign.id, brand_id=campaign.brand_id, creator_id=creator_id, application_id=application_id,
        invitation_id=invitation_id, agreed_fee_paise=fee_paise, status="negotiating",
    )
    session.add(collab)
    await session.flush()
    session.add(CollaborationOffer(collaboration_id=collab.id, proposed_by_id=proposer_id, side=side,
                                   fee_paise=fee_paise, terms=None, deliverables=list(campaign.deliverables or [])))
    await session.flush()
    return collab


# ---------------------------------------------------------------- read models
async def _latest_contract(session: AsyncSession, collab_id: int) -> CollaborationContract | None:
    return (
        await session.execute(
            select(CollaborationContract).where(CollaborationContract.collaboration_id == collab_id)
            .order_by(CollaborationContract.version.desc()).limit(1)
        )
    ).scalar_one_or_none()


async def summary(session: AsyncSession, collab: Collaboration, viewer_id: int | None) -> dict[str, Any]:
    out = {c.key: getattr(collab, c.key) for c in Collaboration.__table__.columns}
    campaign = await session.get(Campaign, collab.campaign_id)
    brand = await session.get(BrandProfile, collab.brand_id)
    creator = await session.get(User, collab.creator_id)
    out.update(campaign_title=campaign.title if campaign else None, brand_name=brand.name if brand else None,
               creator_username=creator.username if creator else None,
               my_side="creator" if viewer_id == collab.creator_id else ("brand" if viewer_id is not None else None))
    return out


async def get_detail(session: AsyncSession, actor_id: int, perms: set[str], collab_id: int) -> dict[str, Any]:
    collab = await _get(session, collab_id)
    await _side(session, collab, actor_id, perms, min_role="analyst")
    out = await summary(session, collab, actor_id)
    out["offers"] = (
        await session.execute(select(CollaborationOffer).where(CollaborationOffer.collaboration_id == collab.id)
                              .order_by(CollaborationOffer.created_at, CollaborationOffer.id))
    ).scalars().all()
    out["contract"] = await _latest_contract(session, collab.id)
    out["deliverables"] = await _deliverables(session, collab.id)
    out["reviews"] = (
        await session.execute(select(CollaborationReview).where(CollaborationReview.collaboration_id == collab.id))
    ).scalars().all()
    return out


async def _deliverables(session: AsyncSession, collab_id: int) -> list[CollaborationDeliverable]:
    return list(
        (await session.execute(select(CollaborationDeliverable)
                               .where(CollaborationDeliverable.collaboration_id == collab_id)
                               .order_by(CollaborationDeliverable.id))).scalars()
    )


async def list_mine(
    session: AsyncSession, user_id: int, page: PaginationParams, *, as_role: str | None, status: str | None,
    campaign_id: int | None, brand_id: int | None,
) -> dict[str, Any]:
    brand_ids = await tenancy.user_brand_ids(session, user_id)
    if as_role == "creator":
        where: list[Any] = [Collaboration.creator_id == user_id]
    elif as_role == "brand":
        where = [Collaboration.brand_id.in_(brand_ids or [-1])]
    else:
        where = [or_(Collaboration.creator_id == user_id, Collaboration.brand_id.in_(brand_ids or [-1]))]
    if status:
        where.append(Collaboration.status == status)
    if campaign_id is not None:
        where.append(Collaboration.campaign_id == campaign_id)
    if brand_id is not None:
        where.append(Collaboration.brand_id == brand_id)
    total = (await session.execute(select(func.count()).select_from(Collaboration).where(*where))).scalar_one()
    rows = (
        await session.execute(select(Collaboration).where(*where).order_by(Collaboration.updated_at.desc(),
                                                                         Collaboration.id.desc())
                              .limit(page.limit).offset(page.offset))
    ).scalars().all()
    return {"items": [await summary(session, c, user_id) for c in rows], "total": total, "limit": page.limit,
            "offset": page.offset}


# ---------------------------------------------------------------- negotiation
async def _current_deliverables(session: AsyncSession, collab: Collaboration) -> list[dict[str, Any]]:
    offer = (
        await session.execute(
            select(CollaborationOffer).where(CollaborationOffer.collaboration_id == collab.id)
            .order_by(CollaborationOffer.created_at.desc(), CollaborationOffer.id.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if offer is not None and offer.deliverables:
        return list(offer.deliverables)
    campaign = await session.get(Campaign, collab.campaign_id)
    return list(campaign.deliverables or []) if campaign else []


async def make_offer(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, data: OfferCreate
) -> CollaborationOffer:
    collab = await _get(session, collab_id, lock=True)
    side = await _side(session, collab, actor_id, perms)
    if collab.status != "negotiating":
        raise _transition_error(collab, "make an offer on")
    deliverables = (
        [d.model_dump(mode="json") for d in data.deliverables] if data.deliverables
        else await _current_deliverables(session, collab)
    )
    await session.execute(
        update(CollaborationOffer).where(CollaborationOffer.collaboration_id == collab.id,
                                         CollaborationOffer.status == "open").values(status="superseded")
    )
    offer = CollaborationOffer(collaboration_id=collab.id, proposed_by_id=actor_id, side=side,
                               fee_paise=data.fee_paise, terms=data.terms, deliverables=deliverables)
    session.add(offer)
    await session.flush()
    await _notify_other(session, collab, side, actor_id, title="New collaboration offer",
                        body=f"{_rupees(data.fee_paise)} proposed.")
    return offer


async def _open_offer_for_response(
    session: AsyncSession, collab: Collaboration, offer_id: int, side: Side
) -> CollaborationOffer:
    offer = (
        await session.execute(select(CollaborationOffer).where(CollaborationOffer.id == offer_id).with_for_update())
    ).scalar_one_or_none()
    if offer is None or offer.collaboration_id != collab.id:
        raise NotFound("Offer not found")
    if offer.status != "open":
        raise Conflict(f"This offer is {offer.status}", code="invalid_transition")
    if offer.side == side:
        raise Forbidden("Only the other party can respond to this offer", code="own_offer")
    return offer


def _contract_text(
    campaign: Campaign, brand: BrandProfile, creator: User, offer: CollaborationOffer, fee: int, brand_fee: int,
    creator_fee: int,
) -> str:
    lines = [
        f'Collaboration agreement for campaign "{campaign.title}" between {brand.name} (brand) '
        f"and @{creator.username} (creator).",
        "",
        f"Creator fee: {_rupees(fee)}. The brand funds this amount into FashionVerse escrow before work starts;",
        "it is released to the creator once every deliverable is approved.",
        f"Platform service fee charged to the brand on top: {_rupees(brand_fee)}.",
        f"Platform fee deducted from the creator's payout: {_rupees(creator_fee)}.",
        "",
        "Deliverables:",
    ]
    for d in offer.deliverables or []:
        due = f" (due {d['due_date']})" if d.get("due_date") else ""
        desc = f": {d['description']}" if d.get("description") else ""
        lines.append(f"  - {d.get('quantity', 1)} x {d['type']}{desc}{due}")
    if campaign.start_date or campaign.end_date:
        lines += ["", f"Campaign window: {campaign.start_date or '-'} to {campaign.end_date or '-'}."]
    lines += [
        "",
        f'Disclosure: all sponsored content must be labelled "Paid partnership with {brand.name}".',
        "The brand may request revisions within the platform revision limit. Cancellation after funding",
        "follows the FashionVerse cancellation policy; disputes are resolved by FashionVerse.",
    ]
    if campaign.terms:
        lines += ["", "Campaign terms:", campaign.terms]
    if offer.terms:
        lines += ["", "Additional agreed terms:", offer.terms]
    return "\n".join(lines)


async def accept_offer(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, offer_id: int
) -> CollaborationContract:
    collab = await _get(session, collab_id, lock=True)
    side = await _side(session, collab, actor_id, perms)
    if collab.status != "negotiating":
        raise _transition_error(collab, "accept an offer on")
    offer = await _open_offer_for_response(session, collab, offer_id, side)
    campaign = await session.get(Campaign, collab.campaign_id)
    brand = await _brand(session, collab.brand_id)
    creator = await session.get(User, collab.creator_id)
    assert campaign is not None and creator is not None
    fee = offer.fee_paise
    brand_fee = apply_bps(fee, campaign.service_fee_bps)
    creator_fee = apply_bps(fee, int(await get_setting(session, "campaign.creator_fee_bps")))
    offer.status, offer.responded_by_id, offer.responded_at = "accepted", actor_id, utcnow()
    collab.agreed_fee_paise, collab.brand_fee_paise, collab.creator_fee_paise = fee, brand_fee, creator_fee
    latest = await _latest_contract(session, collab.id)
    contract = CollaborationContract(
        collaboration_id=collab.id, offer_id=offer.id, version=(latest.version + 1) if latest else 1,
        terms_text=_contract_text(campaign, brand, creator, offer, fee, brand_fee, creator_fee),
        deliverables=list(offer.deliverables or []), fee_paise=fee,
    )
    session.add(contract)
    await session.flush()
    await _notify_other(session, collab, side, actor_id, title="Offer accepted — review the contract",
                        body=f"Contract v{contract.version} for {_rupees(fee)} is ready to sign.")
    return contract


async def reject_offer(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, offer_id: int
) -> CollaborationOffer:
    collab = await _get(session, collab_id, lock=True)
    side = await _side(session, collab, actor_id, perms)
    if collab.status != "negotiating":
        raise _transition_error(collab, "reject an offer on")
    offer = await _open_offer_for_response(session, collab, offer_id, side)
    offer.status, offer.responded_by_id, offer.responded_at = "rejected", actor_id, utcnow()
    await session.flush()
    await _notify_other(session, collab, side, actor_id, title="Offer declined",
                        body="Make a counter-offer to continue negotiating.")
    return offer


async def accept_contract(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, version: int
) -> CollaborationContract:
    # Lock order campaign -> collaboration (same as campaign cancellation) to avoid deadlocks.
    peek = await _get(session, collab_id)
    await _side(session, peek, actor_id, perms)
    campaign = await _campaign(session, peek.campaign_id, lock=True)
    collab = await _get(session, collab_id, lock=True)
    side = await _side(session, collab, actor_id, perms)
    if collab.status != "negotiating":
        raise _transition_error(collab, "sign the contract of")
    contract = (
        await session.execute(
            select(CollaborationContract).where(CollaborationContract.collaboration_id == collab.id)
            .order_by(CollaborationContract.version.desc()).limit(1).with_for_update()
        )
    ).scalar_one_or_none()
    if contract is None:
        raise Conflict("No contract yet: accept an offer first", code="no_contract")
    if contract.version != version:
        raise Conflict(f"Contract v{version} is outdated; the current version is v{contract.version}",
                       code="contract_outdated", details={"current_version": contract.version})
    open_offer = (
        await session.execute(select(CollaborationOffer.id).where(CollaborationOffer.collaboration_id == collab.id,
                                                                  CollaborationOffer.status == "open"))
    ).first()
    if open_offer is not None:
        raise Conflict("A newer offer is pending; respond to it first", code="offer_pending")
    now = utcnow()
    if side == "brand":
        contract.brand_accepted_at = contract.brand_accepted_at or now
        contract.brand_accepted_by_id = contract.brand_accepted_by_id or actor_id
    else:
        contract.creator_accepted_at = contract.creator_accepted_at or now
    if contract.brand_accepted_at and contract.creator_accepted_at:
        if campaign.status not in ("published", "closed") or campaign.deleted_at is not None:
            raise Conflict("The campaign is no longer running", code="campaign_not_active")
        committed = await committed_fee(session, campaign.id, exclude_id=collab.id)
        if committed + contract.fee_paise > campaign.budget_paise:
            raise Conflict(
                "Accepting this contract would exceed the campaign budget", code="campaign_budget_exceeded",
                details={"budget_paise": campaign.budget_paise, "committed_paise": committed,
                         "fee_paise": contract.fee_paise},
            )
        collab.status = "awaiting_funding"
        await session.flush()
        await _notify_other(session, collab, None, actor_id, title="Contract signed by both parties",
                            body=f"Awaiting escrow funding of {_rupees(collab.agreed_fee_paise)}.")
    else:
        await session.flush()
        await _notify_other(session, collab, side, actor_id, title="Contract signed — your signature is needed")
    return contract


# ---------------------------------------------------------------- funding (escrow)
async def fund(session: AsyncSession, actor_id: int, perms: set[str], collab_id: int) -> dict[str, Any]:
    collab = await _get(session, collab_id, lock=True)
    if actor_id == collab.creator_id or await _side(session, collab, actor_id, perms) != "brand":
        raise Forbidden("Only the brand can fund a collaboration")
    if collab.status != "awaiting_funding":
        raise _transition_error(collab, "fund")
    brand = await _brand(session, collab.brand_id)
    contract = await _latest_contract(session, collab.id)
    assert contract is not None
    total = collab.agreed_fee_paise + collab.brand_fee_paise
    payment = await payments.create_payment(
        session, user_id=actor_id, purpose=PURPOSE, reference_type=SUBJECT, reference_id=collab.id,
        amount_paise=total, idempotency_key=f"collab-fund:{collab.id}:v{contract.version}",
        meta={"collaboration_id": collab.id, "fee_paise": collab.agreed_fee_paise,
              "brand_fee_paise": collab.brand_fee_paise, "escrow_owner_id": brand.owner_user_id,
              "contract_version": contract.version},
    )
    return {"collaboration_id": collab.id, "fee_paise": collab.agreed_fee_paise,
            "brand_fee_paise": collab.brand_fee_paise, "total_paise": total,
            "checkout": payments.checkout_payload(payment)}


async def _escrow(session: AsyncSession, owner_id: int, *, lock: bool = False) -> Any:
    return await ledger.get_account(session, "campaign_escrow", owner_user_id=owner_id, lock=lock)


async def _materialise_deliverables(session: AsyncSession, collab: Collaboration) -> None:
    contract = await _latest_contract(session, collab.id)
    campaign = await session.get(Campaign, collab.campaign_id)
    for spec in (contract.deliverables if contract else []) or []:
        due = spec.get("due_date") or (campaign.end_date.isoformat() if campaign and campaign.end_date else None)
        for _ in range(int(spec.get("quantity", 1))):
            session.add(CollaborationDeliverable(
                collaboration_id=collab.id, type=spec["type"], description=spec.get("description"),
                due_date=None if due is None else _parse_date(due),
            ))
    await session.flush()


def _parse_date(value: Any) -> Any:
    from datetime import date

    return value if isinstance(value, date) else date.fromisoformat(str(value))


async def _on_captured(session: AsyncSession, payment: Payment) -> None:
    collab = await _get(session, int(payment.reference_id), lock=True)
    meta = payment.meta or {}
    fee, brand_fee = int(meta["fee_paise"]), int(meta["brand_fee_paise"])
    owner_id = int(meta["escrow_owner_id"])
    if fee + brand_fee != payment.amount_paise:
        raise BadRequest("Collaboration payment split does not match the captured amount")
    legs = [
        ledger.Leg(await ledger.get_account(session, "gateway_clearing"), "debit", payment.amount_paise),
        ledger.Leg(await _escrow(session, owner_id), "credit", fee),
    ]
    if brand_fee > 0:
        legs.append(ledger.Leg(await ledger.get_account(session, "revenue:campaign_fees"), "credit", brand_fee))
    await ledger.post_transaction(
        session, kind="campaign_funding", idempotency_key=f"payment-captured:{payment.id}", legs=legs,
        reference_type=SUBJECT, reference_id=collab.id, description=f"Escrow funding for collaboration {collab.id}",
        meta={"payment_id": payment.id}, created_by_id=payment.user_id,
    )
    if collab.status == "awaiting_funding" and collab.funded_payment_id is None and fee == collab.agreed_fee_paise:
        collab.status = "active"
        collab.funded_payment_id = payment.id
        collab.funded_at = utcnow()
        collab.escrow_owner_id = owner_id
        await session.flush()
        await _materialise_deliverables(session, collab)
        await notify(session, user_id=collab.creator_id, type="collaboration_update",
                     title="Collaboration funded — you can start creating",
                     body=f"{_rupees(fee)} is held in escrow for you.",
                     data={"collaboration_id": collab.id, "campaign_id": collab.campaign_id})
        return
    # Paid for a collaboration that was cancelled or already funded: give the money straight back.
    log.warning("collaboration_payment_not_applicable", collaboration_id=collab.id, payment_id=payment.id,
                status=collab.status)
    await payments.refund_payment(session, payment_id=payment.id, amount_paise=None, actor_id=None,
                                  reason="Collaboration is no longer awaiting funding")
    await audit(session, actor_id=None, action="collaboration.auto_refund", entity_type=SUBJECT,
                entity_id=collab.id, after={"payment_id": payment.id, "status": collab.status})


async def _release_txn_id(session: AsyncSession, collab_id: int) -> int | None:
    return (
        await session.execute(select(LedgerTransaction.id).where(
            LedgerTransaction.idempotency_key == f"collab-release:{collab_id}"))
    ).scalar_one_or_none()


async def _release_exists(session: AsyncSession, collab_id: int) -> bool:
    return await _release_txn_id(session, collab_id) is not None


async def _on_refunded(session: AsyncSession, payment: Payment, refund: Refund) -> None:
    collab = await _get(session, int(payment.reference_id), lock=True)
    meta = payment.meta or {}
    fee, owner_id = int(meta["fee_paise"]), int(meta["escrow_owner_id"])
    total = payment.amount_paise
    after = payment.refunded_paise
    before = after - refund.amount_paise
    # Cumulative proportional split so that a full refund reverses escrow and fee exactly.
    escrow_part = after * fee // total - before * fee // total
    fee_part = refund.amount_paise - escrow_part
    legs = [ledger.Leg(await ledger.get_account(session, "gateway_clearing"), "credit", refund.amount_paise)]
    meta: dict = {"payment_id": payment.id, "refund_id": refund.id, "escrow_paise": escrow_part, "fee_paise": fee_part}
    if fee_part > 0:
        legs.append(ledger.Leg(await ledger.get_account(session, "revenue:campaign_fees"), "debit", fee_part))
    if escrow_part > 0:
        release_id = await _release_txn_id(session, collab.id)
        if release_id is not None:
            # Money already left escrow: claw it back from the creator's earnings and our fee.
            creator_fee_part = collab.creator_fee_paise * escrow_part // collab.agreed_fee_paise
            net = escrow_part - creator_fee_part
            if net > 0:
                leg, released = await earnings.clawback_leg(session, source_txn_id=release_id,
                                                           owner_user_id=collab.creator_id, amount_paise=net)
                legs.append(leg)
                meta |= {"reverses_transaction_id": release_id, "released": released}
            if creator_fee_part > 0:
                legs.append(ledger.Leg(await ledger.get_account(session, "revenue:marketplace_fees"), "debit",
                                       creator_fee_part))
        else:
            legs.append(ledger.Leg(await _escrow(session, owner_id, lock=True), "debit", escrow_part))
    await ledger.post_transaction(
        session, kind="campaign_refund", idempotency_key=f"refund:{refund.id}", legs=legs, reference_type=SUBJECT,
        reference_id=collab.id, description=f"Refund for collaboration {collab.id}",
        meta=meta, created_by_id=refund.requested_by_id,
    )
    if payment.id == collab.funded_payment_id and payment.status == "refunded" \
            and collab.status not in ("cancelled", "completed"):
        collab.status = "cancelled"
        collab.cancelled_at = utcnow()
        collab.cancel_reason = refund.reason or "Payment refunded"
        await session.flush()


async def _on_failed(session: AsyncSession, payment: Payment) -> None:
    collab = await session.get(Collaboration, int(payment.reference_id))
    if collab is not None and collab.status == "awaiting_funding":
        await _notify_other(session, collab, "creator", None, title="Escrow payment failed",
                            body="Retry funding to start the collaboration.", type="payment_update")


payments.register_payment_handler(PURPOSE, on_captured=_on_captured, on_refunded=_on_refunded,
                                  on_failed=_on_failed)


async def _release(session: AsyncSession, collab: Collaboration, amount: int, actor_id: int | None) -> None:
    """Move `amount` (gross) from escrow to the creator's pending earnings, net of the creator fee."""
    if amount <= 0:
        return
    creator_fee = collab.creator_fee_paise * amount // collab.agreed_fee_paise
    net = amount - creator_fee
    hold_days = int(await get_setting(session, "payout.hold_days"))
    available_at = utcnow() + timedelta(days=hold_days)
    legs = [ledger.Leg(await _escrow(session, collab.escrow_owner_id or 0, lock=True), "debit", amount)]
    if net > 0:
        legs.append(ledger.Leg(await ledger.get_account(session, "earnings_pending", owner_user_id=collab.creator_id),
                               "credit", net))
    if creator_fee > 0:
        legs.append(ledger.Leg(await ledger.get_account(session, "revenue:marketplace_fees"), "credit", creator_fee))
    await ledger.post_transaction(
        session, kind="collaboration_release", idempotency_key=f"collab-release:{collab.id}", legs=legs,
        reference_type=SUBJECT, reference_id=collab.id, description=f"Collaboration {collab.id} payout",
        meta={"available_at": available_at.isoformat(), "creator_id": collab.creator_id, "gross_paise": amount,
              "creator_fee_paise": creator_fee},
        created_by_id=actor_id,
    )


async def _complete(session: AsyncSession, collab: Collaboration, actor_id: int | None, release_amount: int) -> None:
    await _release(session, collab, release_amount, actor_id)
    collab.status = "completed"
    collab.completed_at = utcnow()
    collab.status_before_dispute = None
    await session.execute(update(CreatorProfile).where(CreatorProfile.user_id == collab.creator_id)
                          .values(completed_collaborations=CreatorProfile.completed_collaborations + 1))
    await session.flush()
    net = release_amount - collab.creator_fee_paise * release_amount // collab.agreed_fee_paise
    data = {"collaboration_id": collab.id, "campaign_id": collab.campaign_id}
    if net > 0:
        await notify(session, user_id=collab.creator_id, type="payment_update", title="Payment released",
                     body=f"{_rupees(net)} added to your pending earnings.", data=data)
    await _notify_other(session, collab, None, actor_id, title="Collaboration completed")


# ---------------------------------------------------------------- deliverables
async def _lock_deliverable(session: AsyncSession, collab: Collaboration, deliverable_id: int
                            ) -> CollaborationDeliverable:
    d = (
        await session.execute(select(CollaborationDeliverable).where(CollaborationDeliverable.id == deliverable_id)
                              .with_for_update())
    ).scalar_one_or_none()
    if d is None or d.collaboration_id != collab.id:
        raise NotFound("Deliverable not found")
    return d


async def _mark_post_sponsored(session: AsyncSession, collab: Collaboration, post_id: int) -> None:
    if not await table_exists(session, "posts"):
        raise BadRequest("Linking posts is not available yet; submit content URLs instead", code="posts_unavailable")
    author = (await session.execute(text("SELECT author_id FROM posts WHERE id = :p"), {"p": post_id})
              ).scalar_one_or_none()
    if author is None or author != collab.creator_id:
        raise BadRequest("Post not found or not yours", code="invalid_post")
    brand = await _brand(session, collab.brand_id)
    # Sponsored content must always carry a disclosure.
    await session.execute(
        text("UPDATE posts SET is_sponsored = true, sponsor_brand_id = :b, disclosure_label = :label "
             "WHERE id = :p AND author_id = :c"),
        {"b": brand.id, "label": f"Paid partnership with {brand.name}"[:100], "p": post_id, "c": collab.creator_id},
    )


async def _refresh_progress(session: AsyncSession, collab: Collaboration, actor_id: int | None) -> None:
    statuses = [d.status for d in await _deliverables(session, collab.id)]
    if statuses and all(s == "approved" for s in statuses):
        await _complete(session, collab, actor_id, collab.agreed_fee_paise)
    elif any(s == "submitted" for s in statuses):
        collab.status = "in_review"
    else:
        collab.status = "active"
    await session.flush()


async def submit_deliverable(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, deliverable_id: int,
    data: DeliverableSubmit,
) -> CollaborationDeliverable:
    collab = await _get(session, collab_id, lock=True)
    if actor_id != collab.creator_id:
        raise Forbidden("Only the creator can submit deliverables")
    await _side(session, collab, actor_id, perms)
    if collab.status not in ("active", "in_review"):
        raise _transition_error(collab, "submit work for")
    d = await _lock_deliverable(session, collab, deliverable_id)
    if d.status not in ("pending", "revision_requested"):
        raise Conflict(f"This deliverable is {d.status.replace('_', ' ')}", code="invalid_transition")
    if data.post_id is not None:
        await _mark_post_sponsored(session, collab, data.post_id)
    d.post_id = data.post_id
    d.content_urls = list(data.content_urls)
    d.submission_note = data.note
    d.status = "submitted"
    d.submitted_at = utcnow()
    await session.flush()
    await _refresh_progress(session, collab, actor_id)
    await _notify_other(session, collab, "creator", actor_id, title="Deliverable submitted for review")
    return d


async def _review_guard(session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, deliverable_id: int
                        ) -> tuple[Collaboration, CollaborationDeliverable]:
    collab = await _get(session, collab_id, lock=True)
    if actor_id == collab.creator_id:
        raise Forbidden("Creators cannot review their own deliverables", code="self_review")
    await _side(session, collab, actor_id, perms)
    if collab.status not in ("active", "in_review"):
        raise _transition_error(collab, "review work for")
    d = await _lock_deliverable(session, collab, deliverable_id)
    if d.status != "submitted":
        raise Conflict("Only submitted deliverables can be reviewed", code="invalid_transition")
    return collab, d


async def approve_deliverable(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, deliverable_id: int, feedback: str | None
) -> CollaborationDeliverable:
    collab, d = await _review_guard(session, actor_id, perms, collab_id, deliverable_id)
    d.status, d.reviewed_by_id, d.reviewed_at, d.feedback = "approved", actor_id, utcnow(), feedback
    await session.flush()
    await notify(session, user_id=collab.creator_id, type="collaboration_update", title="Deliverable approved",
                 data={"collaboration_id": collab.id, "deliverable_id": d.id}, actor_id=actor_id)
    await _refresh_progress(session, collab, actor_id)
    return d


async def request_revision(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, deliverable_id: int, feedback: str
) -> CollaborationDeliverable:
    collab, d = await _review_guard(session, actor_id, perms, collab_id, deliverable_id)
    max_revisions = int(await get_setting(session, "campaign.max_revisions"))
    if d.revision_count >= max_revisions:
        raise Conflict(f"The revision limit ({max_revisions}) has been reached; approve or open a dispute",
                       code="revision_limit")
    d.status, d.reviewed_by_id, d.reviewed_at, d.feedback = "revision_requested", actor_id, utcnow(), feedback
    d.revision_count += 1
    await session.flush()
    await notify(session, user_id=collab.creator_id, type="collaboration_update", title="Revision requested",
                 body=feedback[:200], data={"collaboration_id": collab.id, "deliverable_id": d.id}, actor_id=actor_id)
    await _refresh_progress(session, collab, actor_id)
    return d


# ---------------------------------------------------------------- cancellation
async def _payment_remaining(session: AsyncSession, collab: Collaboration) -> int:
    if collab.funded_payment_id is None:
        return 0
    payment = await session.get(Payment, collab.funded_payment_id)
    return 0 if payment is None else payment.amount_paise - payment.refunded_paise


async def cancel(session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, reason: str) -> Collaboration:
    collab = await _get(session, collab_id, lock=True)
    side = await _side(session, collab, actor_id, perms)
    before = collab.status
    refund_needed = False
    if collab.status in ("negotiating", "awaiting_funding"):
        pass
    elif collab.status == "active":
        submitted = (
            await session.execute(select(CollaborationDeliverable.id).where(
                CollaborationDeliverable.collaboration_id == collab.id,
                CollaborationDeliverable.submitted_at.is_not(None)).limit(1))
        ).first()
        if submitted is not None:
            raise Conflict("Work has been submitted; open a dispute to cancel", code="dispute_required")
        refund_needed = True
    elif collab.status == "in_review":
        raise Conflict("Work has been submitted; open a dispute to cancel", code="dispute_required")
    else:
        raise _transition_error(collab, "cancel")
    collab.status = "cancelled"
    collab.cancelled_at = utcnow()
    collab.cancelled_by_id = actor_id
    collab.cancel_reason = reason
    await session.execute(update(CollaborationOffer).where(CollaborationOffer.collaboration_id == collab.id,
                                                           CollaborationOffer.status == "open")
                          .values(status="superseded"))
    await session.flush()
    refunded = 0
    if refund_needed and collab.funded_payment_id is not None:
        refunded = await _payment_remaining(session, collab)
        if refunded > 0:
            await payments.refund_payment(session, payment_id=collab.funded_payment_id, amount_paise=None,
                                          reason=f"Collaboration cancelled by {side}: {reason}"[:500],
                                          actor_id=actor_id)
    await audit(session, actor_id=actor_id, action="collaboration.cancel", entity_type=SUBJECT, entity_id=collab.id,
                before={"status": before}, after={"status": "cancelled", "refunded_paise": refunded, "side": side},
                reason=reason)
    await _notify_other(session, collab, side, actor_id, title="Collaboration cancelled", body=reason[:200])
    return collab


# ---------------------------------------------------------------- disputes
async def _counterparty(session: AsyncSession, subject_id: int, opener_id: int) -> int | None:
    collab = await _get(session, subject_id)
    if opener_id == collab.creator_id:
        return (await _brand(session, collab.brand_id)).owner_user_id
    role = await tenancy.brand_role(session, opener_id, collab.brand_id)
    if role is None or tenancy.ROLE_RANK[role] < tenancy.ROLE_RANK["manager"]:
        raise Forbidden("You are not a party to this collaboration")
    return collab.creator_id


async def open_dispute(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, data: DisputeOpen
) -> Dispute:
    collab = await _get(session, collab_id, lock=True)
    side = await _side(session, collab, actor_id, perms)
    if collab.status not in ("active", "in_review"):
        raise _transition_error(collab, "dispute")
    against = await _counterparty(session, collab.id, actor_id)
    existing = (
        await session.execute(select(Dispute.id).where(Dispute.subject_type == SUBJECT, Dispute.subject_id == collab.id,
                                                       Dispute.status.in_(("open", "under_review"))))
    ).first()
    if existing is not None:
        raise Conflict("A dispute is already open for this collaboration", code="dispute_exists")
    dispute = Dispute(subject_type=SUBJECT, subject_id=collab.id, opened_by_id=actor_id, against_user_id=against,
                      reason=data.reason, description=data.description, status="open")
    session.add(dispute)
    collab.status_before_dispute = collab.status
    collab.status = "disputed"
    await session.flush()
    await audit(session, actor_id=actor_id, action="collaboration.dispute_open", entity_type=SUBJECT,
                entity_id=collab.id, before={"status": collab.status_before_dispute},
                after={"status": "disputed", "dispute_id": dispute.id, "side": side}, reason=data.reason)
    await _notify_other(session, collab, side, actor_id, title="A dispute was opened", body=data.reason)
    return dispute


async def resolve_dispute(
    session: AsyncSession, dispute: Any, resolution: str, amount_paise: int | None, actor_id: int
) -> None:
    """Apply a dispute outcome (called by the disputes admin module via the registry)."""
    if resolution not in DISPUTE_RESOLUTIONS:
        raise BadRequest(f"Unknown resolution '{resolution}'")
    collab = await _get(session, int(dispute.subject_id), lock=True)
    if collab.status != "disputed":
        raise _transition_error(collab, "resolve a dispute on")
    before = collab.status_before_dispute
    payment = await session.get(Payment, collab.funded_payment_id) if collab.funded_payment_id else None
    if payment is None:
        raise Conflict("This collaboration has no captured escrow payment", code="not_funded")
    remaining = payment.amount_paise - payment.refunded_paise
    note = f"Dispute #{dispute.id} resolved: {resolution.replace('_', ' ')}"
    released = 0
    if resolution == "refund_full":
        collab.status = "cancelled"
        collab.cancelled_at = utcnow()
        collab.cancelled_by_id = actor_id
        collab.cancel_reason = note
        collab.status_before_dispute = None
        await session.flush()
        if remaining > 0:
            await payments.refund_payment(session, payment_id=payment.id, amount_paise=None, reason=note,
                                          actor_id=actor_id)
    elif resolution == "refund_partial":
        if amount_paise is None or not 0 < amount_paise < remaining:
            raise BadRequest(f"Partial refund must be between 1 and {remaining - 1} paise", code="invalid_amount")
        await payments.refund_payment(session, payment_id=payment.id, amount_paise=amount_paise, reason=note,
                                      actor_id=actor_id)
        fee = int(payment.meta["fee_paise"])
        escrow_refunded = payment.refunded_paise * fee // payment.amount_paise
        released = fee - escrow_refunded
        await _complete(session, collab, actor_id, released)
    elif resolution == "release_payment":
        released = collab.agreed_fee_paise
        await _complete(session, collab, actor_id, released)
    else:  # no_action
        collab.status = before or "active"
        collab.status_before_dispute = None
        await session.flush()
    await audit(session, actor_id=actor_id, action="collaboration.dispute_resolve", entity_type=SUBJECT,
                entity_id=collab.id, before={"status": "disputed", "previous_status": before},
                after={"status": collab.status, "resolution": resolution, "refund_paise": amount_paise,
                       "released_paise": released, "dispute_id": dispute.id})
    await _notify_other(session, collab, None, actor_id, title="Dispute resolved", body=note)


register_dispute_subject(SUBJECT, DisputeSubject(counterparty=_counterparty, resolve=resolve_dispute))


# ---------------------------------------------------------------- reviews
async def create_review(
    session: AsyncSession, actor_id: int, perms: set[str], collab_id: int, data: ReviewCreate
) -> CollaborationReview:
    collab = await _get(session, collab_id, lock=True)
    side = await _side(session, collab, actor_id, perms)
    if collab.status != "completed":
        raise Conflict("Reviews open once the collaboration is completed", code="invalid_transition")
    reviewee = collab.creator_id if side == "brand" else (await _brand(session, collab.brand_id)).owner_user_id
    existing = (
        await session.execute(select(CollaborationReview.id).where(
            CollaborationReview.collaboration_id == collab.id,
            or_(CollaborationReview.reviewer_side == side, CollaborationReview.reviewer_id == actor_id)))
    ).first()
    if existing is not None:
        raise Conflict("You have already reviewed this collaboration", code="already_reviewed")
    review = CollaborationReview(collaboration_id=collab.id, reviewer_id=actor_id, reviewee_id=reviewee,
                                 reviewer_side=side, rating=data.rating, comment=data.comment)
    session.add(review)
    await session.flush()
    if side == "brand":
        avg = (
            await session.execute(select(func.avg(CollaborationReview.rating)).where(
                CollaborationReview.reviewee_id == collab.creator_id, CollaborationReview.reviewer_side == "brand"))
        ).scalar_one()
        await session.execute(update(CreatorProfile).where(CreatorProfile.user_id == collab.creator_id)
                              .values(avg_campaign_rating=round(float(avg), 2) if avg is not None else None))
        await session.flush()
    await notify(session, user_id=reviewee, type="collaboration_update", title="You received a review",
                 body=f"{data.rating}/5", data={"collaboration_id": collab.id}, actor_id=actor_id)
    return review


async def list_reviews(session: AsyncSession, actor_id: int, perms: set[str], collab_id: int
                       ) -> list[CollaborationReview]:
    collab = await _get(session, collab_id)
    await _side(session, collab, actor_id, perms, min_role="analyst")
    return list((await session.execute(select(CollaborationReview).where(
        CollaborationReview.collaboration_id == collab.id).order_by(CollaborationReview.id))).scalars())


# ---------------------------------------------------------------- helpers for campaigns
async def cancel_unfunded_for_campaign(session: AsyncSession, campaign_id: int, actor_id: int, reason: str) -> int:
    """Cancel negotiating/awaiting-funding collaborations of a campaign (campaign row must be locked)."""
    rows = (
        await session.execute(select(Collaboration).where(
            Collaboration.campaign_id == campaign_id,
            Collaboration.status.in_(("negotiating", "awaiting_funding"))).with_for_update())
    ).scalars().all()
    for collab in rows:
        collab.status = "cancelled"
        collab.cancelled_at = utcnow()
        collab.cancelled_by_id = actor_id
        collab.cancel_reason = reason
        await notify(session, user_id=collab.creator_id, type="collaboration_update",
                     title="Collaboration cancelled", body=reason[:200],
                     data={"collaboration_id": collab.id, "campaign_id": campaign_id}, actor_id=actor_id)
    await session.flush()
    return len(rows)


async def link_application_if_any(session: AsyncSession, collab: Collaboration) -> None:
    app_row = (
        await session.execute(select(CampaignApplication).where(
            CampaignApplication.campaign_id == collab.campaign_id, CampaignApplication.creator_id == collab.creator_id,
            CampaignApplication.status.in_(("submitted", "shortlisted"))).with_for_update())
    ).scalar_one_or_none()
    if app_row is not None:
        app_row.status = "accepted"
        app_row.reviewed_at = utcnow()
        collab.application_id = app_row.id
    await session.execute(update(CampaignInvitation).where(
        CampaignInvitation.campaign_id == collab.campaign_id, CampaignInvitation.creator_id == collab.creator_id,
        CampaignInvitation.status == "pending", CampaignInvitation.id != (collab.invitation_id or -1))
        .values(status="cancelled", responded_at=utcnow()))
    await session.flush()
