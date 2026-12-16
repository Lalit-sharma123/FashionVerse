"""Outfit studio schemas: canvas layout, items, analysis results, collections and ratings."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.db.models.outfits import OUTFIT_VISIBILITIES
from app.db.models.wardrobe import SEASONS, WARDROBE_SLOTS
from app.schemas.common import Schema
from app.schemas.wardrobe import WardrobeItemOut

Visibility = Literal[OUTFIT_VISIBILITIES]  # type: ignore[valid-type]
Season = Literal[SEASONS]  # type: ignore[valid-type]
Slot = Literal[WARDROBE_SLOTS]  # type: ignore[valid-type]

_HEX = r"^#[0-9a-fA-F]{6}$"
MAX_CANVAS_ELEMENTS = 60
MAX_OUTFIT_ITEMS = 20


class CanvasCrop(Schema):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class CanvasElement(Schema):
    element_id: str = Field(min_length=1, max_length=40)
    kind: Literal["wardrobe_item", "product", "image", "text", "sticker"]
    ref_id: int | None = Field(None, gt=0)
    image_url: str | None = Field(None, max_length=1024)
    x: float = Field(ge=-5000, le=10000)
    y: float = Field(ge=-5000, le=10000)
    w: float = Field(gt=0, le=10000)
    h: float = Field(gt=0, le=10000)
    rotation: float = Field(0, ge=-360, le=360)
    z: int = Field(0, ge=0, le=1000)
    crop: CanvasCrop | None = None
    text: str | None = Field(None, max_length=500)
    font: str | None = Field(None, max_length=60)
    color: str | None = Field(None, pattern=_HEX)

    @model_validator(mode="after")
    def _kind_fields(self) -> CanvasElement:
        if self.kind in ("wardrobe_item", "product") and self.ref_id is None:
            raise ValueError(f"{self.kind} elements require ref_id")
        if self.kind in ("image", "sticker") and not self.image_url:
            raise ValueError(f"{self.kind} elements require image_url")
        if self.kind == "text" and not self.text:
            raise ValueError("text elements require text")
        return self


class Canvas(Schema):
    width: int = Field(1080, ge=100, le=4096)
    height: int = Field(1350, ge=100, le=4096)
    background: str = Field("#ffffff", max_length=1024)
    elements: list[CanvasElement] = Field(default_factory=list, max_length=MAX_CANVAS_ELEMENTS)

    @field_validator("elements")
    @classmethod
    def _unique_ids(cls, v: list[CanvasElement]) -> list[CanvasElement]:
        ids = [e.element_id for e in v]
        if len(ids) != len(set(ids)):
            raise ValueError("element_id values must be unique")
        return v


class OutfitItemIn(Schema):
    wardrobe_item_id: int | None = Field(None, gt=0)
    product_id: int | None = Field(None, gt=0)
    image_url: str | None = Field(None, max_length=1024)
    slot: Slot | None = None
    position: int | None = Field(None, ge=0, le=100)

    @model_validator(mode="after")
    def _one_source(self) -> OutfitItemIn:
        if sum(v is not None for v in (self.wardrobe_item_id, self.product_id, self.image_url)) != 1:
            raise ValueError("Each item needs exactly one of wardrobe_item_id, product_id or image_url")
        return self


class _OutfitFields(Schema):
    description: str | None = Field(None, max_length=3000)
    occasion: str | None = Field(None, max_length=40)
    season: Season | None = None
    style_tags: list[str] | None = Field(None, max_length=15)
    canvas: Canvas | None = None
    items: list[OutfitItemIn] | None = Field(None, max_length=MAX_OUTFIT_ITEMS)

    @field_validator("style_tags")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        out: list[str] = []
        for t in v:
            t = t.strip().lower()
            if t and len(t) <= 40 and t not in out:
                out.append(t)
        return out

    @field_validator("occasion")
    @classmethod
    def _occasion(cls, v: str | None) -> str | None:
        return v.lower() if v else v


class OutfitCreate(_OutfitFields):
    title: str = Field(min_length=1, max_length=120)


class OutfitUpdate(_OutfitFields):
    title: str | None = Field(None, min_length=1, max_length=120)


class OutfitItemOut(Schema):
    id: int
    wardrobe_item_id: int | None
    product_id: int | None
    image_url: str | None
    slot: str | None
    position: int
    category: str | None = None
    preview_url: str | None = None
    # Full wardrobe details are only returned to the outfit owner (wardrobes are private).
    wardrobe_item: WardrobeItemOut | None = None


class OutfitOut(Schema):
    id: int
    owner_id: int
    title: str
    description: str | None
    occasion: str | None
    season: str | None
    style_tags: list[str]
    canvas: dict[str, Any]
    cover_url: str | None
    status: str
    visibility: str
    scheduled_at: datetime | None
    published_at: datetime | None
    published_post_id: int | None
    source: str
    items: list[OutfitItemOut]
    created_at: datetime
    updated_at: datetime


class OutfitSummary(Schema):
    id: int
    title: str
    cover_url: str | None
    status: str
    occasion: str | None
    season: str | None


class AutoCollageRequest(Schema):
    item_ids: list[int] = Field(min_length=1, max_length=9)
    title: str | None = Field(None, max_length=120)
    occasion: str | None = Field(None, max_length=40)
    season: Season | None = None


class PublishRequest(Schema):
    visibility: Literal["public", "followers"] = "public"
    scheduled_at: datetime | None = None

    @field_validator("scheduled_at")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone")
        return v


class ItemColor(Schema):
    item_id: int
    name: str
    slot: str
    color_primary: str | None
    colors: list[str]


class ColorAnalysis(Schema):
    outfit_id: int
    palette: list[str]
    score: int
    scheme: str
    tip: str
    items: list[ItemColor]
    suggested_accents: list[str]


class CompareRequest(Schema):
    outfit_a: int
    outfit_b: int
    occasion: str | None = Field(None, max_length=40)
    season: Season | None = None


class OutfitEvaluation(Schema):
    outfit_id: int
    title: str
    harmony_score: int
    harmony_scheme: str
    slots_covered: list[str]
    missing_slots: list[str]
    coverage_score: int
    occasion_fit: int | None
    season_fit: int | None
    total_score: int


class CompareOut(Schema):
    outfit_a: OutfitEvaluation
    outfit_b: OutfitEvaluation
    shared_item_ids: list[int]
    winner_outfit_id: int | None
    recommendation: str


class SuggestionOut(Schema):
    items: list[WardrobeItemOut]
    slots: dict[str, int]
    score: int
    harmony_scheme: str
    reasons: list[str]


class DescribeOut(Schema):
    outfit_id: int
    description: str
    saved: bool


class CollectionCreate(Schema):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(None, max_length=1000)


class CollectionUpdate(Schema):
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=1000)


class CollectionOutfitsRequest(Schema):
    outfit_ids: list[int] = Field(min_length=1, max_length=100)


class OutfitCollectionOut(Schema):
    id: int
    name: str
    description: str | None
    outfits_count: int
    created_at: datetime


class OutfitCollectionDetail(OutfitCollectionOut):
    outfits: list[OutfitSummary]


class RatingIn(Schema):
    rating: int = Field(ge=1, le=5)
    feedback: str | None = Field(None, max_length=1000)


class RatingSummary(Schema):
    outfit_id: int
    average: float | None
    count: int
    distribution: dict[str, int]
    my_rating: int | None = None
