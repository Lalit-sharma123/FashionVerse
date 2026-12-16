from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import Schema
from app.schemas.payments import CheckoutOut

BillingCycle = Literal["monthly", "yearly"]
PLAN_CODE = r"^[a-z0-9_]{2,40}$"


class PlanOut(Schema):
    id: int
    code: str
    name: str
    audience: str
    description: str | None
    price_monthly_paise: int
    price_yearly_paise: int
    trial_days: int
    limits: dict[str, int | None]
    features: list[str]
    is_default: bool
    is_active: bool
    sort_order: int


class SubscriptionOut(Schema):
    id: int
    user_id: int
    plan_id: int
    status: str
    billing_cycle: str
    price_paise: int
    current_period_start: datetime | None
    current_period_end: datetime | None
    trial_end: datetime | None
    cancel_at_period_end: bool
    cancelled_at: datetime | None
    coupon_id: int | None
    scheduled_plan_id: int | None
    scheduled_billing_cycle: str | None = None
    created_at: datetime


class UsageOut(Schema):
    key: str
    limit: int | None
    used: int | None
    period: str | None


class MySubscriptionOut(Schema):
    plan: PlanOut | None
    subscription: SubscriptionOut | None
    scheduled_plan: PlanOut | None
    usage: list[UsageOut]
    ai_credit_balance: int
    renewal_checkout: CheckoutOut | None


class CheckoutRequest(Schema):
    plan_code: str = Field(pattern=PLAN_CODE)
    billing_cycle: BillingCycle = "monthly"
    coupon_code: str | None = Field(default=None, max_length=40)


class CheckoutResponse(Schema):
    subscription: SubscriptionOut
    checkout: CheckoutOut | None


class ChangePlanRequest(Schema):
    plan_code: str = Field(pattern=PLAN_CODE)
    billing_cycle: BillingCycle = "monthly"


class ChangePlanResponse(CheckoutResponse):
    effective_at: datetime | None
    charge_paise: int
    credit_paise: int


class PlanCreate(Schema):
    code: str = Field(pattern=PLAN_CODE)
    name: str = Field(min_length=2, max_length=80)
    audience: Literal["user", "brand"]
    description: str | None = Field(default=None, max_length=2000)
    price_monthly_paise: int = Field(ge=0)
    price_yearly_paise: int = Field(ge=0)
    trial_days: int = Field(default=0, ge=0, le=90)
    limits: dict[str, Any] = Field(default_factory=dict)
    features: list[str] = Field(default_factory=list, max_length=30)
    is_default: bool = False
    is_active: bool = True
    sort_order: int = 0


class PlanUpdate(Schema):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    price_monthly_paise: int | None = Field(default=None, ge=0)
    price_yearly_paise: int | None = Field(default=None, ge=0)
    trial_days: int | None = Field(default=None, ge=0, le=90)
    limits: dict[str, Any] | None = None
    features: list[str] | None = Field(default=None, max_length=30)
    is_default: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = None


class CouponCreate(Schema):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{3,40}$")
    description: str | None = Field(default=None, max_length=255)
    discount_type: Literal["percent", "flat"]
    discount_value: int = Field(gt=0, description="percent: basis points; flat: paise")
    applies_to_plan_codes: list[str] = Field(default_factory=list, max_length=50)
    max_redemptions: int | None = Field(default=None, ge=1)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    is_active: bool = True


class CouponUpdate(Schema):
    description: str | None = Field(default=None, max_length=255)
    discount_type: Literal["percent", "flat"] | None = None
    discount_value: int | None = Field(default=None, gt=0)
    applies_to_plan_codes: list[str] | None = Field(default=None, max_length=50)
    max_redemptions: int | None = Field(default=None, ge=1)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    is_active: bool | None = None


class CouponOut(Schema):
    id: int
    code: str
    description: str | None
    discount_type: str
    discount_value: int
    applies_to_plan_codes: list[str]
    max_redemptions: int | None
    redemptions: int
    valid_from: datetime | None
    valid_until: datetime | None
    is_active: bool
    created_at: datetime


class AdminSubscriptionOut(Schema):
    subscription: SubscriptionOut
    plan_code: str
    username: str


class ExtendRequest(Schema):
    days: int = Field(ge=1, le=730)
    reason: str = Field(min_length=3, max_length=500)


class GrantRequest(Schema):
    user_id: int
    plan_code: str = Field(pattern=PLAN_CODE)
    billing_cycle: BillingCycle = "yearly"
    days: int = Field(ge=1, le=1100)
    reason: str = Field(min_length=3, max_length=500)
