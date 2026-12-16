"""Sponsored advertising: brand ad campaigns, creatives and platform-measured delivery events.

Spend is recognised from the ledger (`ad_escrow` -> `revenue:ads`); `spent_paise` on the campaign is
only a cache recomputed from the ledger after each recognition run.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

AD_CAMPAIGN_STATUSES = ("draft", "pending_review", "active", "paused", "completed", "rejected")
AD_OBJECTIVES = ("awareness", "traffic", "engagement")
AD_PLACEMENTS = ("feed", "explore", "product")


class AdCampaign(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "ad_campaigns"
    __table_args__ = (
        CheckConstraint(f"status IN {AD_CAMPAIGN_STATUSES}", name="status_valid"),
        CheckConstraint(f"objective IN {AD_OBJECTIVES}", name="objective_valid"),
        CheckConstraint(f"placement IN {AD_PLACEMENTS}", name="placement_valid"),
        CheckConstraint("budget_paise > 0 AND daily_budget_paise > 0 AND daily_budget_paise <= budget_paise",
                        name="budget_valid"),
        CheckConstraint("ends_at > starts_at", name="window_valid"),
        Index("ix_ad_campaigns_serving", "placement", "status", "starts_at", "ends_at"),
        Index("ix_ad_campaigns_brand_created", "brand_id", "created_at"),
    )

    brand_id: Mapped[int] = mapped_column(ForeignKey("brand_profiles.id", ondelete="RESTRICT"), nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    objective: Mapped[str] = mapped_column(String(20), nullable=False)
    placement: Mapped[str] = mapped_column(String(20), nullable=False)
    budget_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    daily_budget_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cpm_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)  # snapshot of ads.cpm_paise
    # {"interests": [...], "categories": [...], "regions": [...]} — never sensitive attributes.
    targeting: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    funded_payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    spent_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdCreative(IdMixin, TimestampMixin, Base):
    __tablename__ = "ad_creatives"
    __table_args__ = (
        CheckConstraint("status IN ('active','paused','removed')", name="status_valid"),
        CheckConstraint("post_id IS NOT NULL OR product_id IS NOT NULL", name="has_subject"),
    )

    ad_campaign_id: Mapped[int] = mapped_column(ForeignKey("ad_campaigns.id", ondelete="CASCADE"), index=True)
    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    headline: Mapped[str | None] = mapped_column(String(120))
    cta_url: Mapped[str | None] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)


class _AdEventMixin:
    creative_id: Mapped[int] = mapped_column(ForeignKey("ad_creatives.id", ondelete="CASCADE"))
    campaign_id: Mapped[int] = mapped_column(ForeignKey("ad_campaigns.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # "u:<user id>" for signed-in viewers, "ip:<sha256>" for anonymous ones; used for dedupe and reach.
    viewer_key: Mapped[str] = mapped_column(String(80), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    billable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AdImpression(_AdEventMixin, IdMixin, Base):
    __tablename__ = "ad_impressions"
    __table_args__ = (
        Index("ix_ad_impressions_campaign_day", "campaign_id", "day", "billable"),
        Index("ix_ad_impressions_dedupe", "creative_id", "viewer_key", "created_at"),
    )


class AdClick(_AdEventMixin, IdMixin, Base):
    __tablename__ = "ad_clicks"
    __table_args__ = (
        Index("ix_ad_clicks_campaign_day", "campaign_id", "day", "billable"),
        Index("ix_ad_clicks_dedupe", "creative_id", "viewer_key", "created_at"),
    )
