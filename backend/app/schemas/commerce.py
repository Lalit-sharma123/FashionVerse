"""Catalog, discovery, wishlist, review, click and merchant schemas."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, computed_field, field_validator, model_validator

from app.schemas.common import Schema

Gender = Literal["women", "men", "unisex", "kids"]
Availability = Literal["in_stock", "out_of_stock", "preorder", "discontinued"]
ClickSource = Literal["post", "product_page", "search", "outfit", "campaign"]
FitFeedback = Literal["small", "true", "large"]
AffiliateNetwork = Literal["direct", "cuelinks", "admitad", "impact", "other"]
ProductSort = Literal["relevance", "price_asc", "price_desc", "newest", "popular", "rating"]

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_TOKEN_RE = re.compile(r"^[\w&' ./+-]+$", re.UNICODE)

# Bounds on attribute lists (validation limits, not business settings).
MAX_COLORS, MAX_SIZES, MAX_MATERIALS, MAX_TAGS, MAX_IMAGES, MAX_VIDEOS = 20, 30, 10, 20, 12, 4


def https_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or len(value) > 2048:
        raise ValueError("Must be an https:// URL")
    return value


def _clean_list(values: list[str], *, max_items: int, max_len: int, lower: bool = False,
                upper: bool = False) -> list[str]:
    if len(values) > max_items:
        raise ValueError(f"At most {max_items} values allowed")
    out: list[str] = []
    for raw in values:
        v = " ".join(raw.split())
        if not v:
            raise ValueError("Empty values are not allowed")
        if len(v) > max_len or not _TOKEN_RE.match(v):
            raise ValueError(f"Invalid value {raw!r}")
        v = v.lower() if lower else v.upper() if upper else v
        if v not in out:
            out.append(v)
    return out


def _norm_size(value: str | None) -> str | None:
    return value.strip().upper() or None if value else None


def _norm_label(value: str | None) -> str | None:
    if value is None:
        return None
    v = " ".join(value.split()).lower()
    if not v:
        return None
    if not _TOKEN_RE.match(v):
        raise ValueError("Invalid characters")
    return v


class _ProductFields(Schema):
    @field_validator("colors", mode="after", check_fields=False)
    @classmethod
    def _colors(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_list(v, max_items=MAX_COLORS, max_len=30, lower=True)

    @field_validator("sizes", mode="after", check_fields=False)
    @classmethod
    def _sizes(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_list(v, max_items=MAX_SIZES, max_len=20, upper=True)

    @field_validator("materials", mode="after", check_fields=False)
    @classmethod
    def _materials(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_list(v, max_items=MAX_MATERIALS, max_len=50, lower=True)

    @field_validator("tags", mode="after", check_fields=False)
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_list(v, max_items=MAX_TAGS, max_len=50, lower=True)

    @field_validator("image_urls", mode="after", check_fields=False)
    @classmethod
    def _images(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        if len(v) > MAX_IMAGES:
            raise ValueError(f"At most {MAX_IMAGES} images allowed")
        return [https_url(u) for u in v]  # type: ignore[misc]

    @field_validator("video_urls", mode="after", check_fields=False)
    @classmethod
    def _videos(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        if len(v) > MAX_VIDEOS:
            raise ValueError(f"At most {MAX_VIDEOS} videos allowed")
        return [https_url(u) for u in v]  # type: ignore[misc]

    @field_validator("product_url", mode="after", check_fields=False)
    @classmethod
    def _product_url(cls, v: str | None) -> str | None:
        return https_url(v)

    @field_validator("category", "subcategory", mode="after", check_fields=False)
    @classmethod
    def _labels(cls, v: str | None) -> str | None:
        return _norm_label(v)


class ProductCreate(_ProductFields):
    name: str = Field(min_length=2, max_length=200)
    description: str | None = Field(None, max_length=10_000)
    category: str = Field(min_length=2, max_length=50)
    subcategory: str | None = Field(None, max_length=50)
    gender: Gender | None = None
    price_paise: int = Field(ge=0, le=10_000_000_000)
    compare_at_price_paise: int | None = Field(None, ge=0, le=10_000_000_000)
    currency: Literal["INR"] = "INR"
    colors: list[str] = Field(default_factory=list)
    sizes: list[str] = Field(default_factory=list)
    materials: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    image_urls: list[str] = Field(default_factory=list)
    video_urls: list[str] = Field(default_factory=list)
    product_url: str = Field(max_length=2048)
    availability: Availability = "in_stock"
    is_active: bool = True

    @model_validator(mode="after")
    def _prices(self) -> ProductCreate:
        if self.compare_at_price_paise is not None and self.compare_at_price_paise < self.price_paise:
            raise ValueError("compare_at_price_paise must be greater than or equal to price_paise")
        return self


class AdminProductCreate(ProductCreate):
    """Merchant-feed product created by an admin."""

    merchant_id: int
    brand_id: int | None = None


class ProductUpdate(_ProductFields):
    name: str | None = Field(None, min_length=2, max_length=200)
    description: str | None = Field(None, max_length=10_000)
    category: str | None = Field(None, min_length=2, max_length=50)
    subcategory: str | None = Field(None, max_length=50)
    gender: Gender | None = None
    price_paise: int | None = Field(None, ge=0, le=10_000_000_000)
    compare_at_price_paise: int | None = Field(None, ge=0, le=10_000_000_000)
    colors: list[str] | None = None
    sizes: list[str] | None = None
    materials: list[str] | None = None
    tags: list[str] | None = None
    image_urls: list[str] | None = None
    video_urls: list[str] | None = None
    product_url: str | None = Field(None, max_length=2048)
    availability: Availability | None = None
    is_active: bool | None = None


class BulkAvailabilityRequest(Schema):
    product_ids: list[int] = Field(min_length=1, max_length=500)
    availability: Availability


class BulkUpdateResult(Schema):
    updated: int


class VariantCreate(Schema):
    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._/-]+$")
    color: str | None = Field(None, max_length=30)
    size: str | None = Field(None, max_length=20)
    price_paise: int | None = Field(None, ge=0, le=10_000_000_000)
    stock_quantity: int | None = Field(None, ge=0, le=10_000_000)
    availability: Availability = "in_stock"

    _color = field_validator("color")(_norm_label)
    _size = field_validator("size")(_norm_size)


class VariantUpdate(Schema):
    sku: str | None = Field(None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._/-]+$")
    color: str | None = Field(None, max_length=30)
    size: str | None = Field(None, max_length=20)
    price_paise: int | None = Field(None, ge=0, le=10_000_000_000)
    stock_quantity: int | None = Field(None, ge=0, le=10_000_000)
    availability: Availability | None = None

    _color = field_validator("color")(_norm_label)
    _size = field_validator("size")(_norm_size)


class VariantOut(Schema):
    id: int
    product_id: int
    sku: str
    color: str | None
    size: str | None
    price_paise: int | None
    stock_quantity: int | None
    availability: str


class BrandSummary(Schema):
    id: int
    name: str
    slug: str
    logo_url: str | None = None
    is_verified: bool = False


class MerchantSummary(Schema):
    id: int
    name: str
    slug: str
    logo_url: str | None = None


class ProductCard(Schema):
    id: int
    name: str
    slug: str
    brand_id: int | None
    merchant_id: int | None
    category: str
    subcategory: str | None
    gender: str | None
    price_paise: int
    compare_at_price_paise: int | None
    currency: str
    colors: list[str]
    sizes: list[str]
    image_urls: list[str]
    availability: str
    rating_avg: float | None
    rating_count: int
    wishlist_count: int
    click_count: int
    created_at: datetime
    brand: BrandSummary | None = None
    merchant: MerchantSummary | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def discount_bps(self) -> int:
        if not self.compare_at_price_paise or self.compare_at_price_paise <= self.price_paise:
            return 0
        return (self.compare_at_price_paise - self.price_paise) * 10_000 // self.compare_at_price_paise


class ProductOut(ProductCard):
    description: str | None
    materials: list[str]
    tags: list[str]
    video_urls: list[str]
    product_url: str
    is_active: bool
    updated_at: datetime


class RatingSummary(Schema):
    average: float | None
    count: int
    distribution: dict[str, int]
    fit: dict[str, int]


class ProductDetail(ProductOut):
    variants: list[VariantOut] = Field(default_factory=list)
    rating_summary: RatingSummary
    wishlisted: bool = False


class SimilarProduct(Schema):
    product: ProductCard
    score: float
    reasons: list[str]


class ScoredProduct(Schema):
    product: ProductCard
    score: float
    reasons: list[str] = Field(default_factory=list)


class CompareOut(Schema):
    products: list[ProductDetail]
    attributes: dict[str, list[object]]
    common_colors: list[str]
    common_sizes: list[str]
    lowest_price_id: int | None
    highest_rated_id: int | None


class AutocompleteProduct(Schema):
    id: int
    name: str
    slug: str
    image_url: str | None
    price_paise: int


class AutocompleteOut(Schema):
    products: list[AutocompleteProduct]
    categories: list[str]
    brands: list[BrandSummary]


# ---------------------------------------------------------------- collections
class CollectionCreate(Schema):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(None, max_length=5000)
    cover_url: str | None = Field(None, max_length=1024)
    product_ids: list[int] = Field(default_factory=list, max_length=200)

    _cover = field_validator("cover_url")(https_url)


class CollectionUpdate(Schema):
    name: str | None = Field(None, min_length=2, max_length=120)
    description: str | None = Field(None, max_length=5000)
    cover_url: str | None = Field(None, max_length=1024)

    _cover = field_validator("cover_url")(https_url)


class CollectionItemsRequest(Schema):
    product_ids: list[int] = Field(min_length=1, max_length=200)


class CollectionOut(Schema):
    id: int
    brand_id: int
    name: str
    slug: str
    description: str | None
    cover_url: str | None
    is_published: bool
    published_at: datetime | None
    created_at: datetime
    product_count: int = 0


class CollectionDetail(CollectionOut):
    products: list[ProductCard] = Field(default_factory=list)


# ---------------------------------------------------------------- wishlist
class WishlistItem(Schema):
    product: ProductCard
    added_at: datetime


class WishlistStatus(Schema):
    product_id: int
    wishlisted: bool
    wishlist_count: int


# ---------------------------------------------------------------- reviews
class ReviewCreate(Schema):
    rating: int = Field(ge=1, le=5)
    title: str | None = Field(None, max_length=150)
    body: str | None = Field(None, max_length=5000)
    fit_feedback: FitFeedback | None = None


class ReviewUpdate(Schema):
    rating: int | None = Field(None, ge=1, le=5)
    title: str | None = Field(None, max_length=150)
    body: str | None = Field(None, max_length=5000)
    fit_feedback: FitFeedback | None = None


class ReviewAuthor(Schema):
    id: int
    username: str
    display_name: str | None = None
    avatar_url: str | None = None


class ReviewOut(Schema):
    id: int
    product_id: int
    author: ReviewAuthor
    rating: int
    title: str | None
    body: str | None
    fit_feedback: str | None
    is_verified_purchase: bool
    helpful_count: int
    viewer_found_helpful: bool = False
    created_at: datetime
    updated_at: datetime


class HelpfulOut(Schema):
    review_id: int
    helpful_count: int
    voted: bool


# ---------------------------------------------------------------- clicks
class ClickRequest(Schema):
    source: ClickSource = "product_page"
    source_id: int | None = None
    ref: str | None = Field(None, max_length=16, description="Affiliate link code")


class ClickOut(Schema):
    click_id: int
    redirect_url: str
    counted: bool


# ---------------------------------------------------------------- merchants
class MerchantCreate(Schema):
    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(None, min_length=2, max_length=80)
    website: str | None = Field(None, max_length=512)
    logo_url: str | None = Field(None, max_length=1024)
    affiliate_network: AffiliateNetwork = "direct"
    default_commission_bps: int = Field(0, ge=0, le=10_000)
    cookie_days: int = Field(30, ge=0, le=365)
    is_active: bool = True
    brand_id: int | None = None
    postback_secret: str | None = Field(None, min_length=24, max_length=256,
                                        description="Generated when omitted; returned once")

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if v is not None and not SLUG_RE.match(v):
            raise ValueError("Slug may contain lowercase letters, digits and hyphens")
        return v

    _urls = field_validator("website", "logo_url")(https_url)


class MerchantUpdate(Schema):
    name: str | None = Field(None, min_length=2, max_length=120)
    website: str | None = Field(None, max_length=512)
    logo_url: str | None = Field(None, max_length=1024)
    affiliate_network: AffiliateNetwork | None = None
    default_commission_bps: int | None = Field(None, ge=0, le=10_000)
    cookie_days: int | None = Field(None, ge=0, le=365)
    is_active: bool | None = None
    brand_id: int | None = None

    _urls = field_validator("website", "logo_url")(https_url)


class MerchantOut(Schema):
    id: int
    name: str
    slug: str
    website: str | None
    logo_url: str | None
    affiliate_network: str
    default_commission_bps: int
    cookie_days: int
    is_active: bool
    brand_id: int | None
    has_postback_secret: bool
    created_at: datetime


class MerchantWithSecret(MerchantOut):
    postback_secret: str | None = Field(None, description="Shown only once, on create/rotate")
