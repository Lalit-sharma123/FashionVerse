"""Business identities shared across modules: creator profiles, brands (+team), agencies (+clients).

Module-specific detail (portfolios, rates, catalog, campaigns...) lives in the owning module; these
core tables are what other modules reference and authorise against.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin


class CreatorProfile(TimestampMixin, Base):
    __tablename__ = "creator_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    category: Mapped[str | None] = mapped_column(String(50), index=True)
    niches: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    headline: Mapped[str | None] = mapped_column(String(160))
    city: Mapped[str | None] = mapped_column(String(80))
    country: Mapped[str | None] = mapped_column(String(2))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_preference: Mapped[str] = mapped_column(String(20), default="platform", nullable=False)
    available_for_collaborations: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    min_budget_paise: Mapped[int | None] = mapped_column(BigInteger)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Denormalised metrics refreshed by the analytics task (platform-measured).
    engagement_rate_bps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_campaign_rating: Mapped[float | None] = mapped_column(Numeric(3, 2))
    completed_collaborations: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    quality_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 0..100


class BrandProfile(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "brand_profiles"
    __table_args__ = (Index("uq_brand_profiles_slug", "slug", unique=True),)

    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(String(1024))
    cover_url: Mapped[str | None] = mapped_column(String(1024))
    website: Mapped[str | None] = mapped_column(String(512))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    categories: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    city: Mapped[str | None] = mapped_column(String(80))
    country: Mapped[str | None] = mapped_column(String(2))
    legal_name: Mapped[str | None] = mapped_column(String(200))
    gstin: Mapped[str | None] = mapped_column(String(15))
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    followers_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class BrandMember(Base):
    __tablename__ = "brand_members"
    __table_args__ = (CheckConstraint("role IN ('owner','admin','manager','analyst')", name="role_valid"),)

    brand_id: Mapped[int] = mapped_column(ForeignKey("brand_profiles.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(20), default="manager", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BrandFollow(Base):
    __tablename__ = "brand_follows"

    brand_id: Mapped[int] = mapped_column(ForeignKey("brand_profiles.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AgencyProfile(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "agency_profiles"

    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(512))
    logo_url: Mapped[str | None] = mapped_column(String(1024))
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class AgencyMember(Base):
    __tablename__ = "agency_members"
    __table_args__ = (CheckConstraint("role IN ('owner','admin','manager','analyst')", name="role_valid"),)

    agency_id: Mapped[int] = mapped_column(ForeignKey("agency_profiles.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(20), default="manager", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AgencyClient(IdMixin, TimestampMixin, Base):
    """A brand that has granted an agency permission to act on its behalf."""

    __tablename__ = "agency_clients"
    __table_args__ = (
        CheckConstraint("status IN ('pending','active','revoked')", name="status_valid"),
        Index("uq_agency_clients_pair", "agency_id", "brand_id", unique=True),
        Index("ix_agency_clients_active", "brand_id", postgresql_where=text("status = 'active'")),
    )

    agency_id: Mapped[int] = mapped_column(ForeignKey("agency_profiles.id", ondelete="CASCADE"), index=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brand_profiles.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    # Max total the agency may commit across campaigns for this brand (null = unlimited).
    budget_cap_paise: Mapped[int | None] = mapped_column(BigInteger)
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
