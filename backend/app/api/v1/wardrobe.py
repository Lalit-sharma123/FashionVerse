"""Digital wardrobe endpoints (private to the owner)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.api.deps import CurrentUser, DbSession, Pagination, require_permissions
from app.schemas.common import Page
from app.schemas.wardrobe import (
    AvailabilityUpdate,
    CollectionCreate,
    CollectionDetail,
    CollectionItemsRequest,
    CollectionOut,
    CollectionUpdate,
    MatchesOut,
    WardrobeCategoryOut,
    WardrobeItemCreate,
    WardrobeItemOut,
    WardrobeItemUpdate,
    WardrobeStats,
    WornRequest,
)
from app.services import wardrobe as svc

router = APIRouter(prefix="/wardrobe", tags=["wardrobe"])

WardrobeUser = Annotated[CurrentUser, Depends(require_permissions("wardrobe:manage"))]


def parse_json_form(model: type, raw: str | None):
    try:
        return model.model_validate_json(raw or "{}")
    except ValidationError as exc:
        raise RequestValidationError(
            [{**e, "loc": ("body", "data", *e.get("loc", ()))} for e in exc.errors(include_url=False)]
        ) from exc


@router.get("/categories", response_model=list[WardrobeCategoryOut])
async def categories(principal: WardrobeUser, db: DbSession) -> list:
    return await svc.list_categories(db)


@router.post("/items", response_model=WardrobeItemOut, status_code=status.HTTP_201_CREATED)
async def create_item(
    principal: WardrobeUser, db: DbSession,
    image: Annotated[UploadFile, File(description="Photo of the garment (JPEG/PNG/WEBP)")],
    data: Annotated[str | None, Form(description="JSON object with item fields")] = None,
) -> WardrobeItemOut:
    body = parse_json_form(WardrobeItemCreate, data)
    return svc.item_out(await svc.create_item(db, principal.id, body, image))


@router.get("", response_model=Page[WardrobeItemOut])
async def list_items(
    principal: WardrobeUser, db: DbSession, page: Pagination,
    category: str | None = None, color: str | None = Query(None, max_length=30),
    brand: str | None = Query(None, max_length=80), season: str | None = Query(None, max_length=20),
    occasion: str | None = Query(None, max_length=40), tag: str | None = Query(None, max_length=40),
    favorite: bool | None = None, available: bool | None = None, q: str | None = Query(None, max_length=100),
    sort: str = "newest",
) -> Page[WardrobeItemOut]:
    return await svc.list_items(db, principal.id, page, category=category, color_name=color, brand=brand,
                                season=season, occasion=occasion, tag=tag, favorite=favorite, available=available,
                                q=q, sort=sort)


@router.get("/stats", response_model=WardrobeStats)
async def wardrobe_stats(principal: WardrobeUser, db: DbSession) -> WardrobeStats:
    return await svc.stats(db, principal.id)


@router.get("/items/{item_id}", response_model=WardrobeItemOut)
async def get_item(item_id: int, principal: WardrobeUser, db: DbSession) -> WardrobeItemOut:
    return svc.item_out(await svc.get_own_item(db, principal.id, item_id))


@router.patch("/items/{item_id}", response_model=WardrobeItemOut)
async def update_item(item_id: int, body: WardrobeItemUpdate, principal: WardrobeUser,
                      db: DbSession) -> WardrobeItemOut:
    return svc.item_out(await svc.update_item(db, principal.id, item_id, body))


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(item_id: int, principal: WardrobeUser, db: DbSession) -> Response:
    await svc.delete_item(db, principal.id, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/items/{item_id}/favorite", response_model=WardrobeItemOut)
async def toggle_favorite(item_id: int, principal: WardrobeUser, db: DbSession) -> WardrobeItemOut:
    return svc.item_out(await svc.toggle_favorite(db, principal.id, item_id))


@router.post("/items/{item_id}/worn", response_model=WardrobeItemOut)
async def mark_worn(item_id: int, principal: WardrobeUser, db: DbSession,
                    body: WornRequest | None = None) -> WardrobeItemOut:
    body = body or WornRequest()
    await svc.log_wear(db, principal.id, [item_id], worn_on=body.worn_on, outfit_id=body.outfit_id)
    return svc.item_out(await svc.get_own_item(db, principal.id, item_id))


@router.post("/items/{item_id}/availability", response_model=WardrobeItemOut)
async def set_availability(item_id: int, body: AvailabilityUpdate, principal: WardrobeUser,
                           db: DbSession) -> WardrobeItemOut:
    return svc.item_out(await svc.set_availability(db, principal.id, item_id, body))


@router.get("/items/{item_id}/matches", response_model=MatchesOut)
async def item_matches(item_id: int, principal: WardrobeUser, db: DbSession,
                       limit: Annotated[int, Query(ge=1, le=50)] = 20,
                       include_unavailable: bool = False) -> MatchesOut:
    return await svc.matches(db, principal.id, item_id, limit=limit, include_unavailable=include_unavailable)


# ------------------------------------------------------------------ collections
@router.get("/collections", response_model=list[CollectionOut])
async def list_collections(principal: WardrobeUser, db: DbSession) -> list[CollectionOut]:
    return await svc.list_collections(db, principal.id)


@router.post("/collections", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
async def create_collection(body: CollectionCreate, principal: WardrobeUser, db: DbSession) -> CollectionOut:
    return await svc.create_collection(db, principal.id, body)


@router.get("/collections/{collection_id}", response_model=CollectionDetail)
async def get_collection(collection_id: int, principal: WardrobeUser, db: DbSession) -> CollectionDetail:
    return await svc.get_collection(db, principal.id, collection_id)


@router.patch("/collections/{collection_id}", response_model=CollectionDetail)
async def update_collection(collection_id: int, body: CollectionUpdate, principal: WardrobeUser,
                            db: DbSession) -> CollectionDetail:
    return await svc.update_collection(db, principal.id, collection_id, body)


@router.delete("/collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(collection_id: int, principal: WardrobeUser, db: DbSession) -> Response:
    await svc.delete_collection(db, principal.id, collection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/collections/{collection_id}/items", response_model=CollectionDetail)
async def add_collection_items(collection_id: int, body: CollectionItemsRequest, principal: WardrobeUser,
                               db: DbSession) -> CollectionDetail:
    return await svc.add_collection_items(db, principal.id, collection_id, body.item_ids)


@router.delete("/collections/{collection_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_collection_item(collection_id: int, item_id: int, principal: WardrobeUser,
                                 db: DbSession) -> Response:
    await svc.remove_collection_item(db, principal.id, collection_id, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
