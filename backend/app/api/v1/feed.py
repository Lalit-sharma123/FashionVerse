"""Home feeds, recommendation feedback and creator suggestions."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession, OptionalPrincipal, Principal
from app.schemas.common import CursorPage
from app.schemas.social import CreatorSuggestion, FeedbackIn, FeedbackOut, PostOut
from app.services import feed as svc

router = APIRouter(prefix="/feed", tags=["feed"])

Limit = Annotated[int, Query(ge=1, le=50)]


@router.get("/for-you", response_model=CursorPage[PostOut])
async def for_you(principal: Principal, db: DbSession, limit: Limit = 20, cursor: str | None = None,
                  refresh: bool = False) -> CursorPage[PostOut]:
    """Ranked, personalised feed. Each item carries `reasons`; sponsored items carry `sponsored` + label."""
    return await svc.for_you_feed(db, principal, limit, cursor, refresh=refresh)


@router.get("/following", response_model=CursorPage[PostOut])
async def following(principal: Principal, db: DbSession, limit: Limit = 20, cursor: str | None = None
                    ) -> CursorPage[PostOut]:
    return await svc.following_feed(db, principal, limit, cursor)


@router.get("/latest", response_model=CursorPage[PostOut])
async def latest(principal: OptionalPrincipal, db: DbSession, limit: Limit = 20, cursor: str | None = None
                 ) -> CursorPage[PostOut]:
    return await svc.latest_feed(db, principal, limit, cursor)


@router.get("/trending", response_model=CursorPage[PostOut])
async def trending(principal: OptionalPrincipal, db: DbSession, limit: Limit = 20, cursor: str | None = None,
                   refresh: bool = False) -> CursorPage[PostOut]:
    return await svc.trending_feed(db, principal, limit, cursor, refresh=refresh)


@router.get("/videos", response_model=CursorPage[PostOut])
async def videos(principal: OptionalPrincipal, db: DbSession, limit: Limit = 20, cursor: str | None = None
                 ) -> CursorPage[PostOut]:
    return await svc.videos_feed(db, principal, limit, cursor)


@router.post("/feedback", response_model=FeedbackOut)
async def feedback(body: FeedbackIn, principal: Principal, db: DbSession) -> FeedbackOut:
    await svc.record_feedback(db, principal, body)
    return FeedbackOut(recorded=True)


@router.get("/recommended-creators", response_model=list[CreatorSuggestion])
async def recommended_creators(principal: OptionalPrincipal, db: DbSession,
                               limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[CreatorSuggestion]:
    return await svc.recommended_creators(db, principal, limit)
