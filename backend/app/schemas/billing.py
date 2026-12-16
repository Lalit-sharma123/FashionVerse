from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import EmailStr, Field

from app.schemas.common import Schema


class InvoiceOut(Schema):
    id: int
    number: str
    user_id: int
    brand_id: int | None
    payment_id: int
    kind: str
    bill_to: dict[str, Any]
    seller: dict[str, Any]
    line_items: list[dict[str, Any]]
    subtotal_paise: int
    tax_paise: int
    tax_bps: int
    total_paise: int
    refunded_paise: int
    currency: str
    issued_at: datetime
    status: str


class BillingTransactionOut(Schema):
    type: Literal["payment", "refund"]
    id: int
    payment_id: int
    purpose: str
    amount_paise: int
    status: str
    created_at: datetime
    invoice_id: int | None
    invoice_number: str | None


class BillingSummaryOut(Schema):
    brand_id: int
    spend_by_kind: dict[str, int]
    invoice_count: int
    total_spend_paise: int
    subscription: dict[str, Any] | None
    campaign_escrow_paise: int
    ad_budget_remaining_paise: int


class AICreditPackOut(Schema):
    code: str
    credits: int
    price_paise: int


class AICreditsOut(Schema):
    balance: int
    packs: list[AICreditPackOut]


class AICreditPurchaseRequest(Schema):
    pack_code: str = Field(min_length=1, max_length=40)


class EnterpriseInquiryCreate(Schema):
    company_name: str = Field(min_length=2, max_length=160)
    contact_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 ()-]{7,20}$")
    website: str | None = Field(default=None, max_length=512)
    company_size: str | None = Field(default=None, max_length=30)
    needs: str = Field(min_length=10, max_length=5000)
    budget_range: str | None = Field(default=None, max_length=60)


class EnterpriseInquiryOut(Schema):
    id: int
    company_name: str
    contact_name: str
    email: str
    phone: str | None
    website: str | None
    company_size: str | None
    needs: str
    budget_range: str | None
    status: str
    notes: str | None
    created_at: datetime


class EnterpriseInquiryAck(Schema):
    id: int
    status: str


class EnterpriseInquiryUpdate(Schema):
    status: Literal["new", "contacted", "qualified", "closed"] | None = None
    notes: str | None = Field(default=None, max_length=5000)
