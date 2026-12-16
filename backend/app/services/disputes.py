"""Dispute handling: party/staff messaging and controlled resolution through registered subjects."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.security import utcnow
from app.db.models.moderation import Dispute, DisputeMessage
from app.services.audit import audit
from app.services.notifications import notify
from app.services.registries import DISPUTE_RESOLUTIONS, DISPUTE_SUBJECTS

STAFF_PERMISSION = "disputes:handle"


def _is_party(dispute: Dispute, user_id: int) -> bool:
    return user_id in (dispute.opened_by_id, dispute.against_user_id)


async def get_for_viewer(session: AsyncSession, dispute_id: int, user_id: int, permissions: set[str]) -> Dispute:
    dispute = await session.get(Dispute, dispute_id)
    if dispute is None or not (_is_party(dispute, user_id) or STAFF_PERMISSION in permissions):
        raise NotFound("Dispute not found")
    return dispute


async def add_message(session: AsyncSession, dispute: Dispute, author_id: int, body: str) -> DisputeMessage:
    if dispute.status not in ("open", "under_review"):
        raise Conflict("This dispute is closed")
    msg = DisputeMessage(dispute_id=dispute.id, author_id=author_id, body=body)
    session.add(msg)
    await session.flush()
    for uid in {dispute.opened_by_id, dispute.against_user_id} - {author_id, None}:
        await notify(session, user_id=uid, type="system", title="New message on a dispute",  # type: ignore[arg-type]
                     data={"dispute_id": dispute.id}, actor_id=author_id)
    return msg


async def cancel(session: AsyncSession, dispute: Dispute, user_id: int) -> Dispute:
    if dispute.opened_by_id != user_id:
        raise Forbidden("Only the person who opened the dispute can withdraw it")
    if dispute.status not in ("open", "under_review"):
        raise Conflict("This dispute is closed")
    subject = DISPUTE_SUBJECTS.get(dispute.subject_type)
    if subject is not None:
        await subject.resolve(session, dispute, "no_action", None, user_id)
    dispute.status, dispute.resolved_at = "cancelled", utcnow()
    await session.flush()
    return dispute


async def mark_under_review(session: AsyncSession, dispute_id: int, actor_id: int) -> Dispute:
    dispute = (await session.execute(select(Dispute).where(Dispute.id == dispute_id).with_for_update())).scalar_one_or_none()
    if dispute is None:
        raise NotFound("Dispute not found")
    if dispute.status != "open":
        raise Conflict("Dispute is not open")
    dispute.status = "under_review"
    await audit(session, actor_id=actor_id, action="dispute.review", entity_type="dispute", entity_id=dispute.id)
    await session.flush()
    return dispute


async def resolve(
    session: AsyncSession, *, dispute_id: int, actor_id: int, resolution: str, amount_paise: int | None, note: str,
    reject: bool = False,
) -> Dispute:
    if resolution not in DISPUTE_RESOLUTIONS:
        raise BadRequest("Unknown resolution")
    dispute = (await session.execute(select(Dispute).where(Dispute.id == dispute_id).with_for_update())).scalar_one_or_none()
    if dispute is None:
        raise NotFound("Dispute not found")
    if dispute.status not in ("open", "under_review"):
        raise Conflict("Dispute already closed")
    if _is_party(dispute, actor_id):
        raise Forbidden("You cannot resolve a dispute you are a party to")
    if resolution == "refund_partial" and not amount_paise:
        raise BadRequest("A partial refund needs an amount")
    subject = DISPUTE_SUBJECTS.get(dispute.subject_type)
    if subject is None:
        raise BadRequest(f"No resolution handler for '{dispute.subject_type}'")
    effective = "no_action" if reject else resolution
    await subject.resolve(session, dispute, effective, amount_paise, actor_id)
    dispute.status = "rejected" if reject else "resolved"
    dispute.resolution = effective
    dispute.resolution_amount_paise = amount_paise if effective == "refund_partial" else None
    dispute.resolution_note = note
    dispute.resolved_by_id, dispute.resolved_at = actor_id, utcnow()
    await session.flush()
    await audit(session, actor_id=actor_id, action="dispute.resolve", entity_type="dispute", entity_id=dispute.id,
                after={"resolution": effective, "amount_paise": amount_paise, "status": dispute.status}, reason=note)
    for uid in {dispute.opened_by_id, dispute.against_user_id} - {None}:
        await notify(session, user_id=uid, type="payment_update", title="Your dispute has been decided",  # type: ignore[arg-type]
                     body=note, data={"dispute_id": dispute.id, "resolution": effective})
    return dispute
