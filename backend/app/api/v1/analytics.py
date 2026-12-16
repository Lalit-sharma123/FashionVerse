"""Creator and brand analytics dashboards and CSV exports."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import AfterValidator

from app.api.deps import CurrentUser, DbSession, Principal, require_permissions
from app.schemas.analytics import BrandDashboard, CreatorDashboard
from app.services import analytics as svc

router = APIRouter(prefix="/analytics", tags=["analytics"])

Creator = Annotated[CurrentUser, Depends(require_permissions("creator:dashboard"))]
ALLOWED_DAYS = (7, 30, 90)


def _check_days(value: int) -> int:
    if value not in ALLOWED_DAYS:
        raise ValueError(f"days must be one of {ALLOWED_DAYS}")
    return value


Days = Annotated[int, Query(description="Window length in days: 7, 30 or 90"), AfterValidator(_check_days)]


def _csv_response(filename: str, body) -> StreamingResponse:
    return StreamingResponse(body, media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/creator", response_model=CreatorDashboard)
async def creator_dashboard(principal: Creator, db: DbSession, days: Days = 30) -> dict:
    return await svc.creator_dashboard(db, principal.id, days)


@router.get("/creator/export.csv", response_class=StreamingResponse)
async def creator_export(principal: Creator, db: DbSession, days: Days = 30) -> StreamingResponse:
    filename, body = await svc.creator_export(db, principal.id, days)
    return _csv_response(filename, body)


@router.get("/brands/{brand_id}", response_model=BrandDashboard)
async def brand_dashboard(brand_id: int, principal: Principal, db: DbSession, days: Days = 30) -> dict:
    return await svc.brand_dashboard(db, principal.id, brand_id, days)


@router.get("/brands/{brand_id}/export.csv", response_class=StreamingResponse)
async def brand_export(brand_id: int, principal: Principal, db: DbSession, days: Days = 30) -> StreamingResponse:
    filename, body = await svc.brand_export(db, principal.id, brand_id, days)
    return _csv_response(filename, body)
