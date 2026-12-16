"""Direct, group and collaboration conversations, members (with message requests and read
receipts), messages with full-text search, and message attachments."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin

CONVERSATION_KINDS = ("direct", "group", "collaboration")
MEMBER_ROLES = ("owner", "admin", "member")
MEMBER_STATES = ("active", "left", "removed")
REQUEST_STATUSES = ("accepted", "pending", "declined")
MESSAGE_KINDS = ("text", "image", "outfit", "product", "post", "system")
MODERATION_STATUSES = ("ok", "flagged", "blocked")
MAX_MESSAGE_LENGTH = 4000


class Conversation(IdMixin, TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(f"kind IN {CONVERSATION_KINDS}", name="kind_valid"),
        CheckConstraint("(kind = 'direct') = (direct_key IS NOT NULL)", name="direct_key_for_direct"),
        Index("uq_conversations_collaboration", "collaboration_id", unique=True,
              postgresql_where=text("collaboration_id IS NOT NULL")),
    )

    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str | None] = mapped_column(String(100))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # "{min_user_id}:{max_user_id}" for direct conversations, so each pair has exactly one.
    direct_key: Mapped[str | None] = mapped_column(String(41), unique=True)
    collaboration_id: Mapped[int | None] = mapped_column(ForeignKey("collaborations.id", ondelete="SET NULL"))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConversationMember(Base):
    __tablename__ = "conversation_members"
    __table_args__ = (
        CheckConstraint(f"role IN {MEMBER_ROLES}", name="role_valid"),
        CheckConstraint(f"state IN {MEMBER_STATES}", name="state_valid"),
        CheckConstraint(f"request_status IN {REQUEST_STATUSES}", name="request_status_valid"),
        Index("ix_conversation_members_user_inbox", "user_id", "state", "request_status"),
    )

    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(10), default="member", nullable=False)
    state: Mapped[str] = mapped_column(String(10), default="active", nullable=False)
    request_status: Mapped[str] = mapped_column(String(10), default="accepted", nullable=False)
    last_read_message_id: Mapped[int | None] = mapped_column(BigInteger)
    muted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(IdMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(f"kind IN {MESSAGE_KINDS}", name="kind_valid"),
        CheckConstraint(f"moderation_status IN {MODERATION_STATUSES}", name="moderation_status_valid"),
        CheckConstraint(f"char_length(body) <= {MAX_MESSAGE_LENGTH}", name="body_length"),
        Index("ix_messages_conversation_id", "conversation_id", "id"),
        Index("ix_messages_sender_created", "sender_id", "created_at"),
        Index("ix_messages_search", "search_vector", postgresql_using="gin"),
    )

    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(10), default="text", nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    ref_id: Mapped[int | None] = mapped_column(BigInteger)  # -> outfits/products/posts.id depending on kind
    moderation_status: Mapped[str] = mapped_column(String(10), default="ok", nullable=False)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', coalesce(body, ''))", persisted=True), deferred=True
    )


class MessageAttachment(IdMixin, Base):
    __tablename__ = "message_attachments"

    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    key: Mapped[str | None] = mapped_column(String(512))
    media_type: Mapped[str] = mapped_column(String(50), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
