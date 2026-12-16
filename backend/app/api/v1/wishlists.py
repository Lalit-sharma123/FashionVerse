"""Shopper wishlists."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, DbSession, Pagination, require_permissions
from app.schemas.commerce import WishlistItem, WishlistStatus
from app.schemas.common import Page
from app.services import products as svc

router = APIRouter(prefix="/wishlist", tags=["wishlist"])

Browser = Annotated[CurrentUser, Depends(require_permissions("products:browse"))]


@router.get("", response_model=Page[WishlistItem])
async def my_wishlist(principal: Browser, db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_wishlist(db, principal.id, page)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/{product_id}", response_model=WishlistStatus)
async def add(product_id: int, principal: Browser, db: DbSession) -> dict:
    wished, count = await svc.add_to_wishlist(db, principal.id, product_id)
    return {"product_id": product_id, "wishlisted": wished, "wishlist_count": count}


@router.delete("/{product_id}", response_model=WishlistStatus)
async def remove(product_id: int, principal: Browser, db: DbSession) -> dict:
    wished, count = await svc.remove_from_wishlist(db, principal.id, product_id)
    return {"product_id": product_id, "wishlisted": wished, "wishlist_count": count}
