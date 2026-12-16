from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import Schema


class PayoutMethodCreate(Schema):
    method_type: Literal["upi", "bank"]
    vpa: str | None = Field(default=None, max_length=256)
    account_number: str | None = Field(default=None, max_length=30)
    ifsc: str | None = Field(default=None, max_length=11)
    account_holder_name: str | None = Field(default=None, max_length=120)
    make_default: bool = False


class PayoutMethodOut(Schema):
    """Only masked details are ever returned."""

    id: int
    method_type: str
    display_masked: str
    is_default: bool
    verified_at: datetime | None
    created_at: datetime


class PayoutRequestCreate(Schema):
    amount_paise: int = Field(gt=0)
    method_id: int | None = None


class PayoutRequestOut(Schema):
    id: int
    user_id: int
    method_id: int
    amount_paise: int
    currency: str
    status: str
    provider_reference: str | None
    reviewed_at: datetime | None
    paid_at: datetime | None
    settled_at: datetime | None
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime


class AdminPayoutOut(Schema):
    request: PayoutRequestOut
    username: str
    email: str
    method_display: str
    method_type: str
    available_paise: int
    reserved_paise: int
    lifetime_paid_requests: int


class MarkPaidRequest(Schema):
    reference: str = Field(min_length=4, max_length=100)


class ReasonRequest(Schema):
    reason: str = Field(min_length=3, max_length=500)
