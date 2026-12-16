from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from app.schemas.common import Schema

ServiceCategory = Literal[
    "wardrobe_audit", "personal_shopping", "wedding", "occasion", "virtual_consultation", "makeover", "other",
]
ServiceMode = Literal["online", "in_person", "both"]


def _clean_tags(values: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for v in values:
        v = v.strip()
        if v and v.lower() not in {s.lower() for s in seen}:
            seen[v] = None
    return list(seen)


class StylistUpsert(Schema):
    headline: str = Field(min_length=3, max_length=120)
    bio: str | None = Field(None, max_length=5000)
    specializations: list[str] = Field(default_factory=list, max_length=20)
    experience_years: int = Field(0, ge=0, le=80)
    languages: list[str] = Field(default_factory=list, max_length=20)
    city: str | None = Field(None, max_length=80)
    country: str | None = Field(None, min_length=2, max_length=2)
    timezone: str = Field("Asia/Kolkata", max_length=64)
    offers_online: bool = True
    offers_in_person: bool = False
    is_accepting_bookings: bool = True

    @field_validator("specializations", "languages")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        cleaned = _clean_tags(v)
        if any(len(t) > 50 for t in cleaned):
            raise ValueError("Each entry must be at most 50 characters")
        return cleaned

    @field_validator("country")
    @classmethod
    def _country(cls, v: str | None) -> str | None:
        return v.upper() if v else v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Unknown IANA timezone") from exc
        return v

    @model_validator(mode="after")
    def _modes(self) -> StylistUpsert:
        if not (self.offers_online or self.offers_in_person):
            raise ValueError("Offer at least one of online or in-person sessions")
        return self


class StylistOut(Schema):
    user_id: int
    headline: str
    bio: str | None
    specializations: list[str]
    experience_years: int
    languages: list[str]
    city: str | None
    country: str | None
    timezone: str
    offers_online: bool
    offers_in_person: bool
    rating_avg: float
    rating_count: int
    completed_bookings: int
    is_accepting_bookings: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime


class StylistCard(Schema):
    user_id: int
    username: str
    display_name: str | None
    avatar_url: str | None
    headline: str
    specializations: list[str]
    experience_years: int
    city: str | None
    country: str | None
    offers_online: bool
    offers_in_person: bool
    rating_avg: float
    rating_count: int
    completed_bookings: int
    is_verified: bool
    is_accepting_bookings: bool
    min_price_paise: int | None


class ServiceCreate(Schema):
    title: str = Field(min_length=3, max_length=120)
    description: str | None = Field(None, max_length=5000)
    category: ServiceCategory
    duration_minutes: int = Field(ge=15, le=480)
    price_paise: int = Field(gt=0, le=100_000_000)
    mode: ServiceMode = "online"
    is_active: bool = True

    @field_validator("duration_minutes")
    @classmethod
    def _grid(cls, v: int) -> int:
        if v % 15:
            raise ValueError("Duration must be a multiple of 15 minutes")
        return v


class ServiceUpdate(Schema):
    title: str | None = Field(None, min_length=3, max_length=120)
    description: str | None = Field(None, max_length=5000)
    category: ServiceCategory | None = None
    duration_minutes: int | None = Field(None, ge=15, le=480)
    price_paise: int | None = Field(None, gt=0, le=100_000_000)
    mode: ServiceMode | None = None
    is_active: bool | None = None

    @field_validator("duration_minutes")
    @classmethod
    def _grid(cls, v: int | None) -> int | None:
        if v is not None and v % 15:
            raise ValueError("Duration must be a multiple of 15 minutes")
        return v


class ServiceOut(Schema):
    id: int
    stylist_id: int
    title: str
    description: str | None
    category: str
    duration_minutes: int
    price_paise: int
    mode: str
    is_active: bool
    created_at: datetime


class PortfolioItemUpdate(Schema):
    title: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)
    position: int | None = Field(None, ge=0, le=10_000)


class PortfolioItemOut(Schema):
    id: int
    stylist_id: int
    title: str
    description: str | None
    image_url: str
    position: int
    created_at: datetime


class AvailabilityRuleIn(Schema):
    weekday: int = Field(ge=0, le=6, description="0 = Monday ... 6 = Sunday")
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def _order(self) -> AvailabilityRuleIn:
        if self.start_time.tzinfo is not None or self.end_time.tzinfo is not None:
            raise ValueError("Times are local to the stylist's timezone; do not include an offset")
        if self.start_time >= self.end_time:
            raise ValueError("start_time must be before end_time")
        return self


class AvailabilityRuleOut(Schema):
    id: int
    weekday: int
    start_time: time
    end_time: time


class AvailabilityReplace(Schema):
    rules: list[AvailabilityRuleIn] = Field(max_length=100)


class AvailabilityExceptionIn(Schema):
    date: date
    is_unavailable: bool = True
    start_time: time | None = None
    end_time: time | None = None
    reason: str | None = Field(None, max_length=200)

    @model_validator(mode="after")
    def _window(self) -> AvailabilityExceptionIn:
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("Provide both start_time and end_time, or neither")
        if self.start_time is not None and self.end_time is not None and self.start_time >= self.end_time:
            raise ValueError("start_time must be before end_time")
        if not self.is_unavailable and self.start_time is None:
            raise ValueError("An extra availability window needs start_time and end_time")
        return self


class AvailabilityExceptionOut(Schema):
    id: int
    date: date
    is_unavailable: bool
    start_time: time | None
    end_time: time | None
    reason: str | None


class AvailabilityOut(Schema):
    timezone: str
    rules: list[AvailabilityRuleOut]
    exceptions: list[AvailabilityExceptionOut]


class SlotOut(Schema):
    start_at: datetime
    end_at: datetime
    local_start: datetime
    local_end: datetime


class SlotsOut(Schema):
    stylist_id: int
    service_id: int
    date: date
    timezone: str
    duration_minutes: int
    slots: list[SlotOut]


class ReviewOut(Schema):
    id: int
    booking_id: int
    customer_id: int
    customer_username: str | None = None
    rating: int
    comment: str | None
    stylist_reply: str | None
    replied_at: datetime | None
    created_at: datetime


class ReviewSummary(Schema):
    rating_avg: float
    rating_count: int
    distribution: dict[int, int]
    recent: list[ReviewOut]


class StylistDetail(Schema):
    profile: StylistOut
    username: str
    display_name: str | None
    avatar_url: str | None
    services: list[ServiceOut]
    portfolio: list[PortfolioItemOut]
    reviews: ReviewSummary
