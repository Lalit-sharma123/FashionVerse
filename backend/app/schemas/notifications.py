"""Notification center: listing, read state, delivery preferences and push devices."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.db.models.notifications import NOTIFICATION_TYPES
from app.schemas.common import Schema


class ActorOut(Schema):
    id: int
    username: str
    display_name: str | None = None
    avatar_url: str | None = None


class NotificationOut(Schema):
    id: int
    type: str
    title: str
    body: str | None
    data: dict[str, Any]
    actor: ActorOut | None = None
    read: bool
    read_at: datetime | None
    created_at: datetime


class UnreadCount(Schema):
    unread: int


class ReadAllResult(Schema):
    updated: int


class NotificationPreferenceItem(Schema):
    type: str
    in_app: bool
    email: bool
    push: bool

    @field_validator("type")
    @classmethod
    def _type(cls, v: str) -> str:
        if v not in NOTIFICATION_TYPES:
            raise ValueError(f"Unknown notification type '{v}'")
        return v


class NotificationPreferencesIn(Schema):
    preferences: list[NotificationPreferenceItem] = Field(min_length=1, max_length=len(NOTIFICATION_TYPES))


class PushDeviceIn(Schema):
    token: str = Field(min_length=8, max_length=512)
    platform: Literal["ios", "android", "web"]


class PushDeviceOut(Schema):
    id: int
    platform: str
    created_at: datetime
