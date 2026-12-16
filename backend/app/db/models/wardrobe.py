"""Digital wardrobe: items, reference categories, collections and the wear log."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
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

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

WARDROBE_CATEGORIES = (
    "shirts", "t_shirts", "jeans", "trousers", "dresses", "skirts", "jackets", "coats", "shoes", "bags",
    "watches", "accessories", "ethnic_wear", "sportswear", "other",
)
WARDROBE_SLOTS = ("top", "bottom", "one_piece", "outerwear", "footwear", "bag", "accessory", "other")
# code -> (label, slot, sort_order). Seeded into `wardrobe_categories`; also the single source for slot logic.
CATEGORY_DEFINITIONS: dict[str, tuple[str, str, int]] = {
    "shirts": ("Shirts", "top", 10),
    "t_shirts": ("T-Shirts", "top", 20),
    "jeans": ("Jeans", "bottom", 30),
    "trousers": ("Trousers", "bottom", 40),
    "dresses": ("Dresses", "one_piece", 50),
    "skirts": ("Skirts", "bottom", 60),
    "jackets": ("Jackets", "outerwear", 70),
    "coats": ("Coats", "outerwear", 80),
    "shoes": ("Shoes", "footwear", 90),
    "bags": ("Bags", "bag", 100),
    "watches": ("Watches", "accessory", 110),
    "accessories": ("Accessories", "accessory", 120),
    "ethnic_wear": ("Ethnic Wear", "one_piece", 130),
    "sportswear": ("Sportswear", "top", 140),
    "other": ("Other", "other", 150),
}
AI_STATUSES = ("none", "pending", "done", "failed")
SEASONS = ("summer", "winter", "monsoon", "spring", "autumn", "all")
UNAVAILABLE_REASONS = ("laundry", "lent", "repair", "storage", "other")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


class WardrobeCategory(Base):
    __tablename__ = "wardrobe_categories"
    __table_args__ = (CheckConstraint(f"slot IN {_in(WARDROBE_SLOTS)}", name="slot_valid"),)

    code: Mapped[str] = mapped_column(String(30), primary_key=True)
    label: Mapped[str] = mapped_column(String(60), nullable=False)
    slot: Mapped[str] = mapped_column(String(20), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class WardrobeItem(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "wardrobe_items"
    __table_args__ = (
        CheckConstraint(f"category IN {_in(WARDROBE_CATEGORIES)}", name="category_valid"),
        CheckConstraint(f"ai_status IN {_in(AI_STATUSES)}", name="ai_status_valid"),
        CheckConstraint("price_paise IS NULL OR price_paise >= 0", name="price_non_negative"),
        CheckConstraint("wear_count >= 0", name="wear_count_non_negative"),
        Index("ix_wardrobe_items_owner_live", "owner_id", "created_at", postgresql_where=text("deleted_at IS NULL")),
        Index("ix_wardrobe_items_owner_category", "owner_id", "category"),
        Index("ix_wardrobe_items_tags", "tags", postgresql_using="gin"),
        Index("ix_wardrobe_items_colors", "colors", postgresql_using="gin"),
    )

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(30), default="other", nullable=False)
    subcategory: Mapped[str | None] = mapped_column(String(60))
    brand_name: Mapped[str | None] = mapped_column(String(80))
    color_primary: Mapped[str | None] = mapped_column(String(30))
    colors: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list, nullable=False)
    pattern: Mapped[str | None] = mapped_column(String(40))
    material: Mapped[str | None] = mapped_column(String(60))
    size: Mapped[str | None] = mapped_column(String(20))
    price_paise: Mapped[int | None] = mapped_column(BigInteger)
    purchase_date: Mapped[date | None] = mapped_column(Date)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, nullable=False)
    seasons: Mapped[list[str]] = mapped_column(ARRAY(String(20)), default=list, nullable=False)
    occasions: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, nullable=False)
    image_url: Mapped[str | None] = mapped_column(String(1024))
    image_key: Mapped[str | None] = mapped_column(String(512))
    cutout_url: Mapped[str | None] = mapped_column(String(1024))
    # Storage key of the background-removed cutout (filled by the AI module alongside cutout_url).
    cutout_key: Mapped[str | None] = mapped_column(String(512))
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # False while in laundry / lent out / at repair.
    is_available: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    unavailable_reason: Mapped[str | None] = mapped_column(String(20))
    wear_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_worn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_status: Mapped[str] = mapped_column(String(10), default="none", nullable=False)
    ai_attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    ai_confidence: Mapped[float | None] = mapped_column(Float)
    ai_suggested_category: Mapped[str | None] = mapped_column(String(30))
    # True once the owner manually corrected AI-detectable attributes; AI must not overwrite them.
    user_corrected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("wardrobe_items.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)


class WardrobeCollection(IdMixin, TimestampMixin, Base):
    __tablename__ = "wardrobe_collections"
    __table_args__ = (UniqueConstraint("owner_id", "name"),)

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class WardrobeCollectionItem(Base):
    __tablename__ = "wardrobe_collection_items"

    collection_id: Mapped[int] = mapped_column(
        ForeignKey("wardrobe_collections.id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[int] = mapped_column(ForeignKey("wardrobe_items.id", ondelete="CASCADE"), primary_key=True,
                                         index=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WardrobeWearLog(IdMixin, Base):
    __tablename__ = "wardrobe_wear_log"
    # A garment counts as worn at most once per day, so repeated taps cannot inflate wear stats.
    __table_args__ = (UniqueConstraint("item_id", "worn_on"),)

    item_id: Mapped[int] = mapped_column(ForeignKey("wardrobe_items.id", ondelete="CASCADE"), nullable=False)
    worn_on: Mapped[date] = mapped_column(Date, nullable=False)
    outfit_id: Mapped[int | None] = mapped_column(ForeignKey("outfits.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
