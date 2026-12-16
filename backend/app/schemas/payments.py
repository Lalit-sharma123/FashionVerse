from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.schemas.common import Schema


class CheckoutOut(Schema):
    payment_id: int
    provider: str
    key_id: str
    order_id: str | None
    amount_paise: int
    currency: str
    status: str


class ConfirmPaymentRequest(Schema):
    provider_payment_id: str = Field(min_length=3, max_length=64)
    signature: str = Field(min_length=10, max_length=256)


class PaymentOut(Schema):
    id: int
    purpose: str
    reference_type: str
    reference_id: str
    amount_paise: int
    tax_paise: int
    refunded_paise: int
    currency: str
    status: str
    failure_reason: str | None
    captured_at: datetime | None
    created_at: datetime
