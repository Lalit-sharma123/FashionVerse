"""Payout methods (encrypted bank/UPI details) and payout requests for creators and stylists.

Money never lives here: balances are derived from the ledger (`earnings_available`, `payout_reserved`,
`payouts_in_transit`). A payout request only records the workflow state of one withdrawal.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, SoftDeleteMixin, TimestampMixin

PAYOUT_STATUSES = ("requested", "approved", "processing", "paid", "rejected", "failed", "cancelled")
OPEN_PAYOUT_STATUSES = ("requested", "approved", "processing")


class PayoutMethod(IdMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "payout_methods"
    __table_args__ = (
        CheckConstraint("method_type IN ('upi','bank')", name="method_type_valid"),
        Index("uq_payout_methods_default", "user_id", unique=True,
              postgresql_where=text("is_default AND deleted_at IS NULL")),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    method_type: Mapped[str] = mapped_column(String(10), nullable=False)
    # Fernet-encrypted JSON: {"vpa": ...} or {"account_number": ..., "ifsc": ..., "account_holder_name": ...}
    details_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    display_masked: Mapped[str] = mapped_column(String(80), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Set once a payout to this method has been confirmed paid (proven deliverable).
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayoutRequest(IdMixin, TimestampMixin, Base):
    __tablename__ = "payout_requests"
    __table_args__ = (
        CheckConstraint(f"status IN {PAYOUT_STATUSES}", name="status_valid"),
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        # One open request per user at a time.
        Index("uq_payout_requests_open", "user_id", unique=True,
              postgresql_where=text("status IN ('requested','approved','processing')")),
        Index("ix_payout_requests_status_created", "status", "created_at"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    method_id: Mapped[int] = mapped_column(ForeignKey("payout_methods.id", ondelete="RESTRICT"))
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="requested", nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(String(100))  # bank UTR / UPI reference
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
