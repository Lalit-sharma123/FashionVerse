"""Merchant administration (admin:settings) and the public merchant directory."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import CurrentUser, DbSession, Pagination, require_permissions
from app.schemas.commerce import MerchantCreate, MerchantOut, MerchantSummary, MerchantUpdate, MerchantWithSecret
from app.schemas.common import Page
from app.services import merchants as svc

router = APIRouter(tags=["merchants"])

Admin = Annotated[CurrentUser, Depends(require_permissions("admin:settings"))]


@router.get("/merchants", response_model=Page[MerchantSummary])
async def public_merchants(db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_merchants(db, page, active=True)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/admin/merchants", response_model=Page[MerchantOut])
async def list_merchants(principal: Admin, db: DbSession, page: Pagination, active: bool | None = None) -> dict:
    items, total = await svc.list_merchants(db, page, active=active)
    return {"items": [svc.merchant_out(m) for m in items], "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/admin/merchants", response_model=MerchantWithSecret, status_code=status.HTTP_201_CREATED)
async def create_merchant(body: MerchantCreate, principal: Admin, db: DbSession) -> dict:
    merchant, secret = await svc.create_merchant(db, principal.id, body)
    return svc.merchant_out(merchant, secret)


@router.get("/admin/merchants/{merchant_id}", response_model=MerchantOut)
async def get_merchant(merchant_id: int, principal: Admin, db: DbSession) -> dict:
    return svc.merchant_out(await svc.get_merchant(db, merchant_id))


@router.patch("/admin/merchants/{merchant_id}", response_model=MerchantOut)
async def update_merchant(merchant_id: int, body: MerchantUpdate, principal: Admin, db: DbSession) -> dict:
    return svc.merchant_out(await svc.update_merchant(db, principal.id, merchant_id, body))


@router.post("/admin/merchants/{merchant_id}/rotate-secret", response_model=MerchantWithSecret)
async def rotate_secret(merchant_id: int, principal: Admin, db: DbSession) -> dict:
    merchant, secret = await svc.rotate_secret(db, principal.id, merchant_id)
    return svc.merchant_out(merchant, secret)
