"""AI platform: request log (usage/credits), stylist chat, generated outfits, image embeddings,
virtual try-on jobs and cached personal style profiles.

Cross-module entities (wardrobe items, products, posts) are referenced by plain BIGINT ids: those
tables belong to other modules and are optional for this one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin

AI_OPERATIONS = ("chat", "outfit_generate", "outfit_analyze", "color_match", "visual_search", "try_on",
                 "classify", "remove_background", "style_profile")
AI_PROVIDERS = ("ai_service", "ollama", "llm", "rules", "heuristic")  # llm = OpenAI-compatible server
EMBEDDING_ENTITY_TYPES = ("post_media", "product", "wardrobe_item", "upload")
TRY_ON_STATUSES = ("queued", "processing", "succeeded", "failed", "expired", "deleted")
GARMENT_SOURCES = ("product", "wardrobe_item", "upload")


class AIRequest(IdMixin, Base):
    """One row per AI operation: provider used, latency, and how it was paid for."""

    __tablename__ = "ai_requests"
    __table_args__ = (
        CheckConstraint(f"operation IN {AI_OPERATIONS}", name="operation_valid"),
        CheckConstraint(f"provider IN {AI_PROVIDERS}", name="provider_valid"),
        CheckConstraint("charged_via IN ('quota','credits','free')", name="charged_via_valid"),
        CheckConstraint("status IN ('ok','error','rejected')", name="status_valid"),
        Index("ix_ai_requests_user_created", "user_id", "created_at"),
    )

    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    operation: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120))
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    input_hash: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    credits_charged: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    charged_via: Mapped[str] = mapped_column(String(10), default="free", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="ok", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AIChatSession(IdMixin, TimestampMixin, Base):
    __tablename__ = "ai_chat_sessions"
    __table_args__ = (Index("ix_ai_chat_sessions_user_updated", "user_id", "updated_at"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)


class AIChatMessage(IdMixin, Base):
    __tablename__ = "ai_chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant')", name="role_valid"),
        Index("ix_ai_chat_messages_session_created", "session_id", "created_at"),
    )

    session_id: Mapped[int] = mapped_column(ForeignKey("ai_chat_sessions.id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AIGeneratedOutfit(IdMixin, Base):
    __tablename__ = "ai_generated_outfits"
    __table_args__ = (Index("ix_ai_generated_outfits_user_created", "user_id", "created_at"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    saved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ImageEmbedding(IdMixin, Base):
    """Image vector for similarity search. Vectors are only ever compared with the same model + dims."""

    __tablename__ = "image_embeddings"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", "model"),
        CheckConstraint(f"entity_type IN {EMBEDDING_ENTITY_TYPES}", name="entity_type_valid"),
        CheckConstraint("dims > 0", name="dims_positive"),
        Index("ix_image_embeddings_model_type_created", "model", "entity_type", "created_at"),
        Index("ix_image_embeddings_owner", "owner_id", "entity_type", postgresql_where=text("owner_id IS NOT NULL")),
    )

    entity_type: Mapped[str] = mapped_column(String(20), nullable=False)
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner_id: Mapped[int | None] = mapped_column(BigInteger)
    image_url: Mapped[str | None] = mapped_column(String(1024))
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    dims: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[list[float]] = mapped_column(ARRAY(Float), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40))
    colors: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list, nullable=False)
    price_paise: Mapped[int | None] = mapped_column(BigInteger)
    brand_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TryOnJob(IdMixin, TimestampMixin, Base):
    __tablename__ = "try_on_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN {TRY_ON_STATUSES}", name="status_valid"),
        CheckConstraint(f"garment_source IN {GARMENT_SOURCES}", name="garment_source_valid"),
        CheckConstraint("charged_via IN ('quota','credits','free')", name="charged_via_valid"),
        Index("ix_try_on_jobs_user_created", "user_id", "created_at"),
        Index("ix_try_on_jobs_expires", "expires_at", postgresql_where=text("status IN ('succeeded','failed')")),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # Private: never exposed as a URL. Cleared once the job has finished and the file is deleted.
    person_image_key: Mapped[str | None] = mapped_column(String(512))
    garment_source: Mapped[str] = mapped_column(String(20), nullable=False)
    garment_ref_id: Mapped[int | None] = mapped_column(BigInteger)
    garment_image_url: Mapped[str | None] = mapped_column(String(1024))
    garment_image_key: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    result_url: Mapped[str | None] = mapped_column(String(1024))
    result_key: Mapped[str | None] = mapped_column(String(512))
    error: Mapped[str | None] = mapped_column(Text)
    consent_given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # How the job was paid for, so a failure can be refunded exactly.
    charged_via: Mapped[str] = mapped_column(String(10), default="quota", nullable=False)
    credits_charged: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    usage_period: Mapped[str | None] = mapped_column(String(7))
    refunded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class AIStyleProfile(Base):
    __tablename__ = "ai_style_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
