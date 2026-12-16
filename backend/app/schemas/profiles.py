"""Profiles, follow graph, preferences/onboarding, privacy settings and verification applications."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field, HttpUrl, field_validator

from app.schemas.auth import SELF_SERVICE_ACCOUNT_TYPES, USERNAME_RE
from app.schemas.common import Schema

COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
MAX_TAGS = 20


def _tag_list(max_len: int):
    """Validator for user-supplied tag lists: trimmed, non-empty, de-duplicated (case-insensitive), capped."""

    def _clean(values: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in values:
            v = " ".join(str(raw).split())
            if not v:
                continue
            if len(v) > max_len:
                raise ValueError(f"Each item must be at most {max_len} characters")
            if v.lower() in seen:
                continue
            seen.add(v.lower())
            out.append(v)
        if len(out) > MAX_TAGS:
            raise ValueError(f"At most {MAX_TAGS} items allowed")
        return out

    return AfterValidator(_clean)


Interests = Annotated[list[str], Field(max_length=100), _tag_list(50)]
Brands = Annotated[list[str], Field(max_length=100), _tag_list(80)]
Colors = Annotated[list[str], Field(max_length=100), _tag_list(30)]


def _country(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    v = v.upper()
    if not COUNTRY_RE.match(v):
        raise ValueError("Country must be an ISO 3166-1 alpha-2 code")
    return v


def _blank_to_none(v: str | None) -> str | None:
    return v or None


Country = Annotated[str | None, AfterValidator(_country)]
OptText = Annotated[str | None, AfterValidator(_blank_to_none)]


# ---------------------------------------------------------------- user summaries
class UserSummary(Schema):
    id: int
    username: str
    display_name: str
    avatar_url: str | None = None
    is_verified: bool = False
    account_type: str


class FollowEntry(UserSummary):
    followed_at: datetime


class FollowResult(Schema):
    user_id: int
    status: Literal["accepted", "pending"] | None


class RelationEntry(UserSummary):
    since: datetime


# ---------------------------------------------------------------- profiles
class ProfileUpdate(Schema):
    display_name: str | None = Field(None, min_length=1, max_length=80)
    bio: OptText = Field(None, max_length=500)
    website: HttpUrl | None = None
    gender: OptText = Field(None, max_length=40)
    city: OptText = Field(None, max_length=80)
    region: OptText = Field(None, max_length=80)
    country: Country = Field(None, max_length=2)

    @field_validator("website")
    @classmethod
    def _website(cls, v: HttpUrl | None) -> HttpUrl | None:
        if v is not None and len(str(v)) > 512:
            raise ValueError("Website URL too long")
        return v


class MyProfileOut(Schema):
    user_id: int
    username: str
    display_name: str
    bio: str | None
    avatar_url: str | None
    cover_url: str | None
    website: str | None
    gender: str | None
    city: str | None
    region: str | None
    country: str | None
    account_type: str
    is_verified: bool
    is_private: bool
    followers_count: int
    following_count: int
    posts_count: int
    profile_views: int
    created_at: datetime


class CreatorBlock(Schema):
    category: str | None
    niches: list[str]
    headline: str | None
    is_verified: bool
    available_for_collaborations: bool


class PublicProfileOut(Schema):
    user_id: int
    username: str
    display_name: str
    avatar_url: str | None
    account_type: str
    is_verified: bool
    is_private: bool
    # True when private details (bio, location, cover, creator info) are withheld from this viewer.
    is_limited: bool
    followers_count: int
    following_count: int
    posts_count: int
    bio: str | None = None
    cover_url: str | None = None
    website: str | None = None
    city: str | None = None
    region: str | None = None
    country: str | None = None
    creator: CreatorBlock | None = None
    is_self: bool = False
    is_following: bool = False
    follows_you: bool = False
    follow_status: Literal["accepted", "pending"] | None = None
    joined_at: datetime


class ProfileViewResult(Schema):
    counted: bool


class GrowthPoint(Schema):
    date: date
    new_followers: int


class ProfileAnalyticsOut(Schema):
    profile_views: int
    followers_count: int
    following_count: int
    new_followers_30d: int
    follower_growth: list[GrowthPoint]


# ---------------------------------------------------------------- preferences & onboarding
class PreferencesIn(Schema):
    fashion_interests: Interests | None = None
    categories: Interests | None = None
    favorite_brands: Brands | None = None
    preferred_colors: Colors | None = None
    style_preferences: Interests | None = None


class PreferencesOut(Schema):
    fashion_interests: list[str]
    categories: list[str]
    favorite_brands: list[str]
    preferred_colors: list[str]
    style_preferences: list[str]
    onboarding_completed_at: datetime | None


class LocationIn(Schema):
    city: OptText = Field(None, max_length=80)
    region: OptText = Field(None, max_length=80)
    country: Country = Field(None, max_length=2)


class OnboardingIn(Schema):
    display_name: str = Field(min_length=1, max_length=80)
    username: str | None = Field(None, min_length=3, max_length=30)
    bio: OptText = Field(None, max_length=500)
    gender: OptText = Field(None, max_length=40)
    interests: Interests = Field(default_factory=list)
    categories: Interests = Field(default_factory=list)
    brands: Brands = Field(default_factory=list)
    colors: Colors = Field(default_factory=list)
    style_preferences: Interests = Field(default_factory=list)
    location: LocationIn | None = None
    account_type: SELF_SERVICE_ACCOUNT_TYPES | None = None

    @field_validator("username")
    @classmethod
    def _username(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not USERNAME_RE.match(v):
            raise ValueError("Username may contain letters, numbers, '_' and '.' only")
        return v.lower()


class OnboardingOut(Schema):
    profile: MyProfileOut
    preferences: PreferencesOut
    roles: list[str]


# ---------------------------------------------------------------- privacy
class PrivacyIn(Schema):
    is_private: bool | None = None
    show_activity_status: bool | None = None
    allow_messages_from: Literal["everyone", "following", "none"] | None = None
    allow_tagging: bool | None = None
    allow_mentions: bool | None = None
    personalized_recommendations: bool | None = None
    search_history_consent: bool | None = None
    marketing_emails: bool | None = None


class PrivacyOut(Schema):
    is_private: bool
    show_activity_status: bool
    allow_messages_from: str
    allow_tagging: bool
    allow_mentions: bool
    personalized_recommendations: bool
    search_history_consent: bool
    marketing_emails: bool


# ---------------------------------------------------------------- verification applications
Links = Annotated[list[HttpUrl], Field(max_length=10)]


class CreatorDetails(Schema):
    category: str = Field(min_length=2, max_length=50)
    niche: str = Field(min_length=2, max_length=50)
    portfolio_links: Links = Field(default_factory=list)
    social_links: Links = Field(min_length=1)
    about: str | None = Field(None, max_length=1000)


class StylistDetails(Schema):
    specialization: str = Field(min_length=2, max_length=80)
    experience_years: int = Field(ge=0, le=60)
    certifications: Annotated[list[str], Field(max_length=20), _tag_list(120)] = Field(default_factory=list)
    portfolio_links: Links = Field(default_factory=list)


class BrandDetails(Schema):
    brand_id: int = Field(gt=0)
    legal_name: str = Field(min_length=2, max_length=200)
    gstin: str | None = Field(None, max_length=15)
    website: HttpUrl

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str | None) -> str | None:
        if not v:
            return None
        v = v.upper()
        if not GSTIN_RE.match(v):
            raise ValueError("Invalid GSTIN")
        return v


class AgencyDetails(Schema):
    agency_id: int = Field(gt=0)
    legal_name: str | None = Field(None, max_length=200)
    website: HttpUrl | None = None


class CreatorApplicationIn(Schema):
    kind: Literal["creator"]
    details: CreatorDetails


class StylistApplicationIn(Schema):
    kind: Literal["stylist"]
    details: StylistDetails


class BrandApplicationIn(Schema):
    kind: Literal["brand"]
    details: BrandDetails


class AgencyApplicationIn(Schema):
    kind: Literal["agency"]
    details: AgencyDetails


VerificationApplicationIn = Annotated[
    CreatorApplicationIn | StylistApplicationIn | BrandApplicationIn | AgencyApplicationIn,
    Field(discriminator="kind"),
]


class VerificationOut(Schema):
    id: int
    kind: str
    status: str
    details: dict[str, Any]
    documents_count: int
    review_notes: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class VerificationAdminOut(VerificationOut):
    user_id: int
    applicant: UserSummary | None = None
    reviewed_by_id: int | None


class ReviewIn(Schema):
    notes: str | None = Field(None, max_length=2000)


class RejectIn(Schema):
    notes: str = Field(min_length=3, max_length=2000)
