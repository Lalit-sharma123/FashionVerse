from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.db.models.messaging import MAX_MESSAGE_LENGTH
from app.schemas.common import Schema


class DirectConversationCreate(Schema):
    user_id: int


class GroupCreate(Schema):
    title: str = Field(min_length=1, max_length=100)
    member_ids: list[int] = Field(min_length=1, max_length=500)


class GroupRename(Schema):
    title: str = Field(min_length=1, max_length=100)


class MembersAdd(Schema):
    user_ids: list[int] = Field(min_length=1, max_length=500)


class MuteRequest(Schema):
    muted: bool = True


class ReadRequest(Schema):
    message_id: int


class MessageCreate(Schema):
    kind: Literal["text", "outfit", "product", "post"] = "text"
    body: str | None = Field(None, max_length=MAX_MESSAGE_LENGTH)
    ref_id: int | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _shape(self) -> MessageCreate:
        if self.kind == "text":
            if not self.body:
                raise ValueError("A text message needs a body")
            if self.ref_id is not None:
                raise ValueError("Text messages cannot reference content")
        elif self.ref_id is None:
            raise ValueError(f"A {self.kind} message needs ref_id")
        return self


class MessageEdit(Schema):
    body: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class AttachmentOut(Schema):
    id: int
    url: str
    media_type: str
    width: int | None
    height: int | None


class MessageOut(Schema):
    id: int
    conversation_id: int
    sender_id: int | None
    kind: str
    body: str | None
    ref_id: int | None
    moderation_status: str
    is_deleted: bool = False
    edited_at: datetime | None
    created_at: datetime
    attachments: list[AttachmentOut] = Field(default_factory=list)


class MemberOut(Schema):
    user_id: int
    username: str
    display_name: str | None
    avatar_url: str | None
    role: str
    request_status: str


class ConversationOut(Schema):
    id: int
    kind: str
    title: str | None
    created_by_id: int | None
    collaboration_id: int | None
    members: list[MemberOut]
    last_message: MessageOut | None
    last_message_at: datetime | None
    unread_count: int
    muted: bool
    my_role: str
    my_request_status: str
    created_at: datetime


class PresenceOut(Schema):
    user_id: int
    online: bool
