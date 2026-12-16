"""Stylist bookings: slot holds, payment escrow, completion settlement, cancellations/refunds,
reviews, disputes, reminders and the stylist dashboard.

Money flow (all integer paise, double-entry, deterministic idempotency keys):
  * capture    `payment-captured:{payment.id}`   debit gateway_clearing / credit booking_escrow(stylist)
  * settlement `booking-settle:{booking.id}`     debit booking_escrow; credit earnings_pending(stylist)
               (amount − commission, meta.available_at = now + payout.hold_days) and
               revenue:stylist_commission (commission = apply_bps(amount, booking.commission_bps))
  * refund     `refund:{refund.id}`              debit booking_escrow / credit gateway_clearing
  * reversal   `booking-settle-reversal:{refund.id}` when a refund exceeds what is still in escrow for
               the booking (dispute after settlement): debit revenue:stylist_commission and the stylist's
               earnings_available (pro rata) / credit booking_escrow. earnings_available is used because the
               earnings release task always moves the full settled amount out of earnings_pending.

Per booking the escrow holds `price − refund_paise − settled_paise`, which is always ≥ 0.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.identity import User
from app.db.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.db.models.moderation import Dispute
from app.db.models.payments import Payment, Refund
from app.db.models.stylists import Booking, BookingReview, StylingService, Stylist
from app.schemas.bookings import BookingCreate, DisputeCreate, MeetingUpdate, ReviewCreate
from app.services import ledger, payments
from app.services.availability import has_conflict, validate_slot
from app.services.notifications import notify
from app.services.platform_settings import apply_bps, get_setting
from app.services.registries import DisputeSubject, register_dispute_subject
from app.services.stylists import blocked_between, get_stylist, list_reviews
from app.services.text_moderation import moderate_text

log = get_logger(__name__)

HOLD_EXPIRED_REASON = "Payment was not completed in time"
SLOT_LOST_REASON = "The slot was taken before your payment arrived; you have been refunded in full"
DISPUTABLE_STATUSES = ("confirmed", "completed", "no_show")


def _fmt_inr(paise: int) -> str:
    return f"₹{paise / 100:,.2f}"


# ---------------------------------------------------------------- lookups
async def _lock_booking(session: AsyncSession, booking_id: int) -> Booking:
    booking = (
        await session.execute(select(Booking).where(Booking.id == booking_id).with_for_update())
    ).scalar_one_or_none()
    if booking is None:
        raise NotFound("Booking not found")
    return booking


def _require_party(booking: Booking, user_id: int) -> None:
    if user_id not in (booking.customer_id, booking.stylist_id):
        raise NotFound("Booking not found")


async def get_booking(session: AsyncSession, booking_id: int, user_id: int) -> Booking:
    booking = await session.get(Booking, booking_id)
    if booking is None:
        raise NotFound("Booking not found")
    _require_party(booking, user_id)
    return booking


async def list_customer_bookings(
    session: AsyncSession, customer_id: int, *, status: str | None, limit: int, offset: int,
) -> tuple[list[Booking], int]:
    conds: list[Any] = [Booking.customer_id == customer_id]
    if status:
        conds.append(Booking.status == status)
    total = (await session.execute(select(func.count()).select_from(Booking).where(*conds))).scalar_one()
    rows = (
        await session.execute(select(Booking).where(*conds).order_by(Booking.start_at.desc(), Booking.id.desc())
                              .limit(limit).offset(offset))
    ).scalars().all()
    return list(rows), int(total)


async def list_stylist_bookings(
    session: AsyncSession, stylist_id: int, *, scope: str | None, status: str | None, limit: int, offset: int,
    now: datetime | None = None,
) -> tuple[list[Booking], int]:
    await get_stylist(session, stylist_id)
    now = now or utcnow()
    conds: list[Any] = [Booking.stylist_id == stylist_id]
    order: Any = Booking.start_at.desc()
    if scope == "upcoming":
        conds += [Booking.end_at >= now, Booking.status.in_(("confirmed", "pending_payment", "disputed"))]
        order = Booking.start_at.asc()
    elif scope == "past":
        conds.append(Booking.end_at < now)
    if status:
        conds.append(Booking.status == status)
    total = (await session.execute(select(func.count()).select_from(Booking).where(*conds))).scalar_one()
    rows = (
        await session.execute(select(Booking).where(*conds).order_by(order, Booking.id).limit(limit).offset(offset))
    ).scalars().all()
    return list(rows), int(total)


# ---------------------------------------------------------------- ledger helpers
async def _settle(session: AsyncSession, booking: Booking, amount: int, now: datetime) -> None:
    """Release `amount` of the booking's escrow to the stylist (minus commission). One per booking."""
    if amount <= 0:
        return
    commission = apply_bps(amount, booking.commission_bps)
    earnings = amount - commission
    hold_days = int(await get_setting(session, "payout.hold_days"))
    escrow = await ledger.get_account(session, "booking_escrow", owner_user_id=booking.stylist_id)
    legs = [ledger.Leg(escrow, "debit", amount)]
    if earnings > 0:
        pending = await ledger.get_account(session, "earnings_pending", owner_user_id=booking.stylist_id)
        legs.append(ledger.Leg(pending, "credit", earnings))
    if commission > 0:
        revenue = await ledger.get_account(session, "revenue:stylist_commission")
        legs.append(ledger.Leg(revenue, "credit", commission))
    _, created = await ledger.post_transaction(
        session, kind="booking_settlement", idempotency_key=f"booking-settle:{booking.id}", legs=legs,
        reference_type="booking", reference_id=booking.id, description=f"Booking #{booking.id} settlement",
        meta={"available_at": (now + timedelta(days=hold_days)).isoformat(), "booking_id": booking.id,
              "stylist_id": booking.stylist_id, "gross_paise": amount, "commission_paise": commission},
    )
    if created:
        booking.settled_paise += amount
        booking.commission_paise = commission
        booking.settled_at = now
        await session.flush()


async def _refund(session: AsyncSession, booking: Booking, amount: int, *, reason: str, actor_id: int | None) -> None:
    """Refund the customer through the provider; the ledger + booking bookkeeping happens in `_on_refunded`."""
    if amount <= 0 or booking.payment_id is None:
        return
    await payments.refund_payment(session, payment_id=booking.payment_id, amount_paise=amount, reason=reason,
                                  actor_id=actor_id)


async def _on_captured(session: AsyncSession, payment: Payment) -> None:
    booking = (
        await session.execute(select(Booking).where(Booking.id == int(payment.reference_id)).with_for_update())
    ).scalar_one_or_none()
    if booking is None:
        log.error("booking_payment_without_booking", payment_id=payment.id)
        raise NotFound("Booking for this payment no longer exists")
    clearing = await ledger.get_account(session, "gateway_clearing")
    escrow = await ledger.get_account(session, "booking_escrow", owner_user_id=booking.stylist_id)
    await ledger.transfer(
        session, kind="booking_payment", idempotency_key=f"payment-captured:{payment.id}", debit=clearing,
        credit=escrow, amount=payment.amount_paise, reference_type="booking", reference_id=booking.id,
        description=f"Booking #{booking.id} payment held in escrow",
    )
    now = utcnow()
    expired_hold = booking.status == "cancelled" and booking.cancelled_by_id is None \
        and booking.cancel_reason == HOLD_EXPIRED_REASON
    if booking.status == "pending_payment" or expired_hold:
        hold_live = booking.status == "pending_payment" and booking.hold_expires_at is not None \
            and booking.hold_expires_at > now
        if hold_live:
            available = True
        else:
            await get_stylist(session, booking.stylist_id, lock=True)  # serialise with concurrent bookings
            available = booking.start_at > now and not await has_conflict(
                session, booking.stylist_id, booking.start_at, booking.end_at, now, exclude_booking_id=booking.id)
        if available:
            booking.status = "confirmed"
            booking.cancelled_at = booking.cancel_reason = None
            booking.hold_expires_at = None
            await session.flush()
            await notify(session, user_id=booking.customer_id, type="booking", title="Booking confirmed",
                         body="Your styling session is confirmed.", data={"booking_id": booking.id})
            await notify(session, user_id=booking.stylist_id, type="booking", title="New booking",
                         body="You have a new confirmed booking.", data={"booking_id": booking.id},
                         actor_id=booking.customer_id)
            return
        booking.status = "cancelled"
        booking.cancelled_at = now
        booking.cancel_reason = SLOT_LOST_REASON
        await session.flush()
        await _refund(session, booking, booking.price_paise - booking.refund_paise, reason=SLOT_LOST_REASON,
                      actor_id=None)
        await notify(session, user_id=booking.customer_id, type="booking", title="Booking could not be confirmed",
                     body=SLOT_LOST_REASON, data={"booking_id": booking.id})
        return
    if booking.status == "cancelled":
        # Cancelled by a party while the payment was in flight: return the money.
        await _refund(session, booking, booking.price_paise - booking.refund_paise,
                      reason="Booking was cancelled before the payment completed", actor_id=None)
        return
    log.warning("booking_payment_unexpected_status", booking_id=booking.id, status=booking.status)


async def _on_refunded(session: AsyncSession, payment: Payment, refund: Refund) -> None:
    booking = (
        await session.execute(select(Booking).where(Booking.id == int(payment.reference_id)).with_for_update())
    ).scalar_one()
    amount = refund.amount_paise
    escrow = await ledger.get_account(session, "booking_escrow", owner_user_id=booking.stylist_id)
    in_escrow = booking.price_paise - booking.refund_paise - booking.settled_paise
    shortfall = amount - in_escrow
    if shortfall > 0:
        # Claw back from an earlier settlement, pro rata between commission and stylist earnings.
        settled = booking.settled_paise
        if shortfall > settled:
            raise BadRequest("Refund exceeds the amount paid for this booking")
        commission_back = min(booking.commission_paise, (booking.commission_paise * shortfall + settled // 2) // settled)
        earnings_back = shortfall - commission_back
        legs = [ledger.Leg(escrow, "credit", shortfall)]
        if commission_back > 0:
            legs.append(ledger.Leg(await ledger.get_account(session, "revenue:stylist_commission"), "debit",
                                   commission_back))
        if earnings_back > 0:
            legs.append(ledger.Leg(
                await ledger.get_account(session, "earnings_available", owner_user_id=booking.stylist_id),
                "debit", earnings_back))
        _, created = await ledger.post_transaction(
            session, kind="booking_settlement_reversal", idempotency_key=f"booking-settle-reversal:{refund.id}",
            legs=legs, reference_type="booking", reference_id=booking.id,
            description=f"Booking #{booking.id} settlement reversed for refund",
            meta={"refund_id": refund.id, "commission_paise": commission_back, "earnings_paise": earnings_back},
        )
        if created:
            booking.settled_paise -= shortfall
            booking.commission_paise -= commission_back
    clearing = await ledger.get_account(session, "gateway_clearing")
    _, created = await ledger.transfer(
        session, kind="booking_refund", idempotency_key=f"refund:{refund.id}", debit=escrow, credit=clearing,
        amount=amount, reference_type="refund", reference_id=refund.id,
        description=f"Booking #{booking.id} refund",
    )
    if created:
        booking.refund_paise += amount
    await session.flush()


payments.register_payment_handler("booking", on_captured=_on_captured, on_refunded=_on_refunded)


# ---------------------------------------------------------------- create & pay
async def create_booking(
    session: AsyncSession, customer: User, data: BookingCreate, *, now: datetime | None = None,
) -> tuple[Booking, Payment]:
    now = now or utcnow()
    service = await session.get(StylingService, data.service_id)
    if service is None or service.deleted_at is not None or not service.is_active:
        raise NotFound("Service not found")
    if service.stylist_id == customer.id:
        raise BadRequest("You cannot book your own service", code="own_service")
    # Serialise all bookings for this stylist: the overlap re-check below happens under this lock.
    stylist = await get_stylist(session, service.stylist_id, lock=True)
    owner = await session.get(User, stylist.user_id)
    if owner is None or owner.deleted_at is not None or owner.status != "active":
        raise NotFound("Service not found")
    if await blocked_between(session, customer.id, stylist.user_id):
        raise Forbidden("You cannot book this stylist")
    if not stylist.is_accepting_bookings:
        raise Conflict("This stylist is not accepting bookings right now", code="not_accepting_bookings")
    if service.mode != "both" and data.mode != service.mode:
        raise BadRequest(f"This service is only offered {service.mode.replace('_', '-')}", code="mode_unavailable")
    if (data.mode == "online" and not stylist.offers_online) or \
            (data.mode == "in_person" and not stylist.offers_in_person):
        raise BadRequest("The stylist does not offer this session mode", code="mode_unavailable")
    if data.notes and not moderate_text(data.notes).allowed:
        raise BadRequest("Your notes break our community guidelines", code="content_blocked")
    slot = await validate_slot(session, stylist, service, data.start_at, now)

    bps = int(await get_setting(session, "stylist.commission_bps"))
    hold_minutes = int(await get_setting(session, "booking.hold_minutes"))
    booking = Booking(
        customer_id=customer.id, stylist_id=stylist.user_id, service_id=service.id, start_at=slot.start,
        end_at=slot.end, mode=data.mode, customer_notes=data.notes, price_paise=service.price_paise,
        commission_bps=bps, commission_paise=apply_bps(service.price_paise, bps), status="pending_payment",
        hold_expires_at=now + timedelta(minutes=hold_minutes), reminders_sent=[],
    )
    session.add(booking)
    await session.flush()
    payment = await payments.create_payment(
        session, user_id=customer.id, purpose="booking", reference_type="booking", reference_id=booking.id,
        amount_paise=booking.price_paise, idempotency_key=f"booking:{booking.id}",
        meta={"stylist_id": stylist.user_id, "service_id": service.id},
    )
    booking.payment_id = payment.id
    await session.flush()
    await session.refresh(booking)
    log.info("booking_created", booking_id=booking.id, stylist_id=stylist.user_id)
    return booking, payment


async def checkout(session: AsyncSession, booking_id: int, customer_id: int, *, now: datetime | None = None) -> dict:
    now = now or utcnow()
    booking = await get_booking(session, booking_id, customer_id)
    if booking.customer_id != customer_id:
        raise Forbidden("Only the customer can pay for a booking")
    if booking.status != "pending_payment" or booking.payment_id is None:
        raise Conflict("This booking is not awaiting payment")
    if booking.hold_expires_at is not None and booking.hold_expires_at <= now:
        raise Conflict("The slot hold has expired; please book again", code="hold_expired")
    payment = await session.get(Payment, booking.payment_id)
    return payments.checkout_payload(payment)


async def expire_pending_bookings(session: AsyncSession, now: datetime | None = None) -> int:
    """Scheduler: release slots held by unpaid bookings whose hold expired. A payment that still lands
    later re-validates the slot in `_on_captured` (confirm if free, otherwise refund in full)."""
    now = now or utcnow()
    rows = (
        await session.execute(
            select(Booking).where(Booking.status == "pending_payment", Booking.hold_expires_at <= now)
            .order_by(Booking.id).limit(1000).with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for booking in rows:
        booking.status = "cancelled"
        booking.cancelled_at = now
        booking.cancel_reason = HOLD_EXPIRED_REASON
    await session.flush()
    if rows:
        log.info("booking_holds_expired", count=len(rows))
    return len(rows)


# ---------------------------------------------------------------- stylist actions
async def set_meeting(session: AsyncSession, booking_id: int, stylist_id: int, data: MeetingUpdate) -> Booking:
    booking = await _lock_booking(session, booking_id)
    _require_party(booking, stylist_id)
    if booking.stylist_id != stylist_id:
        raise Forbidden("Only the stylist can set meeting details")
    if booking.status != "confirmed":
        raise Conflict("Meeting details can only be set on confirmed bookings")
    if booking.mode == "online" and not data.meeting_url:
        raise BadRequest("Online sessions need a meeting_url")
    if booking.mode == "in_person" and not data.location_text:
        raise BadRequest("In-person sessions need a location_text")
    booking.meeting_url = data.meeting_url if booking.mode == "online" else None
    booking.location_text = data.location_text
    await session.flush()
    await notify(session, user_id=booking.customer_id, type="booking", title="Session details updated",
                 body="Your stylist shared the session details.", data={"booking_id": booking.id},
                 actor_id=booking.stylist_id)
    return booking


async def _finish(session: AsyncSession, booking: Booking, now: datetime, status: str) -> None:
    booking.status = status
    booking.completed_at = now
    await _settle(session, booking, booking.price_paise - booking.refund_paise - booking.settled_paise, now)
    stylist = await get_stylist(session, booking.stylist_id, lock=True)
    if status == "completed":
        stylist.completed_bookings += 1
    await session.flush()
    if status == "completed":
        await notify(session, user_id=booking.customer_id, type="booking", title="How was your session?",
                     body="Your styling session is complete. Leave a review for your stylist.",
                     data={"booking_id": booking.id})


async def complete_booking(
    session: AsyncSession, booking_id: int, stylist_id: int, *, now: datetime | None = None,
) -> Booking:
    now = now or utcnow()
    booking = await _lock_booking(session, booking_id)
    _require_party(booking, stylist_id)
    if booking.stylist_id != stylist_id:
        raise Forbidden("Only the stylist can complete a booking")
    if booking.status != "confirmed":
        raise Conflict(f"A {booking.status} booking cannot be completed")
    if now < booking.end_at:
        raise Conflict("The session has not ended yet", code="session_not_ended")
    await _finish(session, booking, now, "completed")
    return booking


async def mark_no_show(session: AsyncSession, booking_id: int, stylist_id: int, *, now: datetime | None = None) -> Booking:
    now = now or utcnow()
    booking = await _lock_booking(session, booking_id)
    _require_party(booking, stylist_id)
    if booking.stylist_id != stylist_id:
        raise Forbidden("Only the stylist can report a customer no-show")
    if booking.status != "confirmed":
        raise Conflict(f"A {booking.status} booking cannot be marked as no-show")
    grace = int(await get_setting(session, "booking.no_show_grace_minutes"))
    if now < booking.start_at + timedelta(minutes=grace):
        raise Conflict(f"You can report a no-show {grace} minutes after the start time", code="too_early")
    await _finish(session, booking, now, "no_show")
    await notify(session, user_id=booking.customer_id, type="booking", title="Missed session",
                 body="Your stylist reported that you missed the session. You can open a dispute if this is wrong.",
                 data={"booking_id": booking.id}, actor_id=booking.stylist_id)
    return booking


async def customer_confirm(
    session: AsyncSession, booking_id: int, customer_id: int, *, now: datetime | None = None,
) -> Booking:
    now = now or utcnow()
    booking = await _lock_booking(session, booking_id)
    _require_party(booking, customer_id)
    if booking.customer_id != customer_id:
        raise Forbidden("Only the customer can confirm the session")
    if booking.status == "completed":
        booking.customer_confirmed_at = booking.customer_confirmed_at or now
        await session.flush()
        return booking
    if booking.status != "confirmed":
        raise Conflict(f"A {booking.status} booking cannot be confirmed")
    if now < booking.end_at:
        raise Conflict("The session has not ended yet", code="session_not_ended")
    booking.customer_confirmed_at = now
    await _finish(session, booking, now, "completed")
    return booking


async def auto_complete_bookings(session: AsyncSession, now: datetime | None = None) -> int:
    """Scheduler: complete confirmed bookings `booking.auto_complete_hours` after they ended."""
    now = now or utcnow()
    hours = int(await get_setting(session, "booking.auto_complete_hours"))
    rows = (
        await session.execute(
            select(Booking).where(Booking.status == "confirmed", Booking.end_at <= now - timedelta(hours=hours))
            .order_by(Booking.id).limit(500).with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for booking in rows:
        await _finish(session, booking, now, "completed")
    return len(rows)


# ---------------------------------------------------------------- cancellation
async def cancel_booking(
    session: AsyncSession, booking_id: int, actor_id: int, reason: str | None, *, now: datetime | None = None,
) -> Booking:
    now = now or utcnow()
    booking = await _lock_booking(session, booking_id)
    _require_party(booking, actor_id)
    by_customer = actor_id == booking.customer_id
    counterparty = booking.stylist_id if by_customer else booking.customer_id
    if booking.status == "pending_payment":
        booking.status = "cancelled"
        booking.cancelled_by_id, booking.cancelled_at, booking.cancel_reason = actor_id, now, reason
        await session.flush()
        return booking
    if booking.status != "confirmed":
        raise Conflict(f"A {booking.status} booking cannot be cancelled")

    refund = booking.price_paise - booking.refund_paise
    retained = 0
    if by_customer:
        if now >= booking.start_at:
            raise Conflict("The session has already started. Open a dispute if something went wrong.",
                           code="session_started")
        free_hours = int(await get_setting(session, "booking.free_cancellation_hours"))
        if booking.start_at - now < timedelta(hours=free_hours):
            refund = apply_bps(booking.price_paise, int(await get_setting(session, "booking.late_cancellation_refund_bps")))
            retained = booking.price_paise - refund
    booking.status = "cancelled"
    booking.cancelled_by_id, booking.cancelled_at, booking.cancel_reason = actor_id, now, reason
    await session.flush()
    await _refund(session, booking, refund, reason="Booking cancelled by " + ("customer" if by_customer else "stylist"),
                  actor_id=actor_id)
    await _settle(session, booking, retained, now)
    body = (f"{_fmt_inr(refund)} will be refunded to the customer." if refund else "No refund applies.")
    await notify(session, user_id=counterparty, type="booking", title="Booking cancelled", body=body,
                 data={"booking_id": booking.id}, actor_id=actor_id)
    if not by_customer:
        await notify(session, user_id=booking.customer_id, type="booking", title="Refund on its way",
                     body=f"Your stylist cancelled. {_fmt_inr(refund)} will be refunded in full.",
                     data={"booking_id": booking.id})
    return booking


# ---------------------------------------------------------------- reviews
async def _refresh_rating(session: AsyncSession, stylist_id: int) -> None:
    stylist = await get_stylist(session, stylist_id, lock=True)
    avg, count = (
        await session.execute(
            select(func.coalesce(func.avg(BookingReview.rating), 0), func.count())
            .where(BookingReview.stylist_id == stylist_id)
        )
    ).one()
    stylist.rating_avg = round(float(avg), 2)
    stylist.rating_count = int(count)
    await session.flush()


async def create_review(session: AsyncSession, booking_id: int, customer_id: int, data: ReviewCreate) -> dict:
    booking = await _lock_booking(session, booking_id)
    _require_party(booking, customer_id)
    if booking.customer_id != customer_id:
        raise Forbidden("Only the customer can review a booking")
    if booking.status != "completed":
        raise Conflict("Only completed sessions can be reviewed")
    existing = (await session.execute(select(BookingReview).where(BookingReview.booking_id == booking.id))).first()
    if existing is not None:
        raise Conflict("You have already reviewed this session", code="already_reviewed")
    if data.comment and not moderate_text(data.comment).allowed:
        raise BadRequest("Your review breaks our community guidelines", code="content_blocked")
    review = BookingReview(booking_id=booking.id, customer_id=customer_id, stylist_id=booking.stylist_id,
                           rating=data.rating, comment=data.comment)
    session.add(review)
    await session.flush()
    await _refresh_rating(session, booking.stylist_id)
    await notify(session, user_id=booking.stylist_id, type="booking", title="New review",
                 body=f"You received a {data.rating}-star review.", data={"booking_id": booking.id},
                 actor_id=customer_id)
    return await review_out(session, review.id)


async def review_out(session: AsyncSession, review_id: int) -> dict:
    review = await session.get(BookingReview, review_id)
    if review is None:
        raise NotFound("Review not found")
    await session.refresh(review)
    username = (await session.execute(select(User.username).where(User.id == review.customer_id))).scalar()
    return {"id": review.id, "booking_id": review.booking_id, "customer_id": review.customer_id,
            "customer_username": username, "rating": review.rating, "comment": review.comment,
            "stylist_reply": review.stylist_reply, "replied_at": review.replied_at, "created_at": review.created_at}


async def reply_review(session: AsyncSession, booking_id: int, stylist_id: int, reply: str) -> dict:
    review = (
        await session.execute(select(BookingReview).where(BookingReview.booking_id == booking_id).with_for_update())
    ).scalar_one_or_none()
    if review is None or review.stylist_id != stylist_id:
        raise NotFound("Review not found")
    if review.stylist_reply is not None:
        raise Conflict("You have already replied to this review", code="already_replied")
    if not moderate_text(reply).allowed:
        raise BadRequest("Your reply breaks our community guidelines", code="content_blocked")
    review.stylist_reply = reply
    review.replied_at = utcnow()
    await session.flush()
    return await review_out(session, review.id)


# ---------------------------------------------------------------- disputes
async def open_dispute(
    session: AsyncSession, booking_id: int, user_id: int, data: DisputeCreate, *, now: datetime | None = None,
) -> Dispute:
    now = now or utcnow()
    booking = await _lock_booking(session, booking_id)
    _require_party(booking, user_id)
    if booking.status not in DISPUTABLE_STATUSES:
        raise Conflict(f"A {booking.status} booking cannot be disputed")
    if now < booking.start_at:
        raise Conflict("The session has not started yet; cancel the booking instead", code="session_not_started")
    window = int(await get_setting(session, "booking.dispute_window_days"))
    if now > booking.end_at + timedelta(days=window):
        raise Conflict(f"Disputes must be opened within {window} days of the session", code="dispute_window_closed")
    open_exists = (
        await session.execute(
            select(Dispute.id).where(Dispute.subject_type == "booking", Dispute.subject_id == booking.id,
                                     Dispute.status.in_(("open", "under_review")))
        )
    ).first()
    if open_exists:
        raise Conflict("There is already an open dispute for this booking")
    against = await _counterparty(session, booking.id, user_id)
    if not moderate_text(data.description).allowed:
        raise BadRequest("Your description breaks our community guidelines", code="content_blocked")
    dispute = Dispute(subject_type="booking", subject_id=booking.id, opened_by_id=user_id, against_user_id=against,
                      reason=data.reason, description=data.description, status="open")
    session.add(dispute)
    booking.status_before_dispute = booking.status
    booking.status = "disputed"
    await session.flush()
    await session.refresh(dispute)
    await notify(session, user_id=against, type="booking", title="A dispute was opened",
                 body="A dispute was opened on one of your bookings. Our team will review it.",
                 data={"booking_id": booking.id, "dispute_id": dispute.id}, actor_id=user_id)
    return dispute


async def _counterparty(session: AsyncSession, booking_id: int, opener_id: int) -> int:
    booking = await session.get(Booking, booking_id)
    if booking is None:
        raise NotFound("Booking not found")
    if opener_id == booking.customer_id:
        return booking.stylist_id
    if opener_id == booking.stylist_id:
        return booking.customer_id
    raise Forbidden("You are not a party to this booking")


async def _resolve_dispute(
    session: AsyncSession, dispute: Any, resolution: str, amount_paise: int | None, actor_id: int,
) -> None:
    booking = await _lock_booking(session, dispute.subject_id)
    if booking.resolved_dispute_id == dispute.id:
        return  # already applied
    now = utcnow()
    previous = booking.status_before_dispute if booking.status == "disputed" else booking.status
    if previous in (None, "disputed"):
        previous = "confirmed"
    refundable = booking.price_paise - booking.refund_paise
    if resolution == "refund_full":
        amount = refundable
    elif resolution == "refund_partial":
        if amount_paise is None or not 0 < amount_paise <= refundable:
            raise BadRequest(f"Partial refund must be between 1 and {refundable} paise")
        amount = amount_paise
    elif resolution in ("release_payment", "no_action"):
        amount = 0
    else:
        raise BadRequest("Unknown resolution")
    paid = booking.payment_id is not None and previous in DISPUTABLE_STATUSES
    if amount > 0 and paid:
        await _refund(session, booking, amount, reason=f"Dispute #{dispute.id} resolution", actor_id=actor_id)

    if resolution in ("refund_partial", "release_payment"):
        if paid:
            await _settle(session, booking, booking.price_paise - booking.refund_paise - booking.settled_paise, now)
        if previous == "confirmed":
            stylist = await get_stylist(session, booking.stylist_id, lock=True)
            stylist.completed_bookings += 1
        booking.status = "no_show" if previous == "no_show" else "completed"
        booking.completed_at = booking.completed_at or now
    elif resolution == "refund_full":
        booking.status = "refunded"
    else:
        booking.status = previous
    booking.status_before_dispute = None
    booking.resolved_dispute_id = dispute.id
    await session.flush()
    for uid in (booking.customer_id, booking.stylist_id):
        await notify(session, user_id=uid, type="booking", title="Booking dispute resolved",
                     body=f"Outcome: {resolution.replace('_', ' ')}.",
                     data={"booking_id": booking.id, "dispute_id": dispute.id, "resolution": resolution})


register_dispute_subject("booking", DisputeSubject(counterparty=_counterparty, resolve=_resolve_dispute))


# ---------------------------------------------------------------- reminders
REMINDER_STAGES: tuple[tuple[str, timedelta], ...] = (("24h", timedelta(hours=24)), ("1h", timedelta(hours=1)))


async def send_booking_reminders(session: AsyncSession, now: datetime | None = None) -> int:
    """Scheduler (run every few minutes): remind both parties 24h and 1h before a confirmed session.
    Each stage is sent once per booking (tracked in `reminders_sent`)."""
    now = now or utcnow()
    sent = 0
    for index, (stage, lead) in enumerate(REMINDER_STAGES):
        later_lead = REMINDER_STAGES[index + 1][1] if index + 1 < len(REMINDER_STAGES) else timedelta(0)
        rows = (
            await session.execute(
                select(Booking).where(
                    Booking.status == "confirmed", Booking.start_at > now + later_lead,
                    Booking.start_at <= now + lead, ~Booking.reminders_sent.any(stage),
                ).order_by(Booking.start_at).limit(500).with_for_update(skip_locked=True)
            )
        ).scalars().all()
        for booking in rows:
            when = "tomorrow" if stage == "24h" else "in about an hour"
            for uid in (booking.customer_id, booking.stylist_id):
                await notify(session, user_id=uid, type="booking", title="Upcoming styling session",
                             body=f"Your session starts {when}.",
                             data={"booking_id": booking.id, "start_at": booking.start_at.isoformat(),
                                   "reminder": stage})
            booking.reminders_sent = [*booking.reminders_sent, stage]
            booking.reminder_sent_at = now
            sent += 1
    await session.flush()
    return sent


# ---------------------------------------------------------------- dashboard
async def dashboard(session: AsyncSession, stylist_id: int, *, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    stylist: Stylist = await get_stylist(session, stylist_id)
    tz = ZoneInfo(stylist.timezone)
    local_today = now.astimezone(tz).date()
    day_start = datetime.combine(local_today, time(0), tzinfo=tz).astimezone(UTC)
    day_end = datetime.combine(local_today + timedelta(days=1), time(0), tzinfo=tz).astimezone(UTC)
    month_start = datetime.combine(local_today.replace(day=1), time(0), tzinfo=tz).astimezone(UTC)

    upcoming = (
        await session.execute(
            select(Booking).where(Booking.stylist_id == stylist_id, Booking.status == "confirmed",
                                  Booking.end_at >= now).order_by(Booking.start_at).limit(10)
        )
    ).scalars().all()
    today_count = (
        await session.execute(
            select(func.count()).select_from(Booking).where(
                Booking.stylist_id == stylist_id, Booking.start_at >= day_start, Booking.start_at < day_end,
                Booking.status.in_(("confirmed", "completed", "no_show", "disputed")))
        )
    ).scalar_one()
    earnings = (
        await session.execute(
            select(func.coalesce(func.sum(LedgerEntry.amount_paise), 0))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
            .where(and_(
                LedgerAccount.owner_user_id == stylist_id,
                LedgerAccount.code.in_(("earnings_pending", "earnings_available")),
                LedgerEntry.direction == "credit",
                LedgerTransaction.idempotency_key.like("booking-settle:%"),
                LedgerTransaction.created_at >= month_start,
            ))
        )
    ).scalar_one()
    return {
        "upcoming": upcoming,
        "today_count": int(today_count),
        "completed_count": stylist.completed_bookings,
        "rating_avg": stylist.rating_avg,
        "rating_count": stylist.rating_count,
        "earnings_this_month_paise": int(earnings),
        "pending_balance_paise": await ledger.user_balance(session, stylist_id, "earnings_pending"),
        "available_balance_paise": await ledger.user_balance(session, stylist_id, "earnings_available"),
        "recent_reviews": await list_reviews(session, stylist_id, limit=5, offset=0),
    }
