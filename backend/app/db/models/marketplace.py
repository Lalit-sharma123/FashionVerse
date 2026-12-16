"""Creator marketplace: creator portfolio/rates/media kits, campaigns, applications, invitations,
collaborations (negotiation, contracts, deliverables, escrow) and reviews.

Money is integer paise. Escrow and fees are never stored as balances here: the ledger is the source
of truth. Fee columns on `collaborations` are the *agreed* fee snapshot shown in the contract.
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

DELIVERABLE_TYPES = ("post", "reel", "story", "video", "event", "bundle")
CAMPAIGN_OBJECTIVES = ("awareness", "engagement", "traffic", "sales", "ugc")
CAMPAIGN_STATUSES = ("draft", "published", "closed", "completed", "cancelled")
CAMPAIGN_VISIBILITIES = ("public", "invite_only")
APPLICATION_STATUSES = ("submitted", "shortlisted", "accepted", "rejected", "withdrawn")
INVITATION_STATUSES = ("pending", "accepted", "declined", "expired", "cancelled")
COLLABORATION_STATUSES = ("negotiating", "awaiting_funding", "active", "in_review", "completed", "cancelled",
                          "disputed")
OFFER_STATUSES = ("open", "accepted", "superseded", "rejected")
DELIVERABLE_STATUSES = ("pending", "submitted", "revision_requested", "approved")
SIDES = ("brand", "creator")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


# ---------------------------------------------------------------- creator side
class CreatorPortfolioItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "creator_portfolio_items"
    __table_args__ = (Index("ix_creator_portfolio_items_creator_position", "creator_id", "position"),)

    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    media_url: Mapped[str | None] = mapped_column(String(1024))
    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), index=True)
    brand_name: Mapped[str | None] = mapped_column(String(120))  # self-reported
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CreatorRate(IdMixin, TimestampMixin, Base):
    __tablename__ = "creator_rates"
    __table_args__ = (
        CheckConstraint(_in("deliverable_type", DELIVERABLE_TYPES), name="deliverable_type_valid"),
        CheckConstraint("price_paise > 0", name="price_positive"),
        Index("ix_creator_rates_creator_price", "creator_id", "price_paise"),
    )

    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    deliverable_type: Mapped[str] = mapped_column(String(20), nullable=False)
    price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CreatorMediaKit(IdMixin, Base):
    __tablename__ = "creator_media_kits"

    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    share_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# ---------------------------------------------------------------- campaigns
class Campaign(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint(_in("objective", CAMPAIGN_OBJECTIVES), name="objective_valid"),
        CheckConstraint(_in("status", CAMPAIGN_STATUSES), name="status_valid"),
        CheckConstraint(_in("visibility", CAMPAIGN_VISIBILITIES), name="visibility_valid"),
        CheckConstraint("budget_paise >= 0", name="budget_non_negative"),
        CheckConstraint("service_fee_bps BETWEEN 0 AND 10000", name="service_fee_bps_valid"),
        CheckConstraint("max_followers IS NULL OR min_followers IS NULL OR max_followers >= min_followers",
                        name="follower_range_valid"),
        Index("ix_campaigns_directory", "status", "visibility", "application_deadline",
              postgresql_where=text("deleted_at IS NULL")),
        Index("ix_campaigns_brand_status", "brand_id", "status"),
        Index("ix_campaigns_category", "category"),
        Index("ix_campaigns_budget", "budget_paise"),
    )

    brand_id: Mapped[int] = mapped_column(ForeignKey("brand_profiles.id", ondelete="RESTRICT"), nullable=False)
    # Set when the campaign was created by an agency acting for the brand (budget caps apply).
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agency_profiles.id", ondelete="SET NULL"), index=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    objective: Mapped[str] = mapped_column(String(20), default="awareness", nullable=False)
    category: Mapped[str | None] = mapped_column(String(50))
    # Targeting criteria (age_range, genders, interests, regions) — not personal data.
    target_audience: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    location: Mapped[str | None] = mapped_column(String(120))
    budget_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    service_fee_bps: Mapped[int] = mapped_column(Integer, nullable=False)  # snapshot at creation
    min_followers: Mapped[int | None] = mapped_column(Integer)
    max_followers: Mapped[int | None] = mapped_column(Integer)
    min_engagement_bps: Mapped[int | None] = mapped_column(Integer)
    deliverables: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    application_deadline: Mapped[date | None] = mapped_column(Date)
    terms: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(String(20), default="public", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CampaignProduct(Base):
    __tablename__ = "campaign_products"

    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True, index=True)


class CampaignApplication(IdMixin, TimestampMixin, Base):
    __tablename__ = "campaign_applications"
    __table_args__ = (
        CheckConstraint(_in("status", APPLICATION_STATUSES), name="status_valid"),
        CheckConstraint("proposed_fee_paise > 0", name="fee_positive"),
        UniqueConstraint("campaign_id", "creator_id"),
        Index("ix_campaign_applications_campaign_status", "campaign_id", "status", "created_at"),
    )

    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    pitch: Mapped[str | None] = mapped_column(Text)
    proposed_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="submitted", nullable=False)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CampaignInvitation(IdMixin, TimestampMixin, Base):
    __tablename__ = "campaign_invitations"
    __table_args__ = (
        CheckConstraint(_in("status", INVITATION_STATUSES), name="status_valid"),
        CheckConstraint("offered_fee_paise > 0", name="fee_positive"),
        Index("uq_campaign_invitations_pending", "campaign_id", "creator_id", unique=True,
              postgresql_where=text("status = 'pending'")),
        Index("ix_campaign_invitations_campaign_status", "campaign_id", "status"),
        Index("ix_campaign_invitations_creator_status", "creator_id", "status"),
    )

    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    message: Mapped[str | None] = mapped_column(Text)
    offered_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- collaborations
class Collaboration(IdMixin, TimestampMixin, Base):
    __tablename__ = "collaborations"
    __table_args__ = (
        CheckConstraint(_in("status", COLLABORATION_STATUSES), name="status_valid"),
        CheckConstraint("agreed_fee_paise > 0", name="fee_positive"),
        CheckConstraint("brand_fee_paise >= 0 AND creator_fee_paise >= 0", name="platform_fees_non_negative"),
        CheckConstraint("creator_fee_paise <= agreed_fee_paise", name="creator_fee_within_fee"),
        # One live collaboration per creator per campaign.
        Index("uq_collaborations_live", "campaign_id", "creator_id", unique=True,
              postgresql_where=text("status <> 'cancelled'")),
        Index("ix_collaborations_campaign_status", "campaign_id", "status"),
        Index("ix_collaborations_brand_status", "brand_id", "status"),
        Index("ix_collaborations_creator_status", "creator_id", "status"),
    )

    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="RESTRICT"), nullable=False)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brand_profiles.id", ondelete="RESTRICT"), nullable=False)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("campaign_applications.id", ondelete="SET NULL"))
    invitation_id: Mapped[int | None] = mapped_column(ForeignKey("campaign_invitations.id", ondelete="SET NULL"))
    agreed_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    brand_fee_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)  # charged on top to brand
    creator_fee_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)  # deducted from creator
    status: Mapped[str] = mapped_column(String(20), default="negotiating", nullable=False)
    status_before_dispute: Mapped[str | None] = mapped_column(String(20))
    funded_payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    # Owner of the campaign_escrow ledger account holding this collaboration's money.
    escrow_owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    funded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    cancel_reason: Mapped[str | None] = mapped_column(Text)


class CollaborationOffer(IdMixin, TimestampMixin, Base):
    __tablename__ = "collaboration_offers"
    __table_args__ = (
        CheckConstraint(_in("status", OFFER_STATUSES), name="status_valid"),
        CheckConstraint(_in("side", SIDES), name="side_valid"),
        CheckConstraint("fee_paise > 0", name="fee_positive"),
        Index("uq_collaboration_offers_open", "collaboration_id", unique=True,
              postgresql_where=text("status = 'open'")),
    )

    collaboration_id: Mapped[int] = mapped_column(ForeignKey("collaborations.id", ondelete="CASCADE"), index=True)
    proposed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    terms: Mapped[str | None] = mapped_column(Text)
    deliverables: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    responded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CollaborationContract(IdMixin, TimestampMixin, Base):
    __tablename__ = "collaboration_contracts"
    __table_args__ = (
        UniqueConstraint("collaboration_id", "version"),
        CheckConstraint("fee_paise > 0", name="fee_positive"),
    )

    collaboration_id: Mapped[int] = mapped_column(ForeignKey("collaborations.id", ondelete="CASCADE"), nullable=False)
    offer_id: Mapped[int | None] = mapped_column(ForeignKey("collaboration_offers.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    terms_text: Mapped[str] = mapped_column(Text, nullable=False)
    deliverables: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    brand_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    brand_accepted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    creator_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CollaborationDeliverable(IdMixin, TimestampMixin, Base):
    __tablename__ = "collaboration_deliverables"
    __table_args__ = (
        CheckConstraint(_in("status", DELIVERABLE_STATUSES), name="status_valid"),
        CheckConstraint(_in("type", DELIVERABLE_TYPES), name="type_valid"),
        Index("ix_collaboration_deliverables_collab_status", "collaboration_id", "status"),
    )

    collaboration_id: Mapped[int] = mapped_column(ForeignKey("collaborations.id", ondelete="CASCADE"), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), index=True)
    content_urls: Mapped[list[str]] = mapped_column(ARRAY(String(1024)), default=list, nullable=False)
    submission_note: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    feedback: Mapped[str | None] = mapped_column(Text)
    revision_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CollaborationReview(IdMixin, TimestampMixin, Base):
    __tablename__ = "collaboration_reviews"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
        CheckConstraint(_in("reviewer_side", SIDES), name="reviewer_side_valid"),
        UniqueConstraint("collaboration_id", "reviewer_id"),
        # Each side reviews the other once (a brand team reviews once, whoever writes it).
        UniqueConstraint("collaboration_id", "reviewer_side"),
        Index("ix_collaboration_reviews_reviewee", "reviewee_id", "reviewer_side"),
    )

    collaboration_id: Mapped[int] = mapped_column(ForeignKey("collaborations.id", ondelete="CASCADE"), nullable=False)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    reviewee_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    reviewer_side: Mapped[str] = mapped_column(String(10), nullable=False)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
