"""Verification applications (applicant endpoints) and the staff review queue."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, File, Query, Request, Response, UploadFile, status

from app.api.deps import CurrentUser, DbSession, Pagination, require_permissions
from app.core.rate_limit import client_ip
from app.schemas.common import Page
from app.schemas.profiles import RejectIn, ReviewIn, VerificationAdminOut, VerificationApplicationIn, VerificationOut
from app.services import verification as svc

router = APIRouter(tags=["verifications"])

Applicant = Annotated[CurrentUser, Depends(require_permissions("verification:apply"))]
Reviewer = Annotated[CurrentUser, Depends(require_permissions("admin:verifications"))]


@router.post("/verifications", response_model=VerificationOut, status_code=status.HTTP_201_CREATED)
async def apply(body: Annotated[VerificationApplicationIn, Body()], principal: Applicant, db: DbSession) -> dict:
    return svc.to_out(await svc.apply(db, principal.user, body))


@router.get("/verifications/mine", response_model=list[VerificationOut])
async def my_applications(principal: Applicant, db: DbSession) -> list[dict]:
    return [svc.to_out(a) for a in await svc.list_mine(db, principal.id)]


@router.post("/verifications/{application_id}/documents", response_model=VerificationOut)
async def upload_document(
    application_id: int, principal: Applicant, db: DbSession, file: Annotated[UploadFile, File()]
) -> dict:
    return svc.to_out(await svc.add_document(db, principal.user, application_id, file))


@router.post("/verifications/{application_id}/withdraw", response_model=VerificationOut)
async def withdraw(application_id: int, principal: Applicant, db: DbSession) -> dict:
    return svc.to_out(await svc.withdraw(db, principal.user, application_id))


# ---------------------------------------------------------------- staff
@router.get("/admin/verifications", response_model=Page[VerificationAdminOut])
async def admin_list(
    principal: Reviewer, db: DbSession, page: Pagination,
    status_: Annotated[Literal["pending", "approved", "rejected", "withdrawn"] | None, Query(alias="status")] = None,
    kind: Literal["creator", "stylist", "brand", "agency"] | None = None,
) -> Page:
    return await svc.admin_list(db, status=status_, kind=kind, page=page)


@router.get("/admin/verifications/{application_id}", response_model=VerificationAdminOut)
async def admin_get(application_id: int, principal: Reviewer, db: DbSession) -> dict:
    return await svc.to_admin_out(db, await svc.get_application(db, application_id))


@router.get("/admin/verifications/{application_id}/documents/{index}")
async def admin_document(application_id: int, index: int, principal: Reviewer, db: DbSession) -> Response:
    data, content_type = await svc.read_document(db, application_id, index)
    return Response(content=data, media_type=content_type,
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/admin/verifications/{application_id}/approve", response_model=VerificationAdminOut)
async def admin_approve(
    application_id: int, request: Request, principal: Reviewer, db: DbSession, body: ReviewIn | None = None
) -> dict:
    app = await svc.approve(db, principal.user, application_id, body.notes if body else None, ip=client_ip(request))
    return await svc.to_admin_out(db, app)


@router.post("/admin/verifications/{application_id}/reject", response_model=VerificationAdminOut)
async def admin_reject(application_id: int, body: RejectIn, request: Request, principal: Reviewer,
                       db: DbSession) -> dict:
    app = await svc.reject(db, principal.user, application_id, body.notes, ip=client_ip(request))
    return await svc.to_admin_out(db, app)
