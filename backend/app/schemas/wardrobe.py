"""Digital wardrobe request/response schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.db.models.wardrobe import SEASONS, UNAVAILABLE_REASONS, WARDROBE_CATEGORIES
from app.schemas.common import Schema

Category = Literal[WARDROBE_CATEGORIES]  # type: ignore[valid-type]
Season = Literal[SEASONS]  # type: ignore[valid-type]
UnavailableReason = Literal[UNAVAILABLE_REASONS]  # type: ignore[valid-type]


def _clean_list(values: list[str] | None, *, max_len: int) -> list[str] | None:
    if values is None:
        return None
    out: list[str] = []
    for v in values:
        v = v.strip().lower()
        if not v:
            continue
        if len(v) > max_len:
            raise ValueError(f"values must be at most {max_len} characters")
        if v not in out:
            out.append(v)
    return out


class _ItemFields(Schema):
    subcategory: str | None = Field(None, max_length=60)
    brand_name: str | None = Field(None, max_length=80)
    color_primary: str | None = Field(None, max_length=30)
    colors: list[str] | None = Field(None, max_length=8)
    pattern: str | None = Field(None, max_length=40)
    material: str | None = Field(None, max_length=60)
    size: str | None = Field(None, max_length=20)
    price_paise: int | None = Field(None, ge=0, le=100_000_000_00)
    purchase_date: date | None = None
    tags: list[str] | None = Field(None, max_length=30)
    seasons: list[Season] | None = Field(None, max_length=6)
    occasions: list[str] | None = Field(None, max_length=15)
    notes: str | None = Field(None, max_length=2000)

    @field_validator("colors", mode="after")
    @classmethod
    def _colors(cls, v: list[str] | None) -> list[str] | None:
        return _clean_list(v, max_len=30)

    @field_validator("tags", mode="after")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return _clean_list(v, max_len=40)

    @field_validator("occasions", mode="after")
    @classmethod
    def _occasions(cls, v: list[str] | None) -> list[str] | None:
        return _clean_list(v, max_len=40)

    @field_validator("color_primary", mode="after")
    @classmethod
    def _primary(cls, v: str | None) -> str | None:
        return v.lower() if v else v

    @field_validator("purchase_date")
    @classmethod
    def _not_future(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("purchase_date cannot be in the future")
        return v


class WardrobeItemCreate(_ItemFields):
    name: str | None = Field(None, min_length=1, max_length=120)
    category: Category | None = None  # left empty → "other" until AI classification suggests one


class WardrobeItemUpdate(_ItemFields):
    name: str | None = Field(None, min_length=1, max_length=120)
    category: Category | None = None
    is_favorite: bool | None = None


class AvailabilityUpdate(Schema):
    is_available: bool
    reason: UnavailableReason | None = None


class WornRequest(Schema):
    worn_on: date | None = None
    outfit_id: int | None = None


class WardrobeItemOut(Schema):
    id: int
    owner_id: int
    name: str
    category: str
    slot: str
    subcategory: str | None
    brand_name: str | None
    color_primary: str | None
    colors: list[str]
    pattern: str | None
    material: str | None
    size: str | None
    price_paise: int | None
    purchase_date: date | None
    tags: list[str]
    seasons: list[str]
    occasions: list[str]
    image_url: str | None
    cutout_url: str | None
    is_favorite: bool
    is_available: bool
    unavailable_reason: str | None
    wear_count: int
    last_worn_at: datetime | None
    cost_per_wear_paise: int | None
    ai_status: str
    ai_attributes: dict[str, Any]
    ai_confidence: float | None
    ai_suggested_category: str | None
    user_corrected: bool
    duplicate_of_id: int | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class WardrobeCategoryOut(Schema):
    code: str
    label: str
    slot: str
    sort_order: int


class ItemSummary(Schema):
    id: int
    name: str
    category: str
    color_primary: str | None
    image_url: str | None
    wear_count: int
    price_paise: int | None = None
    cost_per_wear_paise: int | None = None


class CategoryCount(Schema):
    category: str
    label: str
    count: int
    value_paise: int


class WardrobeStats(Schema):
    total_items: int
    available_items: int
    unavailable_items: int
    favorites: int
    total_value_paise: int
    total_wears: int
    average_cost_per_wear_paise: int | None
    by_category: list[CategoryCount]
    by_color: dict[str, int]
    most_worn: list[ItemSummary]
    least_worn: list[ItemSummary]
    never_worn_count: int
    never_worn: list[ItemSummary]
    best_value: list[ItemSummary]


class MatchOut(Schema):
    item: WardrobeItemOut
    slot: str
    score: int
    harmony_scheme: str
    reasons: list[str]


class MatchesOut(Schema):
    item_id: int
    slot: str
    suggested_colors: list[str]
    matches: list[MatchOut]


class CollectionCreate(Schema):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(None, max_length=1000)


class CollectionUpdate(Schema):
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=1000)


class CollectionItemsRequest(Schema):
    item_ids: list[int] = Field(min_length=1, max_length=100)


class CollectionOut(Schema):
    id: int
    name: str
    description: str | None
    items_count: int
    cover_image_url: str | None = None
    created_at: datetime


class CollectionDetail(CollectionOut):
    items: list[WardrobeItemOut]
