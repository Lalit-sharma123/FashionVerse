"""Sponsored advertising: brand ad campaigns, funding, review, serving, delivery events and spend
recognition.

Money flow (ledger):
  funding capture   payment-captured:{payment.id}  debit gateway_clearing / credit ad_escrow (brand owner)
  daily spend       ad-spend:{campaign_id}:{day}   debit ad_escrow / credit revenue:ads (taxable) + tax_payable
  unspent refund    refund:{refund.id}             debit ad_escrow / credit gateway_clearing
Funding amounts are GST-inclusive; tax is recognised together with the spend it relates to.

Impressions and clicks are platform-measured. A repeat event by the same viewer on the same creative
within `ads.impression_dedupe_seconds`, or by the sponsoring brand's own team, is recorded but not
billed. Days are UTC calendar days; a day is recognised once it has ended (or the campaign has).
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, NotFound, PaymentRequired
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.ads import AdCampaign, AdClick, AdCreative, AdImpression
from app.db.models.identity import UserPreferences, UserProfile
from app.db.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.db.models.payments import Payment, Refund
from app.services import entitlements, invoices, ledger, payments, references
from app.services.audit import audit
from app.services.notifications import notify
from app.services.platform_settings import get_setting
from app.services.registries import FeedSlotRequest, register_feed_injector
from app.services.tenancy import brand_role, get_brand_or_404, require_brand_access

log = get_logger(__name__)

PURPOSE = "ad_campaign"
TARGETING_KEYS = ("interests", "categories", "regions")
EDITABLE_STATUSES = ("draft",)
SERVING_STATUSES = ("active",)


# ---------------------------------------------------------------- helpers
def clean_targeting(targeting: dict[str, Any] | None) -> dict[str, list[str]]:
    clean: dict[str, list[str]] = {}
    for key, values in (targeting or {}).items():
        if key not in TARGETING_KEYS:
            raise BadRequest(f"Unsupported targeting '{key}'. Allowed: {', '.join(TARGETING_KEYS)}",
                             code="invalid_targeting")
        if not isinstance(values, list) or len(values) > 30 or not all(isinstance(v, str) for v in values):
            raise BadRequest(f"Targeting '{key}' must be a list of up to 30 strings", code="invalid_targeting")
        vals = sorted({v.strip().lower()[:60] for v in values if v.strip()})
        if vals:
            clean[key] = vals
    return clean


async def _campaign_for_team(session: AsyncSession, user_id: int, campaign_id: int, *, min_role: str = "manager"
                             ) -> AdCampaign:
    campaign = await session.get(AdCampaign, campaign_id)
    if campaign is None or campaign.deleted_at is not None:
        raise NotFound("Ad campaign not found")
    await require_brand_access(session, user_id, campaign.brand_id, min_role=min_role)
    return campaign


async def _lock_campaign(session: AsyncSession, campaign_id: int) -> AdCampaign:
    campaign = (await session.execute(select(AdCampaign).where(AdCampaign.id == campaign_id).with_for_update())
                ).scalar_one_or_none()
    if campaign is None or campaign.deleted_at is not None:
        raise NotFound("Ad campaign not found")
    return campaign


async def recognized_spend(session: AsyncSession, campaign_id: int) -> int:
    value = (await session.execute(
        select(func.coalesce(func.sum(LedgerEntry.amount_paise), 0))
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(LedgerTransaction.kind == "ad_spend", LedgerTransaction.reference_type == "ad_campaign",
               LedgerTransaction.reference_id == str(campaign_id), LedgerAccount.code == "ad_escrow",
               LedgerEntry.direction == "debit")
    )).scalar_one()
    return int(value)


async def _refunded(session: AsyncSession, campaign: AdCampaign) -> int:
    if campaign.funded_payment_id is None:
        return 0
    payment = await session.get(Payment, campaign.funded_payment_id)
    return payment.refunded_paise if payment else 0


async def remaining_budget(session: AsyncSession, campaign: AdCampaign) -> int:
    if campaign.funded_payment_id is None:
        return 0
    return max(0, campaign.budget_paise - await recognized_spend(session, campaign.id) - await _refunded(session, campaign))


# ---------------------------------------------------------------- brand-side management
async def create_campaign(session: AsyncSession, user_id: int, data: dict[str, Any]) -> AdCampaign:
    brand = await require_brand_access(session, user_id, data["brand_id"], min_role="manager")
    ads_enabled = await entitlements.get_limit(session, brand.owner_user_id, "ads_enabled")
    if ads_enabled is not None and ads_enabled < 1:
        raise PaymentRequired("Sponsored ads are not included in your plan. Upgrade to advertise.",
                              code="plan_limit_reached", details={"feature": "ads_enabled"})
    await _validate_budget(session, data["budget_paise"], data["daily_budget_paise"], data["starts_at"],
                           data["ends_at"])
    campaign = AdCampaign(
        brand_id=brand.id, created_by_id=user_id, name=data["name"], objective=data["objective"],
        placement=data["placement"], budget_paise=data["budget_paise"], daily_budget_paise=data["daily_budget_paise"],
        cpm_paise=int(await get_setting(session, "ads.cpm_paise")), targeting=clean_targeting(data.get("targeting")),
        starts_at=data["starts_at"], ends_at=data["ends_at"], status="draft",
    )
    session.add(campaign)
    await session.flush()
    return campaign


async def _validate_budget(session: AsyncSession, budget: int, daily: int, starts_at: datetime, ends_at: datetime
                           ) -> None:
    minimum = int(await get_setting(session, "ads.min_daily_budget_paise"))
    if daily < minimum:
        raise BadRequest(f"Daily budget must be at least ₹{minimum / 100:,.2f}", code="daily_budget_too_low")
    if budget < daily:
        raise BadRequest("Total budget must be at least the daily budget", code="budget_too_low")
    if ends_at <= starts_at:
        raise BadRequest("End must be after start", code="invalid_window")
    if ends_at <= utcnow():
        raise BadRequest("End must be in the future", code="invalid_window")


async def update_campaign(session: AsyncSession, user_id: int, campaign_id: int, changes: dict[str, Any]
                          ) -> AdCampaign:
    campaign = await _campaign_for_team(session, user_id, campaign_id)
    campaign = await _lock_campaign(session, campaign.id)
    if campaign.status not in EDITABLE_STATUSES:
        raise Conflict("Only draft campaigns can be edited", code="invalid_status")
    if "targeting" in changes:
        changes["targeting"] = clean_targeting(changes["targeting"])
    for key, value in changes.items():
        setattr(campaign, key, value)
    await _validate_budget(session, campaign.budget_paise, campaign.daily_budget_paise, campaign.starts_at,
                           campaign.ends_at)
    await session.flush()
    return campaign


async def delete_campaign(session: AsyncSession, user_id: int, campaign_id: int) -> None:
    campaign = await _campaign_for_team(session, user_id, campaign_id)
    if campaign.status not in ("draft", "rejected", "completed"):
        raise Conflict("Only draft, rejected or completed campaigns can be deleted", code="invalid_status")
    campaign.deleted_at = utcnow()
    await session.flush()


async def list_campaigns(session: AsyncSession, user_id: int, brand_id: int, *, status: str | None, limit: int,
                         offset: int) -> tuple[list[AdCampaign], int]:
    await require_brand_access(session, user_id, brand_id, min_role="analyst")
    stmt = select(AdCampaign).where(AdCampaign.brand_id == brand_id, AdCampaign.deleted_at.is_(None))
    if status:
        stmt = stmt.where(AdCampaign.status == status)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    items = (await session.execute(stmt.order_by(AdCampaign.created_at.desc()).limit(limit).offset(offset))).scalars()
    return list(items), total


async def get_campaign(session: AsyncSession, user_id: int, campaign_id: int) -> AdCampaign:
    return await _campaign_for_team(session, user_id, campaign_id, min_role="analyst")


async def list_creatives(session: AsyncSession, campaign_id: int) -> list[AdCreative]:
    return list((await session.execute(
        select(AdCreative).where(AdCreative.ad_campaign_id == campaign_id, AdCreative.status != "removed")
        .order_by(AdCreative.id))).scalars())


async def add_creative(session: AsyncSession, user_id: int, campaign_id: int, data: dict[str, Any]) -> AdCreative:
    campaign = await _campaign_for_team(session, user_id, campaign_id)
    if campaign.status not in ("draft", "paused", "active"):
        raise Conflict("Creatives cannot be added to this campaign", code="invalid_status")
    if data.get("post_id") is None and data.get("product_id") is None:
        raise BadRequest("A creative needs a post or a product", code="creative_subject_required")
    if campaign.placement in ("feed", "explore") and data.get("post_id") is None:
        raise BadRequest("Feed and explore placements need a post", code="creative_post_required")
    url = data.get("cta_url")
    if url is not None and not url.lower().startswith("https://"):
        raise BadRequest("Call-to-action links must use https", code="invalid_cta_url")
    if data.get("post_id") is not None:
        await references.require_brand_promotable_post(session, campaign.brand_id, data["post_id"])
    if data.get("product_id") is not None:
        await references.require_live_products(session, [data["product_id"]], brand_id=campaign.brand_id)
    creative = AdCreative(ad_campaign_id=campaign.id, post_id=data.get("post_id"), product_id=data.get("product_id"),
                          headline=data.get("headline"), cta_url=url, status="active")
    session.add(creative)
    await session.flush()
    return creative


async def remove_creative(session: AsyncSession, user_id: int, campaign_id: int, creative_id: int) -> None:
    await _campaign_for_team(session, user_id, campaign_id)
    creative = await session.get(AdCreative, creative_id)
    if creative is None or creative.ad_campaign_id != campaign_id:
        raise NotFound("Creative not found")
    creative.status = "removed"
    await session.flush()


async def submit_campaign(session: AsyncSession, user_id: int, campaign_id: int) -> Payment:
    campaign = await _campaign_for_team(session, user_id, campaign_id)
    campaign = await _lock_campaign(session, campaign.id)
    if campaign.status != "draft":
        raise Conflict("Only draft campaigns can be submitted", code="invalid_status")
    if not await list_creatives(session, campaign.id):
        raise BadRequest("Add at least one creative before submitting", code="no_creatives")
    brand = await get_brand_or_404(session, campaign.brand_id)
    ads_enabled = await entitlements.get_limit(session, brand.owner_user_id, "ads_enabled")
    if ads_enabled is not None and ads_enabled < 1:
        raise PaymentRequired("Sponsored ads are not included in your plan.", code="plan_limit_reached")
    await _validate_budget(session, campaign.budget_paise, campaign.daily_budget_paise, campaign.starts_at,
                           campaign.ends_at)
    tax, bps = await invoices.tax_for(session, campaign.budget_paise)
    return await payments.create_payment(
        session, user_id=user_id, purpose=PURPOSE, reference_type="ad_campaign", reference_id=campaign.id,
        amount_paise=campaign.budget_paise, idempotency_key=f"ad-campaign-funding:{campaign.id}:{campaign.budget_paise}",
        tax_paise=tax, meta={"brand_id": campaign.brand_id, "tax_bps": bps,
                             "description": f"Sponsored ads budget — {campaign.name}"},
    )


async def set_paused(session: AsyncSession, user_id: int, campaign_id: int, paused: bool) -> AdCampaign:
    campaign = await _campaign_for_team(session, user_id, campaign_id)
    campaign = await _lock_campaign(session, campaign.id)
    if paused and campaign.status != "active":
        raise Conflict("Only active campaigns can be paused", code="invalid_status")
    if not paused and campaign.status != "paused":
        raise Conflict("Only paused campaigns can be resumed", code="invalid_status")
    if not paused and campaign.ends_at <= utcnow():
        raise Conflict("The campaign has ended", code="campaign_ended")
    campaign.status = "paused" if paused else "active"
    await session.flush()
    return campaign


# ---------------------------------------------------------------- payment handlers
async def _on_captured(session: AsyncSession, payment: Payment) -> None:
    campaign = await _lock_campaign(session, int(payment.reference_id))
    brand = await get_brand_or_404(session, campaign.brand_id)
    clearing = await ledger.get_account(session, "gateway_clearing")
    escrow = await ledger.get_account(session, "ad_escrow", owner_user_id=brand.owner_user_id)
    await ledger.transfer(session, kind="payment_captured", idempotency_key=f"payment-captured:{payment.id}",
                          debit=clearing, credit=escrow, amount=payment.amount_paise, reference_type="payment",
                          reference_id=payment.id, description=f"Ad budget for campaign {campaign.id}")
    await invoices.ensure_invoice_for_payment(session, payment)
    if campaign.status == "draft" and campaign.funded_payment_id is None:
        campaign.funded_payment_id = payment.id
        campaign.status = "pending_review"
        await session.flush()
    else:
        # Funded twice or no longer fundable: return the money.
        await payments.refund_payment(session, payment_id=payment.id, amount_paise=None,
                                      reason="Campaign is no longer awaiting funding", actor_id=None)
    await notify(session, user_id=payment.user_id, type="campaign_update", title="Ad campaign submitted for review",
                 body=f"'{campaign.name}' is funded and awaiting review.", data={"ad_campaign_id": campaign.id})


async def _on_refunded(session: AsyncSession, payment: Payment, refund: Refund) -> None:
    campaign = await session.get(AdCampaign, int(payment.reference_id))
    brand = await get_brand_or_404(session, campaign.brand_id) if campaign else None
    owner = brand.owner_user_id if brand else payment.user_id
    escrow = await ledger.get_account(session, "ad_escrow", owner_user_id=owner, lock=True)
    from_escrow = min(refund.amount_paise, await ledger.balance(session, escrow))
    remainder = refund.amount_paise - from_escrow
    legs = [ledger.Leg(await ledger.get_account(session, "gateway_clearing"), "credit", refund.amount_paise)]
    if from_escrow > 0:
        legs.append(ledger.Leg(escrow, "debit", from_escrow))
    if remainder > 0:  # already recognised as revenue: reverse revenue and tax
        taxable, tax = invoices.split_inclusive(remainder, int(payment.meta.get("tax_bps") or 0))
        legs.append(ledger.Leg(await ledger.get_account(session, "revenue:ads"), "debit", taxable))
        if tax:
            legs.append(ledger.Leg(await ledger.get_account(session, "tax_payable"), "debit", tax))
    await ledger.post_transaction(session, kind="refund", idempotency_key=f"refund:{refund.id}", legs=legs,
                                  reference_type="refund", reference_id=refund.id,
                                  description=f"Ad budget refund (payment {payment.id})",
                                  created_by_id=refund.requested_by_id)
    await invoices.sync_invoice_refund(session, payment)


payments.register_payment_handler(PURPOSE, on_captured=_on_captured, on_refunded=_on_refunded)


# ---------------------------------------------------------------- admin review
async def admin_review(session: AsyncSession, campaign_id: int, *, approve: bool, note: str | None, actor_id: int
                       ) -> AdCampaign:
    campaign = await _lock_campaign(session, campaign_id)
    if campaign.status != "pending_review":
        raise Conflict("Campaign is not awaiting review", code="invalid_status")
    before = {"status": campaign.status}
    campaign.review_note, campaign.reviewed_by_id, campaign.reviewed_at = note, actor_id, utcnow()
    if approve:
        campaign.status = "active"
    else:
        campaign.status = "rejected"
        await session.flush()
        remaining = await remaining_budget(session, campaign)
        if remaining > 0 and campaign.funded_payment_id is not None:
            await payments.refund_payment(session, payment_id=campaign.funded_payment_id, amount_paise=remaining,
                                          reason=f"Ad campaign rejected: {note or ''}".strip(), actor_id=actor_id)
    await session.flush()
    await audit(session, actor_id=actor_id, action="ad_campaign.approve" if approve else "ad_campaign.reject",
                entity_type="ad_campaign", entity_id=campaign.id, before=before, after={"status": campaign.status},
                reason=note)
    if campaign.created_by_id:
        await notify(session, user_id=campaign.created_by_id, type="campaign_update",
                     title="Ad campaign approved" if approve else "Ad campaign rejected",
                     body=(f"'{campaign.name}' will run from {campaign.starts_at:%d %b %Y}." if approve
                           else f"'{campaign.name}' was rejected and its budget refunded. {note or ''}".strip()),
                     data={"ad_campaign_id": campaign.id})
    return campaign


async def admin_list(session: AsyncSession, *, status: str | None, limit: int, offset: int
                     ) -> tuple[list[AdCampaign], int]:
    stmt = select(AdCampaign).where(AdCampaign.deleted_at.is_(None))
    if status:
        stmt = stmt.where(AdCampaign.status == status)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    items = (await session.execute(stmt.order_by(AdCampaign.created_at).limit(limit).offset(offset))).scalars()
    return list(items), total


# ---------------------------------------------------------------- serving
async def _servable_campaigns(session: AsyncSession, placement: str, now: datetime) -> list[AdCampaign]:
    campaigns = list((await session.execute(
        select(AdCampaign).where(AdCampaign.placement == placement, AdCampaign.status.in_(SERVING_STATUSES),
                                 AdCampaign.deleted_at.is_(None), AdCampaign.starts_at <= now,
                                 AdCampaign.ends_at > now, AdCampaign.funded_payment_id.is_not(None))
    )).scalars())
    if not campaigns:
        return []
    ids = [c.id for c in campaigns]
    today = now.date()
    counts = {
        cid: (int(total), int(today_n)) for cid, total, today_n in (await session.execute(
            select(AdImpression.campaign_id, func.count(),
                   func.count().filter(AdImpression.day == today))
            .where(AdImpression.campaign_id.in_(ids), AdImpression.billable.is_(True))
            .group_by(AdImpression.campaign_id)
        )).all()
    }
    refunded = dict((await session.execute(
        select(Payment.id, Payment.refunded_paise).where(Payment.id.in_([c.funded_payment_id for c in campaigns]))
    )).all())
    servable = []
    for c in campaigns:
        total, today_n = counts.get(c.id, (0, 0))
        budget = c.budget_paise - int(refunded.get(c.funded_payment_id, 0))
        if total * c.cpm_paise // 1000 >= budget:
            continue
        if today_n * c.cpm_paise // 1000 >= c.daily_budget_paise:
            continue
        servable.append(c)
    return servable


def _matches(targeting: dict[str, list[str]], signals: dict[str, set[str]] | None) -> bool:
    if not targeting:
        return True
    if signals is None:
        return False
    return all(set(values) & signals.get(key, set()) for key, values in targeting.items())


async def _viewer_signals(session: AsyncSession, user_id: int) -> dict[str, set[str]]:
    prefs = await session.get(UserPreferences, user_id)
    profile = await session.get(UserProfile, user_id)

    def low(values: Any) -> set[str]:
        return {str(v).strip().lower() for v in (values or []) if v}

    return {
        "interests": low(prefs.fashion_interests if prefs else []) | low(prefs.style_preferences if prefs else []),
        "categories": low(prefs.categories if prefs else []),
        "regions": low([profile.region, profile.city, profile.country] if profile else []),
    }


async def sponsored_items(session: AsyncSession, request: FeedSlotRequest, now: datetime | None = None
                          ) -> list[dict[str, Any]]:
    now = now or utcnow()
    if request.count <= 0:
        return []
    campaigns = await _servable_campaigns(session, request.placement, now)
    if not campaigns:
        return []
    signals = await _viewer_signals(session, request.user_id) if request.user_id else None
    campaigns = [c for c in campaigns if _matches(c.targeting, signals)]
    if not campaigns:
        return []
    creatives = list((await session.execute(
        select(AdCreative).where(AdCreative.ad_campaign_id.in_([c.id for c in campaigns]),
                                 AdCreative.status == "active")
    )).scalars())
    by_campaign = {c.id: c for c in campaigns}
    eligible = [cr for cr in creatives
                if (cr.post_id is not None or request.placement == "product")]
    random.shuffle(eligible)
    items, used_campaigns = [], set()
    for cr in eligible:
        if len(items) >= request.count:
            break
        if cr.ad_campaign_id in used_campaigns:
            continue  # one creative per campaign per slot request
        used_campaigns.add(cr.ad_campaign_id)
        campaign = by_campaign[cr.ad_campaign_id]
        items.append({
            "post_id": cr.post_id, "product_id": cr.product_id, "ad_creative_id": cr.id, "ad_campaign_id": campaign.id,
            "label": "Sponsored", "sponsor_brand_id": campaign.brand_id, "headline": cr.headline,
            "cta_url": cr.cta_url, "objective": campaign.objective,
        })
    return items


async def feed_injector(session: AsyncSession, request: FeedSlotRequest) -> list[dict[str, Any]]:
    """Registered with the feed. Never raises: ad failures must not break the feed."""
    try:
        async with session.begin_nested():
            return await sponsored_items(session, request)
    except Exception:
        log.exception("ad_injector_failed", placement=request.placement)
        return []


register_feed_injector(feed_injector)


# ---------------------------------------------------------------- delivery events
def viewer_key(user_id: int | None, client_ip: str | None) -> str:
    if user_id is not None:
        return f"u:{user_id}"
    digest = hashlib.sha256((client_ip or "unknown").encode()).hexdigest()[:40]
    return f"ip:{digest}"


async def record_event(session: AsyncSession, model: type[AdImpression] | type[AdClick], *, creative_id: int,
                       user_id: int | None, client_ip: str | None, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    row = (await session.execute(
        select(AdCreative, AdCampaign).join(AdCampaign, AdCampaign.id == AdCreative.ad_campaign_id)
        .where(AdCreative.id == creative_id)
    )).first()
    if row is None:
        raise NotFound("Ad not found")
    creative, campaign = row
    servable = (campaign.status in SERVING_STATUSES and creative.status == "active" and campaign.deleted_at is None
                and campaign.starts_at <= now < campaign.ends_at)
    if not servable:
        return {"recorded": False, "billable": False}
    key = viewer_key(user_id, client_ip)
    window = int(await get_setting(session, "ads.impression_dedupe_seconds"))
    recent = (await session.execute(
        select(model.id).where(model.creative_id == creative.id, model.viewer_key == key,
                               model.created_at > now - timedelta(seconds=window)).limit(1)
    )).first()
    billable = recent is None
    if billable and user_id is not None:
        billable = await brand_role(session, user_id, campaign.brand_id) is None  # own team views are free
    session.add(model(creative_id=creative.id, campaign_id=campaign.id, user_id=user_id, viewer_key=key,
                      day=now.date(), billable=billable, created_at=now))
    await session.flush()
    return {"recorded": True, "billable": billable}


# ---------------------------------------------------------------- spend recognition
async def _complete(session: AsyncSession, campaign: AdCampaign, now: datetime, reason: str) -> None:
    campaign.status, campaign.completed_at = "completed", now
    await session.flush()
    remaining = await remaining_budget(session, campaign)
    if remaining > 0 and campaign.funded_payment_id is not None:
        await payments.refund_payment(session, payment_id=campaign.funded_payment_id, amount_paise=remaining,
                                      reason=f"Unspent ad budget ({reason})", actor_id=None)
    if campaign.created_by_id:
        await notify(session, user_id=campaign.created_by_id, type="campaign_update", title="Ad campaign completed",
                     body=f"'{campaign.name}' has finished. Unspent budget: ₹{remaining / 100:,.2f} refunded.",
                     data={"ad_campaign_id": campaign.id})


async def recognize_ad_spend(session: AsyncSession, now: datetime | None = None) -> int:
    """Scheduler: recognise billable delivery as revenue, complete finished campaigns and refund leftovers.
    Returns the number of spend transactions posted."""
    now = now or utcnow()
    today = now.date()
    tax_bps = await invoices.gst_bps(session)
    posted = 0
    campaigns = list((await session.execute(
        select(AdCampaign).where(AdCampaign.status.in_(("active", "paused", "pending_review")),
                                 AdCampaign.deleted_at.is_(None))
        .order_by(AdCampaign.id).with_for_update(skip_locked=True)
    )).scalars())
    for campaign in campaigns:
        if campaign.status == "pending_review":
            if now >= campaign.ends_at:
                campaign.review_note = "Expired before review"
                await _complete(session, campaign, now, "expired before review")
            continue
        ended = now >= campaign.ends_at
        days = (await session.execute(
            select(AdImpression.day, func.count())
            .where(AdImpression.campaign_id == campaign.id, AdImpression.billable.is_(True))
            .group_by(AdImpression.day).order_by(AdImpression.day)
        )).all()
        brand = await get_brand_or_404(session, campaign.brand_id)
        for day, impressions in days:
            if not ended and day >= today:
                continue
            posted += await _recognize_day(session, campaign, brand.owner_user_id, day, int(impressions), tax_bps)
        campaign.spent_paise = await recognized_spend(session, campaign.id)
        await session.flush()
        if ended:
            await _complete(session, campaign, now, "campaign ended")
        elif await remaining_budget(session, campaign) <= 0:
            await _complete(session, campaign, now, "budget exhausted")
    log.info("ad_spend_recognized", transactions=posted)
    return posted


async def _recognize_day(session: AsyncSession, campaign: AdCampaign, owner_id: int, day: date, impressions: int,
                         tax_bps: int) -> int:
    key = f"ad-spend:{campaign.id}:{day.isoformat()}"
    if (await session.execute(select(LedgerTransaction.id).where(LedgerTransaction.idempotency_key == key))).first():
        return 0
    escrow = await ledger.get_account(session, "ad_escrow", owner_user_id=owner_id, lock=True)
    amount = min(impressions * campaign.cpm_paise // 1000, campaign.daily_budget_paise,
                 await remaining_budget(session, campaign), await ledger.balance(session, escrow))
    if amount <= 0:
        return 0
    taxable, tax = invoices.split_inclusive(amount, tax_bps)
    legs = [ledger.Leg(escrow, "debit", amount),
            ledger.Leg(await ledger.get_account(session, "revenue:ads"), "credit", taxable)]
    if tax:
        legs.append(ledger.Leg(await ledger.get_account(session, "tax_payable"), "credit", tax))
    _, created = await ledger.post_transaction(
        session, kind="ad_spend", idempotency_key=key, legs=legs, reference_type="ad_campaign",
        reference_id=campaign.id, description=f"Ad delivery {day.isoformat()}",
        meta={"day": day.isoformat(), "impressions": impressions, "cpm_paise": campaign.cpm_paise},
    )
    return int(created)


# ---------------------------------------------------------------- reporting
async def campaign_report(session: AsyncSession, user_id: int, campaign_id: int) -> dict[str, Any]:
    campaign = await _campaign_for_team(session, user_id, campaign_id, min_role="analyst")
    imp = (await session.execute(
        select(func.count(), func.count().filter(AdImpression.billable.is_(True)),
               func.count(func.distinct(AdImpression.viewer_key)))
        .where(AdImpression.campaign_id == campaign.id)
    )).one()
    clicks = (await session.execute(
        select(func.count().filter(AdClick.billable.is_(True))).where(AdClick.campaign_id == campaign.id)
    )).scalar_one()
    daily_imp = dict((await session.execute(
        select(AdImpression.day, func.count()).where(AdImpression.campaign_id == campaign.id,
                                                     AdImpression.billable.is_(True)).group_by(AdImpression.day)
    )).all())
    daily_clk = dict((await session.execute(
        select(AdClick.day, func.count()).where(AdClick.campaign_id == campaign.id,
                                                AdClick.billable.is_(True)).group_by(AdClick.day)
    )).all())
    spend = await recognized_spend(session, campaign.id)
    billable_impressions, total_clicks = int(imp[1]), int(clicks)
    return {
        "campaign_id": campaign.id, "status": campaign.status, "budget_paise": campaign.budget_paise,
        "impressions": billable_impressions, "impressions_total": int(imp[0]), "reach": int(imp[2]),
        "clicks": total_clicks,
        "ctr_bps": total_clicks * 10_000 // billable_impressions if billable_impressions else 0,
        "spend_paise": spend, "remaining_paise": await remaining_budget(session, campaign),
        "effective_cpm_paise": spend * 1000 // billable_impressions if billable_impressions else 0,
        "cpc_paise": spend // total_clicks if total_clicks else 0,
        "daily": [{"day": d, "impressions": int(daily_imp.get(d, 0)), "clicks": int(daily_clk.get(d, 0))}
                  for d in sorted(set(daily_imp) | set(daily_clk))],
        "measurement": "platform",
    }
