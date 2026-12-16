"""Request/response models for the creator marketplace (creators, brands, agencies, campaigns,
applications, invitations, collaborations)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.common import Schema

DeliverableType = Literal["post", "reel", "story", "video", "event", "bundle"]
TeamRole = Literal["owner", "admin", "manager", "analyst"]
Objective = Literal["awareness", "engagement", "traffic", "sales", "ugc"]
Visibility = Literal["public", "invite_only"]

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def _country(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.upper()
    if not COUNTRY_RE.match(v):
        raise ValueError("country must be an ISO 3166-1 alpha-2 code")
    return v


def _url(v: str | None) -> str | None:
    if v is not None and not URL_RE.match(v):
        raise ValueError("must be an http(s) URL")
    return v


def _tags(values: list[str]) -> list[str]:
    seen: list[str] = []
    for v in values:
        t = v.strip().lower()
        if t and t not in seen:
            seen.append(t)
    return seen


# ---------------------------------------------------------------- creators
class CreatorProfileIn(Schema):
    category: str | None = Field(None, max_length=50)
    niches: list[str] = Field(default_factory=list, max_length=15)
    headline: str | None = Field(None, max_length=160)
    city: str | None = Field(None, max_length=80)
    country: str | None = None
    contact_email: str | None = Field(None, max_length=320)
    contact_preference: Literal["platform", "email"] = "platform"
    available_for_collaborations: bool = True
    min_budget_paise: int | None = Field(None, ge=0)

    check_country = field_validator("country")(_country)

    @field_validator("niches")
    @classmethod
    def _niches(cls, v: list[str]) -> list[str]:
        if any(len(n) > 50 for n in v):
            raise ValueError("niche too long")
        return _tags(v)

    @field_validator("category")
    @classmethod
    def _category(cls, v: str | None) -> str | None:
        return v.lower() if v else v


class MetricOut(Schema):
    value: Any
    source: Literal["platform_measured", "self_reported"]


class CreatorProfileOut(Schema):
    user_id: int
    category: str | None
    niches: list[str]
    headline: str | None
    city: str | None
    country: str | None
    contact_email: str | None = None
    contact_preference: str
    available_for_collaborations: bool
    min_budget_paise: int | None
    is_verified: bool
    engagement_rate_bps: int
    avg_campaign_rating: float | None
    completed_collaborations: int
    quality_score: int


class PortfolioItemIn(Schema):
    title: str = Field(min_length=1, max_length=160)
    description: str | None = Field(None, max_length=5000)
    media_url: str | None = Field(None, max_length=1024)
    post_id: int | None = None
    brand_name: str | None = Field(None, max_length=120)
    position: int = Field(0, ge=0, le=10_000)

    check_media_url = field_validator("media_url")(_url)


class PortfolioItemUpdate(Schema):
    title: str | None = Field(None, min_length=1, max_length=160)
    description: str | None = Field(None, max_length=5000)
    media_url: str | None = Field(None, max_length=1024)
    post_id: int | None = None
    brand_name: str | None = Field(None, max_length=120)
    position: int | None = Field(None, ge=0, le=10_000)

    check_media_url = field_validator("media_url")(_url)


class PortfolioItemOut(Schema):
    id: int
    creator_id: int
    title: str
    description: str | None
    media_url: str | None
    post_id: int | None
    brand_name: str | None
    position: int
    created_at: datetime


class RateIn(Schema):
    deliverable_type: DeliverableType
    price_paise: int = Field(gt=0, le=10_000_000_000)
    description: str | None = Field(None, max_length=2000)
    is_public: bool = True


class RateUpdate(Schema):
    deliverable_type: DeliverableType | None = None
    price_paise: int | None = Field(None, gt=0, le=10_000_000_000)
    description: str | None = Field(None, max_length=2000)
    is_public: bool | None = None


class RateOut(Schema):
    id: int
    creator_id: int
    deliverable_type: str
    price_paise: int
    description: str | None
    is_public: bool


class CreatorCardOut(Schema):
    user_id: int
    username: str
    display_name: str
    avatar_url: str | None
    category: str | None
    niches: list[str]
    city: str | None
    country: str | None
    is_verified: bool
    available_for_collaborations: bool
    followers_count: int
    engagement_rate_bps: int
    avg_campaign_rating: float | None
    completed_collaborations: int
    min_budget_paise: int | None
    min_rate_paise: int | None = None


class RecommendedCreatorOut(CreatorCardOut):
    match_score: int
    reasons: list[str]


class CreatorPublicOut(Schema):
    user_id: int
    username: str
    display_name: str
    avatar_url: str | None
    bio: str | None
    profile: CreatorProfileOut
    verified: bool
    metrics: dict[str, MetricOut]
    portfolio: list[PortfolioItemOut]
    portfolio_hidden: bool = False
    rates: list[RateOut]


class MediaKitOut(Schema):
    share_token: str
    generated_at: datetime
    snapshot: dict[str, Any]


class MediaKitGenerateIn(Schema):
    rotate_token: bool = False


# ---------------------------------------------------------------- brands
class BrandCreate(Schema):
    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(None, min_length=2, max_length=80)
    description: str | None = Field(None, max_length=5000)
    website: str | None = Field(None, max_length=512)
    contact_email: str | None = Field(None, max_length=320)
    contact_phone: str | None = Field(None, max_length=20)
    categories: list[str] = Field(default_factory=list, max_length=10)
    city: str | None = Field(None, max_length=80)
    country: str | None = None
    legal_name: str | None = Field(None, max_length=200)
    gstin: str | None = Field(None, pattern=r"^[0-9A-Z]{15}$")

    check_country = field_validator("country")(_country)
    check_website = field_validator("website")(_url)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.lower()
        if not SLUG_RE.match(v) or v.isdigit():
            raise ValueError("slug may contain lowercase letters, digits and hyphens and must not be numeric")
        return v

    @field_validator("categories")
    @classmethod
    def _categories(cls, v: list[str]) -> list[str]:
        return _tags(v)


class BrandUpdate(Schema):
    name: str | None = Field(None, min_length=2, max_length=120)
    description: str | None = Field(None, max_length=5000)
    website: str | None = Field(None, max_length=512)
    contact_email: str | None = Field(None, max_length=320)
    contact_phone: str | None = Field(None, max_length=20)
    categories: list[str] | None = Field(None, max_length=10)
    city: str | None = Field(None, max_length=80)
    country: str | None = None
    legal_name: str | None = Field(None, max_length=200)
    gstin: str | None = Field(None, pattern=r"^[0-9A-Z]{15}$")

    check_country = field_validator("country")(_country)
    check_website = field_validator("website")(_url)

    @field_validator("categories")
    @classmethod
    def _categories(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _tags(v)


class BrandOut(Schema):
    id: int
    name: str
    slug: str
    description: str | None
    logo_url: str | None
    cover_url: str | None
    website: str | None
    categories: list[str]
    city: str | None
    country: str | None
    is_verified: bool
    followers_count: int
    created_at: datetime


class BrandDetailOut(BrandOut):
    contact_email: str | None = None
    is_following: bool = False
    my_role: str | None = None


class BrandPrivateOut(BrandOut):
    owner_user_id: int
    contact_email: str | None
    contact_phone: str | None
    legal_name: str | None
    gstin: str | None


class MyBrandOut(BrandOut):
    role: str
    via_agency: bool


class MemberAdd(Schema):
    username: str = Field(min_length=1, max_length=30)
    role: TeamRole = "manager"


class MemberUpdate(Schema):
    role: TeamRole


class MemberOut(Schema):
    user_id: int
    username: str
    display_name: str | None
    avatar_url: str | None
    role: str
    created_at: datetime


# ---------------------------------------------------------------- agencies
class AgencyCreate(Schema):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(None, max_length=5000)
    website: str | None = Field(None, max_length=512)

    check_website = field_validator("website")(_url)


class AgencyUpdate(Schema):
    name: str | None = Field(None, min_length=2, max_length=120)
    description: str | None = Field(None, max_length=5000)
    website: str | None = Field(None, max_length=512)

    check_website = field_validator("website")(_url)


class AgencyOut(Schema):
    id: int
    owner_user_id: int
    name: str
    description: str | None
    website: str | None
    logo_url: str | None
    is_verified: bool
    created_at: datetime


class MyAgencyOut(AgencyOut):
    role: str


class AgencyClientCreate(Schema):
    brand_id: int


class AgencyClientApprove(Schema):
    budget_cap_paise: int | None = Field(None, ge=0)


class AgencyClientOut(Schema):
    id: int
    agency_id: int
    brand_id: int
    status: str
    budget_cap_paise: int | None
    approved_by_id: int | None
    agency_name: str | None = None
    brand_name: str | None = None
    committed_paise: int = 0
    created_at: datetime


# ---------------------------------------------------------------- campaigns
class DeliverableSpec(Schema):
    type: DeliverableType
    quantity: int = Field(1, ge=1, le=50)
    description: str | None = Field(None, max_length=2000)
    due_date: date | None = None


class TargetAudience(Schema):
    age_range: list[int] | None = Field(None, min_length=2, max_length=2)
    genders: list[str] = Field(default_factory=list, max_length=10)
    interests: list[str] = Field(default_factory=list, max_length=30)
    regions: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("age_range")
    @classmethod
    def _ages(cls, v: list[int] | None) -> list[int] | None:
        if v is not None and not (13 <= v[0] <= v[1] <= 100):
            raise ValueError("age_range must be [min, max] within 13..100")
        return v

    @field_validator("interests", "genders", "regions")
    @classmethod
    def _norm(cls, v: list[str]) -> list[str]:
        return _tags(v)


class CampaignBase(Schema):
    description: str | None = Field(None, max_length=10_000)
    objective: Objective | None = None
    category: str | None = Field(None, max_length=50)
    target_audience: TargetAudience | None = None
    location: str | None = Field(None, max_length=120)
    budget_paise: int | None = Field(None, ge=0, le=100_000_000_000)
    min_followers: int | None = Field(None, ge=0)
    max_followers: int | None = Field(None, ge=0)
    min_engagement_bps: int | None = Field(None, ge=0, le=10_000)
    deliverables: list[DeliverableSpec] | None = Field(None, max_length=20)
    start_date: date | None = None
    end_date: date | None = None
    application_deadline: date | None = None
    terms: str | None = Field(None, max_length=20_000)
    visibility: Visibility | None = None
    product_ids: list[int] | None = Field(None, max_length=50)

    @field_validator("category")
    @classmethod
    def _category(cls, v: str | None) -> str | None:
        return v.lower() if v else v

    @model_validator(mode="after")
    def _followers(self) -> CampaignBase:
        if self.min_followers is not None and self.max_followers is not None and self.max_followers < self.min_followers:
            raise ValueError("max_followers must be >= min_followers")
        return self


class CampaignCreate(CampaignBase):
    brand_id: int
    title: str = Field(min_length=3, max_length=160)


class CampaignUpdate(CampaignBase):
    title: str | None = Field(None, min_length=3, max_length=160)


class BrandMiniOut(Schema):
    id: int
    name: str
    slug: str
    logo_url: str | None
    is_verified: bool


class CampaignOut(Schema):
    id: int
    brand_id: int
    agency_id: int | None
    brand: BrandMiniOut | None = None
    title: str
    description: str | None
    objective: str
    category: str | None
    target_audience: dict[str, Any]
    location: str | None
    budget_paise: int
    service_fee_bps: int
    min_followers: int | None
    max_followers: int | None
    min_engagement_bps: int | None
    deliverables: list[dict[str, Any]]
    start_date: date | None
    end_date: date | None
    application_deadline: date | None
    terms: str | None
    visibility: str
    status: str
    product_ids: list[int] = Field(default_factory=list)
    published_at: datetime | None
    created_at: datetime
    my_application_status: str | None = None
    my_invitation_status: str | None = None


class CampaignCancelIn(Schema):
    reason: str | None = Field(None, max_length=1000)


class ApplicationCreate(Schema):
    pitch: str | None = Field(None, max_length=5000)
    proposed_fee_paise: int = Field(gt=0, le=100_000_000_000)


class ApplicationOut(Schema):
    id: int
    campaign_id: int
    creator_id: int
    pitch: str | None
    proposed_fee_paise: int
    status: str
    reviewed_at: datetime | None
    created_at: datetime
    creator: CreatorCardOut | None = None
    collaboration_id: int | None = None


class InvitationCreate(Schema):
    creator_id: int
    offered_fee_paise: int = Field(gt=0, le=100_000_000_000)
    message: str | None = Field(None, max_length=5000)


class InvitationOut(Schema):
    id: int
    campaign_id: int
    creator_id: int
    invited_by_id: int | None
    message: str | None
    offered_fee_paise: int
    status: str
    expires_at: datetime | None
    responded_at: datetime | None
    created_at: datetime
    campaign_title: str | None = None
    collaboration_id: int | None = None


# ---------------------------------------------------------------- collaborations
class OfferCreate(Schema):
    fee_paise: int = Field(gt=0, le=100_000_000_000)
    terms: str | None = Field(None, max_length=10_000)
    deliverables: list[DeliverableSpec] | None = Field(None, max_length=20)


class OfferOut(Schema):
    id: int
    collaboration_id: int
    proposed_by_id: int | None
    side: str
    fee_paise: int
    terms: str | None
    deliverables: list[dict[str, Any]]
    status: str
    responded_at: datetime | None
    created_at: datetime


class ContractOut(Schema):
    id: int
    collaboration_id: int
    version: int
    terms_text: str
    deliverables: list[dict[str, Any]]
    fee_paise: int
    brand_accepted_at: datetime | None
    creator_accepted_at: datetime | None
    created_at: datetime


class ContractAcceptIn(Schema):
    version: int = Field(ge=1)


class DeliverableOut(Schema):
    id: int
    collaboration_id: int
    type: str
    description: str | None
    due_date: date | None
    status: str
    post_id: int | None
    content_urls: list[str]
    submission_note: str | None
    submitted_at: datetime | None
    reviewed_by_id: int | None
    reviewed_at: datetime | None
    feedback: str | None
    revision_count: int


class DeliverableSubmit(Schema):
    post_id: int | None = None
    content_urls: list[str] = Field(default_factory=list, max_length=20)
    note: str | None = Field(None, max_length=5000)

    @field_validator("content_urls")
    @classmethod
    def _urls(cls, v: list[str]) -> list[str]:
        for u in v:
            if len(u) > 1024 or not URL_RE.match(u):
                raise ValueError("content_urls must be http(s) URLs")
        return v

    @model_validator(mode="after")
    def _something(self) -> DeliverableSubmit:
        if self.post_id is None and not self.content_urls:
            raise ValueError("Provide post_id and/or content_urls")
        return self


class DeliverableReview(Schema):
    feedback: str | None = Field(None, max_length=5000)


class RevisionRequest(Schema):
    feedback: str = Field(min_length=1, max_length=5000)


class CancelIn(Schema):
    reason: str = Field(min_length=3, max_length=1000)


class DisputeOpen(Schema):
    reason: str = Field(min_length=3, max_length=60)
    description: str = Field(min_length=10, max_length=10_000)


class DisputeOut(Schema):
    id: int
    subject_type: str
    subject_id: int
    opened_by_id: int
    against_user_id: int | None
    reason: str
    description: str
    status: str
    created_at: datetime


class ReviewCreate(Schema):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(None, max_length=5000)


class ReviewOut(Schema):
    id: int
    collaboration_id: int
    reviewer_id: int
    reviewee_id: int
    reviewer_side: str
    rating: int
    comment: str | None
    created_at: datetime


class CollaborationOut(Schema):
    id: int
    campaign_id: int
    campaign_title: str | None = None
    brand_id: int
    brand_name: str | None = None
    creator_id: int
    creator_username: str | None = None
    application_id: int | None
    invitation_id: int | None
    agreed_fee_paise: int
    brand_fee_paise: int
    creator_fee_paise: int
    status: str
    funded_payment_id: int | None
    funded_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    created_at: datetime
    my_side: str | None = None


class CollaborationDetailOut(CollaborationOut):
    offers: list[OfferOut] = Field(default_factory=list)
    contract: ContractOut | None = None
    deliverables: list[DeliverableOut] = Field(default_factory=list)
    reviews: list[ReviewOut] = Field(default_factory=list)


class FundingOut(Schema):
    collaboration_id: int
    fee_paise: int
    brand_fee_paise: int
    total_paise: int
    checkout: dict[str, Any]
