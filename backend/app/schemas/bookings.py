from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator

from app.schemas.common import Schema
from app.schemas.stylists import ReviewOut


class BookingCreate(Schema):
    service_id: int
    start_at: datetime = Field(description="ISO-8601 with an explicit UTC offset")
    mode: Literal["online", "in_person"]
    notes: str | None = Field(None, max_length=2000)

    @field_validator("start_at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("start_at must include a timezone offset")
        return v


class BookingOut(Schema):
    id: int
    customer_id: int
    stylist_id: int
    service_id: int
    start_at: datetime
    end_at: datetime
    mode: str
    meeting_url: str | None
    location_text: str | None
    customer_notes: str | None
    price_paise: int
    commission_bps: int
    commission_paise: int
    status: str
    payment_id: int | None
    hold_expires_at: datetime | None
    cancelled_by_id: int | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    refund_paise: int
    completed_at: datetime | None
    customer_confirmed_at: datetime | None
    created_at: datetime


class BookingCheckout(Schema):
    booking: BookingOut
    checkout: dict[str, Any]


class MeetingUpdate(Schema):
    meeting_url: str | None = Field(None, max_length=1024)
    location_text: str | None = Field(None, max_length=500)

    @field_validator("meeting_url")
    @classmethod
    def _https(cls, v: str | None) -> str | None:
        if v is None:
            return v
        parsed = urlparse(v)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("Meeting link must be an https:// URL")
        return v

    @model_validator(mode="after")
    def _one(self) -> MeetingUpdate:
        if not self.meeting_url and not self.location_text:
            raise ValueError("Provide a meeting_url or a location_text")
        return self


class CancelRequest(Schema):
    reason: str | None = Field(None, max_length=500)


class ReviewCreate(Schema):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(None, max_length=2000)


class ReviewReply(Schema):
    reply: str = Field(min_length=1, max_length=2000)


class DisputeCreate(Schema):
    reason: Literal["stylist_no_show", "service_not_as_described", "quality", "billing", "other"]
    description: str = Field(min_length=10, max_length=5000)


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


class DashboardOut(Schema):
    upcoming: list[BookingOut]
    today_count: int
    completed_count: int
    rating_avg: float
    rating_count: int
    earnings_this_month_paise: int
    pending_balance_paise: int
    available_balance_paise: int
    recent_reviews: list[ReviewOut]
