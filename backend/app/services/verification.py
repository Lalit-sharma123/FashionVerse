"""Verification applications: creators, stylists, brands and agencies apply to be verified without creating a
new account; staff review them.

Documents are stored under the `verification-docs/` storage prefix. Their keys are never returned to API
clients; reviewers fetch the bytes through the authenticated admin endpoint.
"""

from __future__ import annotations

import mimetypes
from typing import Any

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.business import AgencyProfile, BrandProfile, CreatorProfile
from app.db.models.identity import User, UserProfile, VerificationApplication
from app.integrations import storage
from app.schemas.common import Page, PaginationParams
from app.schemas.profiles import (
    AgencyApplicationIn,
    BrandApplicationIn,
    CreatorApplicationIn,
    StylistApplicationIn,
)
from app.services.audit import audit
from app.services.notifications import notify
from app.services.platform_settings import get_setting
from app.services.rbac import grant_role
from app.services.tenancy import require_agency_access, require_brand_access

log = get_logger(__name__)

DOCS_FOLDER = "verification-docs"
KIND_LABEL = {"creator": "creator", "stylist": "stylist", "brand": "brand", "agency": "agency"}

ApplicationIn = CreatorApplicationIn | StylistApplicationIn | BrandApplicationIn | AgencyApplicationIn


# ---------------------------------------------------------------- serialisation
def to_out(app: VerificationApplication) -> dict[str, Any]:
    return {
        "id": app.id, "kind": app.kind, "status": app.status, "details": app.details or {},
        "documents_count": len(app.document_urls or []), "review_notes": app.review_notes,
        "reviewed_at": app.reviewed_at, "created_at": app.created_at, "updated_at": app.updated_at,
    }


async def to_admin_out(session: AsyncSession, app: VerificationApplication) -> dict[str, Any]:
    out = to_out(app)
    row = (
        await session.execute(
            select(User.id, User.username, UserProfile.display_name, UserProfile.avatar_url, User.is_verified,
                   User.account_type)
            .join(UserProfile, UserProfile.user_id == User.id).where(User.id == app.user_id)
        )
    ).first()
    out.update(user_id=app.user_id, reviewed_by_id=app.reviewed_by_id, applicant=(
        {"id": row[0], "username": row[1], "display_name": row[2], "avatar_url": row[3], "is_verified": row[4],
         "account_type": row[5]} if row else None
    ))
    return out


# ---------------------------------------------------------------- applicant side
async def _ensure_not_already_verified(session: AsyncSession, user: User, data: ApplicationIn) -> None:
    if isinstance(data, CreatorApplicationIn):
        creator = await session.get(CreatorProfile, user.id)
        if creator is not None and creator.is_verified:
            raise Conflict("You are already a verified creator", code="already_verified")
    elif isinstance(data, StylistApplicationIn):
        approved = (
            await session.execute(
                select(VerificationApplication.id).where(
                    VerificationApplication.user_id == user.id, VerificationApplication.kind == "stylist",
                    VerificationApplication.status == "approved",
                ).limit(1)
            )
        ).first()
        if approved is not None and user.is_verified:
            raise Conflict("You are already a verified stylist", code="already_verified")
    elif isinstance(data, BrandApplicationIn):
        brand = await require_brand_access(session, user.id, data.details.brand_id, min_role="owner")
        if brand.owner_user_id != user.id:
            raise Forbidden("Only the brand owner can apply for verification")
        if brand.is_verified:
            raise Conflict("This brand is already verified", code="already_verified")
    elif isinstance(data, AgencyApplicationIn):
        agency = await require_agency_access(session, user.id, data.details.agency_id, min_role="owner")
        if agency.owner_user_id != user.id:
            raise Forbidden("Only the agency owner can apply for verification")
        if agency.is_verified:
            raise Conflict("This agency is already verified", code="already_verified")


async def apply(session: AsyncSession, user: User, data: ApplicationIn) -> VerificationApplication:
    await _ensure_not_already_verified(session, user, data)
    app = VerificationApplication(
        user_id=user.id, kind=data.kind, status="pending", details=data.details.model_dump(mode="json"),
        document_urls=[],
    )
    try:
        async with session.begin_nested():
            session.add(app)
            await session.flush()
    except IntegrityError as exc:
        raise Conflict(f"You already have a pending {data.kind} verification application",
                       code="application_pending") from exc
    await session.refresh(app)
    log.info("verification_applied", user_id=user.id, kind=data.kind, application_id=app.id)
    return app


async def _own_application(
    session: AsyncSession, user_id: int, application_id: int, *, for_update: bool = False
) -> VerificationApplication:
    stmt = select(VerificationApplication).where(VerificationApplication.id == application_id)
    if for_update:
        stmt = stmt.with_for_update()
    app = (await session.execute(stmt)).scalar_one_or_none()
    if app is None or app.user_id != user_id:
        raise NotFound("Application not found")
    return app


async def add_document(
    session: AsyncSession, user: User, application_id: int, upload: UploadFile
) -> VerificationApplication:
    app = await _own_application(session, user.id, application_id, for_update=True)
    if app.status != "pending":
        raise Conflict("Documents can only be added to pending applications")
    max_docs = int(await get_setting(session, "verification.max_documents"))
    if len(app.document_urls or []) >= max_docs:
        raise BadRequest(f"At most {max_docs} documents per application", code="too_many_documents")
    stored = await storage.save_image(upload, folder=DOCS_FOLDER, owner_id=user.id)
    app.document_urls = [*(app.document_urls or []), stored.key]
    await session.flush()
    await session.refresh(app)
    return app


async def list_mine(session: AsyncSession, user_id: int) -> list[VerificationApplication]:
    return list(
        (
            await session.execute(
                select(VerificationApplication).where(VerificationApplication.user_id == user_id)
                .order_by(VerificationApplication.created_at.desc(), VerificationApplication.id.desc())
            )
        ).scalars()
    )


async def withdraw(session: AsyncSession, user: User, application_id: int) -> VerificationApplication:
    app = await _own_application(session, user.id, application_id, for_update=True)
    if app.status != "pending":
        raise Conflict("Only pending applications can be withdrawn")
    app.status = "withdrawn"
    await session.flush()
    await session.refresh(app)
    return app


# ---------------------------------------------------------------- staff side
async def admin_list(
    session: AsyncSession, *, status: str | None, kind: str | None, page: PaginationParams
) -> Page[dict]:
    stmt = select(VerificationApplication)
    if status:
        stmt = stmt.where(VerificationApplication.status == status)
    if kind:
        stmt = stmt.where(VerificationApplication.kind == kind)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await session.execute(
            stmt.order_by(VerificationApplication.created_at.asc(), VerificationApplication.id.asc())
            .limit(page.limit).offset(page.offset)
        )
    ).scalars().all()
    items = [await to_admin_out(session, a) for a in rows]
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


async def get_application(
    session: AsyncSession, application_id: int, *, for_update: bool = False
) -> VerificationApplication:
    stmt = select(VerificationApplication).where(VerificationApplication.id == application_id)
    if for_update:
        stmt = stmt.with_for_update()
    app = (await session.execute(stmt)).scalar_one_or_none()
    if app is None:
        raise NotFound("Application not found")
    return app


async def read_document(session: AsyncSession, application_id: int, index: int) -> tuple[bytes, str]:
    app = await get_application(session, application_id)
    docs = app.document_urls or []
    if not 0 <= index < len(docs):
        raise NotFound("Document not found")
    key = docs[index]
    data = await storage.read_bytes(key)
    return data, mimetypes.guess_type(key)[0] or "application/octet-stream"


async def _lock_for_review(session: AsyncSession, reviewer: User, application_id: int) -> VerificationApplication:
    app = await get_application(session, application_id, for_update=True)
    if app.user_id == reviewer.id:
        raise Forbidden("You cannot review your own application", code="self_review")
    if app.status != "pending":
        raise Conflict(f"Application is already {app.status}")
    return app


async def _apply_approval_effects(session: AsyncSession, app: VerificationApplication, reviewer: User) -> dict:
    now = utcnow()
    user = await session.get(User, app.user_id, with_for_update=True)
    if user is None:
        raise NotFound("Applicant not found")
    details = dict(app.details or {})
    effects: dict[str, Any] = {"kind": app.kind}
    if app.kind == "creator":
        await grant_role(session, user.id, "creator", granted_by_id=reviewer.id)
        creator = await session.get(CreatorProfile, user.id, with_for_update=True)
        if creator is None:
            creator = CreatorProfile(user_id=user.id, niches=[])
            session.add(creator)
        creator.is_verified, creator.verified_at = True, now
        if not creator.category and details.get("category"):
            creator.category = str(details["category"])[:50]
        niche = details.get("niche")
        if niche and niche not in (creator.niches or []):
            creator.niches = [*(creator.niches or []), str(niche)[:50]]
        user.is_verified = True
        if user.account_type == "user":
            user.account_type = "creator"
        effects.update(role="creator", user_verified=True)
    elif app.kind == "stylist":
        await grant_role(session, user.id, "stylist", granted_by_id=reviewer.id)
        user.is_verified = True
        if user.account_type == "user":
            user.account_type = "stylist"
        details.update(granted_role="stylist", verified_at=now.isoformat())
        app.details = details
        effects.update(role="stylist", user_verified=True)
    elif app.kind == "brand":
        brand_id = int(details["brand_id"])
        try:
            brand = await require_brand_access(session, user.id, brand_id, min_role="owner")
        except (Forbidden, NotFound) as exc:
            raise Conflict("Applicant no longer owns this brand", code="ownership_changed") from exc
        brand = await session.get(BrandProfile, brand.id, with_for_update=True)
        brand.is_verified, brand.verified_at = True, now  # type: ignore[union-attr]
        if details.get("legal_name"):
            brand.legal_name = details["legal_name"]  # type: ignore[union-attr]
        if details.get("gstin"):
            brand.gstin = details["gstin"]  # type: ignore[union-attr]
        await grant_role(session, user.id, "brand", granted_by_id=reviewer.id)
        effects.update(brand_id=brand_id, role="brand")
    elif app.kind == "agency":
        agency_id = int(details["agency_id"])
        try:
            agency = await require_agency_access(session, user.id, agency_id, min_role="owner")
        except (Forbidden, NotFound) as exc:
            raise Conflict("Applicant no longer owns this agency", code="ownership_changed") from exc
        agency = await session.get(AgencyProfile, agency.id, with_for_update=True)
        agency.is_verified = True  # type: ignore[union-attr]
        await grant_role(session, user.id, "agency", granted_by_id=reviewer.id)
        effects.update(agency_id=agency_id, role="agency")
    await session.flush()
    return effects


async def approve(
    session: AsyncSession, reviewer: User, application_id: int, notes: str | None, *, ip: str | None = None
) -> VerificationApplication:
    app = await _lock_for_review(session, reviewer, application_id)
    effects = await _apply_approval_effects(session, app, reviewer)
    app.status, app.reviewed_by_id, app.reviewed_at, app.review_notes = "approved", reviewer.id, utcnow(), notes
    await session.flush()
    await audit(session, actor_id=reviewer.id, action="verification.approve", entity_type="verification_application",
                entity_id=app.id, before={"status": "pending"}, after={"status": "approved", **effects},
                reason=notes, ip_address=ip)
    await notify(session, user_id=app.user_id, type="system",
                 title=f"Your {KIND_LABEL[app.kind]} verification was approved",
                 body=notes or "Congratulations! Your account now shows a verified badge.",
                 data={"verification_id": app.id, "kind": app.kind, "status": "approved"})
    await session.refresh(app)
    log.info("verification_approved", application_id=app.id, reviewer_id=reviewer.id)
    return app


async def reject(
    session: AsyncSession, reviewer: User, application_id: int, notes: str, *, ip: str | None = None
) -> VerificationApplication:
    app = await _lock_for_review(session, reviewer, application_id)
    app.status, app.reviewed_by_id, app.reviewed_at, app.review_notes = "rejected", reviewer.id, utcnow(), notes
    await session.flush()
    await audit(session, actor_id=reviewer.id, action="verification.reject", entity_type="verification_application",
                entity_id=app.id, before={"status": "pending"}, after={"status": "rejected", "kind": app.kind},
                reason=notes, ip_address=ip)
    await notify(session, user_id=app.user_id, type="system",
                 title=f"Your {KIND_LABEL[app.kind]} verification was not approved", body=notes,
                 data={"verification_id": app.id, "kind": app.kind, "status": "rejected"})
    await session.refresh(app)
    return app
