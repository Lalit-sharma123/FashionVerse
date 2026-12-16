"""Saved-post collections."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, require_permissions
from app.schemas.common import Page
from app.schemas.social import CollectionCreate, CollectionDetail, CollectionOut, CollectionUpdate
from app.services import engagement as svc

router = APIRouter(tags=["collections"])

Engager = Annotated[CurrentUser, Depends(require_permissions("social:engage"))]


@router.post("/collections", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
async def create_collection(body: CollectionCreate, principal: Engager, db: DbSession) -> CollectionOut:
    return CollectionOut.model_validate(await svc.create_collection(db, principal, body))


@router.get("/collections", response_model=Page[CollectionOut])
async def my_collections(principal: Engager, db: DbSession, page: Pagination) -> Page[CollectionOut]:
    return await svc.list_collections(db, principal, principal.id, page.limit, page.offset)


@router.get("/collections/{collection_id}", response_model=CollectionDetail)
async def get_collection(collection_id: int, principal: OptionalPrincipal, db: DbSession,
                         limit: Annotated[int, Query(ge=1, le=50)] = 20, cursor: str | None = None
                         ) -> CollectionDetail:
    return await svc.get_collection(db, principal, collection_id, limit, cursor)


@router.patch("/collections/{collection_id}", response_model=CollectionOut)
async def update_collection(collection_id: int, body: CollectionUpdate, principal: Engager, db: DbSession
                            ) -> CollectionOut:
    return CollectionOut.model_validate(await svc.update_collection(db, principal, collection_id, body))


@router.delete("/collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(collection_id: int, principal: Engager, db: DbSession) -> Response:
    await svc.delete_collection(db, principal, collection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/collections/{collection_id}/items/{post_id}", response_model=CollectionOut)
async def add_item(collection_id: int, post_id: int, principal: Engager, db: DbSession) -> CollectionOut:
    return CollectionOut.model_validate(await svc.add_collection_item(db, principal, collection_id, post_id))


@router.delete("/collections/{collection_id}/items/{post_id}", response_model=CollectionOut)
async def remove_item(collection_id: int, post_id: int, principal: Engager, db: DbSession) -> CollectionOut:
    return CollectionOut.model_validate(await svc.remove_collection_item(db, principal, collection_id, post_id))


@router.get("/users/{user_id}/collections", response_model=Page[CollectionOut])
async def user_collections(user_id: int, principal: OptionalPrincipal, db: DbSession, page: Pagination
                           ) -> Page[CollectionOut]:
    return await svc.list_collections(db, principal, user_id, page.limit, page.offset)
