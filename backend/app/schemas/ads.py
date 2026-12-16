from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import Schema

Objective = Literal["awareness", "traffic", "engagement"]
Placement = Literal["feed", "explore", "product"]


class AdCampaignCreate(Schema):
    brand_id: int
    name: str = Field(min_length=2, max_length=120)
    objective: Objective
    placement: Placement
    budget_paise: int = Field(gt=0)
    daily_budget_paise: int = Field(gt=0)
    targeting: dict[str, list[str]] = Field(default_factory=dict)
    starts_at: datetime
    ends_at: datetime


class AdCampaignUpdate(Schema):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    objective: Objective | None = None
    budget_paise: int | None = Field(default=None, gt=0)
    daily_budget_paise: int | None = Field(default=None, gt=0)
    targeting: dict[str, list[str]] | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class AdCampaignOut(Schema):
    id: int
    brand_id: int
    name: str
    objective: str
    placement: str
    budget_paise: int
    daily_budget_paise: int
    cpm_paise: int
    targeting: dict[str, list[str]]
    starts_at: datetime
    ends_at: datetime
    status: str
    funded_payment_id: int | None
    review_note: str | None
    spent_paise: int
    created_at: datetime


class AdCreativeCreate(Schema):
    post_id: int | None = None
    product_id: int | None = None
    headline: str | None = Field(default=None, max_length=120)
    cta_url: str | None = Field(default=None, max_length=1024)


class AdCreativeOut(Schema):
    id: int
    ad_campaign_id: int
    post_id: int | None
    product_id: int | None
    headline: str | None
    cta_url: str | None
    status: str


class AdEventRequest(Schema):
    creative_id: int


class AdEventOut(Schema):
    recorded: bool
    billable: bool


class SponsoredItemOut(Schema):
    post_id: int | None
    product_id: int | None
    ad_creative_id: int
    ad_campaign_id: int
    label: str
    sponsor_brand_id: int
    headline: str | None
    cta_url: str | None
    objective: str


class AdReviewRequest(Schema):
    note: str | None = Field(default=None, max_length=1000)


class DailyStatOut(Schema):
    day: date
    impressions: int
    clicks: int


class AdReportOut(Schema):
    campaign_id: int
    status: str
    budget_paise: int
    impressions: int
    impressions_total: int
    reach: int
    clicks: int
    ctr_bps: int
    spend_paise: int
    remaining_paise: int
    effective_cpm_paise: int
    cpc_paise: int
    daily: list[DailyStatOut]
    measurement: str
