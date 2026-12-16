"""Subscription plans (admin-configurable), subscriptions, coupons and usage counters."""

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
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin

LIVE_SUBSCRIPTION_STATUSES = ("trialing", "active", "past_due")


class SubscriptionPlan(IdMixin, TimestampMixin, Base):
    __tablename__ = "subscription_plans"
    __table_args__ = (CheckConstraint("audience IN ('user','brand')", name="audience_valid"),)

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    audience: Mapped[str] = mapped_column(String(10), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    price_monthly_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    price_yearly_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    trial_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # e.g. {"ai_requests_per_month": 30, "wardrobe_items": 200, "try_on_per_month": 0, "active_campaigns": 1}
    # A missing key means "not available"; null means unlimited.
    limits: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    features: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Subscription(IdMixin, TimestampMixin, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','trialing','active','past_due','cancelled','expired')", name="status_valid"
        ),
        CheckConstraint("billing_cycle IN ('monthly','yearly')", name="cycle_valid"),
        # One live subscription per user.
        Index("uq_subscriptions_live", "user_id", unique=True,
              postgresql_where=text("status IN ('trialing','active','past_due')")),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("subscription_plans.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(10), default="monthly", nullable=False)
    price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    trial_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    coupon_id: Mapped[int | None] = mapped_column(ForeignKey("coupons.id", ondelete="SET NULL"))
    scheduled_plan_id: Mapped[int | None] = mapped_column(ForeignKey("subscription_plans.id", ondelete="SET NULL"))
    # Billing cycle that takes effect with the scheduled change at period end (null = keep current).
    scheduled_billing_cycle: Mapped[str | None] = mapped_column(String(10))


class Coupon(IdMixin, TimestampMixin, Base):
    __tablename__ = "coupons"
    __table_args__ = (
        CheckConstraint("discount_type IN ('percent','flat')", name="discount_type_valid"),
        CheckConstraint("discount_value > 0", name="discount_positive"),
    )

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    discount_type: Mapped[str] = mapped_column(String(10), nullable=False)
    # percent: basis points (e.g. 2000 = 20%); flat: paise
    discount_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    applies_to_plan_codes: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, nullable=False)
    max_redemptions: Mapped[int | None] = mapped_column(Integer)
    redemptions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class UsageCounter(Base):
    """Per-user, per-feature, per-period usage (AI requests, try-ons, uploads...)."""

    __tablename__ = "usage_counters"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    feature: Mapped[str] = mapped_column(String(40), primary_key=True)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)  # YYYY-MM
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
