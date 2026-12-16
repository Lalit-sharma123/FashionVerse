"""Prepaid AI credit packs (setting `ai.credit_packs`).

Purchase -> payment purpose "ai_credits". On capture: revenue:ai_credits (GST split) and credits are
granted with key `ai-credits:{payment.id}`. On refund: unspent credits are clawed back (never more than
the wallet holds) and revenue/tax are reversed proportionally to the refunded amount.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, NotFound
from app.core.logging import get_logger
from app.db.models.payments import Payment, Refund
from app.services import entitlements, invoices, ledger, payments
from app.services.notifications import notify
from app.services.platform_settings import get_setting

log = get_logger(__name__)

PURPOSE = "ai_credits"


async def list_packs(session: AsyncSession) -> list[dict[str, Any]]:
    packs = await get_setting(session, "ai.credit_packs")
    clean = []
    for pack in packs or []:
        try:
            code, credits, price = str(pack["code"]), int(pack["credits"]), int(pack["price_paise"])
        except (KeyError, TypeError, ValueError):
            log.error("ai_credit_pack_misconfigured", pack=pack)
            continue
        if credits > 0 and price > 0:
            clean.append({"code": code, "credits": credits, "price_paise": price})
    return clean


async def overview(session: AsyncSession, user_id: int) -> dict[str, Any]:
    return {"balance": await entitlements.ai_credit_balance(session, user_id), "packs": await list_packs(session)}


async def purchase(session: AsyncSession, user_id: int, pack_code: str, idempotency_key: str | None) -> Payment:
    pack = next((p for p in await list_packs(session) if p["code"] == pack_code), None)
    if pack is None:
        raise NotFound("Credit pack not found")
    tax, bps = await invoices.tax_for(session, pack["price_paise"])
    key = f"ai-pack:{idempotency_key or uuid.uuid4().hex}"
    if len(key) > 100:
        raise BadRequest("Idempotency key too long")
    return await payments.create_payment(
        session, user_id=user_id, purpose=PURPOSE, reference_type="ai_credit_pack", reference_id=pack["code"],
        amount_paise=pack["price_paise"], idempotency_key=key, tax_paise=tax,
        meta={"pack_code": pack["code"], "credits": pack["credits"], "tax_bps": bps,
              "description": f"{pack['credits']} FashionVerse AI credits ({pack['code']} pack)"},
    )


async def _on_captured(session: AsyncSession, payment: Payment) -> None:
    credits = int((payment.meta or {}).get("credits") or 0)
    await invoices.record_captured_sale(session, payment, "ai_credits")
    if credits > 0:
        await entitlements.grant_ai_credits(
            session, payment.user_id, credits, idempotency_key=f"ai-credits:{payment.id}",
            reason="AI credit pack purchase", reference_type="payment", reference_id=payment.id,
        )
    await invoices.ensure_invoice_for_payment(session, payment)
    await notify(session, user_id=payment.user_id, type="payment_update", title="AI credits added",
                 body=f"{credits} AI credits are ready to use.", data={"payment_id": payment.id, "credits": credits})


async def _on_refunded(session: AsyncSession, payment: Payment, refund: Refund) -> None:
    await invoices.reverse_sale(session, payment, refund, "ai_credits", actor_id=refund.requested_by_id)
    purchased = int((payment.meta or {}).get("credits") or 0)
    owed = purchased * refund.amount_paise // payment.amount_paise if payment.amount_paise else 0
    wallet = await ledger.get_account(session, "ai_credits", owner_user_id=payment.user_id,
                                      currency=entitlements.CREDITS, lock=True)
    clawback = min(owed, await ledger.balance(session, wallet))
    if clawback > 0:
        issued = await ledger.get_account(session, "ai_credits_issued", currency=entitlements.CREDITS)
        await ledger.transfer(session, kind="ai_credits_clawback", idempotency_key=f"ai-credits-clawback:{refund.id}",
                              debit=wallet, credit=issued, amount=clawback, reference_type="refund",
                              reference_id=refund.id, description="Unspent credits reclaimed on refund")
    log.info("ai_credits_refunded", payment_id=payment.id, refund_id=refund.id, clawback=clawback)


payments.register_payment_handler(PURPOSE, on_captured=_on_captured, on_refunded=_on_refunded)
