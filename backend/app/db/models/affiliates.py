"""Affiliate marketing: programs, configurable commission split rules, creator links, conversions,
commissions (creator/platform split) and merchant settlements.

Money flow (see app.services.affiliates):
  approval    debit affiliate_receivable / credit earnings_pending(creator) + revenue:affiliate
  reversal    mirror of the approval legs
  settlement  debit gateway_clearing / credit affiliate_receivable
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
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

PROGRAM_STATUSES = ("active", "paused", "ended")
RULE_SCOPES = ("global", "merchant", "program", "campaign", "creator_agreement")
ORDER_STATUSES = ("pending", "confirmed", "cancelled", "returned")
CONVERSION_STATUSES = ("pending", "approved", "rejected", "reversed")
COMMISSION_STATUSES = ("pending", "approved", "reversed")


class AffiliateProgram(IdMixin, TimestampMixin, Base):
    __tablename__ = "affiliate_programs"
    __table_args__ = (
        CheckConstraint(f"status IN {PROGRAM_STATUSES}", name="status_valid"),
        CheckConstraint("commission_bps BETWEEN 0 AND 10000", name="commission_bps_range"),
        CheckConstraint("cookie_days BETWEEN 0 AND 365", name="cookie_days_range"),
        CheckConstraint("merchant_id IS NOT NULL OR brand_id IS NOT NULL", name="has_owner"),
        CheckConstraint("ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at", name="window_valid"),
        Index("ix_affiliate_programs_status", "status"),
    )

    merchant_id: Mapped[int | None] = mapped_column(ForeignKey("merchants.id", ondelete="CASCADE"), index=True)
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brand_profiles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    commission_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    cookie_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="active", nullable=False)
    terms: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CommissionRule(IdMixin, TimestampMixin, Base):
    """Creator share of an affiliate commission. The most specific active rule wins:
    creator_agreement > campaign > program > merchant > global, then creator-specific, then priority."""

    __tablename__ = "commission_rules"
    __table_args__ = (
        CheckConstraint(f"scope IN {RULE_SCOPES}", name="scope_valid"),
        CheckConstraint("creator_share_bps BETWEEN 0 AND 10000", name="share_bps_range"),
        CheckConstraint("(scope = 'global') = (scope_id IS NULL) OR scope = 'creator_agreement'",
                        name="scope_id_matches_scope"),
        CheckConstraint("scope <> 'creator_agreement' OR creator_id IS NOT NULL", name="agreement_has_creator"),
        CheckConstraint("active_until IS NULL OR active_from IS NULL OR active_until > active_from",
                        name="window_valid"),
        Index("ix_commission_rules_lookup", "scope", "scope_id", "is_active"),
        Index("ix_commission_rules_creator", "creator_id"),
    )

    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    # merchant -> merchants.id, program -> affiliate_programs.id, campaign -> campaigns.id,
    # creator_agreement -> optional merchants.id restriction (NULL = all merchants).
    scope_id: Mapped[int | None] = mapped_column(BigInteger)
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    creator_share_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    note: Mapped[str | None] = mapped_column(String(255))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AffiliateLink(IdMixin, Base):
    __tablename__ = "affiliate_links"
    __table_args__ = (
        UniqueConstraint("code"),
        Index("ix_affiliate_links_creator_created", "creator_id", "created_at"),
        Index("ix_affiliate_links_product", "product_id"),
        Index("ix_affiliate_links_campaign", "campaign_id"),
        Index("ix_affiliate_links_post", "post_id"),
    )

    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    program_id: Mapped[int | None] = mapped_column(ForeignKey("affiliate_programs.id", ondelete="SET NULL"))
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"))
    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"))
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    clicks_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    conversions_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AffiliateConversion(IdMixin, TimestampMixin, Base):
    __tablename__ = "affiliate_conversions"
    __table_args__ = (
        UniqueConstraint("merchant_id", "merchant_order_id"),
        CheckConstraint(f"order_status IN {ORDER_STATUSES}", name="order_status_valid"),
        CheckConstraint(f"status IN {CONVERSION_STATUSES}", name="status_valid"),
        CheckConstraint("order_amount_paise >= 0", name="order_amount_non_negative"),
        CheckConstraint("commission_paise >= 0 AND commission_paise <= order_amount_paise", name="commission_range"),
        Index("ix_affiliate_conversions_creator_ordered", "creator_id", "ordered_at"),
        Index("ix_affiliate_conversions_status_eligible", "status", "eligible_at"),
        Index("ix_affiliate_conversions_held", "created_at", postgresql_where=text("held_for_review")),
        Index("ix_affiliate_conversions_product", "product_id"),
        Index("ix_affiliate_conversions_click", "click_id"),
        Index("ix_affiliate_conversions_link", "link_id"),
    )

    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False)
    merchant_order_id: Mapped[str] = mapped_column(String(100), nullable=False)
    link_id: Mapped[int | None] = mapped_column(ForeignKey("affiliate_links.id", ondelete="SET NULL"))
    click_id: Mapped[int | None] = mapped_column(ForeignKey("product_clicks.id", ondelete="SET NULL"))
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    program_id: Mapped[int | None] = mapped_column(ForeignKey("affiliate_programs.id", ondelete="SET NULL"))
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"))
    order_amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    commission_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    order_status: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    eligible_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    source: Mapped[str] = mapped_column(String(10), default="postback", nullable=False)  # postback | manual
    held_for_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    review_reason: Mapped[str | None] = mapped_column(String(255))


class AffiliateCommission(IdMixin, Base):
    """The split of one conversion's merchant commission. `creator_id` is NULL for organic (unattributed)
    conversions, in which case the platform keeps the whole commission."""

    __tablename__ = "affiliate_commissions"
    __table_args__ = (
        UniqueConstraint("conversion_id"),
        CheckConstraint(f"status IN {COMMISSION_STATUSES}", name="status_valid"),
        CheckConstraint("creator_share_bps BETWEEN 0 AND 10000", name="share_bps_range"),
        CheckConstraint("creator_amount_paise >= 0 AND platform_amount_paise >= 0", name="amounts_non_negative"),
        Index("ix_affiliate_commissions_creator_status", "creator_id", "status"),
    )

    conversion_id: Mapped[int] = mapped_column(ForeignKey("affiliate_conversions.id", ondelete="CASCADE"),
                                               nullable=False)
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("commission_rules.id", ondelete="SET NULL"))
    creator_share_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    creator_amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    platform_amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    ledger_txn_key: Mapped[str | None] = mapped_column(String(200))
    reversal_txn_key: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AffiliateSettlement(IdMixin, Base):
    """A payment received from a merchant / network for commissions owed."""

    __tablename__ = "affiliate_settlements"
    __table_args__ = (
        UniqueConstraint("merchant_id", "reference"),
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        CheckConstraint("period_end IS NULL OR period_start IS NULL OR period_end >= period_start",
                        name="period_valid"),
        Index("ix_affiliate_settlements_created", "created_at"),
    )

    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id", ondelete="RESTRICT"), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    reference: Mapped[str] = mapped_column(String(100), nullable=False)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
