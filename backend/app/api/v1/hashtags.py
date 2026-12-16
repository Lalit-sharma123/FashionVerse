"""Hashtag discovery."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession, OptionalPrincipal
from app.schemas.common import CursorPage
from app.schemas.social import HashtagOut, PostOut, TrendingHashtagOut
from app.services import explore as svc

router = APIRouter(prefix="/hashtags", tags=["hashtags"])


@router.get("/trending", response_model=list[TrendingHashtagOut])
async def trending(db: DbSession, limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[TrendingHashtagOut]:
    return await svc.trending_hashtags(db, limit)


@router.get("/search", response_model=list[HashtagOut])
async def search(db: DbSession, q: Annotated[str, Query(min_length=1, max_length=100)],
                 limit: Annotated[int, Query(ge=1, le=20)] = 10) -> list[HashtagOut]:
    return await svc.search_hashtags(db, q, limit)


@router.get("/{name}", response_model=HashtagOut)
async def get_hashtag(name: str, db: DbSession) -> HashtagOut:
    return HashtagOut.model_validate(await svc.get_hashtag(db, name))


@router.get("/{name}/posts", response_model=CursorPage[PostOut])
async def hashtag_posts(name: str, principal: OptionalPrincipal, db: DbSession,
                        limit: Annotated[int, Query(ge=1, le=50)] = 20, cursor: str | None = None
                        ) -> CursorPage[PostOut]:
    return await svc.hashtag_posts(db, principal, name, limit, cursor)
