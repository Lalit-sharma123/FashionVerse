"""Schemas for challenges, battles, badges and leaderboards."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from app.db.models.challenges import CHALLENGE_CADENCES, CHALLENGE_STATUSES
from app.schemas.common import Schema

Cadence = Literal[CHALLENGE_CADENCES]  # type: ignore[valid-type]
ChallengeStatus = Literal[CHALLENGE_STATUSES]  # type: ignore[valid-type]


class UserSummary(Schema):
    id: int
    username: str
    display_name: str | None = None
    avatar_url: str | None = None
    is_verified: bool = False


# ------------------------------------------------------------------ entries (shared by challenges and battles)
class EntrySource(Schema):
    """What is being entered: one of the user's own posts or outfits, or an image they uploaded."""

    post_id: int | None = Field(None, gt=0)
    outfit_id: int | None = Field(None, gt=0)
    image_url: str | None = Field(None, max_length=1024)

    @model_validator(mode="after")
    def _one_source(self) -> EntrySource:
        if self.post_id is None and self.outfit_id is None and self.image_url is None:
            raise ValueError("Provide post_id, outfit_id or image_url")
        if self.post_id is not None and self.outfit_id is not None:
            raise ValueError("Provide either post_id or outfit_id, not both")
        return self


# ------------------------------------------------------------------ challenges
class ChallengeCreate(Schema):
    title: str = Field(min_length=3, max_length=160)
    description: str | None = Field(None, max_length=5000)
    theme: str | None = Field(None, max_length=120)
    cadence: Cadence = "special"
    community_id: int | None = None
    sponsor_brand_id: int | None = None
    prize_description: str | None = Field(None, max_length=2000)
    cover_url: str | None = Field(None, max_length=1024)
    starts_at: datetime
    ends_at: datetime
    voting_ends_at: datetime

    @model_validator(mode="after")
    def _times(self) -> ChallengeCreate:
        for name in ("starts_at", "ends_at", "voting_ends_at"):
            if getattr(self, name).tzinfo is None:
                raise ValueError(f"{name} must include a timezone")
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        if self.voting_ends_at <= self.ends_at:
            raise ValueError("voting_ends_at must be after ends_at")
        return self


class SponsorOut(Schema):
    id: int
    name: str
    slug: str
    logo_url: str | None = None


class ChallengeOut(Schema):
    id: int
    title: str
    description: str | None
    theme: str | None
    cadence: str
    community_id: int | None
    is_sponsored: bool
    sponsor: SponsorOut | None
    sponsor_label: str | None
    prize_description: str | None
    cover_url: str | None
    starts_at: datetime
    ends_at: datetime
    voting_ends_at: datetime
    status: str
    entries_count: int
    created_by: int | None
    created_at: datetime
    my_entry_id: int | None = None
    my_votes_used: int | None = None
    max_votes_per_user: int | None = None


class EntryCreate(EntrySource):
    caption: str | None = Field(None, max_length=1000)


class EntryOut(Schema):
    id: int
    challenge_id: int
    user: UserSummary
    post_id: int | None
    outfit_id: int | None
    image_url: str | None
    caption: str | None
    votes_count: int
    rank: int | None
    created_at: datetime
    voted_by_me: bool | None = None


class ChallengeVoteOut(Schema):
    entry_id: int
    counted: bool
    votes_count: int
    votes_remaining: int


class ChallengeLeaderboardRow(Schema):
    rank: int
    entry_id: int
    user: UserSummary
    image_url: str | None
    votes_count: int


class MyChallengeEntry(Schema):
    entry: EntryOut
    challenge: ChallengeOut


# ------------------------------------------------------------------ battles
class BattleCreate(Schema):
    opponent_id: int
    entry: EntrySource
    theme: str = Field(min_length=2, max_length=120)
    duration_hours: int = Field(24, ge=1)
    community_id: int | None = None


class BattleAccept(Schema):
    entry: EntrySource


class BattleVoteIn(Schema):
    side: Literal["a", "b"]


class BattleEntryOut(Schema):
    user: UserSummary
    post_id: int | None
    outfit_id: int | None
    image_url: str | None


class MyBattleVote(Schema):
    side: str
    counted: bool


class BattleOut(Schema):
    id: int
    theme: str
    status: str
    challenger: UserSummary
    opponent: UserSummary
    entry_a: BattleEntryOut
    entry_b: BattleEntryOut | None
    duration_hours: int
    starts_at: datetime | None
    ends_at: datetime | None
    votes_a: int
    votes_b: int
    total_votes: int
    winner_id: int | None
    is_draw: bool
    community_id: int | None
    created_at: datetime
    my_vote: MyBattleVote | None = None


# ------------------------------------------------------------------ badges & leaderboards
class BadgeOut(Schema):
    id: int
    code: str
    name: str
    description: str | None
    icon: str | None
    category: str
    criteria: dict[str, Any]


class UserBadgeOut(Schema):
    badge: BadgeOut
    awarded_at: datetime


class LeaderboardRow(Schema):
    rank: int
    user: UserSummary
    points: int


class LeaderboardOut(Schema):
    period: str
    scope: str
    community_id: int | None = None
    items: list[LeaderboardRow]
    me: LeaderboardRow | None = None


class GamificationOut(Schema):
    points: int
    level: int
    next_level_points: int
    points_to_next_level: int
    streak_days: int
    weekly_points: int
    rank: int
    badges: list[UserBadgeOut]
