"""Payment orchestration: create orders, confirm via signature + server-side fetch, process signed
webhooks idempotently, refunds. Fulfilment is delegated to per-purpose handlers that modules
register with `register_payment_handler`.

A handler receives the captured `Payment` inside the same DB transaction and must:
  * post the ledger transaction for the money received (debit `gateway_clearing`, credit
    revenue/escrow), using `payment-captured:{payment.id}` as idempotency key;
  * fulfil the purchase (activate subscription, fund campaign, confirm booking...).
Refund handlers reverse the economic effect for the refunded amount.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound, Unauthorized
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.payments import Payment, PaymentWebhookEvent, Refund
from app.integrations.payments import get_payment_provider
from app.services import ledger
from app.services.notifications import notify

log = get_logger(__name__)

PaymentHandler = Callable[[AsyncSession, Payment], Awaitable[None]]
RefundHandler = Callable[[AsyncSession, Payment, Refund], Awaitable[None]]
FailureHandler = Callable[[AsyncSession, Payment], Awaitable[None]]


@dataclass
class _Handlers:
    on_captured: PaymentHandler
    on_refunded: RefundHandler | None = None
    on_failed: FailureHandler | None = None


_HANDLERS: dict[str, _Handlers] = {}


def register_payment_handler(
    purpose: str, *, on_captured: PaymentHandler, on_refunded: RefundHandler | None = None,
    on_failed: FailureHandler | None = None,
) -> None:
    _HANDLERS[purpose] = _Handlers(on_captured, on_refunded, on_failed)


async def create_payment(
    session: AsyncSession,
    *,
    user_id: int,
    purpose: str,
    reference_type: str,
    reference_id: Any,
    amount_paise: int,
    idempotency_key: str,
    tax_paise: int = 0,
    meta: dict[str, Any] | None = None,
) -> Payment:
    if purpose not in _HANDLERS:
        raise BadRequest(f"Unsupported payment purpose '{purpose}'")
    if amount_paise <= 0:
        raise BadRequest("Amount must be positive")
    existing = (
        await session.execute(
            select(Payment).where(Payment.user_id == user_id, Payment.idempotency_key == idempotency_key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.amount_paise != amount_paise or existing.purpose != purpose:
            raise Conflict("Idempotency key reused with different parameters")
        return existing

    provider = get_payment_provider()
    payment = Payment(
        user_id=user_id, purpose=purpose, reference_type=reference_type, reference_id=str(reference_id),
        amount_paise=amount_paise, tax_paise=tax_paise, currency="INR", provider=provider.name,
        idempotency_key=idempotency_key, meta=meta or {},
    )
    session.add(payment)
    await session.flush()
    order = await provider.create_order(
        amount=amount_paise, currency="INR", receipt=f"fv_{payment.id}",
        notes={"payment_id": payment.id, "purpose": purpose},
    )
    payment.provider_order_id = order.order_id
    await session.flush()
    log.info("payment_created", payment_id=payment.id, purpose=purpose, amount=amount_paise)
    return payment


def checkout_payload(payment: Payment) -> dict[str, Any]:
    """What the web/mobile client needs to open the provider checkout."""
    return {
        "payment_id": payment.id,
        "provider": payment.provider,
        "key_id": get_payment_provider().public_key,
        "order_id": payment.provider_order_id,
        "amount_paise": payment.amount_paise,
        "currency": payment.currency,
        "status": payment.status,
    }


async def _lock_payment(session: AsyncSession, **where: Any) -> Payment | None:
    stmt = select(Payment).with_for_update()
    for key, value in where.items():
        stmt = stmt.where(getattr(Payment, key) == value)
    return (await session.execute(stmt)).scalar_one_or_none()


async def _mark_captured(session: AsyncSession, payment: Payment, provider_payment_id: str, amount: int) -> bool:
    if payment.status in ("captured", "refunded", "partially_refunded"):
        return False  # already processed: idempotent
    if amount != payment.amount_paise:
        payment.status = "failed"
        payment.failure_reason = f"Amount mismatch: expected {payment.amount_paise}, got {amount}"
        log.error("payment_amount_mismatch", payment_id=payment.id)
        await session.flush()
        return False
    payment.status = "captured"
    payment.provider_payment_id = provider_payment_id
    payment.captured_at = utcnow()
    await session.flush()
    await _HANDLERS[payment.purpose].on_captured(session, payment)
    await notify(session, user_id=payment.user_id, type="payment_update", title="Payment successful",
                 body=f"We received ₹{payment.amount_paise / 100:,.2f}.", data={"payment_id": payment.id})
    log.info("payment_captured", payment_id=payment.id, purpose=payment.purpose)
    return True


async def confirm_payment(
    session: AsyncSession, *, user_id: int, payment_id: int, provider_payment_id: str, signature: str
) -> Payment:
    """Client-side confirmation. Requires a valid checkout signature *and* re-fetches the payment from
    the provider; the frontend's word alone is never trusted."""
    payment = await _lock_payment(session, id=payment_id)
    if payment is None:
        raise NotFound("Payment not found")
    if payment.user_id != user_id:
        raise Forbidden("Not your payment")
    provider = get_payment_provider()
    if not provider.verify_checkout_signature(
        order_id=payment.provider_order_id or "", payment_id=provider_payment_id, signature=signature
    ):
        raise BadRequest("Payment signature verification failed", code="invalid_signature")
    remote = await provider.fetch_payment(provider_payment_id)
    if remote.order_id != payment.provider_order_id:
        raise BadRequest("Payment does not belong to this order", code="order_mismatch")
    if remote.status != "captured":
        raise Conflict(f"Payment not captured yet (status: {remote.status})", code="payment_pending")
    await _mark_captured(session, payment, remote.payment_id, remote.amount)
    return payment


async def handle_webhook(session: AsyncSession, *, raw_body: bytes, signature: str, event_id: str | None) -> dict:
    provider = get_payment_provider()
    if not provider.verify_webhook_signature(raw_body=raw_body, signature=signature):
        raise Unauthorized("Invalid webhook signature", code="invalid_signature")
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise BadRequest("Malformed webhook payload") from exc
    event_type = payload.get("event", "")
    event_key = event_id or payload.get("id") or f"{event_type}:{payload.get('created_at')}"

    existing = (
        await session.execute(
            select(PaymentWebhookEvent).where(
                PaymentWebhookEvent.provider == provider.name, PaymentWebhookEvent.event_id == event_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status == "processed":
        return {"status": "duplicate"}
    event = existing or PaymentWebhookEvent(
        provider=provider.name, event_id=event_key, event_type=event_type, payload=payload
    )
    session.add(event)
    await session.flush()

    entity = (payload.get("payload") or {})
    pay = (entity.get("payment") or {}).get("entity") or {}
    refund_entity = (entity.get("refund") or {}).get("entity") or {}

    if event_type in ("payment.captured", "order.paid") and pay:
        payment = await _lock_payment(session, provider=provider.name, provider_order_id=pay.get("order_id"))
        if payment is not None:
            await _mark_captured(session, payment, pay["id"], int(pay["amount"]))
    elif event_type == "payment.failed" and pay:
        payment = await _lock_payment(session, provider=provider.name, provider_order_id=pay.get("order_id"))
        if payment is not None and payment.status in ("created", "authorized"):
            payment.status = "failed"
            payment.failure_reason = (pay.get("error_description") or "Payment failed")[:500]
            handler = _HANDLERS[payment.purpose].on_failed
            if handler:
                await handler(session, payment)
            await notify(session, user_id=payment.user_id, type="payment_update", title="Payment failed",
                         body=payment.failure_reason, data={"payment_id": payment.id})
    elif event_type == "refund.processed" and refund_entity:
        refund = (
            await session.execute(
                select(Refund).where(Refund.provider_refund_id == refund_entity.get("id")).with_for_update()
            )
        ).scalar_one_or_none()
        if refund is not None and refund.status == "pending":
            refund.status = "processed"
    elif event_type == "refund.failed" and refund_entity:
        refund = (
            await session.execute(
                select(Refund).where(Refund.provider_refund_id == refund_entity.get("id")).with_for_update()
            )
        ).scalar_one_or_none()
        if refund is not None and refund.status == "pending":
            # The customer was not repaid although the ledger already reversed the sale. This needs a human:
            # retry the refund at the provider or settle it manually. Failed refunds are listed for finance.
            refund.status = "failed"
            log.error("refund_failed_at_provider", refund_id=refund.id, payment_id=refund.payment_id,
                      provider_refund_id=refund.provider_refund_id)
    event.status = "processed"
    event.processed_at = utcnow()
    await session.flush()
    return {"status": "processed", "event": event_type}


async def refund_payment(
    session: AsyncSession, *, payment_id: int, amount_paise: int | None, reason: str, actor_id: int | None
) -> Refund:
    payment = await _lock_payment(session, id=payment_id)
    if payment is None:
        raise NotFound("Payment not found")
    if payment.status not in ("captured", "partially_refunded"):
        raise Conflict("Only captured payments can be refunded")
    remaining = payment.amount_paise - payment.refunded_paise
    amount = remaining if amount_paise is None else amount_paise
    if amount <= 0 or amount > remaining:
        raise BadRequest(f"Refund amount must be between 1 and {remaining} paise")
    provider = get_payment_provider()
    provider_refund_id = await provider.refund(
        payment_id=payment.provider_payment_id or "", amount=amount, notes={"payment_id": payment.id}
    )
    refund = Refund(payment_id=payment.id, amount_paise=amount, provider_refund_id=provider_refund_id,
                    reason=reason, requested_by_id=actor_id, status="pending")
    session.add(refund)
    payment.refunded_paise += amount
    payment.status = "refunded" if payment.refunded_paise == payment.amount_paise else "partially_refunded"
    await session.flush()

    handler = _HANDLERS[payment.purpose].on_refunded
    if handler is not None:
        await handler(session, payment, refund)
    else:
        # Default: the refund reverses platform revenue recorded for this purpose.
        revenue = await ledger.get_account(session, f"revenue:{_DEFAULT_REVENUE.get(payment.purpose, 'enterprise')}")
        clearing = await ledger.get_account(session, "gateway_clearing")
        await ledger.transfer(session, kind="refund", idempotency_key=f"refund:{refund.id}",
                              debit=revenue, credit=clearing, amount=amount,
                              reference_type="refund", reference_id=refund.id, created_by_id=actor_id)
    await notify(session, user_id=payment.user_id, type="payment_update", title="Refund initiated",
                 body=f"₹{amount / 100:,.2f} is on its way back to you.", data={"payment_id": payment.id})
    log.info("refund_created", payment_id=payment.id, refund_id=refund.id, amount=amount)
    return refund


_DEFAULT_REVENUE = {
    "subscription": "subscriptions",
    "ai_credits": "ai_credits",
    "ad_campaign": "ads",
    "enterprise": "enterprise",
}
