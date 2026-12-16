"""Platform-wide daily metric rollups, written by `app.services.analytics.aggregate_daily_metrics`."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PlatformDailyMetric(Base):
    """One value per (UTC day, metric, dimension). `dimension` is '' for the overall total, otherwise a
    breakdown key (account type, revenue source, plan code...). Money metrics end in `_paise`."""

    __tablename__ = "platform_daily_metrics"
    __table_args__ = (Index("ix_platform_daily_metrics_metric_day", "metric", "dimension", "day"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    metric: Mapped[str] = mapped_column(String(60), primary_key=True)
    dimension: Mapped[str] = mapped_column(String(60), primary_key=True, default="", server_default="")
    value: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)
