"""Community schemas: communities, membership, rules, threads, comments, polls, ratings and events."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.db.models.communities import RSVP_STATUSES, THREAD_TYPES
from app.schemas.challenges import UserSummary
from app.schemas.common import Schema

ThreadType = Literal[THREAD_TYPES]  # type: ignore[valid-type]
RsvpStatus = Literal[RSVP_STATUSES]  # type: ignore[valid-type]
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,58}[a-z0-9])$")
_HEX = r"^#[0-9a-fA-F]{6}$"


def _require_tz(v: datetime | None) -> datetime | None:
    if v is not None and v.tzinfo is None:
        raise ValueError("datetimes must include a timezone")
    return v


class CommunityCreate(Schema):
    name: str = Field(min_length=3, max_length=80)
    slug: str | None = Field(None, min_length=3, max_length=60)
    description: str | None = Field(None, max_length=5000)
    category: str | None = Field(None, max_length=50)
    cover_url: str | None = Field(None, max_length=1024)
    visibility: Literal["public", "private"] = "public"
    rules_text: str | None = Field(None, max_length=5000)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.lower()
        if not SLUG_RE.match(v):
            raise ValueError("slug may contain lowercase letters, digits and hyphens")
        return v


class CommunityUpdate(Schema):
    name: str | None = Field(None, min_length=3, max_length=80)
    description: str | None = Field(None, max_length=5000)
    category: str | None = Field(None, max_length=50)
    cover_url: str | None = Field(None, max_length=1024)
    visibility: Literal["public", "private"] | None = None
    rules_text: str | None = Field(None, max_length=5000)


class MembershipOut(Schema):
    status: Literal["none", "member", "banned", "requested"]
    role: str | None = None


class CommunityOut(Schema):
    id: int
    slug: str
    name: str
    description: str | None
    category: str | None
    cover_url: str | None
    visibility: str
    owner_id: int
    members_count: int
    posts_count: int
    created_at: datetime
    membership: MembershipOut | None = None


class RuleIn(Schema):
    title: str = Field(min_length=1, max_length=120)
    body: str | None = Field(None, max_length=2000)
    position: int | None = Field(None, ge=0, le=1000)


class RuleUpdate(Schema):
    title: str | None = Field(None, min_length=1, max_length=120)
    body: str | None = Field(None, max_length=2000)
    position: int | None = Field(None, ge=0, le=1000)


class RuleOut(Schema):
    id: int
    position: int
    title: str
    body: str | None


class CommunityDetail(CommunityOut):
    rules_text: str | None
    rules: list[RuleOut]
    owner: UserSummary | None = None


class JoinRequestIn(Schema):
    message: str | None = Field(None, max_length=500)


class JoinResult(Schema):
    status: Literal["joined", "requested"]
    membership: MembershipOut


class JoinRequestOut(Schema):
    id: int
    user: UserSummary
    status: str
    message: str | None
    created_at: datetime


class MemberOut(Schema):
    user: UserSummary
    role: str
    status: str
    joined_at: datetime


class RoleChange(Schema):
    role: Literal["moderator", "member"]


class BanRequest(Schema):
    reason: str | None = Field(None, max_length=500)


class PollOptionIn(Schema):
    label: str = Field(min_length=1, max_length=120)
    color_hex: str | None = Field(None, pattern=_HEX)


class ThreadCreate(Schema):
    thread_type: ThreadType = "discussion"
    title: str = Field(min_length=3, max_length=200)
    body: str | None = Field(None, max_length=10_000)
    image_urls: list[str] = Field(default_factory=list, max_length=10)
    option_a_image_url: str | None = Field(None, max_length=1024)
    option_b_image_url: str | None = Field(None, max_length=1024)
    post_id: int | None = Field(None, gt=0)
    options: list[PollOptionIn] | None = Field(None, max_length=10)
    closes_at: datetime | None = None
    multi_choice: bool = False

    @field_validator("closes_at")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v)

    @model_validator(mode="after")
    def _by_type(self) -> ThreadCreate:
        t = self.thread_type
        if t == "this_or_that" and not (self.option_a_image_url and self.option_b_image_url):
            raise ValueError("this_or_that threads need option_a_image_url and option_b_image_url")
        if t in ("poll", "color_vote"):
            if not self.options or len(self.options) < 2:
                raise ValueError("Polls need at least two options")
            labels = [o.label.lower() for o in self.options]
            if len(set(labels)) != len(labels):
                raise ValueError("Poll options must be distinct")
            if t == "color_vote" and any(o.color_hex is None for o in self.options):
                raise ValueError("color_vote options need color_hex")
        elif self.options:
            raise ValueError("Only poll and color_vote threads take options")
        if t == "rate_my_outfit" and not (self.image_urls or self.post_id):
            raise ValueError("rate_my_outfit threads need at least one image or a post")
        return self


class ThreadUpdate(Schema):
    title: str | None = Field(None, min_length=3, max_length=200)
    body: str | None = Field(None, max_length=10_000)


class PollOptionOut(Schema):
    id: int
    label: str
    color_hex: str | None
    votes_count: int
    percent: float


class PollOut(Schema):
    closes_at: datetime | None
    multi_choice: bool
    is_closed: bool
    voters_count: int
    options: list[PollOptionOut]
    my_option_ids: list[int] = []


class ThreadOut(Schema):
    id: int
    community_id: int
    author: UserSummary
    thread_type: str
    title: str
    body: str | None
    image_urls: list[str]
    option_a_image_url: str | None
    option_b_image_url: str | None
    post_id: int | None
    comment_count: int
    vote_count: int
    rating_average: float | None
    rating_count: int
    my_rating: int | None = None
    pinned: bool
    locked: bool
    created_at: datetime
    poll: PollOut | None = None


class FlagRequest(Schema):
    value: bool = True


class RemoveRequest(Schema):
    reason: str = Field(min_length=3, max_length=500)


class CommentCreate(Schema):
    body: str = Field(min_length=1, max_length=5000)
    parent_id: int | None = None


class CommentOut(Schema):
    id: int
    thread_id: int
    author: UserSummary
    parent_id: int | None
    body: str
    created_at: datetime


class VoteIn(Schema):
    option_ids: list[int] = Field(min_length=1, max_length=10)


class RatingIn(Schema):
    rating: int = Field(ge=1, le=10)


class RatingOut(Schema):
    thread_id: int
    average: float | None
    count: int
    my_rating: int | None


class EventCreate(Schema):
    title: str = Field(min_length=3, max_length=160)
    description: str | None = Field(None, max_length=5000)
    starts_at: datetime
    ends_at: datetime | None = None
    location: str | None = Field(None, max_length=200)
    online_url: str | None = Field(None, max_length=1024)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v)

    @model_validator(mode="after")
    def _times(self) -> EventCreate:
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        if self.online_url and not self.online_url.startswith(("https://", "http://")):
            raise ValueError("online_url must be an http(s) URL")
        return self


class EventUpdate(Schema):
    title: str | None = Field(None, min_length=3, max_length=160)
    description: str | None = Field(None, max_length=5000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    location: str | None = Field(None, max_length=200)
    online_url: str | None = Field(None, max_length=1024)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v)


class RsvpIn(Schema):
    status: RsvpStatus


class EventOut(Schema):
    id: int
    community_id: int
    title: str
    description: str | None
    starts_at: datetime
    ends_at: datetime | None
    location: str | None
    online_url: str | None
    created_by: int | None
    cancelled: bool
    rsvp_counts: dict[str, int]
    my_rsvp: str | None = None


class MediaOut(Schema):
    url: str
    width: int | None
    height: int | None
