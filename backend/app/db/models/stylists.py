"""Professional stylist marketplace: stylist profiles, portfolio, services, weekly availability,
date exceptions, bookings (with payment escrow) and booking reviews."""

from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

SERVICE_CATEGORIES = (
    "wardrobe_audit", "personal_shopping", "wedding", "occasion", "virtual_consultation", "makeover", "other",
)
SERVICE_MODES = ("online", "in_person", "both")
BOOKING_MODES = ("online", "in_person")
BOOKING_STATUSES = ("pending_payment", "confirmed", "completed", "cancelled", "no_show", "disputed", "refunded")
# Statuses whose time range is unavailable to other customers (pending_payment only while its hold is live).
SLOT_BLOCKING_STATUSES = ("confirmed", "completed", "no_show", "disputed")


class Stylist(TimestampMixin, Base):
    __tablename__ = "stylists"
    __table_args__ = (
        CheckConstraint("experience_years >= 0 AND experience_years <= 80", name="experience_valid"),
        CheckConstraint("rating_avg >= 0 AND rating_avg <= 5", name="rating_valid"),
        Index("ix_stylists_specializations", "specializations", postgresql_using="gin"),
        Index("ix_stylists_city_lower", func.lower(text("city"))),
        Index("ix_stylists_rating", "rating_avg", "rating_count"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    headline: Mapped[str] = mapped_column(String(120), nullable=False)
    bio: Mapped[str | None] = mapped_column(Text)
    specializations: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    experience_years: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, nullable=False)
    city: Mapped[str | None] = mapped_column(String(80))
    country: Mapped[str | None] = mapped_column(String(2))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    offers_online: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    offers_in_person: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rating_avg: Mapped[float] = mapped_column(Numeric(3, 2, asdecimal=False), default=0, nullable=False)
    rating_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_bookings: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_accepting_bookings: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    # Mirrors users.is_verified (synced on profile save; discovery filters on users.is_verified).
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class StylistPortfolioItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "stylist_portfolio_items"
    __table_args__ = (Index("ix_stylist_portfolio_items_stylist_position", "stylist_id", "position"),)

    stylist_id: Mapped[int] = mapped_column(ForeignKey("stylists.user_id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    image_key: Mapped[str | None] = mapped_column(String(512))
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class StylingService(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "styling_services"
    __table_args__ = (
        CheckConstraint(f"category IN {SERVICE_CATEGORIES}", name="category_valid"),
        CheckConstraint(f"mode IN {SERVICE_MODES}", name="mode_valid"),
        CheckConstraint("duration_minutes BETWEEN 15 AND 480", name="duration_valid"),
        CheckConstraint("price_paise > 0", name="price_positive"),
        Index("ix_styling_services_active", "stylist_id", "price_paise",
              postgresql_where=text("is_active AND deleted_at IS NULL")),
        Index("ix_styling_services_stylist", "stylist_id"),
    )

    stylist_id: Mapped[int] = mapped_column(ForeignKey("stylists.user_id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mode: Mapped[str] = mapped_column(String(10), default="online", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class StylistAvailabilityRule(IdMixin, Base):
    """A weekly recurring window, in local wall-clock time of the stylist's timezone."""

    __tablename__ = "stylist_availability_rules"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday_valid"),
        CheckConstraint("start_time < end_time", name="window_valid"),
        Index("ix_stylist_availability_rules_stylist_weekday", "stylist_id", "weekday"),
    )

    stylist_id: Mapped[int] = mapped_column(ForeignKey("stylists.user_id", ondelete="CASCADE"), nullable=False)
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 0 = Monday
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)


class StylistAvailabilityException(IdMixin, TimestampMixin, Base):
    """Date override. `is_unavailable` without times = whole day off; with times = that window blocked.
    `is_unavailable = false` with times = an extra available window on that date."""

    __tablename__ = "stylist_availability_exceptions"
    __table_args__ = (
        CheckConstraint(
            "(start_time IS NULL AND end_time IS NULL) OR "
            "(start_time IS NOT NULL AND end_time IS NOT NULL AND start_time < end_time)",
            name="window_valid",
        ),
        CheckConstraint("is_unavailable OR start_time IS NOT NULL", name="extra_window_has_times"),
        Index("ix_stylist_availability_exceptions_stylist_date", "stylist_id", "date"),
    )

    stylist_id: Mapped[int] = mapped_column(ForeignKey("stylists.user_id", ondelete="CASCADE"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    is_unavailable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    reason: Mapped[str | None] = mapped_column(String(200))


class Booking(IdMixin, TimestampMixin, Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint(f"status IN {BOOKING_STATUSES}", name="status_valid"),
        CheckConstraint(f"mode IN {BOOKING_MODES}", name="mode_valid"),
        CheckConstraint("end_at > start_at", name="range_valid"),
        CheckConstraint("price_paise > 0", name="price_positive"),
        CheckConstraint("commission_bps BETWEEN 0 AND 10000", name="commission_bps_valid"),
        CheckConstraint("commission_paise >= 0 AND commission_paise <= price_paise", name="commission_valid"),
        CheckConstraint("refund_paise >= 0 AND refund_paise <= price_paise", name="refund_valid"),
        CheckConstraint("settled_paise >= 0 AND settled_paise + refund_paise <= price_paise", name="settled_valid"),
        Index("ix_bookings_stylist_start", "stylist_id", "start_at"),
        Index("ix_bookings_customer_created", "customer_id", "created_at"),
        Index("ix_bookings_status_start", "status", "start_at"),
        Index("ix_bookings_pending_hold", "hold_expires_at", postgresql_where=text("status = 'pending_payment'")),
    )

    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    stylist_id: Mapped[int] = mapped_column(ForeignKey("stylists.user_id", ondelete="RESTRICT"), nullable=False)
    service_id: Mapped[int] = mapped_column(ForeignKey("styling_services.id", ondelete="RESTRICT"), index=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    meeting_url: Mapped[str | None] = mapped_column(String(1024))
    location_text: Mapped[str | None] = mapped_column(String(500))
    customer_notes: Mapped[str | None] = mapped_column(Text)
    price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    commission_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    # Snapshot of the commission on the full price; updated to the commission actually charged on settlement.
    commission_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending_payment", nullable=False)
    status_before_dispute: Mapped[str | None] = mapped_column(String(20))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"), index=True)
    hold_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    refund_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    settled_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Reminder stages already delivered, e.g. ["24h", "1h"].
    reminders_sent: Mapped[list[str]] = mapped_column(ARRAY(String(10)), default=list, nullable=False)
    resolved_dispute_id: Mapped[int | None] = mapped_column(ForeignKey("disputes.id", ondelete="SET NULL"))


class BookingReview(IdMixin, Base):
    __tablename__ = "booking_reviews"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_valid"),
        Index("ix_booking_reviews_stylist_created", "stylist_id", "created_at"),
    )

    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    stylist_id: Mapped[int] = mapped_column(ForeignKey("stylists.user_id", ondelete="CASCADE"), nullable=False)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    stylist_reply: Mapped[str | None] = mapped_column(Text)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
