"""Fashion challenges, 1-v-1 style battles, badges and user badges."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin

CHALLENGE_CADENCES = ("daily", "weekly", "monthly", "special")
CHALLENGE_STATUSES = ("upcoming", "open", "voting", "closed")
BATTLE_STATUSES = ("pending", "active", "closed", "declined", "cancelled")
BADGE_CATEGORIES = ("user", "creator")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


class FashionChallenge(IdMixin, TimestampMixin, Base):
    __tablename__ = "fashion_challenges"
    __table_args__ = (
        CheckConstraint(f"cadence IN {_in(CHALLENGE_CADENCES)}", name="cadence_valid"),
        CheckConstraint(f"status IN {_in(CHALLENGE_STATUSES)}", name="status_valid"),
        CheckConstraint("ends_at > starts_at AND voting_ends_at >= ends_at", name="times_ordered"),
        Index("ix_fashion_challenges_status_starts", "status", "starts_at"),
    )

    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    theme: Mapped[str | None] = mapped_column(String(120))
    cadence: Mapped[str] = mapped_column(String(10), default="special", nullable=False)
    community_id: Mapped[int | None] = mapped_column(ForeignKey("communities.id", ondelete="CASCADE"), index=True)
    # Sponsored challenges are always shown with a "Sponsored by <brand>" label.
    sponsor_brand_id: Mapped[int | None] = mapped_column(ForeignKey("brand_profiles.id", ondelete="SET NULL"),
                                                         index=True)
    prize_description: Mapped[str | None] = mapped_column(Text)
    cover_url: Mapped[str | None] = mapped_column(String(1024))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    voting_ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="upcoming", nullable=False)
    entries_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChallengeEntry(IdMixin, TimestampMixin, Base):
    __tablename__ = "challenge_entries"
    __table_args__ = (
        UniqueConstraint("challenge_id", "user_id"),
        Index("ix_challenge_entries_challenge_votes", "challenge_id", "votes_count"),
    )

    challenge_id: Mapped[int] = mapped_column(ForeignKey("fashion_challenges.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), index=True)
    outfit_id: Mapped[int | None] = mapped_column(ForeignKey("outfits.id", ondelete="SET NULL"))
    image_url: Mapped[str | None] = mapped_column(String(1024))
    caption: Mapped[str | None] = mapped_column(Text)
    votes_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rank: Mapped[int | None] = mapped_column(Integer)


class ChallengeVote(Base):
    __tablename__ = "challenge_votes"
    __table_args__ = (Index("ix_challenge_votes_challenge_user", "challenge_id", "user_id"),)

    entry_id: Mapped[int] = mapped_column(ForeignKey("challenge_entries.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    challenge_id: Mapped[int] = mapped_column(ForeignKey("fashion_challenges.id", ondelete="CASCADE"),
                                              nullable=False)
    # Votes from ineligible accounts (unverified, too new) are stored for audit but never tallied.
    counted: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FashionBattle(IdMixin, TimestampMixin, Base):
    __tablename__ = "fashion_battles"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(BATTLE_STATUSES)}", name="status_valid"),
        CheckConstraint("challenger_id <> opponent_id", name="distinct_players"),
        CheckConstraint("duration_hours > 0", name="duration_positive"),
        Index("ix_fashion_battles_status_ends", "status", "ends_at"),
        Index("ix_fashion_battles_challenger", "challenger_id", "created_at"),
        Index("ix_fashion_battles_opponent", "opponent_id", "created_at"),
    )

    challenger_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    opponent_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    entry_a_post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"))
    entry_a_outfit_id: Mapped[int | None] = mapped_column(ForeignKey("outfits.id", ondelete="SET NULL"))
    entry_a_image_url: Mapped[str | None] = mapped_column(String(1024))
    entry_b_post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"))
    entry_b_outfit_id: Mapped[int | None] = mapped_column(ForeignKey("outfits.id", ondelete="SET NULL"))
    entry_b_image_url: Mapped[str | None] = mapped_column(String(1024))
    theme: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    duration_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    votes_a: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    votes_b: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    winner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    community_id: Mapped[int | None] = mapped_column(ForeignKey("communities.id", ondelete="SET NULL"), index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BattleVote(Base):
    __tablename__ = "battle_votes"
    __table_args__ = (CheckConstraint("side IN ('a','b')", name="side_valid"),)

    battle_id: Mapped[int] = mapped_column(ForeignKey("fashion_battles.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    side: Mapped[str] = mapped_column(String(1), nullable=False)
    counted: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Badge(IdMixin, TimestampMixin, Base):
    __tablename__ = "badges"
    __table_args__ = (
        UniqueConstraint("code"),
        CheckConstraint(f"category IN {_in(BADGE_CATEGORIES)}", name="category_valid"),
    )

    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(10), default="user", nullable=False)
    # e.g. {"type": "wardrobe_items", "min": 10}; evaluated by app.services.badges.
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)


class UserBadge(Base):
    __tablename__ = "user_badges"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    badge_id: Mapped[int] = mapped_column(ForeignKey("badges.id", ondelete="CASCADE"), primary_key=True, index=True)
    awarded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
