"""Badge catalogue and users' earned badges."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.schemas.challenges import BadgeOut, UserBadgeOut
from app.services import badges as svc

router = APIRouter(tags=["badges"])


@router.get("/badges", response_model=list[BadgeOut])
async def list_badges(db: DbSession) -> list:
    return await svc.list_badges(db)


@router.get("/users/{user_id}/badges", response_model=list[UserBadgeOut])
async def user_badges(user_id: int, db: DbSession) -> list[UserBadgeOut]:
    return [UserBadgeOut(badge=BadgeOut.model_validate(b), awarded_at=ub.awarded_at)
            for b, ub in await svc.user_badges(db, user_id)]
