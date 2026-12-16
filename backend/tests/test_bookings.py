from __future__ import annotations

import asyncio
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from app.db.models.ledger import LedgerTransaction
from app.db.models.moderation import Dispute
from app.db.models.notifications import Notification
from app.db.models.payments import Payment
from app.db.models.stylists import Booking
from app.services import bookings as booking_svc
from app.services import disputes as dispute_svc
from app.services import ledger
from app.services.platform_settings import set_setting
from tests.conftest import pay
from tests.test_stylists import make_stylist

TZ = "Asia/Kolkata"
PRICE = 100_000


def slot(days: int = 3, hour: int = 10, minute: int = 0) -> datetime:
    d = datetime.now(ZoneInfo(TZ)).date() + timedelta(days=days)
    return datetime.combine(d, time(hour, minute), tzinfo=ZoneInfo(TZ))


async def book(client, customer, service, start, mode="online"):
    return await client.post("/bookings", headers=customer.headers, json={
        "service_id": service["id"], "start_at": start.isoformat(), "mode": mode, "notes": "Need a mehendi look"})


async def booked_and_paid(client, make_user, payments, *, start=None, price=PRICE):
    stylist, service = await make_stylist(client, make_user, price=price)
    customer = await make_user()
    r = await book(client, customer, service, start or slot())
    assert r.status_code == 201, r.text
    await pay(client, payments, customer, r.json()["checkout"])
    return stylist, customer, service, r.json()["booking"]


async def bal(db, user_id, code):
    value = await ledger.user_balance(db, user_id, code)
    await db.commit()
    return value


async def platform(db, code):
    value = await ledger.balance(db, await ledger.get_account(db, code))
    await db.commit()
    return value


async def trial_zero(db):
    tb = await ledger.trial_balance(db)
    await db.commit()
    assert all(v == 0 for v in tb.values()), tb


async def shift_to_past(db, booking_id, *, ended_hours_ago=1, duration_hours=1):
    await db.execute(text(
        "UPDATE bookings SET start_at = now() - make_interval(hours => :s), end_at = now() - make_interval(hours => :e) "
        "WHERE id = :id"), {"s": ended_hours_ago + duration_hours, "e": ended_hours_ago, "id": booking_id})
    await db.commit()


async def load(db, booking_id) -> Booking:
    db.expire_all()
    b = await db.get(Booking, booking_id)
    await db.refresh(b)
    await db.commit()
    return b


async def test_booking_payment_holds_money_in_escrow(client, make_user, payments, db):
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    assert booking["status"] == "pending_payment" and booking["commission_bps"] == 1500
    b = await load(db, booking["id"])
    assert b.status == "confirmed"
    assert await bal(db, stylist.id, "booking_escrow") == PRICE
    assert await platform(db, "gateway_clearing") == PRICE
    await trial_zero(db)
    notes = (await db.execute(select(Notification.user_id).where(Notification.type == "booking"))).scalars().all()
    await db.commit()
    assert {stylist.id, customer.id} <= set(notes)
    r = await client.get(f"/bookings/{booking['id']}", headers=customer.headers)
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    stranger = await make_user()
    assert (await client.get(f"/bookings/{booking['id']}", headers=stranger.headers)).status_code == 404
    r = await client.get("/stylists/me/bookings", headers=stylist.headers, params={"scope": "upcoming"})
    assert [x["id"] for x in r.json()["items"]] == [booking["id"]]


async def test_booking_validation(client, make_user):
    stylist, service = await make_stylist(client, make_user)
    customer = await make_user()
    r = await book(client, stylist, service, slot())
    assert r.status_code == 400 and r.json()["error"]["code"] == "own_service"
    r = await book(client, customer, service, slot(hour=20))
    assert r.status_code == 400 and r.json()["error"]["code"] == "slot_unavailable"
    r = await book(client, customer, service, slot(minute=7))
    assert r.status_code == 400
    r = await client.post("/bookings", headers=customer.headers, json={
        "service_id": service["id"], "start_at": slot().replace(tzinfo=None).isoformat(), "mode": "online"})
    assert r.status_code == 422
    await client.post("/stylists/me", headers=stylist.headers, json={
        "headline": "Taking a break", "is_accepting_bookings": False})
    r = await book(client, customer, service, slot())
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_accepting_bookings"


async def test_double_booking_prevented_concurrently(client, make_user, payments):
    _, service = await make_stylist(client, make_user)
    c1, c2 = await make_user(), await make_user()
    start = slot()
    r1, r2 = await asyncio.gather(book(client, c1, service, start), book(client, c2, service, start))
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], (r1.text, r2.text)
    # Overlapping (not identical) slot is also unavailable while the hold is live.
    r3 = await book(client, c2, service, start + timedelta(minutes=30))
    assert r3.status_code == 409


async def test_hold_expiry_and_late_payment_refund(client, make_user, payments, db):
    stylist, service = await make_stylist(client, make_user)
    c1, c2 = await make_user(), await make_user()
    start = slot()
    r1 = await book(client, c1, service, start)
    assert r1.status_code == 201
    assert await booking_svc.expire_pending_bookings(db, datetime.now(UTC) + timedelta(minutes=20)) == 1
    await db.commit()
    b1 = await load(db, r1.json()["booking"]["id"])
    assert b1.status == "cancelled" and b1.cancel_reason == booking_svc.HOLD_EXPIRED_REASON
    # Slot is free again: c2 books and pays.
    r2 = await book(client, c2, service, start)
    assert r2.status_code == 201
    await pay(client, payments, c2, r2.json()["checkout"])
    # c1's payment lands late: slot taken -> refunded in full, booking stays cancelled.
    await pay(client, payments, c1, r1.json()["checkout"])
    b1 = await load(db, b1.id)
    assert b1.status == "cancelled" and b1.refund_paise == PRICE
    assert b1.cancel_reason == booking_svc.SLOT_LOST_REASON
    payment = await db.get(Payment, b1.payment_id)
    await db.refresh(payment)
    await db.commit()
    assert payment.status == "refunded"
    assert await bal(db, stylist.id, "booking_escrow") == PRICE  # only c2's money
    await trial_zero(db)


async def test_late_payment_confirms_when_slot_still_free(client, make_user, payments, db):
    _, service = await make_stylist(client, make_user)
    c1 = await make_user()
    r = await book(client, c1, service, slot())
    await db.execute(text("UPDATE bookings SET hold_expires_at = now() - interval '1 minute' WHERE id = :id"),
                     {"id": r.json()["booking"]["id"]})
    await db.commit()
    await pay(client, payments, c1, r.json()["checkout"])
    assert (await load(db, r.json()["booking"]["id"])).status == "confirmed"


async def test_completion_settlement_split_uses_setting(client, make_user, payments, db):
    await set_setting(db, "stylist.commission_bps", 2000, updated_by_id=None)
    await db.commit()
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    r = await client.post(f"/bookings/{booking['id']}/complete", headers=stylist.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "session_not_ended"
    await shift_to_past(db, booking["id"])
    r = await client.post(f"/bookings/{booking['id']}/complete", headers=customer.headers)
    assert r.status_code == 403
    r = await client.post(f"/bookings/{booking['id']}/complete", headers=stylist.headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed" and r.json()["commission_paise"] == 20_000
    assert await bal(db, stylist.id, "booking_escrow") == 0
    assert await bal(db, stylist.id, "earnings_pending") == 80_000
    assert await platform(db, "revenue:stylist_commission") == 20_000
    txn = (await db.execute(select(LedgerTransaction).where(
        LedgerTransaction.idempotency_key == f"booking-settle:{booking['id']}"))).scalar_one()
    await db.commit()
    available_at = datetime.fromisoformat(txn.meta["available_at"])
    assert timedelta(days=6, hours=23) < available_at - datetime.now(UTC) <= timedelta(days=7)
    await trial_zero(db)
    # Completing twice is rejected; customer confirm afterwards just records the confirmation.
    assert (await client.post(f"/bookings/{booking['id']}/complete", headers=stylist.headers)).status_code == 409
    r = await client.post(f"/bookings/{booking['id']}/confirm", headers=customer.headers)
    assert r.status_code == 200 and r.json()["customer_confirmed_at"]
    assert await bal(db, stylist.id, "earnings_pending") == 80_000

    dash = (await client.get("/stylists/me/dashboard", headers=stylist.headers)).json()
    assert dash["completed_count"] == 1
    assert dash["earnings_this_month_paise"] == 80_000
    assert dash["pending_balance_paise"] == 80_000 and dash["available_balance_paise"] == 0


async def test_customer_confirm_completes(client, make_user, payments, db):
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    await shift_to_past(db, booking["id"])
    r = await client.post(f"/bookings/{booking['id']}/confirm", headers=customer.headers)
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert await bal(db, stylist.id, "earnings_pending") == PRICE - 15_000


async def test_auto_complete_and_no_show(client, make_user, payments, db):
    stylist, _, _, booking = await booked_and_paid(client, make_user, payments)
    b = await load(db, booking["id"])
    assert await booking_svc.auto_complete_bookings(db, b.end_at + timedelta(hours=47)) == 0
    assert await booking_svc.auto_complete_bookings(db, b.end_at + timedelta(hours=49)) == 1
    await db.commit()
    assert (await load(db, b.id)).status == "completed"
    assert await bal(db, stylist.id, "earnings_pending") == 85_000

    stylist2, _, _, booking2 = await booked_and_paid(client, make_user, payments)
    r = await client.post(f"/bookings/{booking2['id']}/no-show", headers=stylist2.headers)
    assert r.status_code == 409
    await shift_to_past(db, booking2["id"], ended_hours_ago=0, duration_hours=1)
    r = await client.post(f"/bookings/{booking2['id']}/no-show", headers=stylist2.headers)
    assert r.status_code == 200 and r.json()["status"] == "no_show"
    assert await bal(db, stylist2.id, "earnings_pending") == 85_000
    await trial_zero(db)


async def test_free_cancellation_full_refund(client, make_user, payments, db):
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    r = await client.post(f"/bookings/{booking['id']}/cancel", headers=customer.headers, json={"reason": "Plans changed"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled" and r.json()["refund_paise"] == PRICE
    assert await bal(db, stylist.id, "booking_escrow") == 0
    assert await bal(db, stylist.id, "earnings_pending") == 0
    assert await platform(db, "gateway_clearing") == 0
    assert len(payments.refunds) == 1 and next(iter(payments.refunds.values()))[1] == PRICE
    await trial_zero(db)
    assert (await client.post(f"/bookings/{booking['id']}/cancel", headers=customer.headers)).status_code == 409


async def test_late_cancellation_partial_refund_and_settlement(client, make_user, payments, db):
    await set_setting(db, "booking.free_cancellation_hours", 200, updated_by_id=None)
    await set_setting(db, "booking.late_cancellation_refund_bps", 4000, updated_by_id=None)
    await db.commit()
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    r = await client.post(f"/bookings/{booking['id']}/cancel", headers=customer.headers)
    assert r.status_code == 200, r.text
    assert r.json()["refund_paise"] == 40_000
    retained = 60_000
    commission = 9_000  # 15% of the retained part
    assert await bal(db, stylist.id, "booking_escrow") == 0
    assert await bal(db, stylist.id, "earnings_pending") == retained - commission
    assert await platform(db, "revenue:stylist_commission") == commission
    assert await platform(db, "gateway_clearing") == retained
    await trial_zero(db)


async def test_stylist_cancel_full_refund_even_when_late(client, make_user, payments, db):
    await set_setting(db, "booking.free_cancellation_hours", 200, updated_by_id=None)
    await db.commit()
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    r = await client.post(f"/bookings/{booking['id']}/cancel", headers=stylist.headers, json={"reason": "Unwell"})
    assert r.status_code == 200 and r.json()["refund_paise"] == PRICE
    assert await bal(db, stylist.id, "booking_escrow") == 0
    assert await bal(db, stylist.id, "earnings_pending") == 0
    await trial_zero(db)
    titles = (await db.execute(select(Notification.title).where(Notification.user_id == customer.id))).scalars().all()
    await db.commit()
    assert "Booking cancelled" in titles


async def test_unpaid_cancel_moves_no_money(client, make_user, payments, db):
    stylist, service = await make_stylist(client, make_user)
    customer = await make_user()
    r = await book(client, customer, service, slot())
    bid = r.json()["booking"]["id"]
    r = await client.post(f"/bookings/{bid}/cancel", headers=customer.headers)
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["refund_paise"] == 0
    assert await bal(db, stylist.id, "booking_escrow") == 0
    assert (await client.post(f"/bookings/{bid}/checkout", headers=customer.headers)).status_code == 409


async def test_meeting_details(client, make_user, payments):
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    url = f"/bookings/{booking['id']}/meeting"
    assert (await client.post(url, headers=stylist.headers, json={"meeting_url": "http://meet.example.com/x"})).status_code == 422
    assert (await client.post(url, headers=customer.headers, json={"meeting_url": "https://meet.example.com/x"})).status_code == 403
    r = await client.post(url, headers=stylist.headers, json={"meeting_url": "https://meet.example.com/x"})
    assert r.status_code == 200 and r.json()["meeting_url"] == "https://meet.example.com/x"


async def test_reviews_once_and_reply_once(client, make_user, payments, db):
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    url = f"/bookings/{booking['id']}/review"
    assert (await client.post(url, headers=customer.headers, json={"rating": 5})).status_code == 409  # not completed
    await shift_to_past(db, booking["id"])
    await client.post(f"/bookings/{booking['id']}/complete", headers=stylist.headers)
    assert (await client.post(url, headers=customer.headers, json={"rating": 6})).status_code == 422
    r = await client.post(url, headers=customer.headers, json={"rating": 4, "comment": "Lovely session"})
    assert r.status_code == 201, r.text
    assert (await client.post(url, headers=customer.headers, json={"rating": 5})).status_code == 409
    r = await client.post(f"{url}/reply", headers=stylist.headers, json={"reply": "Thank you!"})
    assert r.status_code == 200 and r.json()["stylist_reply"] == "Thank you!"
    assert (await client.post(f"{url}/reply", headers=stylist.headers, json={"reply": "Again"})).status_code == 409
    profile = (await client.get(f"/stylists/{stylist.id}")).json()
    assert profile["profile"]["rating_avg"] == 4.0 and profile["profile"]["rating_count"] == 1
    assert profile["reviews"]["distribution"]["4"] == 1
    reviews = (await client.get(f"/stylists/{stylist.id}/reviews")).json()
    assert reviews["items"][0]["comment"] == "Lovely session"


async def _open_dispute(client, user, booking_id):
    r = await client.post(f"/bookings/{booking_id}/dispute", headers=user.headers, json={
        "reason": "stylist_no_show", "description": "The stylist never joined the call."})
    return r


async def test_dispute_refund_full_after_settlement(client, make_user, payments, db):
    admin = await make_user(roles=("admin",))
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    assert (await _open_dispute(client, customer, booking["id"])).status_code == 409  # not started yet
    await shift_to_past(db, booking["id"])
    await client.post(f"/bookings/{booking['id']}/complete", headers=stylist.headers)
    r = await _open_dispute(client, customer, booking["id"])
    assert r.status_code == 201, r.text
    assert r.json()["against_user_id"] == stylist.id
    assert (await load(db, booking["id"])).status == "disputed"
    assert (await _open_dispute(client, customer, booking["id"])).status_code == 409

    await dispute_svc.resolve(db, dispute_id=r.json()["id"], actor_id=admin.id, resolution="refund_full",
                              amount_paise=None, note="Stylist did not attend")
    await db.commit()
    b = await load(db, booking["id"])
    assert b.status == "refunded" and b.refund_paise == PRICE and b.settled_paise == 0
    assert await bal(db, stylist.id, "booking_escrow") == 0
    assert await platform(db, "revenue:stylist_commission") == 0
    pending = await bal(db, stylist.id, "earnings_pending")
    available = await bal(db, stylist.id, "earnings_available")
    assert pending == 85_000 and pending + available == 0
    assert await platform(db, "gateway_clearing") == 0
    await trial_zero(db)


async def test_dispute_partial_refund_before_settlement(client, make_user, payments, db):
    admin = await make_user(roles=("admin",))
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    await shift_to_past(db, booking["id"])
    r = await _open_dispute(client, customer, booking["id"])
    assert r.status_code == 201
    await dispute_svc.resolve(db, dispute_id=r.json()["id"], actor_id=admin.id, resolution="refund_partial",
                              amount_paise=30_000, note="Session was cut short")
    await db.commit()
    b = await load(db, booking["id"])
    assert b.status == "completed" and b.refund_paise == 30_000 and b.settled_paise == 70_000
    assert await bal(db, stylist.id, "booking_escrow") == 0
    assert await bal(db, stylist.id, "earnings_pending") == 70_000 - 10_500
    assert await platform(db, "revenue:stylist_commission") == 10_500
    await trial_zero(db)
    # Idempotent: replaying the subject resolution changes nothing.
    dispute = await db.get(Dispute, r.json()["id"])
    from app.services.registries import DISPUTE_SUBJECTS

    await DISPUTE_SUBJECTS["booking"].resolve(db, dispute, "refund_partial", 30_000, admin.id)
    await db.commit()
    assert (await load(db, booking["id"])).refund_paise == 30_000


async def test_dispute_release_payment_and_withdrawal(client, make_user, payments, db):
    admin = await make_user(roles=("admin",))
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    await shift_to_past(db, booking["id"])
    r = await _open_dispute(client, stylist, booking["id"])
    assert r.status_code == 201 and r.json()["against_user_id"] == customer.id
    await dispute_svc.resolve(db, dispute_id=r.json()["id"], actor_id=admin.id, resolution="release_payment",
                              amount_paise=None, note="Session happened")
    await db.commit()
    assert (await load(db, booking["id"])).status == "completed"
    assert await bal(db, stylist.id, "earnings_pending") == 85_000

    stylist2, customer2, _, booking2 = await booked_and_paid(client, make_user, payments)
    await shift_to_past(db, booking2["id"])
    r = await _open_dispute(client, customer2, booking2["id"])
    dispute = await dispute_svc.get_for_viewer(db, r.json()["id"], customer2.id, set())
    await dispute_svc.cancel(db, dispute, customer2.id)
    await db.commit()
    b2 = await load(db, booking2["id"])
    assert b2.status == "confirmed" and b2.refund_paise == 0
    assert await bal(db, stylist2.id, "booking_escrow") == PRICE
    await trial_zero(db)


async def test_dispute_window_and_parties(client, make_user, payments, db):
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    stranger = await make_user()
    await shift_to_past(db, booking["id"], ended_hours_ago=24 * 8)
    assert (await _open_dispute(client, stranger, booking["id"])).status_code == 404
    r = await _open_dispute(client, customer, booking["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "dispute_window_closed"


async def test_reminders_sent_once_per_stage(client, make_user, payments, db):
    stylist, customer, _, booking = await booked_and_paid(client, make_user, payments)
    b = await load(db, booking["id"])
    assert await booking_svc.send_booking_reminders(db, b.start_at - timedelta(hours=30)) == 0
    assert await booking_svc.send_booking_reminders(db, b.start_at - timedelta(hours=23)) == 1
    await db.commit()
    assert await booking_svc.send_booking_reminders(db, b.start_at - timedelta(hours=22)) == 0
    assert await booking_svc.send_booking_reminders(db, b.start_at - timedelta(minutes=30)) == 1
    await db.commit()
    b = await load(db, booking["id"])
    assert b.reminders_sent == ["24h", "1h"] and b.reminder_sent_at is not None
    count = (await db.execute(select(Notification).where(Notification.title == "Upcoming styling session"))).scalars().all()
    await db.commit()
    assert len(count) == 4  # 2 stages x 2 parties
