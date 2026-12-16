"""User-facing reporting of content and accounts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select

from app.api.deps import DbSession, Pagination, Principal, require_permissions
from app.db.models.moderation import Report
from app.schemas.admin import ReportCreate, ReportOut
from app.schemas.common import Page
from app.services import moderation as svc

router = APIRouter(prefix="/reports", tags=["moderation"])


@router.post("", response_model=ReportOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(require_permissions("reports:create"))])
async def create_report(body: ReportCreate, principal: Principal, db: DbSession) -> Report:
    return await svc.create_report(db, reporter_id=principal.id, target_type=body.target_type,
                                   target_id=body.target_id, reason=body.reason, details=body.details)


@router.get("/mine", response_model=Page[ReportOut])
async def my_reports(principal: Principal, db: DbSession, page: Pagination) -> dict:
    where = Report.reporter_id == principal.id
    total = (await db.execute(select(func.count()).select_from(Report).where(where))).scalar_one()
    items = (await db.execute(select(Report).where(where).order_by(Report.id.desc())
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}
