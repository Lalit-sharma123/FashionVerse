"""Outfit planner schemas: calendar entries, trips, packing lists and weather suggestions."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.db.models.outfits import TRIP_TYPES
from app.schemas.common import Schema
from app.schemas.outfits import OutfitSummary, SuggestionOut
from app.schemas.wardrobe import WardrobeItemOut

TripType = Literal[TRIP_TYPES]  # type: ignore[valid-type]


class _ReminderTz(Schema):
    @field_validator("reminder_at", check_fields=False)
    @classmethod
    def _tz(cls, v: dt.datetime | None) -> dt.datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("reminder_at must include a timezone")
        return v


class EntryCreate(_ReminderTz):
    date: dt.date
    outfit_id: int | None = None
    occasion: str | None = Field(None, max_length=40)
    event_name: str | None = Field(None, max_length=120)
    notes: str | None = Field(None, max_length=2000)
    reminder_at: dt.datetime | None = None


class EntryUpdate(_ReminderTz):
    date: dt.date | None = None
    outfit_id: int | None = None
    occasion: str | None = Field(None, max_length=40)
    event_name: str | None = Field(None, max_length=120)
    notes: str | None = Field(None, max_length=2000)
    reminder_at: dt.datetime | None = None
    status: Literal["planned", "skipped"] | None = None


class PlannerWarning(Schema):
    code: str
    message: str
    item_id: int | None = None
    other_date: dt.date | None = None


class EntryOut(Schema):
    id: int
    date: dt.date
    outfit_id: int | None
    outfit: OutfitSummary | None = None
    occasion: str | None
    event_name: str | None
    notes: str | None
    reminder_at: dt.datetime | None
    reminded_at: dt.datetime | None
    status: str
    created_at: dt.datetime
    warnings: list[PlannerWarning] = []


class WornOut(Schema):
    entry: EntryOut
    logged_item_ids: list[int]


class TripCreate(Schema):
    name: str = Field(min_length=1, max_length=120)
    destination: str | None = Field(None, max_length=120)
    start_date: dt.date
    end_date: dt.date
    trip_type: TripType = "vacation"
    notes: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _dates(self) -> TripCreate:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days > 90:
            raise ValueError("Trips can be at most 90 days long")
        return self


class TripUpdate(Schema):
    name: str | None = Field(None, min_length=1, max_length=120)
    destination: str | None = Field(None, max_length=120)
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    trip_type: TripType | None = None
    notes: str | None = Field(None, max_length=2000)


class TripItemsRequest(Schema):
    wardrobe_item_ids: list[int] = Field(min_length=1, max_length=100)


class TripItemUpdate(Schema):
    packed: bool | None = None
    quantity: int | None = Field(None, ge=1, le=20)


class TripItemOut(Schema):
    item: WardrobeItemOut
    packed: bool
    quantity: int


class TripOut(Schema):
    id: int
    name: str
    destination: str | None
    start_date: dt.date
    end_date: dt.date
    trip_type: str
    notes: str | None
    days: int
    items_count: int
    packed_count: int
    created_at: dt.datetime


class TripDetail(TripOut):
    items: list[TripItemOut]


class PackSuggestion(Schema):
    item: WardrobeItemOut
    slot: str
    reason: str


class PackListOut(Schema):
    trip_id: int
    days: int
    targets: dict[str, int]
    items: list[PackSuggestion]
    shortfall: dict[str, int]


class WeatherSuggestionOut(Schema):
    city: str
    date: dt.date
    forecast: dict[str, Any] | None
    season: str
    rules: list[str]
    suggestions: list[SuggestionOut]
