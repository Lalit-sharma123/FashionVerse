"""Invoices (one per captured payment, sequential GST numbering per financial year) and enterprise
sales inquiries."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin

INVOICE_KINDS = ("subscription", "campaign_funding", "ad_campaign", "ai_credits", "booking", "enterprise")
INVOICE_STATUSES = ("issued", "void", "refunded")
INQUIRY_STATUSES = ("new", "contacted", "qualified", "closed")


class InvoiceCounter(Base):
    """Row-locked per-financial-year counter so invoice numbers are gapless and unique."""

    __tablename__ = "invoice_counters"

    fy: Mapped[str] = mapped_column(String(7), primary_key=True)  # e.g. "2026-27"
    last_number: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)


class Invoice(IdMixin, TimestampMixin, Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint(f"kind IN {INVOICE_KINDS}", name="kind_valid"),
        CheckConstraint(f"status IN {INVOICE_STATUSES}", name="status_valid"),
        CheckConstraint("total_paise = subtotal_paise + tax_paise", name="totals_consistent"),
        Index("ix_invoices_user_issued", "user_id", "issued_at"),
        Index("ix_invoices_brand_issued", "brand_id", "issued_at"),
    )

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brand_profiles.id", ondelete="SET NULL"))
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"), unique=True,
                                            nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    bill_to: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    seller: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    line_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tax_bps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    refunded_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="issued", nullable=False, index=True)


class EnterpriseInquiry(IdMixin, TimestampMixin, Base):
    __tablename__ = "enterprise_inquiries"
    __table_args__ = (
        CheckConstraint(f"status IN {INQUIRY_STATUSES}", name="status_valid"),
        Index("ix_enterprise_inquiries_status_created", "status", "created_at"),
    )

    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    company_name: Mapped[str] = mapped_column(String(160), nullable=False)
    contact_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20))
    website: Mapped[str | None] = mapped_column(String(512))
    company_size: Mapped[str | None] = mapped_column(String(30))
    needs: Mapped[str] = mapped_column(Text, nullable=False)
    budget_range: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), default="new", nullable=False)
    handled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)
