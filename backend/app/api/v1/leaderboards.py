"""Global leaderboards and the signed-in user's gamification summary."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import DbSession, OptionalPrincipal, Principal
from app.schemas.challenges import GamificationOut, LeaderboardOut
from app.services import leaderboards as svc

router = APIRouter(tags=["leaderboards"])


@router.get("/leaderboards", response_model=LeaderboardOut)
async def leaderboard(
    db: DbSession, principal: OptionalPrincipal,
    period: Literal["week", "month", "all"] = "week",
    scope: Literal["global"] = "global",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> LeaderboardOut:
    return await svc.leaderboard(db, period=period, limit=limit,
                                 viewer_id=principal.id if principal else None)


@router.get("/users/me/gamification", response_model=GamificationOut)
async def my_gamification(principal: Principal, db: DbSession) -> GamificationOut:
    return await svc.my_gamification(db, principal.id)
