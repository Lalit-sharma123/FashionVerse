"""Outfit studio endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.schemas.common import Page
from app.schemas.outfits import (
    AutoCollageRequest,
    CollectionCreate,
    CollectionOutfitsRequest,
    CollectionUpdate,
    ColorAnalysis,
    CompareOut,
    CompareRequest,
    DescribeOut,
    OutfitCollectionDetail,
    OutfitCollectionOut,
    OutfitCreate,
    OutfitOut,
    OutfitUpdate,
    PublishRequest,
    RatingIn,
    RatingSummary,
    Season,
    SuggestionOut,
)
from app.services import outfits as svc

router = APIRouter(prefix="/outfits", tags=["outfits"])

StudioUser = Annotated[CurrentUser, Depends(require_permissions("wardrobe:manage"))]


@router.get("", response_model=Page[OutfitOut])
async def list_outfits(principal: StudioUser, db: DbSession, page: Pagination,
                       status_: Annotated[Literal["draft", "published", "scheduled"] | None,
                                          Query(alias="status")] = None,
                       occasion: str | None = Query(None, max_length=40), season: Season | None = None
                       ) -> Page[OutfitOut]:
    return await svc.list_outfits(db, principal.id, page, status=status_, occasion=occasion, season=season)


@router.post("", response_model=OutfitOut, status_code=status.HTTP_201_CREATED)
async def create_outfit(body: OutfitCreate, principal: StudioUser, db: DbSession) -> OutfitOut:
    return await svc.outfit_out(db, await svc.create_outfit(db, principal.id, body), principal.id)


@router.post("/auto-collage", response_model=OutfitOut, status_code=status.HTTP_201_CREATED)
async def auto_collage(body: AutoCollageRequest, principal: StudioUser, db: DbSession) -> OutfitOut:
    return await svc.outfit_out(db, await svc.auto_collage(db, principal.id, body), principal.id)


@router.post("/compare", response_model=CompareOut)
async def compare(body: CompareRequest, principal: Principal, db: DbSession) -> CompareOut:
    return await svc.compare(db, principal.id, body)


@router.get("/suggestions", response_model=list[SuggestionOut])
async def suggestions(principal: StudioUser, db: DbSession, occasion: str | None = Query(None, max_length=40),
                      season: Season | None = None,
                      limit: Annotated[int, Query(ge=1, le=10)] = 5) -> list[SuggestionOut]:
    return await svc.suggestions(db, principal.id, occasion=occasion, season=season, limit=limit)


# ------------------------------------------------------------------ collections
@router.get("/collections", response_model=list[OutfitCollectionOut])
async def list_collections(principal: StudioUser, db: DbSession) -> list[OutfitCollectionOut]:
    return await svc.list_collections(db, principal.id)


@router.post("/collections", response_model=OutfitCollectionOut, status_code=status.HTTP_201_CREATED)
async def create_collection(body: CollectionCreate, principal: StudioUser, db: DbSession) -> OutfitCollectionOut:
    return await svc.create_collection(db, principal.id, body)


@router.get("/collections/{collection_id}", response_model=OutfitCollectionDetail)
async def get_collection(collection_id: int, principal: StudioUser, db: DbSession) -> OutfitCollectionDetail:
    return await svc.get_collection(db, principal.id, collection_id)


@router.patch("/collections/{collection_id}", response_model=OutfitCollectionDetail)
async def update_collection(collection_id: int, body: CollectionUpdate, principal: StudioUser,
                            db: DbSession) -> OutfitCollectionDetail:
    return await svc.update_collection(db, principal.id, collection_id, body)


@router.delete("/collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(collection_id: int, principal: StudioUser, db: DbSession) -> Response:
    await svc.delete_collection(db, principal.id, collection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/collections/{collection_id}/outfits", response_model=OutfitCollectionDetail)
async def add_to_collection(collection_id: int, body: CollectionOutfitsRequest, principal: StudioUser,
                            db: DbSession) -> OutfitCollectionDetail:
    return await svc.add_to_collection(db, principal.id, collection_id, body.outfit_ids)


@router.delete("/collections/{collection_id}/outfits/{outfit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_from_collection(collection_id: int, outfit_id: int, principal: StudioUser,
                                 db: DbSession) -> Response:
    await svc.remove_from_collection(db, principal.id, collection_id, outfit_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ single outfit
@router.get("/{outfit_id}", response_model=OutfitOut)
async def get_outfit(outfit_id: int, principal: OptionalPrincipal, db: DbSession) -> OutfitOut:
    viewer = principal.id if principal else None
    return await svc.outfit_out(db, await svc.get_visible_outfit(db, outfit_id, viewer), viewer)


@router.patch("/{outfit_id}", response_model=OutfitOut)
async def update_outfit(outfit_id: int, body: OutfitUpdate, principal: StudioUser, db: DbSession) -> OutfitOut:
    return await svc.outfit_out(db, await svc.update_outfit(db, principal.id, outfit_id, body), principal.id)


@router.delete("/{outfit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_outfit(outfit_id: int, principal: StudioUser, db: DbSession) -> Response:
    await svc.delete_outfit(db, principal.id, outfit_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{outfit_id}/cover", response_model=OutfitOut)
async def upload_cover(outfit_id: int, principal: StudioUser, db: DbSession,
                       image: Annotated[UploadFile, File(description="Rendered collage image")]) -> OutfitOut:
    return await svc.outfit_out(db, await svc.upload_cover(db, principal.id, outfit_id, image), principal.id)


@router.get("/{outfit_id}/colors", response_model=ColorAnalysis)
async def colors(outfit_id: int, principal: Principal, db: DbSession) -> ColorAnalysis:
    return await svc.color_analysis(db, outfit_id, principal.id)


@router.post("/{outfit_id}/describe", response_model=DescribeOut)
async def describe(outfit_id: int, principal: StudioUser, db: DbSession, save: bool = False) -> DescribeOut:
    return await svc.describe(db, principal.id, outfit_id, save=save)


@router.post("/{outfit_id}/publish", response_model=OutfitOut)
async def publish(outfit_id: int, principal: StudioUser, db: DbSession,
                  body: PublishRequest | None = None) -> OutfitOut:
    outfit = await svc.publish(db, principal.id, outfit_id, body or PublishRequest())
    return await svc.outfit_out(db, outfit, principal.id)


@router.post("/{outfit_id}/unpublish", response_model=OutfitOut)
async def unpublish(outfit_id: int, principal: StudioUser, db: DbSession) -> OutfitOut:
    return await svc.outfit_out(db, await svc.unpublish(db, principal.id, outfit_id), principal.id)


@router.post("/{outfit_id}/ratings", response_model=RatingSummary)
async def rate(outfit_id: int, body: RatingIn, principal: Principal, db: DbSession) -> RatingSummary:
    principal.require("social:engage")
    return await svc.rate(db, principal.id, outfit_id, body)


@router.get("/{outfit_id}/ratings", response_model=RatingSummary)
async def ratings(outfit_id: int, principal: OptionalPrincipal, db: DbSession) -> RatingSummary:
    return await svc.rating_summary(db, outfit_id, principal.id if principal else None)
