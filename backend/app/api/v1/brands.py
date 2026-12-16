"""Brands: creation, public directory and page, profile/media edits, team, follows, my brands."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.db.models.business import BrandProfile
from app.schemas.common import Page
from app.schemas.marketplace import (
    BrandCreate,
    BrandDetailOut,
    BrandOut,
    BrandPrivateOut,
    BrandUpdate,
    MemberAdd,
    MemberOut,
    MemberUpdate,
    MyBrandOut,
)
from app.services import brands as svc

router = APIRouter(tags=["brands"])

BrandManager = Annotated[CurrentUser, Depends(require_permissions("brand:manage"))]
Engager = Annotated[CurrentUser, Depends(require_permissions("social:engage"))]


@router.post("/brands", response_model=BrandPrivateOut, status_code=status.HTTP_201_CREATED)
async def create_brand(body: BrandCreate, principal: BrandManager, db: DbSession) -> BrandProfile:
    return await svc.create_brand(db, principal.id, body)


@router.get("/brands", response_model=Page[BrandOut])
async def list_brands(
    db: DbSession,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=80)] = None,
    category: Annotated[str | None, Query(max_length=50)] = None,
    verified: bool | None = None,
) -> dict:
    return await svc.list_brands(db, page, q=q, category=category, verified=verified)


@router.get("/users/me/brands", response_model=list[MyBrandOut])
async def my_brands(principal: Principal, db: DbSession) -> list[dict]:
    return await svc.my_brands(db, principal.id)


@router.get("/brands/{slug_or_id}", response_model=BrandDetailOut)
async def brand_page(slug_or_id: str, principal: OptionalPrincipal, db: DbSession) -> dict:
    return await svc.brand_page(db, slug_or_id, principal.id if principal else None)


@router.patch("/brands/{brand_id}", response_model=BrandPrivateOut)
async def update_brand(brand_id: int, body: BrandUpdate, principal: Principal, db: DbSession) -> BrandProfile:
    return await svc.update_brand(db, principal.id, brand_id, body)


@router.post("/brands/{brand_id}/logo", response_model=BrandPrivateOut)
async def upload_logo(brand_id: int, principal: Principal, db: DbSession, file: UploadFile = File(...)
                      ) -> BrandProfile:
    return await svc.upload_brand_image(db, principal.id, brand_id, file, "logo")


@router.post("/brands/{brand_id}/cover", response_model=BrandPrivateOut)
async def upload_cover(brand_id: int, principal: Principal, db: DbSession, file: UploadFile = File(...)
                       ) -> BrandProfile:
    return await svc.upload_brand_image(db, principal.id, brand_id, file, "cover")


# ---------------------------------------------------------------- team
@router.get("/brands/{brand_id}/members", response_model=list[MemberOut])
async def list_members(brand_id: int, principal: Principal, db: DbSession) -> list[dict]:
    return await svc.brand_members(db, principal.id, brand_id)


@router.post("/brands/{brand_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(brand_id: int, body: MemberAdd, principal: Principal, db: DbSession) -> dict:
    return await svc.add_brand_member(db, principal.id, brand_id, body.username, body.role)


@router.patch("/brands/{brand_id}/members/{user_id}", response_model=MemberOut)
async def update_member(brand_id: int, user_id: int, body: MemberUpdate, principal: Principal, db: DbSession) -> dict:
    return await svc.update_brand_member(db, principal.id, brand_id, user_id, body.role)


@router.delete("/brands/{brand_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(brand_id: int, user_id: int, principal: Principal, db: DbSession) -> None:
    await svc.remove_brand_member(db, principal.id, brand_id, user_id)


# ---------------------------------------------------------------- follows
@router.post("/brands/{brand_id}/follow", response_model=BrandOut)
async def follow(brand_id: int, principal: Engager, db: DbSession) -> BrandProfile:
    return await svc.follow_brand(db, principal.id, brand_id)


@router.delete("/brands/{brand_id}/follow", response_model=BrandOut)
async def unfollow(brand_id: int, principal: Engager, db: DbSession) -> BrandProfile:
    return await svc.unfollow_brand(db, principal.id, brand_id)
