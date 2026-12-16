"""Request/response models for posts, media, engagement, collections, hashtags, feeds and explore."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.common import Schema

PostType = Literal["image", "video", "outfit"]
Visibility = Literal["public", "followers", "private"]
CreateStatus = Literal["draft", "scheduled", "published"]
ShareChannel = Literal["internal", "whatsapp", "instagram", "copy_link", "message"]
FeedbackEvent = Literal["impression", "open", "like", "save", "share", "hide", "not_interested", "report"]
StatKind = Literal["impression", "profile_visit", "product_click"]


def _clean_list(values: list[str], *, max_len: int) -> list[str]:
    out: list[str] = []
    for v in values:
        v = " ".join(v.split()).strip().lower()
        if v and len(v) <= max_len and v not in out:
            out.append(v)
    return out


# ---------------------------------------------------------------- shared output fragments
class UserBrief(Schema):
    id: int
    username: str
    display_name: str | None = None
    avatar_url: str | None = None
    is_verified: bool = False


class MediaUploadOut(Schema):
    id: int
    url: str
    media_type: str
    content_type: str
    width: int | None = None
    height: int | None = None
    size: int
    attached_post_id: int | None = None
    created_at: datetime


class PostMediaOut(Schema):
    url: str
    media_type: str
    width: int | None = None
    height: int | None = None
    position: int
    alt_text: str | None = None
    thumbnail_url: str | None = None


class UserTagOut(Schema):
    user: UserBrief
    x_pct: float | None = None
    y_pct: float | None = None


class ProductTagOut(Schema):
    product_id: int
    x_pct: float | None = None
    y_pct: float | None = None
    label: str | None = None


class BrandTagOut(Schema):
    brand_id: int
    name: str
    slug: str


class ViewerState(Schema):
    liked: bool = False
    saved: bool = False
    reaction: str | None = None
    reposted: bool = False
    is_author: bool = False


class PostOut(Schema):
    id: int
    author: UserBrief
    post_type: str
    caption: str | None = None
    description: str | None = None
    visibility: str
    status: str
    scheduled_at: datetime | None = None
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    location_name: str | None = None
    categories: list[str] = []
    colors: list[str] = []
    occasion: str | None = None
    season: str | None = None
    outfit_details: dict[str, Any] | None = None
    outfit_id: int | None = None
    community_id: int | None = None
    media: list[PostMediaOut] = []
    hashtags: list[str] = []
    mentions: list[str] = []
    user_tags: list[UserTagOut] = []
    product_tags: list[ProductTagOut] = []
    brand_tags: list[BrandTagOut] = []
    is_sponsored: bool = False
    sponsor_brand_id: int | None = None
    disclosure_label: str | None = None
    like_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    save_count: int = 0
    repost_count: int = 0
    view_count: int = 0
    hidden_reason: str | None = None  # only exposed to the author
    repost_of_id: int | None = None
    repost_of: PostOut | None = None
    repost_unavailable: bool = False
    viewer: ViewerState = ViewerState()
    # Feed-only fields
    reasons: list[str] = []
    sponsored: bool = False
    sponsored_label: str | None = None
    ad_creative_id: int | None = None


PostOut.model_rebuild()


# ---------------------------------------------------------------- post input
class MediaRef(Schema):
    upload_id: int
    alt_text: str | None = Field(None, max_length=500)


class UserTagIn(Schema):
    user_id: int
    x_pct: float | None = Field(None, ge=0, le=100)
    y_pct: float | None = Field(None, ge=0, le=100)


class ProductTagIn(Schema):
    product_id: int = Field(gt=0)
    x_pct: float | None = Field(None, ge=0, le=100)
    y_pct: float | None = Field(None, ge=0, le=100)
    label: str | None = Field(None, max_length=120)


class OutfitPiece(Schema):
    label: str = Field(min_length=1, max_length=80)
    brand: str | None = Field(None, max_length=80)
    product_id: int | None = Field(None, gt=0)
    price_paise: int | None = Field(None, ge=0)
    color: str | None = Field(None, max_length=30)


class OutfitDetails(Schema):
    pieces: list[OutfitPiece] = Field(default_factory=list, max_length=30)
    notes: str | None = Field(None, max_length=500)


class _PostFields(Schema):
    caption: str | None = Field(None, max_length=2200)
    description: str | None = Field(None, max_length=5000)
    hashtags: list[str] = Field(default_factory=list, max_length=60)
    categories: list[str] = Field(default_factory=list, max_length=10)
    colors: list[str] = Field(default_factory=list, max_length=10)
    occasion: str | None = Field(None, max_length=50)
    season: str | None = Field(None, max_length=20)
    location_name: str | None = Field(None, max_length=120)
    outfit_details: OutfitDetails | None = None
    visibility: Visibility = "public"
    user_tags: list[UserTagIn] = Field(default_factory=list, max_length=50)
    product_tags: list[ProductTagIn] = Field(default_factory=list, max_length=50)
    brand_tags: list[int] = Field(default_factory=list, max_length=10)
    disclosure_label: str | None = Field(None, max_length=120)

    @field_validator("categories")
    @classmethod
    def _cats(cls, v: list[str]) -> list[str]:
        return _clean_list(v, max_len=50)

    @field_validator("colors")
    @classmethod
    def _colors(cls, v: list[str]) -> list[str]:
        return _clean_list(v, max_len=30)

    @field_validator("occasion", "season")
    @classmethod
    def _lower(cls, v: str | None) -> str | None:
        return v.strip().lower() or None if v else None


class PostCreate(_PostFields):
    media: list[MediaRef] = Field(default_factory=list, max_length=20)
    post_type: PostType | None = None
    status: CreateStatus = "published"
    scheduled_at: datetime | None = None
    outfit_id: int | None = Field(None, gt=0)
    community_id: int | None = Field(None, gt=0)
    is_sponsored: bool = False
    sponsor_brand_id: int | None = None

    @model_validator(mode="after")
    def _check(self) -> PostCreate:
        if self.status == "scheduled" and self.scheduled_at is None:
            raise ValueError("scheduled_at is required for scheduled posts")
        if self.scheduled_at is not None and self.scheduled_at.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone")
        if self.is_sponsored and self.sponsor_brand_id is None:
            raise ValueError("sponsor_brand_id is required for sponsored posts")
        return self


class PostUpdate(Schema):
    caption: str | None = Field(None, max_length=2200)
    description: str | None = Field(None, max_length=5000)
    hashtags: list[str] | None = Field(None, max_length=60)
    categories: list[str] | None = Field(None, max_length=10)
    colors: list[str] | None = Field(None, max_length=10)
    occasion: str | None = Field(None, max_length=50)
    season: str | None = Field(None, max_length=20)
    location_name: str | None = Field(None, max_length=120)
    outfit_details: OutfitDetails | None = None
    visibility: Visibility | None = None
    user_tags: list[UserTagIn] | None = Field(None, max_length=50)
    product_tags: list[ProductTagIn] | None = Field(None, max_length=50)
    brand_tags: list[int] | None = Field(None, max_length=10)
    media: list[MediaRef] | None = Field(None, max_length=20)
    scheduled_at: datetime | None = None
    is_sponsored: bool | None = None
    sponsor_brand_id: int | None = None
    disclosure_label: str | None = Field(None, max_length=120)

    @field_validator("categories", "colors")
    @classmethod
    def _clean(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_list(v, max_len=50)

    @field_validator("occasion", "season")
    @classmethod
    def _lower(cls, v: str | None) -> str | None:
        return v.strip().lower() or None if v else None


class RepostCreate(Schema):
    caption: str | None = Field(None, max_length=2200)
    visibility: Visibility = "public"


class StatEvent(Schema):
    post_id: int
    kind: StatKind = "impression"
    source: str | None = Field(None, max_length=30)


class StatBatch(Schema):
    events: list[StatEvent] = Field(min_length=1, max_length=100)


class PostStatEvents(Schema):
    kind: StatKind = "impression"
    count: int = Field(1, ge=1, le=50)
    source: str | None = Field(None, max_length=30)


class StatsAccepted(Schema):
    accepted: int


class PostDailyStatOut(Schema):
    day: date
    impressions: int
    unique_viewers: int
    profile_visits: int
    product_clicks: int
    saves: int
    shares: int


# ---------------------------------------------------------------- engagement
class LikeState(Schema):
    liked: bool
    like_count: int


class ReactionIn(Schema):
    emoji: str = Field(min_length=1, max_length=16)


class ReactionState(Schema):
    reaction: str | None


class BookmarkState(Schema):
    saved: bool
    save_count: int


class ShareIn(Schema):
    channel: ShareChannel = "internal"


class ShareOut(Schema):
    share_count: int
    url: str


class LikerOut(Schema):
    user: UserBrief
    liked_at: datetime


class CommentCreate(Schema):
    body: str = Field(min_length=1, max_length=1000)
    parent_id: int | None = None


class CommentUpdate(Schema):
    body: str = Field(min_length=1, max_length=1000)


class CommentOut(Schema):
    id: int
    post_id: int
    parent_id: int | None = None
    depth: int
    author: UserBrief | None = None
    body: str | None = None
    is_deleted: bool = False
    like_count: int = 0
    reply_count: int = 0
    liked: bool = False
    my_reaction: str | None = None
    created_at: datetime
    updated_at: datetime
    replies: list[CommentOut] = []


CommentOut.model_rebuild()


class CommentLikeIn(Schema):
    emoji: str | None = Field(None, max_length=16)


class CommentLikeState(Schema):
    liked: bool
    like_count: int


# ---------------------------------------------------------------- collections
class CollectionCreate(Schema):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(None, max_length=500)
    is_private: bool = False


class CollectionUpdate(Schema):
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=500)
    is_private: bool | None = None
    cover_url: str | None = Field(None, max_length=1024)


class CollectionOut(Schema):
    id: int
    owner_id: int
    name: str
    description: str | None = None
    is_private: bool
    cover_url: str | None = None
    items_count: int
    created_at: datetime
    updated_at: datetime


class CollectionDetail(CollectionOut):
    items: list[PostOut] = []
    next_cursor: str | None = None


# ---------------------------------------------------------------- hashtags / explore / feed
class HashtagOut(Schema):
    id: int
    name: str
    post_count: int
    last_used_at: datetime | None = None


class TrendingHashtagOut(Schema):
    name: str
    post_count: int
    recent_count: int
    previous_count: int
    score: float


class CategoryOut(Schema):
    name: str
    post_count: int
    featured: bool = False


class CreatorSuggestion(Schema):
    user: UserBrief
    followers_count: int
    category: str | None = None
    niches: list[str] = []
    reasons: list[str] = []
    score: float


class ExploreOut(Schema):
    trending_posts: list[PostOut]
    trending_hashtags: list[TrendingHashtagOut]
    recommended_creators: list[CreatorSuggestion]
    featured_categories: list[CategoryOut]


class FeedbackIn(Schema):
    post_id: int
    event: FeedbackEvent
    source: str | None = Field(None, max_length=30)


class FeedbackOut(Schema):
    recorded: bool
