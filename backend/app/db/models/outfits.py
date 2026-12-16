"""Outfit studio (outfits, items, collections, ratings) and the outfit planner (calendar, trips)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

OUTFIT_STATUSES = ("draft", "published", "scheduled")
OUTFIT_VISIBILITIES = ("public", "followers", "private")
OUTFIT_SOURCES = ("manual", "ai", "auto_collage")
CALENDAR_STATUSES = ("planned", "worn", "skipped")
TRIP_TYPES = ("vacation", "wedding", "business", "other")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


class Outfit(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "outfits"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(OUTFIT_STATUSES)}", name="status_valid"),
        CheckConstraint(f"visibility IN {_in(OUTFIT_VISIBILITIES)}", name="visibility_valid"),
        CheckConstraint(f"source IN {_in(OUTFIT_SOURCES)}", name="source_valid"),
        Index("ix_outfits_owner_live", "owner_id", "created_at", postgresql_where=text("deleted_at IS NULL")),
        Index("ix_outfits_scheduled", "scheduled_at", postgresql_where=text("status = 'scheduled'")),
    )

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    occasion: Mapped[str | None] = mapped_column(String(40))
    season: Mapped[str | None] = mapped_column(String(20))
    style_tags: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, nullable=False)
    # {"elements": [{element_id, kind, ref_id, x, y, w, h, rotation, z, crop, text, font, color, image_url}],
    #  "background": "#ffffff", "width": 1080, "height": 1350}
    canvas: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    cover_url: Mapped[str | None] = mapped_column(String(1024))
    cover_key: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(12), default="draft", nullable=False)
    visibility: Mapped[str] = mapped_column(String(12), default="private", nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # -> posts.id (FK added at integration)
    published_post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL", use_alter=True), index=True)
    source: Mapped[str] = mapped_column(String(14), default="manual", nullable=False)


class OutfitItem(IdMixin, Base):
    __tablename__ = "outfit_items"
    __table_args__ = (
        CheckConstraint(
            "(wardrobe_item_id IS NOT NULL)::int + (product_id IS NOT NULL)::int + (image_url IS NOT NULL)::int = 1",
            name="exactly_one_source",
        ),
        Index("ix_outfit_items_outfit", "outfit_id", "position"),
    )

    outfit_id: Mapped[int] = mapped_column(ForeignKey("outfits.id", ondelete="CASCADE"), nullable=False)
    wardrobe_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("wardrobe_items.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    image_url: Mapped[str | None] = mapped_column(String(1024))
    slot: Mapped[str | None] = mapped_column(String(20))
    position: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)


class OutfitCollection(IdMixin, TimestampMixin, Base):
    __tablename__ = "outfit_collections"
    __table_args__ = (UniqueConstraint("owner_id", "name"),)

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class OutfitCollectionItem(Base):
    __tablename__ = "outfit_collection_items"

    collection_id: Mapped[int] = mapped_column(ForeignKey("outfit_collections.id", ondelete="CASCADE"),
                                               primary_key=True)
    outfit_id: Mapped[int] = mapped_column(ForeignKey("outfits.id", ondelete="CASCADE"), primary_key=True,
                                           index=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class OutfitRating(Base):
    __tablename__ = "outfit_ratings"
    __table_args__ = (CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),)

    outfit_id: Mapped[int] = mapped_column(ForeignKey("outfits.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    feedback: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


# ------------------------------------------------------------------ planner
class OutfitCalendarEntry(IdMixin, TimestampMixin, Base):
    __tablename__ = "outfit_calendar"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(CALENDAR_STATUSES)}", name="status_valid"),
        Index("ix_outfit_calendar_user_date", "user_id", "date"),
        Index("ix_outfit_calendar_due_reminders", "reminder_at",
              postgresql_where=text("reminded_at IS NULL AND reminder_at IS NOT NULL")),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    outfit_id: Mapped[int | None] = mapped_column(ForeignKey("outfits.id", ondelete="SET NULL"), index=True)
    occasion: Mapped[str | None] = mapped_column(String(40))
    event_name: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default="planned", nullable=False)


class PlannerTrip(IdMixin, TimestampMixin, Base):
    __tablename__ = "planner_trips"
    __table_args__ = (
        CheckConstraint(f"trip_type IN {_in(TRIP_TYPES)}", name="trip_type_valid"),
        CheckConstraint("end_date >= start_date", name="dates_ordered"),
        Index("ix_planner_trips_user_start", "user_id", "start_date"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    destination: Mapped[str | None] = mapped_column(String(120))
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    trip_type: Mapped[str] = mapped_column(String(10), default="vacation", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class PlannerTripItem(Base):
    __tablename__ = "planner_trip_items"

    trip_id: Mapped[int] = mapped_column(ForeignKey("planner_trips.id", ondelete="CASCADE"), primary_key=True)
    wardrobe_item_id: Mapped[int] = mapped_column(ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
                                                  primary_key=True, index=True)
    packed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
