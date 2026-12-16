"""Shared schema primitives: base model config, pagination envelopes, cursor helpers."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.core.exceptions import BadRequest

T = TypeVar("T")


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True, str_strip_whitespace=True)


class Page(Schema, Generic[T]):
    """Offset pagination envelope (admin/back-office lists)."""

    items: list[T]
    total: int
    limit: int
    offset: int


class CursorPage(Schema, Generic[T]):
    """Cursor pagination envelope (high-volume feeds)."""

    items: list[T]
    next_cursor: str | None = None


class PaginationParams(Schema):
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0, le=100_000)


class Message(Schema):
    message: str


def encode_cursor(**values: Any) -> str:
    def _default(o: Any) -> Any:
        if isinstance(o, datetime):
            return {"__dt__": o.isoformat()}
        raise TypeError(type(o))

    raw = json.dumps(values, default=_default, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (ValueError, json.JSONDecodeError) as exc:
        raise BadRequest("Invalid cursor") from exc
    for k, v in list(data.items()):
        if isinstance(v, dict) and "__dt__" in v:
            data[k] = datetime.fromisoformat(v["__dt__"])
    return data
