"""Payment confirmation, signed provider webhooks and payment history."""

from __future__ import annotations

from fastapi import APIRouter, Header, Request
from sqlalchemy import func, select

from app.api.deps import DbSession, Pagination, Principal
from app.core.exceptions import NotFound
from app.db.models.payments import Payment
from app.schemas.common import Page
from app.schemas.payments import ConfirmPaymentRequest, PaymentOut
from app.services import payments as svc

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("/webhook", include_in_schema=True, summary="Payment provider webhook (signature-verified)")
async def webhook(
    request: Request,
    db: DbSession,
    x_razorpay_signature: str = Header(default=""),
    x_razorpay_event_id: str | None = Header(default=None),
) -> dict:
    raw = await request.body()
    return await svc.handle_webhook(db, raw_body=raw, signature=x_razorpay_signature, event_id=x_razorpay_event_id)


@router.post("/{payment_id}/confirm", response_model=PaymentOut)
async def confirm(payment_id: int, body: ConfirmPaymentRequest, principal: Principal, db: DbSession) -> Payment:
    return await svc.confirm_payment(db, user_id=principal.id, payment_id=payment_id,
                                     provider_payment_id=body.provider_payment_id, signature=body.signature)


@router.get("", response_model=Page[PaymentOut])
async def my_payments(principal: Principal, db: DbSession, page: Pagination) -> dict:
    where = Payment.user_id == principal.id
    total = (await db.execute(select(func.count()).select_from(Payment).where(where))).scalar_one()
    items = (
        await db.execute(select(Payment).where(where).order_by(Payment.created_at.desc())
                         .limit(page.limit).offset(page.offset))
    ).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/{payment_id}", response_model=PaymentOut)
async def get_payment(payment_id: int, principal: Principal, db: DbSession) -> Payment:
    payment = await db.get(Payment, payment_id)
    if payment is None or payment.user_id != principal.id:
        raise NotFound("Payment not found")
    return payment
