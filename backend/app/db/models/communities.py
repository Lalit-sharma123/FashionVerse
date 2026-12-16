"""Fashion communities: membership, join requests, rules, threads, comments, polls, ratings and events."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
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
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

COMMUNITY_VISIBILITIES = ("public", "private")
MEMBER_ROLES = ("owner", "moderator", "member")
MEMBER_STATUSES = ("active", "banned")
JOIN_REQUEST_STATUSES = ("pending", "approved", "rejected")
THREAD_TYPES = ("discussion", "rate_my_outfit", "advice", "this_or_that", "poll", "color_vote")
RSVP_STATUSES = ("going", "interested", "not_going")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


class Community(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "communities"
    __table_args__ = (
        Index("uq_communities_slug", "slug", unique=True),
        CheckConstraint(f"visibility IN {_in(COMMUNITY_VISIBILITIES)}", name="visibility_valid"),
        Index("ix_communities_live_members", "members_count", postgresql_where=text("deleted_at IS NULL")),
        Index("ix_communities_category", "category"),
    )

    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(50))
    cover_url: Mapped[str | None] = mapped_column(String(1024))
    visibility: Mapped[str] = mapped_column(String(10), default="public", nullable=False)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=False)
    members_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    posts_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rules_text: Mapped[str | None] = mapped_column(Text)


class CommunityMember(Base):
    __tablename__ = "community_members"
    __table_args__ = (
        CheckConstraint(f"role IN {_in(MEMBER_ROLES)}", name="role_valid"),
        CheckConstraint(f"status IN {_in(MEMBER_STATUSES)}", name="status_valid"),
        Index("ix_community_members_community_role", "community_id", "status", "role"),
    )

    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(10), default="member", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="active", nullable=False)
    banned_reason: Mapped[str | None] = mapped_column(Text)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CommunityJoinRequest(IdMixin, TimestampMixin, Base):
    __tablename__ = "community_join_requests"
    __table_args__ = (
        UniqueConstraint("community_id", "user_id"),
        CheckConstraint(f"status IN {_in(JOIN_REQUEST_STATUSES)}", name="status_valid"),
        Index("ix_community_join_requests_pending", "community_id", "created_at",
              postgresql_where=text("status = 'pending'")),
    )

    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    message: Mapped[str | None] = mapped_column(String(500))
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommunityRule(IdMixin, TimestampMixin, Base):
    __tablename__ = "community_rules"
    __table_args__ = (Index("ix_community_rules_community_position", "community_id", "position"),)

    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)


class CommunityThread(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "community_threads"
    __table_args__ = (
        CheckConstraint(f"thread_type IN {_in(THREAD_TYPES)}", name="thread_type_valid"),
        Index("ix_community_threads_listing", "community_id", "pinned", "created_at",
              postgresql_where=text("deleted_at IS NULL AND hidden_reason IS NULL")),
        Index("ix_community_threads_author", "author_id", "created_at"),
    )

    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    thread_type: Mapped[str] = mapped_column(String(20), default="discussion", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    image_urls: Mapped[list[str]] = mapped_column(ARRAY(String(1024)), default=list, nullable=False)
    option_a_image_url: Mapped[str | None] = mapped_column(String(1024))
    option_b_image_url: Mapped[str | None] = mapped_column(String(1024))
    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), index=True)
    comment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    vote_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rating_sum: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rating_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hidden_reason: Mapped[str | None] = mapped_column(Text)


class CommunityComment(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "community_comments"
    __table_args__ = (Index("ix_community_comments_thread_created", "thread_id", "created_at"),)

    thread_id: Mapped[int] = mapped_column(ForeignKey("community_threads.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("community_comments.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    hidden_reason: Mapped[str | None] = mapped_column(Text)


class CommunityPoll(Base):
    __tablename__ = "community_polls"

    thread_id: Mapped[int] = mapped_column(ForeignKey("community_threads.id", ondelete="CASCADE"), primary_key=True)
    closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    multi_choice: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    voters_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CommunityPollOption(IdMixin, Base):
    __tablename__ = "community_poll_options"
    __table_args__ = (Index("ix_community_poll_options_thread", "thread_id", "position"),)

    thread_id: Mapped[int] = mapped_column(ForeignKey("community_polls.thread_id", ondelete="CASCADE"),
                                           nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    color_hex: Mapped[str | None] = mapped_column(String(7))
    position: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    votes_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CommunityPollVote(Base):
    __tablename__ = "community_poll_votes"
    __table_args__ = (Index("ix_community_poll_votes_thread_user", "thread_id", "user_id"),)

    thread_id: Mapped[int] = mapped_column(ForeignKey("community_polls.thread_id", ondelete="CASCADE"),
                                           nullable=False)
    option_id: Mapped[int] = mapped_column(ForeignKey("community_poll_options.id", ondelete="CASCADE"),
                                           primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CommunityThreadRating(Base):
    __tablename__ = "community_thread_ratings"
    __table_args__ = (CheckConstraint("rating BETWEEN 1 AND 10", name="rating_range"),)

    thread_id: Mapped[int] = mapped_column(ForeignKey("community_threads.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CommunityEvent(IdMixin, TimestampMixin, Base):
    __tablename__ = "community_events"
    __table_args__ = (
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="times_ordered"),
        Index("ix_community_events_community_start", "community_id", "starts_at"),
    )

    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    location: Mapped[str | None] = mapped_column(String(200))
    online_url: Mapped[str | None] = mapped_column(String(1024))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommunityEventRsvp(Base):
    __tablename__ = "community_event_rsvps"
    __table_args__ = (CheckConstraint(f"status IN {_in(RSVP_STATUSES)}", name="status_valid"),)

    event_id: Mapped[int] = mapped_column(ForeignKey("community_events.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
