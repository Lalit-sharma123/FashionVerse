"""Disputes: parties discuss, staff review and resolve. Disputes are opened from the transaction
(collaboration, booking...) itself; resolution is applied by that module's registered handler."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select

from app.api.deps import CurrentUser, DbSession, Pagination, Principal, require_permissions
from app.db.models.moderation import Dispute, DisputeMessage
from app.schemas.admin import DisputeDetail, DisputeMessageCreate, DisputeMessageOut, DisputeOut, DisputeResolve
from app.schemas.common import Page
from app.services import disputes as svc

router = APIRouter(tags=["disputes"])
Staff = Annotated[CurrentUser, Depends(require_permissions("disputes:handle"))]


async def _detail(db, dispute: Dispute) -> DisputeDetail:
    msgs = (await db.execute(select(DisputeMessage).where(DisputeMessage.dispute_id == dispute.id)
                             .order_by(DisputeMessage.id))).scalars().all()
    return DisputeDetail(**DisputeOut.model_validate(dispute).model_dump(),
                         messages=[DisputeMessageOut.model_validate(m) for m in msgs])


@router.get("/disputes", response_model=Page[DisputeOut])
async def my_disputes(principal: Principal, db: DbSession, page: Pagination) -> dict:
    where = or_(Dispute.opened_by_id == principal.id, Dispute.against_user_id == principal.id)
    total = (await db.execute(select(func.count()).select_from(Dispute).where(where))).scalar_one()
    items = (await db.execute(select(Dispute).where(where).order_by(Dispute.id.desc())
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/disputes/{dispute_id}", response_model=DisputeDetail)
async def get_dispute(dispute_id: int, principal: Principal, db: DbSession) -> DisputeDetail:
    return await _detail(db, await svc.get_for_viewer(db, dispute_id, principal.id, principal.permissions))


@router.post("/disputes/{dispute_id}/messages", response_model=DisputeMessageOut, status_code=201)
async def post_message(dispute_id: int, body: DisputeMessageCreate, principal: Principal, db: DbSession):
    dispute = await svc.get_for_viewer(db, dispute_id, principal.id, principal.permissions)
    return await svc.add_message(db, dispute, principal.id, body.body)


@router.post("/disputes/{dispute_id}/cancel", response_model=DisputeOut)
async def cancel(dispute_id: int, principal: Principal, db: DbSession) -> Dispute:
    dispute = await svc.get_for_viewer(db, dispute_id, principal.id, principal.permissions)
    return await svc.cancel(db, dispute, principal.id)


@router.get("/admin/disputes", response_model=Page[DisputeOut])
async def queue(db: DbSession, _: Staff, page: Pagination, status: str | None = Query(None),
                subject_type: str | None = None) -> dict:
    filters = []
    if status:
        filters.append(Dispute.status == status)
    if subject_type:
        filters.append(Dispute.subject_type == subject_type)
    total = (await db.execute(select(func.count()).select_from(Dispute).where(*filters))).scalar_one()
    items = (await db.execute(select(Dispute).where(*filters).order_by(Dispute.created_at)
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/admin/disputes/{dispute_id}/review", response_model=DisputeOut)
async def review(dispute_id: int, db: DbSession, principal: Staff) -> Dispute:
    return await svc.mark_under_review(db, dispute_id, principal.id)


@router.post("/admin/disputes/{dispute_id}/resolve", response_model=DisputeOut)
async def resolve(dispute_id: int, body: DisputeResolve, db: DbSession, principal: Staff) -> Dispute:
    return await svc.resolve(db, dispute_id=dispute_id, actor_id=principal.id, resolution=body.resolution,
                             amount_paise=body.amount_paise, note=body.note)


@router.post("/admin/disputes/{dispute_id}/reject", response_model=DisputeOut)
async def reject(dispute_id: int, body: DisputeMessageCreate, db: DbSession, principal: Staff) -> Dispute:
    return await svc.resolve(db, dispute_id=dispute_id, actor_id=principal.id, resolution="no_action",
                             amount_paise=None, note=body.body, reject=True)
