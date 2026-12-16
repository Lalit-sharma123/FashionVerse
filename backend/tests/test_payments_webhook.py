from __future__ import annotations

import json

from sqlalchemy import select

from app.db.models.payments import Payment, Refund
from app.db.session import SessionLocal
from app.services import entitlements, ledger
from app.services import payments as payments_svc


def _event(event_id: str, event: str, **entities) -> bytes:
    return json.dumps({"event": event, "id": event_id,
                       "payload": {k: {"entity": v} for k, v in entities.items()}}).encode()


async def _post(client, payments, body: bytes, *, signature: str | None = None):
    sig = payments.sign_webhook(body) if signature is None else signature
    return await client.post("/payments/webhook", content=body, headers={"X-Razorpay-Signature": sig})


async def _checkout(client, user) -> dict:
    r = await client.post("/ai-credits/purchase", headers=user.headers, json={"pack_code": "small"})
    assert r.status_code == 201, r.text
    return r.json()


async def test_webhook_captures_without_client_confirm_and_is_idempotent(client, payments, make_user):
    u = await make_user("hookbuyer")
    checkout = await _checkout(client, u)
    pid, _ = payments.simulate_capture(checkout["order_id"])
    order = payments.orders[checkout["order_id"]]
    body = _event("evt_cap_1", "payment.captured",
                  payment={"id": pid, "order_id": checkout["order_id"], "amount": order.amount})

    r = await _post(client, payments, body, signature="not-a-valid-signature")
    assert r.status_code == 401
    r = await _post(client, payments, body)
    assert r.status_code == 200 and r.json()["status"] == "processed"
    assert (await _post(client, payments, body)).json()["status"] == "duplicate"

    async with SessionLocal() as s:
        payment = await s.get(Payment, checkout["payment_id"])
        assert payment.status == "captured" and payment.provider_payment_id == pid
        assert await entitlements.ai_credit_balance(s, u.id) == 50  # granted exactly once
        assert await ledger.trial_balance(s) == {"INR": 0, "CRD": 0}


async def test_refund_processed_and_failed_webhooks(client, payments, make_user):
    from tests.conftest import pay

    u = await make_user("refundee")
    checkout = await _checkout(client, u)
    await pay(client, payments, u, checkout)
    async with SessionLocal() as s:
        first = await payments_svc.refund_payment(s, payment_id=checkout["payment_id"], amount_paise=5_000,
                                                  reason="partial", actor_id=None)
        second = await payments_svc.refund_payment(s, payment_id=checkout["payment_id"], amount_paise=5_000,
                                                   reason="partial again", actor_id=None)
        await s.commit()
        ids = (first.id, first.provider_refund_id), (second.id, second.provider_refund_id)

    r = await _post(client, payments, _event("evt_rf_1", "refund.processed", refund={"id": ids[0][1]}))
    assert r.status_code == 200
    r = await _post(client, payments, _event("evt_rf_2", "refund.failed", refund={"id": ids[1][1]}))
    assert r.status_code == 200
    async with SessionLocal() as s:
        statuses = dict((await s.execute(select(Refund.id, Refund.status)
                                         .where(Refund.id.in_([ids[0][0], ids[1][0]])))).tuples().all())
        assert statuses == {ids[0][0]: "processed", ids[1][0]: "failed"}
