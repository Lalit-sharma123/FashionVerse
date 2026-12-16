"""Staff platform analytics: live overview and `platform_daily_metrics` time series."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession, require_permissions
from app.schemas.analytics import AdminOverview, Timeseries
from app.services import analytics as svc

router = APIRouter(prefix="/admin/analytics", tags=["admin"])


def staff(*codes: str):
    return Annotated[CurrentUser, Depends(require_permissions(*codes))]


@router.get("/overview", response_model=AdminOverview)
async def overview(db: DbSession, _: staff("admin:dashboard")) -> dict:
    return await svc.admin_overview(db)


@router.get("/timeseries", response_model=Timeseries)
async def timeseries(
    db: DbSession, _: staff("admin:dashboard"),
    metric: Annotated[str, Query(min_length=1, max_length=60)],
    dimension: Annotated[str, Query(max_length=60)] = "",
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> dict:
    return await svc.timeseries(db, metric, dimension, days)
