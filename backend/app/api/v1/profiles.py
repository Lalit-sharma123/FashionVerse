"""Profile endpoints: own profile, media, analytics, public profiles and profile view counting."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Request, UploadFile

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Principal, require_permissions
from app.core.rate_limit import client_ip
from app.schemas.profiles import (
    MyProfileOut,
    ProfileAnalyticsOut,
    ProfileUpdate,
    ProfileViewResult,
    PublicProfileOut,
)
from app.services import profiles as svc

router = APIRouter(prefix="/profiles", tags=["profiles"])

Editor = Annotated[CurrentUser, Depends(require_permissions("profile:update"))]


@router.get("/me", response_model=MyProfileOut)
async def get_my_profile(principal: Principal, db: DbSession) -> dict:
    return await svc.my_profile(db, principal.user)


@router.put("/me", response_model=MyProfileOut)
async def update_my_profile(body: ProfileUpdate, principal: Editor, db: DbSession) -> dict:
    return await svc.update_profile(db, principal.user, body)


@router.post("/me/avatar", response_model=MyProfileOut)
async def upload_avatar(principal: Editor, db: DbSession, file: Annotated[UploadFile, File()]) -> dict:
    return await svc.set_image(db, principal.user, file, kind="avatar")


@router.post("/me/cover", response_model=MyProfileOut)
async def upload_cover(principal: Editor, db: DbSession, file: Annotated[UploadFile, File()]) -> dict:
    return await svc.set_image(db, principal.user, file, kind="cover")


@router.get("/me/analytics", response_model=ProfileAnalyticsOut)
async def my_analytics(principal: Principal, db: DbSession) -> dict:
    return await svc.analytics(db, principal.id)


@router.get("/{username}", response_model=PublicProfileOut)
async def get_profile(username: str, principal: OptionalPrincipal, db: DbSession) -> dict:
    return await svc.public_profile(db, principal.id if principal else None, username)


@router.post("/{username}/view", response_model=ProfileViewResult)
async def record_view(username: str, request: Request, principal: OptionalPrincipal, db: DbSession
                      ) -> ProfileViewResult:
    counted = await svc.record_view(db, principal.id if principal else None, username, client_ip(request))
    return ProfileViewResult(counted=counted)
