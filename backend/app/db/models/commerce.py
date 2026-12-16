"""Fashion product catalog: merchants, products, variants, collections, wishlists, reviews and click tracking.

`products.search_vector` is a generated tsvector over the product's own text fields (name, category,
subcategory, tags, description) with a GIN index; discovery queries use `websearch_to_tsquery`.
Tags are stored lower-cased so the array lexemes match normalised query terms.
"""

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
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

AFFILIATE_NETWORKS = ("direct", "cuelinks", "admitad", "impact", "other")
GENDERS = ("women", "men", "unisex", "kids")
AVAILABILITY = ("in_stock", "out_of_stock", "preorder", "discontinued")
CLICK_SOURCES = ("post", "product_page", "search", "outfit", "campaign")
FIT_FEEDBACK = ("small", "true", "large")

_SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('english'::regconfig, coalesce(name, '')), 'A') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(category, '') || ' ' || coalesce(subcategory, '')), 'B') "
    "|| setweight(array_to_tsvector(tags::text[]), 'B') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(description, '')), 'C')"
)


class Merchant(IdMixin, TimestampMixin, Base):
    """A retailer / affiliate network merchant whose product links we send traffic to."""

    __tablename__ = "merchants"
    __table_args__ = (
        UniqueConstraint("slug"),
        CheckConstraint(f"affiliate_network IN {AFFILIATE_NETWORKS}", name="network_valid"),
        CheckConstraint("default_commission_bps BETWEEN 0 AND 10000", name="commission_bps_range"),
        CheckConstraint("cookie_days BETWEEN 0 AND 365", name="cookie_days_range"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    website: Mapped[str | None] = mapped_column(String(512))
    logo_url: Mapped[str | None] = mapped_column(String(1024))
    affiliate_network: Mapped[str] = mapped_column(String(20), default="direct", nullable=False)
    default_commission_bps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cookie_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    # Shared secret used to verify server-to-server conversion postbacks (Fernet-encrypted at rest).
    postback_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brand_profiles.id", ondelete="SET NULL"), index=True)


class Product(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("slug"),
        CheckConstraint("price_paise >= 0", name="price_non_negative"),
        CheckConstraint("compare_at_price_paise IS NULL OR compare_at_price_paise >= price_paise",
                        name="compare_at_gte_price"),
        CheckConstraint(f"gender IS NULL OR gender IN {GENDERS}", name="gender_valid"),
        CheckConstraint(f"availability IN {AVAILABILITY}", name="availability_valid"),
        CheckConstraint("product_url LIKE 'https://%'", name="product_url_https"),
        CheckConstraint("brand_id IS NOT NULL OR merchant_id IS NOT NULL", name="has_owner"),
        Index("ix_products_search_vector", "search_vector", postgresql_using="gin"),
        Index("ix_products_category", "category", "subcategory"),
        Index("ix_products_price", "price_paise"),
        Index("ix_products_brand_created", "brand_id", "created_at"),
        Index("ix_products_merchant", "merchant_id"),
        Index("ix_products_created", "created_at"),
        Index("ix_products_popular", "click_count", "wishlist_count"),
        Index("ix_products_rating", "rating_avg"),
        Index("ix_products_colors", "colors", postgresql_using="gin"),
        Index("ix_products_sizes", "sizes", postgresql_using="gin"),
        Index("ix_products_live", "id", postgresql_where=text("is_active AND deleted_at IS NULL")),
    )

    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brand_profiles.id", ondelete="RESTRICT"))
    merchant_id: Mapped[int | None] = mapped_column(ForeignKey("merchants.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    subcategory: Mapped[str | None] = mapped_column(String(50))
    gender: Mapped[str | None] = mapped_column(String(10))
    price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    compare_at_price_paise: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    colors: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list, nullable=False)
    sizes: Mapped[list[str]] = mapped_column(ARRAY(String(20)), default=list, nullable=False)
    materials: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, nullable=False)
    image_urls: Mapped[list[str]] = mapped_column(ARRAY(String(1024)), default=list, nullable=False)
    video_urls: Mapped[list[str]] = mapped_column(ARRAY(String(1024)), default=list, nullable=False)
    product_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    availability: Mapped[str] = mapped_column(String(20), default="in_stock", nullable=False)
    rating_avg: Mapped[float | None] = mapped_column(Numeric(3, 2))
    rating_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    click_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    wishlist_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR, Computed(_SEARCH_VECTOR_SQL, persisted=True))


class ProductVariant(IdMixin, TimestampMixin, Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        UniqueConstraint("sku"),
        CheckConstraint(f"availability IN {AVAILABILITY}", name="availability_valid"),
        CheckConstraint("price_paise IS NULL OR price_paise >= 0", name="price_non_negative"),
        CheckConstraint("stock_quantity IS NULL OR stock_quantity >= 0", name="stock_non_negative"),
    )

    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    color: Mapped[str | None] = mapped_column(String(30))
    size: Mapped[str | None] = mapped_column(String(20))
    price_paise: Mapped[int | None] = mapped_column(BigInteger)
    stock_quantity: Mapped[int | None] = mapped_column(Integer)
    availability: Mapped[str] = mapped_column(String(20), default="in_stock", nullable=False)


class ProductCollection(IdMixin, TimestampMixin, Base):
    __tablename__ = "product_collections"
    __table_args__ = (
        UniqueConstraint("brand_id", "slug"),
        Index("ix_product_collections_brand_published", "brand_id", "is_published"),
    )

    brand_id: Mapped[int] = mapped_column(ForeignKey("brand_profiles.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    cover_url: Mapped[str | None] = mapped_column(String(1024))
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductCollectionItem(Base):
    __tablename__ = "product_collection_items"

    collection_id: Mapped[int] = mapped_column(
        ForeignKey("product_collections.id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True,
                                            index=True)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Wishlist(Base):
    __tablename__ = "wishlists"
    __table_args__ = (
        Index("ix_wishlists_user_created", "user_id", "created_at"),
        Index("ix_wishlists_product_created", "product_id", "created_at"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ProductReview(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "product_reviews"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
        CheckConstraint(f"fit_feedback IS NULL OR fit_feedback IN {FIT_FEEDBACK}", name="fit_feedback_valid"),
        Index("uq_product_reviews_user_product", "product_id", "user_id", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
        Index("ix_product_reviews_product_helpful", "product_id", "helpful_count"),
        Index("ix_product_reviews_product_created", "product_id", "created_at"),
        Index("ix_product_reviews_user", "user_id"),
    )

    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str | None] = mapped_column(String(150))
    body: Mapped[str | None] = mapped_column(Text)
    fit_feedback: Mapped[str | None] = mapped_column(String(10))
    is_verified_purchase: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    helpful_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Set when a moderator removes the review; hidden reviews are excluded from listings and ratings.
    hidden_reason: Mapped[str | None] = mapped_column(String(255))
    # Soft signals from text moderation (accepted but worth a moderator's look).
    moderation_flags: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, nullable=False)


class ProductReviewVote(Base):
    __tablename__ = "product_review_votes"

    review_id: Mapped[int] = mapped_column(ForeignKey("product_reviews.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ProductClick(IdMixin, Base):
    """Every outbound product click. Only `is_unique AND NOT is_suspected_fraud` clicks are counted."""

    __tablename__ = "product_clicks"
    __table_args__ = (
        CheckConstraint(f"source IN {CLICK_SOURCES}", name="source_valid"),
        Index("ix_product_clicks_product_created", "product_id", "created_at"),
        Index("ix_product_clicks_link_visitor", "affiliate_link_id", "visitor_hash", "created_at"),
        Index("ix_product_clicks_product_visitor", "product_id", "visitor_hash", "created_at"),
        Index("ix_product_clicks_ip_created", "ip_hash", "created_at"),
        Index("ix_product_clicks_created", "created_at"),
    )

    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    affiliate_link_id: Mapped[int | None] = mapped_column(ForeignKey("affiliate_links.id", ondelete="SET NULL"))
    visitor_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    ip_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    source_id: Mapped[int | None] = mapped_column(BigInteger)
    is_suspected_fraud: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fraud_reason: Mapped[str | None] = mapped_column(String(40))
    is_unique: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
