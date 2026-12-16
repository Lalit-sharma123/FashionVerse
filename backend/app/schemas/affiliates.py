"""Affiliate programs, commission rules, links, conversions, settlements and reports."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.commerce import ProductCard
from app.schemas.common import Schema

ProgramStatus = Literal["active", "paused", "ended"]
RuleScope = Literal["global", "merchant", "program", "campaign", "creator_agreement"]
OrderStatus = Literal["pending", "confirmed", "cancelled", "returned"]


def _aware(v: datetime | None) -> datetime | None:
    if v is not None and v.tzinfo is None:
        return v.replace(tzinfo=UTC)
    return v


# ---------------------------------------------------------------- programs
class ProgramCreate(Schema):
    name: str = Field(min_length=2, max_length=120)
    commission_bps: int = Field(ge=0, le=10_000)
    cookie_days: int = Field(30, ge=0, le=365)
    status: ProgramStatus = "active"
    terms: str | None = Field(None, max_length=10_000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    _tz = field_validator("starts_at", "ends_at")(_aware)

    @model_validator(mode="after")
    def _window(self) -> ProgramCreate:
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class AdminProgramCreate(ProgramCreate):
    merchant_id: int | None = None
    brand_id: int | None = None

    @model_validator(mode="after")
    def _owner(self) -> AdminProgramCreate:
        if self.merchant_id is None and self.brand_id is None:
            raise ValueError("merchant_id or brand_id is required")
        return self


class ProgramUpdate(Schema):
    name: str | None = Field(None, min_length=2, max_length=120)
    commission_bps: int | None = Field(None, ge=0, le=10_000)
    cookie_days: int | None = Field(None, ge=0, le=365)
    status: ProgramStatus | None = None
    terms: str | None = Field(None, max_length=10_000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    _tz = field_validator("starts_at", "ends_at")(_aware)


class ProgramOut(Schema):
    id: int
    merchant_id: int | None
    brand_id: int | None
    name: str
    commission_bps: int
    cookie_days: int
    status: str
    terms: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    created_at: datetime


# ---------------------------------------------------------------- commission rules
class RuleCreate(Schema):
    scope: RuleScope
    scope_id: int | None = None
    creator_id: int | None = None
    creator_share_bps: int = Field(ge=0, le=10_000)
    priority: int = Field(0, ge=-1000, le=1000)
    active_from: datetime | None = None
    active_until: datetime | None = None
    is_active: bool = True
    note: str | None = Field(None, max_length=255)

    _tz = field_validator("active_from", "active_until")(_aware)

    @model_validator(mode="after")
    def _shape(self) -> RuleCreate:
        if self.scope == "global" and self.scope_id is not None:
            raise ValueError("Global rules cannot have a scope_id")
        if self.scope in ("merchant", "program", "campaign") and self.scope_id is None:
            raise ValueError(f"scope_id is required for {self.scope} rules")
        if self.scope == "creator_agreement" and self.creator_id is None:
            raise ValueError("creator_id is required for creator_agreement rules")
        if self.active_from and self.active_until and self.active_until <= self.active_from:
            raise ValueError("active_until must be after active_from")
        return self


class RuleUpdate(Schema):
    creator_share_bps: int | None = Field(None, ge=0, le=10_000)
    priority: int | None = Field(None, ge=-1000, le=1000)
    active_from: datetime | None = None
    active_until: datetime | None = None
    is_active: bool | None = None
    note: str | None = Field(None, max_length=255)

    _tz = field_validator("active_from", "active_until")(_aware)


class RuleOut(Schema):
    id: int
    scope: str
    scope_id: int | None
    creator_id: int | None
    creator_share_bps: int
    priority: int
    active_from: datetime | None
    active_until: datetime | None
    is_active: bool
    note: str | None
    created_by_id: int | None
    created_at: datetime
    updated_at: datetime


class RuleCandidate(Schema):
    rule: RuleOut
    applies: bool
    reason: str


class RulePreviewOut(Schema):
    creator_id: int
    product_id: int | None
    merchant_id: int | None
    program_id: int | None
    campaign_id: int | None
    creator_share_bps: int
    platform_share_bps: int
    source: Literal["rule", "default_setting"]
    rule: RuleOut | None
    explanation: str
    candidates: list[RuleCandidate]


# ---------------------------------------------------------------- links
class LinkCreate(Schema):
    product_id: int
    program_id: int | None = None
    campaign_id: int | None = None
    post_id: int | None = None


class LinkOut(Schema):
    id: int
    code: str
    url: str
    creator_id: int
    product_id: int
    program_id: int | None
    campaign_id: int | None
    post_id: int | None
    clicks_count: int
    conversions_count: int
    earnings_paise: int = 0
    pending_earnings_paise: int = 0
    is_active: bool
    created_at: datetime
    product: ProductCard | None = None


# ---------------------------------------------------------------- conversions
class PostbackPayload(Schema):
    order_id: str = Field(min_length=1, max_length=100)
    click_id: int | None = None
    ref: str | None = Field(None, max_length=16)
    order_amount_paise: int = Field(ge=0, le=100_000_000_000)
    commission_paise: int | None = Field(None, ge=0, le=100_000_000_000)
    currency: Literal["INR"] = "INR"
    status: OrderStatus
    ordered_at: datetime

    _tz = field_validator("ordered_at")(_aware)

    @model_validator(mode="after")
    def _amounts(self) -> PostbackPayload:
        if self.commission_paise is not None and self.commission_paise > self.order_amount_paise:
            raise ValueError("commission_paise cannot exceed order_amount_paise")
        return self


class ManualConversionImport(PostbackPayload):
    merchant_id: int


class CommissionOut(Schema):
    id: int
    conversion_id: int
    creator_id: int | None
    rule_id: int | None
    creator_share_bps: int
    creator_amount_paise: int
    platform_amount_paise: int
    status: str
    ledger_txn_key: str | None
    reversal_txn_key: str | None
    created_at: datetime
    approved_at: datetime | None
    reversed_at: datetime | None


class ConversionOut(Schema):
    id: int
    merchant_id: int
    merchant_order_id: str
    link_id: int | None
    click_id: int | None
    creator_id: int | None
    product_id: int | None
    program_id: int | None
    campaign_id: int | None
    order_amount_paise: int
    commission_paise: int
    currency: str
    order_status: str
    status: str
    ordered_at: datetime
    eligible_at: datetime
    approved_at: datetime | None
    reversed_at: datetime | None
    held_for_review: bool
    review_reason: str | None
    source: str
    created_at: datetime
    commission: CommissionOut | None = None


class CreatorConversionOut(Schema):
    """What a creator sees about a conversion (no raw merchant payload, no platform cut)."""

    id: int
    merchant_id: int
    product_id: int | None
    link_id: int | None
    order_amount_paise: int
    order_status: str
    status: str
    ordered_at: datetime
    eligible_at: datetime
    held_for_review: bool
    creator_amount_paise: int
    commission_status: str | None


class PostbackResult(Schema):
    conversion_id: int
    status: str
    order_status: str
    created: bool
    changed: bool


class ApproveRequest(Schema):
    release_hold: bool = Field(False, description="Clear a fraud/self-click hold after manual review")
    note: str | None = Field(None, max_length=255)


class RejectRequest(Schema):
    reason: str = Field(min_length=3, max_length=255)


# ---------------------------------------------------------------- settlements
class SettlementCreate(Schema):
    merchant_id: int
    amount_paise: int = Field(gt=0, le=100_000_000_000)
    reference: str = Field(min_length=1, max_length=100)
    period_start: datetime | None = None
    period_end: datetime | None = None
    note: str | None = Field(None, max_length=2000)

    _tz = field_validator("period_start", "period_end")(_aware)

    @model_validator(mode="after")
    def _period(self) -> SettlementCreate:
        if self.period_start and self.period_end and self.period_end < self.period_start:
            raise ValueError("period_end must not be before period_start")
        return self


class SettlementOut(Schema):
    id: int
    merchant_id: int
    amount_paise: int
    currency: str
    reference: str
    period_start: datetime | None
    period_end: datetime | None
    note: str | None
    recorded_by_id: int | None
    created_at: datetime
    ledger_txn_key: str


# ---------------------------------------------------------------- reports
class EarningsTotals(Schema):
    pending_paise: int
    approved_paise: int
    reversed_paise: int


class MonthEarnings(Schema):
    month: str
    pending_paise: int
    approved_paise: int
    reversed_paise: int
    conversions: int


class ProductEarnings(Schema):
    product_id: int | None
    product_name: str | None
    conversions: int
    earnings_paise: int


class EarningsOut(Schema):
    totals: EarningsTotals
    by_month: list[MonthEarnings]
    by_product: list[ProductEarnings]
    unique_clicks: int
    conversions: int
    conversion_rate_bps: int


class ClickSourceCount(Schema):
    source: str
    clicks: int


class DayClicks(Schema):
    day: str
    clicks: int


class ClicksSummaryOut(Schema):
    days: int
    total_clicks: int
    unique_clicks: int
    duplicate_clicks: int
    flagged_clicks: int
    by_source: list[ClickSourceCount]
    by_day: list[DayClicks]


class MerchantRevenue(Schema):
    merchant_id: int
    merchant_name: str
    conversions: int
    commission_paise: int
    platform_revenue_paise: int
    creator_earnings_paise: int
    settled_paise: int


class AdminOverviewOut(Schema):
    days: int
    clicks: int
    unique_clicks: int
    flagged_clicks: int
    fraud_flag_rate_bps: int
    conversions: int
    commission_totals: dict[str, int]
    platform_revenue_by_merchant: list[MerchantRevenue]
    held_for_review_count: int
    held_for_review: list[ConversionOut]
    affiliate_receivable_paise: int
