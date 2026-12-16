"""Creator marketplace profile: own profile, portfolio, rate card, media kit, public profile, discovery."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, require_permissions
from app.db.models.business import CreatorProfile
from app.db.models.marketplace import CreatorMediaKit, CreatorPortfolioItem, CreatorRate
from app.schemas.common import Page
from app.schemas.marketplace import (
    CreatorCardOut,
    CreatorProfileIn,
    CreatorProfileOut,
    CreatorPublicOut,
    MediaKitGenerateIn,
    MediaKitOut,
    PortfolioItemIn,
    PortfolioItemOut,
    PortfolioItemUpdate,
    RateIn,
    RateOut,
    RateUpdate,
    ReviewOut,
)
from app.services import creators as svc
from app.services import media_kits

router = APIRouter(tags=["creators"])

Creator = Annotated[CurrentUser, Depends(require_permissions("creator:dashboard"))]
Discoverer = Annotated[CurrentUser, Depends(require_permissions("creators:discover"))]


# ---------------------------------------------------------------- own profile
@router.get("/creators/me", response_model=CreatorProfileOut)
async def get_me(principal: Creator, db: DbSession) -> CreatorProfile:
    return await svc.get_my_profile(db, principal.id)


@router.put("/creators/me", response_model=CreatorProfileOut)
async def put_me(body: CreatorProfileIn, principal: Creator, db: DbSession) -> CreatorProfile:
    return await svc.upsert_profile(db, principal.id, body)


@router.get("/creators/me/portfolio", response_model=list[PortfolioItemOut])
async def my_portfolio(principal: Creator, db: DbSession) -> list[CreatorPortfolioItem]:
    return list(await svc.list_portfolio(db, principal.id))


@router.post("/creators/me/portfolio", response_model=PortfolioItemOut, status_code=status.HTTP_201_CREATED)
async def add_portfolio(body: PortfolioItemIn, principal: Creator, db: DbSession) -> CreatorPortfolioItem:
    return await svc.add_portfolio_item(db, principal.id, body)


@router.patch("/creators/me/portfolio/{item_id}", response_model=PortfolioItemOut)
async def update_portfolio(item_id: int, body: PortfolioItemUpdate, principal: Creator, db: DbSession
                           ) -> CreatorPortfolioItem:
    return await svc.update_portfolio_item(db, principal.id, item_id, body)


@router.delete("/creators/me/portfolio/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_portfolio(item_id: int, principal: Creator, db: DbSession) -> None:
    await svc.delete_portfolio_item(db, principal.id, item_id)


@router.get("/creators/me/rates", response_model=list[RateOut])
async def my_rates(principal: Creator, db: DbSession) -> list[CreatorRate]:
    return list(await svc.list_rates(db, principal.id, public_only=False))


@router.post("/creators/me/rates", response_model=RateOut, status_code=status.HTTP_201_CREATED)
async def add_rate(body: RateIn, principal: Creator, db: DbSession) -> CreatorRate:
    return await svc.add_rate(db, principal.id, body)


@router.patch("/creators/me/rates/{rate_id}", response_model=RateOut)
async def update_rate(rate_id: int, body: RateUpdate, principal: Creator, db: DbSession) -> CreatorRate:
    return await svc.update_rate(db, principal.id, rate_id, body)


@router.delete("/creators/me/rates/{rate_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rate(rate_id: int, principal: Creator, db: DbSession) -> None:
    await svc.delete_rate(db, principal.id, rate_id)


@router.post("/creators/me/media-kit", response_model=MediaKitOut)
async def generate_media_kit(principal: Creator, db: DbSession, body: MediaKitGenerateIn | None = None
                             ) -> CreatorMediaKit:
    return await media_kits.generate(db, principal.id, rotate_token=bool(body and body.rotate_token))


@router.get("/creators/me/media-kit", response_model=MediaKitOut)
async def my_media_kit(principal: Creator, db: DbSession) -> CreatorMediaKit:
    return await media_kits.get_mine(db, principal.id)


@router.get("/media-kits/{share_token}", response_model=MediaKitOut, summary="Public shared media kit")
async def shared_media_kit(share_token: str, db: DbSession) -> CreatorMediaKit:
    return await media_kits.get_shared(db, share_token)


# ---------------------------------------------------------------- discovery & public profile
@router.get("/creators/discover", response_model=Page[CreatorCardOut])
async def discover(
    principal: Discoverer,
    db: DbSession,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=80)] = None,
    min_followers: Annotated[int | None, Query(ge=0)] = None,
    max_followers: Annotated[int | None, Query(ge=0)] = None,
    min_engagement_bps: Annotated[int | None, Query(ge=0, le=10_000)] = None,
    category: Annotated[str | None, Query(max_length=50)] = None,
    niche: Annotated[str | None, Query(max_length=50)] = None,
    city: Annotated[str | None, Query(max_length=80)] = None,
    country: Annotated[str | None, Query(min_length=2, max_length=2)] = None,
    available: bool | None = None,
    budget_min_paise: Annotated[int | None, Query(ge=0)] = None,
    budget_max_paise: Annotated[int | None, Query(ge=0)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    min_completed: Annotated[int | None, Query(ge=0)] = None,
    verified: bool | None = None,
    sort: Literal["relevance", "followers", "engagement", "rating"] = "relevance",
) -> dict:
    return await svc.discover(
        db, viewer_id=principal.id, page=page, q=q, min_followers=min_followers, max_followers=max_followers,
        min_engagement_bps=min_engagement_bps, category=category, niche=niche, city=city, country=country,
        available=available, budget_min_paise=budget_min_paise, budget_max_paise=budget_max_paise,
        min_rating=min_rating, min_completed=min_completed, verified=verified, sort=sort,
    )


@router.get("/creators/{user_id}", response_model=CreatorPublicOut)
async def public_profile(user_id: int, principal: OptionalPrincipal, db: DbSession) -> dict:
    return await svc.public_profile(db, user_id, principal.id if principal else None)


@router.get("/creators/{user_id}/reviews", response_model=Page[ReviewOut])
async def creator_reviews(user_id: int, db: DbSession, page: Pagination) -> dict:
    await svc.get_active_creator(db, user_id)
    return await svc.reviews_for_creator(db, user_id, page)
