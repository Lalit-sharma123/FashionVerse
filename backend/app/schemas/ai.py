"""Request/response models for the AI platform."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.ai.stylist_rules import OCCASIONS
from app.schemas.common import Schema

Occasion = Literal["wedding", "office", "college", "casual", "party", "festive", "date", "travel", "gym"]
if set(OCCASIONS) != set(Occasion.__args__):  # keep the schema and the rules engine in sync
    raise RuntimeError("Occasion literal out of sync with stylist_rules.OCCASIONS")


# ---------------------------------------------------------------- chat
class ChatRequest(Schema):
    session_id: int | None = None
    message: str = Field(min_length=1, max_length=2000)


class ChatMessageOut(Schema):
    id: int
    role: str
    content: str
    meta: dict[str, Any] = {}
    created_at: datetime


class ChatResponse(Schema):
    session_id: int
    message: ChatMessageOut
    provider: str
    fallback_used: bool


class ChatSessionOut(Schema):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class ChatSessionDetail(ChatSessionOut):
    messages: list[ChatMessageOut]


# ---------------------------------------------------------------- outfits
class WeatherIn(Schema):
    temp_c: float | None = Field(None, ge=-60, le=60)
    condition: str | None = Field(None, max_length=40)


class OutfitPreferencesIn(Schema):
    presentation: Literal["any", "menswear", "womenswear"] = "any"
    avoid_colors: list[str] = Field(default_factory=list, max_length=10)
    avoid_categories: list[str] = Field(default_factory=list, max_length=10)


class OutfitGenerateRequest(Schema):
    occasion: Occasion
    style: str | None = Field(None, max_length=40)
    budget_paise: int | None = Field(None, ge=0, le=100_000_000)
    colors: list[str] = Field(default_factory=list, max_length=6)
    weather: WeatherIn | None = None
    city: str | None = Field(None, max_length=80)
    on_date: date | None = Field(None, alias="date")
    use_wardrobe: bool = True
    preferences: OutfitPreferencesIn | None = None

    @field_validator("colors")
    @classmethod
    def _short(cls, v: list[str]) -> list[str]:
        return [c.strip()[:30] for c in v if c and c.strip()]


class OutfitItemOut(Schema):
    slot: str
    source: Literal["wardrobe", "product", "generic"]
    ref_id: int | None = None
    name: str
    color: str | None = None
    image_url: str | None = None
    category: str | None = None


class LookOut(Schema):
    title: str
    items: list[OutfitItemOut]
    palette: list[str]
    footwear: str
    accessories: list[str]
    styling_tips: list[str]
    harmony_score: int
    harmony_scheme: str | None = None
    structure: str | None = None


class AlternativeOut(Schema):
    slot: str
    options: list[OutfitItemOut]


class SimilarProductOut(Schema):
    id: int
    name: str
    price_paise: int
    image_url: str | None = None
    product_url: str | None = None
    category: str | None = None
    slot: str | None = None
    brand_id: int | None = None


class OutfitGenerateResponse(Schema):
    generated_id: int
    occasion: str
    weather_used: dict[str, Any]
    looks: list[LookOut]
    alternatives: list[AlternativeOut]
    similar_products: list[SimilarProductOut]
    budget_allocation: dict[str, int] = {}
    provider: str
    fallback_used: bool
    cached: bool = False


class GeneratedOutfitOut(Schema):
    id: int
    request: dict[str, Any]
    result: dict[str, Any]
    saved: bool
    created_at: datetime


# ---------------------------------------------------------------- analysis / colours
class DetectedGarment(Schema):
    label: str
    category: str | None = None
    confidence: float
    box: list[float] | None = None
    colors: list[str] = []


class ColorOut(Schema):
    name: str
    hex: str
    share: float


class LabelScore(Schema):
    label: str | None
    confidence: float


class OutfitAnalysisResponse(Schema):
    garments: list[DetectedGarment]
    colors: list[ColorOut]
    pattern: LabelScore
    accessories: list[DetectedGarment]
    style: LabelScore
    harmony: dict[str, Any]
    suggestions: list[str]
    disclaimer: str
    provider: str
    fallback_used: bool
    saved_image_url: str | None = None
    cached: bool = False


class ColorMatchRequest(Schema):
    colors: list[str] = Field(min_length=1, max_length=8)


class ColorMatchResponse(Schema):
    colors: list[str]
    harmony: dict[str, Any]
    suggestions: dict[str, list[str]]
    palette_hex: dict[str, str]
    unknown_colors: list[str]


# ---------------------------------------------------------------- wardrobe AI
class WardrobeAnalysisResponse(Schema):
    item_id: int
    ai_status: str
    suggested_category: str | None = None
    confidence: float | None = None
    attributes: dict[str, Any] = {}
    applied: list[str] = []
    cutout_url: str | None = None
    duplicate_of_id: int | None = None
    provider: str
    fallback_used: bool


class CutoutResponse(Schema):
    item_id: int
    cutout_url: str


# ---------------------------------------------------------------- visual search
class VisualResult(Schema):
    entity_type: Literal["post", "product"]
    id: int
    score: float
    image_url: str | None = None
    # products
    name: str | None = None
    price_paise: int | None = None
    product_url: str | None = None
    brand_id: int | None = None
    category: str | None = None
    # posts
    author_id: int | None = None
    author_username: str | None = None


class VisualSearchResponse(Schema):
    results: list[VisualResult]
    model: str
    provider: str
    fallback_used: bool
    cached: bool = False


# ---------------------------------------------------------------- style profile
class StyleProfileOut(Schema):
    summary: dict[str, Any]
    computed_at: datetime
    cached: bool


# ---------------------------------------------------------------- try-on
class TryOnOut(Schema):
    id: int
    status: str
    garment_source: str
    garment_ref_id: int | None = None
    garment_image_url: str | None = None
    result_url: str | None = None
    error: str | None = None
    is_shared: bool
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    disclaimer: str


# ---------------------------------------------------------------- usage
class FeatureUsage(Schema):
    key: str
    used: int
    limit: int | None


class AIRequestOut(Schema):
    id: int
    operation: str
    provider: str
    model: str | None
    fallback_used: bool
    latency_ms: int
    credits_charged: int
    charged_via: str
    status: str
    created_at: datetime


class UsageResponse(Schema):
    period: str
    features: list[FeatureUsage]
    operations: dict[str, dict[str, int]]
    credit_balance: int
    credit_costs: dict[str, int]
    recent: list[AIRequestOut]
