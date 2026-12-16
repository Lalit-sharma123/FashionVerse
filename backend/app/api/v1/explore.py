"""Explore: discovery sections, filtered post search and categories."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession, OptionalPrincipal
from app.schemas.common import CursorPage
from app.schemas.social import CategoryOut, ExploreOut, PostOut
from app.services import explore as svc

router = APIRouter(prefix="/explore", tags=["explore"])


@router.get("", response_model=ExploreOut)
async def explore(principal: OptionalPrincipal, db: DbSession) -> ExploreOut:
    return await svc.explore(db, principal)


@router.get("/posts", response_model=CursorPage[PostOut])
async def explore_posts(
    principal: OptionalPrincipal, db: DbSession,
    category: Annotated[str | None, Query(max_length=50)] = None,
    color: Annotated[str | None, Query(max_length=30)] = None,
    occasion: Annotated[str | None, Query(max_length=50)] = None,
    season: Annotated[str | None, Query(max_length=20)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
) -> CursorPage[PostOut]:
    return await svc.search_posts(db, principal, limit=limit, cursor=cursor, category=category, color=color,
                                  occasion=occasion, season=season, q=q)


@router.get("/categories", response_model=list[CategoryOut])
async def categories(db: DbSession, limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[CategoryOut]:
    return await svc.categories(db, limit)
