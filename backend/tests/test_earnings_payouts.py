from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.ledger import LedgerTransaction
from app.db.models.payouts import PayoutMethod
from app.db.session import SessionLocal
from app.services import earnings, ledger
from app.services.earnings import release_matured_earnings
from app.services.payouts import decrypt_method_details


async def _credit_pending(user_id: int, amount: int, available_at, key: str, kind: str = "collaboration_earning") -> int:
    async with SessionLocal() as s:
        clearing = await ledger.get_account(s, "gateway_clearing")
        pending = await ledger.get_account(s, "earnings_pending", owner_user_id=user_id)
        txn, _ = await ledger.transfer(s, kind=kind, idempotency_key=key, debit=clearing, credit=pending, amount=amount,
                                       meta={"available_at": available_at.isoformat()})
        await s.commit()
        return txn.id


async def _balances(user_id: int) -> dict[str, int]:
    async with SessionLocal() as s:
        return {code: await ledger.user_balance(s, user_id, code)
                for code in ("earnings_pending", "earnings_available", "payout_reserved")}


async def _release(now) -> int:
    async with SessionLocal() as s:
        n = await release_matured_earnings(s, now)
        await s.commit()
        return n


async def _verify_phone(user_id: int) -> None:
    async with SessionLocal() as s:
        await s.execute(text("UPDATE users SET phone = :p, phone_verified_at = now() WHERE id = :u"),
                        {"p": f"+9198765{user_id:05d}", "u": user_id})
        await s.commit()


async def _funded_creator(make_user, client, name: str, amount: int = 200_000):
    u = await make_user(name, account_type="creator")
    await _verify_phone(u.id)
    await _credit_pending(u.id, amount, utcnow() - timedelta(minutes=1), f"seed:{name}")
    await _release(utcnow())
    r = await client.post("/payouts/methods", headers=u.headers, json={"method_type": "upi", "vpa": "creator@okicici"})
    assert r.status_code == 201, r.text
    return u, r.json()["id"]


async def test_release_only_after_available_at(make_user):
    u = await make_user("earner", account_type="creator")
    now = utcnow()
    t1 = await _credit_pending(u.id, 10_000, now - timedelta(days=1), "e1")
    await _credit_pending(u.id, 25_000, now + timedelta(days=3), "e2", kind="affiliate_commission")
    assert await _release(now) == 1
    assert await _release(now) == 0  # idempotent
    assert await _balances(u.id) == {"earnings_pending": 25_000, "earnings_available": 10_000, "payout_reserved": 0}
    async with SessionLocal() as s:
        rel = (await s.execute(select(LedgerTransaction).where(LedgerTransaction.idempotency_key == f"earning-release:{t1}"))
               ).scalar_one()
        assert rel.meta["source_txn"] == t1
    assert await _release(now + timedelta(days=3, seconds=1)) == 1
    assert (await _balances(u.id))["earnings_available"] == 35_000
    async with SessionLocal() as s:
        assert await ledger.trial_balance(s) == {"INR": 0}


async def _clawback(user_id: int, source_txn: int, amount: int, key: str) -> bool:
    async with SessionLocal() as s:
        leg, released = await earnings.clawback_leg(s, source_txn_id=source_txn, owner_user_id=user_id, amount_paise=amount)
        clearing = await ledger.get_account(s, "gateway_clearing")
        await ledger.post_transaction(s, kind="test_reversal", idempotency_key=key,
                                      legs=[leg, ledger.Leg(clearing, "credit", amount)],
                                      meta={"reverses_transaction_id": source_txn})
        await s.commit()
        return released


async def test_reversed_earning_does_not_release_other_earnings_early(make_user):
    u = await make_user("revearner", account_type="creator")
    now = utcnow()
    a = await _credit_pending(u.id, 10_000, now - timedelta(minutes=5), "ra")
    await _credit_pending(u.id, 30_000, now + timedelta(days=5), "rb")
    # A is fully reversed before its release; B is still on hold.
    assert await _clawback(u.id, a, 10_000, "rev-a") is False
    assert await _release(now) == 0
    assert await _balances(u.id) == {"earnings_pending": 30_000, "earnings_available": 0, "payout_reserved": 0}
    # A partial reversal releases only the remainder.
    c = await _credit_pending(u.id, 8_000, now - timedelta(minutes=1), "rc")
    await _clawback(u.id, c, 3_000, "rev-c")
    assert await _release(now) == 1
    assert await _balances(u.id) == {"earnings_pending": 30_000, "earnings_available": 5_000, "payout_reserved": 0}
    # After release, a clawback hits available instead of pending.
    assert await _clawback(u.id, c, 1_000, "rev-c2") is True
    assert (await _balances(u.id))["earnings_available"] == 4_000
    async with SessionLocal() as s:
        assert await ledger.trial_balance(s) == {"INR": 0}


async def test_earnings_endpoint_and_statement(client, make_user):
    plain = await make_user("plainuser")
    assert (await client.get("/earnings", headers=plain.headers)).status_code == 403
    u = await make_user("stmt", account_type="stylist")
    now = utcnow()
    await _credit_pending(u.id, 10_000, now - timedelta(hours=1), "s1", kind="booking_earning")
    await _credit_pending(u.id, 5_000, now + timedelta(days=2), "s2", kind="booking_earning")
    await _release(now)
    body = (await client.get("/earnings", headers=u.headers)).json()
    assert body["pending_paise"] == 5_000 and body["available_paise"] == 10_000
    assert body["lifetime_earned_paise"] == 15_000 and body["by_source"] == {"booking_earning": 15_000}
    assert body["next_release_at"] is not None

    r = await client.get("/earnings/statement", headers=u.headers)
    st = r.json()
    assert st["total"] == 4  # two pending credits, release debit + available credit
    latest_available = next(i for i in st["items"] if i["account"] == "earnings_available")
    assert latest_available["balance_after"] == 10_000
    r = await client.get("/earnings/statement", headers=u.headers, params={"format": "csv"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("date,account") and len(lines) == 5


async def test_payout_methods_are_masked_and_encrypted(client, make_user):
    u = await make_user("masker", account_type="creator")
    r = await client.post("/payouts/methods", headers=u.headers, json={"method_type": "upi", "vpa": "bad"})
    assert r.status_code == 400
    r = await client.post("/payouts/methods", headers=u.headers, json={
        "method_type": "bank", "account_number": "123456789012", "ifsc": "HDFC0001234", "account_holder_name": "Masker"})
    assert r.status_code == 201
    body = r.json()
    assert body["display_masked"] == "Bank ••••9012 · HDFC" and body["is_default"] is True
    assert "123456789012" not in r.text
    async with SessionLocal() as s:
        m = await s.get(PayoutMethod, body["id"])
        assert "123456789012" not in m.details_encrypted
        assert decrypt_method_details(m)["account_number"] == "123456789012"
    plain = await make_user("nomethods")
    assert (await client.get("/payouts/methods", headers=plain.headers)).status_code == 403


async def test_payout_rules_kyc_minimum_balance_one_open(client, make_user):
    u = await make_user("rules", account_type="creator")
    await _credit_pending(u.id, 80_000, utcnow() - timedelta(minutes=1), "r1")
    await _release(utcnow())
    await client.post("/payouts/methods", headers=u.headers, json={"method_type": "upi", "vpa": "rules@okaxis"})
    r = await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 60_000})
    assert r.status_code == 403 and r.json()["error"]["code"] == "kyc_required"
    await _verify_phone(u.id)
    r = await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 49_999})
    assert r.json()["error"]["code"] == "below_minimum"
    r = await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 90_000})
    assert r.json()["error"]["code"] == "insufficient_balance"
    r = await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 50_000})
    assert r.status_code == 201, r.text
    assert await _balances(u.id) == {"earnings_pending": 0, "earnings_available": 30_000, "payout_reserved": 50_000}
    # Second open request is refused even though the balance would not allow it anyway.
    await _credit_pending(u.id, 100_000, utcnow() - timedelta(minutes=1), "r2")
    await _release(utcnow())
    r = await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 50_000})
    assert r.status_code == 409 and r.json()["error"]["code"] == "payout_open"
    plain = await make_user("noperm")
    await _verify_phone(plain.id)
    assert (await client.post("/payouts/requests", headers=plain.headers, json={"amount_paise": 50_000})).status_code == 403


async def test_cancel_releases_reservation(client, make_user):
    u, _ = await _funded_creator(make_user, client, "canceller")
    req = (await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 60_000})).json()
    r = await client.post(f"/payouts/requests/{req['id']}/cancel", headers=u.headers)
    assert r.json()["status"] == "cancelled"
    assert await _balances(u.id) == {"earnings_pending": 0, "earnings_available": 200_000, "payout_reserved": 0}
    other = await make_user("other", account_type="creator")
    assert (await client.post(f"/payouts/requests/{req['id']}/cancel", headers=other.headers)).status_code == 404


async def test_full_payout_lifecycle_ledger_effects(client, make_user):
    admin = await make_user("finance", roles=("admin",))
    u, method_id = await _funded_creator(make_user, client, "payee")
    req = (await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 150_000})).json()
    assert (await client.post(f"/admin/payouts/{req['id']}/approve", headers=u.headers)).status_code == 403

    queue = (await client.get("/admin/payouts", headers=admin.headers, params={"status": "requested"})).json()
    assert queue["total"] == 1 and queue["items"][0]["method_display"] == "UPI ••••@okicici"
    assert queue["items"][0]["reserved_paise"] == 150_000

    # Cannot mark paid before approval.
    r = await client.post(f"/admin/payouts/{req['id']}/mark-paid", headers=admin.headers, json={"reference": "UTR123456"})
    assert r.status_code == 409
    r = await client.post(f"/admin/payouts/{req['id']}/approve", headers=admin.headers)
    assert r.json()["status"] == "processing"
    r = await client.post(f"/admin/payouts/{req['id']}/mark-paid", headers=admin.headers, json={"reference": "UTR123456"})
    assert r.json()["status"] == "paid" and r.json()["provider_reference"] == "UTR123456"
    async with SessionLocal() as s:
        assert await ledger.balance(s, await ledger.get_account(s, "payouts_in_transit")) == 150_000
        assert (await s.get(PayoutMethod, method_id)).verified_at is not None
    assert await _balances(u.id) == {"earnings_pending": 0, "earnings_available": 50_000, "payout_reserved": 0}
    r = await client.post(f"/admin/payouts/{req['id']}/settle", headers=admin.headers)
    assert r.status_code == 200 and r.json()["settled_at"] is not None
    assert (await client.post(f"/admin/payouts/{req['id']}/settle", headers=admin.headers)).status_code == 409
    async with SessionLocal() as s:
        assert await ledger.balance(s, await ledger.get_account(s, "payouts_in_transit")) == 0
        assert await ledger.trial_balance(s) == {"INR": 0}
    summary = (await client.get("/earnings", headers=u.headers)).json()
    assert summary["paid_out_paise"] == 150_000
    rec = (await client.get("/admin/finance/reconciliation", headers=admin.headers)).json()
    assert rec["payout_reserve_mismatches"] == []
    async with SessionLocal() as s:
        notes = (await s.execute(text("SELECT count(*) FROM notifications WHERE user_id=:u AND type='payout_update'"),
                                 {"u": u.id})).scalar_one()
        assert notes == 4


async def test_reject_and_fail_release_funds(client, make_user):
    admin = await make_user("finance2", roles=("admin",))
    u, _ = await _funded_creator(make_user, client, "rejected")
    req = (await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 100_000})).json()
    r = await client.post(f"/admin/payouts/{req['id']}/reject", headers=admin.headers, json={"reason": "KYC mismatch."})
    assert r.json()["status"] == "rejected"
    assert await _balances(u.id) == {"earnings_pending": 0, "earnings_available": 200_000, "payout_reserved": 0}

    # A payout that bounces after being sent returns to available.
    req = (await client.post("/payouts/requests", headers=u.headers, json={"amount_paise": 100_000})).json()
    await client.post(f"/admin/payouts/{req['id']}/approve", headers=admin.headers)
    await client.post(f"/admin/payouts/{req['id']}/mark-paid", headers=admin.headers, json={"reference": "UTR999999"})
    r = await client.post(f"/admin/payouts/{req['id']}/fail", headers=admin.headers, json={"reason": "Account closed."})
    assert r.json()["status"] == "failed"
    assert await _balances(u.id) == {"earnings_pending": 0, "earnings_available": 200_000, "payout_reserved": 0}
    async with SessionLocal() as s:
        assert await ledger.balance(s, await ledger.get_account(s, "payouts_in_transit")) == 0
        assert await ledger.trial_balance(s) == {"INR": 0}
