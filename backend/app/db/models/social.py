"""Social graph content: uploads, posts (+media/tags), hashtags, mentions, engagement, collections,
per-post analytics, recommendation feedback and interest profiles, and automated content flags."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

POST_TYPES = ("image", "video", "outfit", "repost")
POST_VISIBILITIES = ("public", "followers", "private")
POST_STATUSES = ("draft", "scheduled", "published", "removed")
MEDIA_TYPES = ("image", "video")
SHARE_CHANNELS = ("internal", "whatsapp", "instagram", "copy_link", "message")
RECOMMENDATION_EVENTS = ("impression", "open", "like", "save", "share", "hide", "not_interested", "report")
ALLOWED_REACTIONS = ("❤️", "🔥", "😍", "👏", "😂", "😮", "💯", "✨")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


class MediaUpload(IdMixin, Base):
    __tablename__ = "media_uploads"
    __table_args__ = (
        CheckConstraint(f"media_type IN {_in(MEDIA_TYPES)}", name="media_type_valid"),
        Index("ix_media_uploads_owner_unattached", "owner_id", "created_at",
              postgresql_where=text("attached_post_id IS NULL")),
    )

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(512), nullable=False)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    media_type: Mapped[str] = mapped_column(String(10), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    attached_post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Post(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "posts"
    __table_args__ = (
        CheckConstraint(f"post_type IN {_in(POST_TYPES)}", name="post_type_valid"),
        CheckConstraint(f"visibility IN {_in(POST_VISIBILITIES)}", name="visibility_valid"),
        CheckConstraint(f"status IN {_in(POST_STATUSES)}", name="status_valid"),
        CheckConstraint("status <> 'scheduled' OR scheduled_at IS NOT NULL", name="scheduled_has_time"),
        CheckConstraint(
            "NOT is_sponsored OR (disclosure_label IS NOT NULL AND length(btrim(disclosure_label)) > 0)",
            name="sponsored_disclosed",
        ),
        CheckConstraint("post_type <> 'repost' OR repost_of_id IS NOT NULL", name="repost_has_original"),
        Index("ix_posts_author_published", "author_id", "published_at"),
        Index("ix_posts_status_published", "status", "published_at"),
        Index("ix_posts_scheduled_due", "scheduled_at", postgresql_where=text("status = 'scheduled'")),
        Index("ix_posts_type_published", "post_type", "published_at",
              postgresql_where=text("status = 'published' AND deleted_at IS NULL")),
        Index("ix_posts_categories", "categories", postgresql_using="gin"),
        Index("ix_posts_colors", "colors", postgresql_using="gin"),
        Index("ix_posts_search_vector", "search_vector", postgresql_using="gin"),
        Index("uq_posts_one_repost_per_user", "author_id", "repost_of_id", unique=True,
              postgresql_where=text("repost_of_id IS NOT NULL AND deleted_at IS NULL")),
    )

    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    post_type: Mapped[str] = mapped_column(String(10), default="image", nullable=False)
    caption: Mapped[str | None] = mapped_column(String(2200))
    description: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(String(10), default="public", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="published", nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    location_name: Mapped[str | None] = mapped_column(String(120))
    categories: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    colors: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list, nullable=False)
    occasion: Mapped[str | None] = mapped_column(String(50), index=True)
    season: Mapped[str | None] = mapped_column(String(20), index=True)
    outfit_details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    outfit_id: Mapped[int | None] = mapped_column(ForeignKey("outfits.id", ondelete="SET NULL"), index=True)
    community_id: Mapped[int | None] = mapped_column(ForeignKey("communities.id", ondelete="SET NULL"), index=True)
    repost_of_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), index=True)
    is_sponsored: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sponsor_brand_id: Mapped[int | None] = mapped_column(
        ForeignKey("brand_profiles.id", ondelete="SET NULL"), index=True
    )
    disclosure_label: Mapped[str | None] = mapped_column(String(120))
    like_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    share_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    save_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    repost_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    view_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    quality_score: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    hidden_reason: Mapped[str | None] = mapped_column(String(255))
    search_vector: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', coalesce(caption,'') || ' ' || coalesce(description,''))", persisted=True),
    )


class PostMedia(IdMixin, Base):
    __tablename__ = "post_media"
    __table_args__ = (
        UniqueConstraint("post_id", "position"),
        CheckConstraint(f"media_type IN {_in(MEDIA_TYPES)}", name="media_type_valid"),
    )

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), nullable=False)
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("media_uploads.id", ondelete="SET NULL"), index=True)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    media_type: Mapped[str] = mapped_column(String(10), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    alt_text: Mapped[str | None] = mapped_column(String(500))
    thumbnail_url: Mapped[str | None] = mapped_column(String(1024))


class PostProductTag(IdMixin, Base):
    __tablename__ = "post_product_tags"
    __table_args__ = (
        CheckConstraint("x_pct IS NULL OR (x_pct >= 0 AND x_pct <= 100)", name="x_range"),
        CheckConstraint("y_pct IS NULL OR (y_pct >= 0 AND y_pct <= 100)", name="y_range"),
    )

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    x_pct: Mapped[float | None] = mapped_column(Float)
    y_pct: Mapped[float | None] = mapped_column(Float)
    label: Mapped[str | None] = mapped_column(String(120))


class PostUserTag(Base):
    __tablename__ = "post_user_tags"
    __table_args__ = (
        CheckConstraint("x_pct IS NULL OR (x_pct >= 0 AND x_pct <= 100)", name="x_range"),
        CheckConstraint("y_pct IS NULL OR (y_pct >= 0 AND y_pct <= 100)", name="y_range"),
    )

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    x_pct: Mapped[float | None] = mapped_column(Float)
    y_pct: Mapped[float | None] = mapped_column(Float)


class PostBrandTag(Base):
    __tablename__ = "post_brand_tags"

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    brand_id: Mapped[int] = mapped_column(
        ForeignKey("brand_profiles.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Hashtag(IdMixin, Base):
    __tablename__ = "hashtags"
    __table_args__ = (
        UniqueConstraint("name"),
        CheckConstraint("name = lower(name)", name="name_lowercase"),
        Index("ix_hashtags_name_prefix", "name", postgresql_ops={"name": "varchar_pattern_ops"}),
        Index("ix_hashtags_post_count", "post_count"),
    )

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    post_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PostHashtag(Base):
    __tablename__ = "post_hashtags"

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    hashtag_id: Mapped[int] = mapped_column(ForeignKey("hashtags.id", ondelete="CASCADE"), primary_key=True,
                                            index=True)


class Mention(IdMixin, Base):
    __tablename__ = "mentions"
    __table_args__ = (
        CheckConstraint("(post_id IS NULL) <> (comment_id IS NULL)", name="one_target"),
        Index("uq_mentions_post_user", "post_id", "mentioned_user_id", unique=True,
              postgresql_where=text("post_id IS NOT NULL")),
        Index("uq_mentions_comment_user", "comment_id", "mentioned_user_id", unique=True,
              postgresql_where=text("comment_id IS NOT NULL")),
    )

    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"))
    comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"))
    mentioned_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Like(Base):
    __tablename__ = "likes"
    __table_args__ = (Index("ix_likes_post_created", "post_id", "created_at"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PostReaction(Base):
    __tablename__ = "post_reactions"
    __table_args__ = (
        CheckConstraint(f"emoji IN {_in(ALLOWED_REACTIONS)}", name="emoji_valid"),
        Index("ix_post_reactions_post", "post_id"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    emoji: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Comment(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "comments"
    __table_args__ = (
        CheckConstraint("depth BETWEEN 1 AND 3", name="depth_valid"),
        CheckConstraint("char_length(body) <= 1000", name="body_length"),
        Index("ix_comments_post_toplevel", "post_id", "created_at", "id", postgresql_where=text("parent_id IS NULL")),
        Index("ix_comments_parent_created", "parent_id", "created_at", "id"),
    )

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"))
    depth: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    like_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reply_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    hidden_reason: Mapped[str | None] = mapped_column(String(255))


class CommentReaction(Base):
    """A like on a comment is a reaction (default ❤️); like_count counts reactions."""

    __tablename__ = "comment_reactions"
    __table_args__ = (
        CheckConstraint(f"emoji IN {_in(ALLOWED_REACTIONS)}", name="emoji_valid"),
        Index("ix_comment_reactions_comment", "comment_id"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    comment_id: Mapped[int] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True)
    emoji: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Bookmark(Base):
    __tablename__ = "bookmarks"
    __table_args__ = (
        Index("ix_bookmarks_user_created", "user_id", "created_at"),
        Index("ix_bookmarks_post", "post_id"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Collection(IdMixin, TimestampMixin, Base):
    __tablename__ = "collections"
    __table_args__ = (
        Index("uq_collections_owner_name", "owner_id", func.lower(text("name")), unique=True),
        Index("ix_collections_owner_created", "owner_id", "created_at"),
    )

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cover_url: Mapped[str | None] = mapped_column(String(1024))
    items_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CollectionItem(Base):
    __tablename__ = "collection_items"
    __table_args__ = (
        Index("ix_collection_items_added", "collection_id", "added_at"),
        Index("ix_collection_items_post", "post_id"),
    )

    collection_id: Mapped[int] = mapped_column(ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Share(IdMixin, Base):
    __tablename__ = "shares"
    __table_args__ = (
        CheckConstraint(f"channel IN {_in(SHARE_CHANNELS)}", name="channel_valid"),
        Index("ix_shares_post_created", "post_id", "created_at"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PostDailyStat(Base):
    """Platform-measured per-day metrics. `impressions` counts every render; `unique_viewers` counts
    distinct viewers per post per day (reach). They are deliberately kept separate."""

    __tablename__ = "post_daily_stats"
    __table_args__ = (Index("ix_post_daily_stats_day", "day"),)

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    impressions: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    unique_viewers: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    profile_visits: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    product_clicks: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    saves: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    shares: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)


class RecommendationEvent(IdMixin, Base):
    __tablename__ = "recommendation_events"
    __table_args__ = (
        CheckConstraint(f"event IN {_in(RECOMMENDATION_EVENTS)}", name="event_valid"),
        Index("ix_recommendation_events_user_event_post", "user_id", "event", "post_id"),
        Index("ix_recommendation_events_created", "created_at"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str | None] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserInterestScore(Base):
    """Decayed interest profile. Keys: 'cat:<category>', 'tag:<hashtag>', 'author:<user id>'."""

    __tablename__ = "user_interest_scores"
    __table_args__ = (Index("ix_user_interest_scores_user_score", "user_id", "score"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ContentFlag(IdMixin, Base):
    """Automated moderation flag (text heuristics). Open flags (reviewed_at IS NULL) keep content out of
    discovery surfaces until a moderator reviews it."""

    __tablename__ = "content_flags"
    __table_args__ = (
        Index("ix_content_flags_open_target", "target_type", "target_id", postgresql_where=text("reviewed_at IS NULL")),
        Index("ix_content_flags_target", "target_type", "target_id"),
    )

    target_type: Mapped[str] = mapped_column(String(30), nullable=False)
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reasons: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
