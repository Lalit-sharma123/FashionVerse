"""Fashion challenge endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.schemas.challenges import (
    ChallengeCreate,
    ChallengeLeaderboardRow,
    ChallengeOut,
    ChallengeStatus,
    ChallengeVoteOut,
    EntryCreate,
    EntryOut,
    MyChallengeEntry,
)
from app.schemas.common import Page
from app.services import challenges as svc

router = APIRouter(tags=["challenges"])

Participant = Annotated[CurrentUser, Depends(require_permissions("challenges:participate"))]


@router.get("/challenges", response_model=Page[ChallengeOut])
async def list_challenges(db: DbSession, principal: OptionalPrincipal, page: Pagination,
                          status_: Annotated[ChallengeStatus | None, Query(alias="status")] = None,
                          community_id: int | None = None, sponsored: bool | None = None) -> Page[ChallengeOut]:
    return await svc.list_challenges(db, page, status=status_, community_id=community_id, sponsored=sponsored,
                                     viewer_id=principal.id if principal else None)


@router.post("/challenges", response_model=ChallengeOut, status_code=status.HTTP_201_CREATED)
async def create_challenge(body: ChallengeCreate, principal: Principal, db: DbSession) -> ChallengeOut:
    c = await svc.create_challenge(db, principal.id, principal.permissions, body)
    return await svc.challenge_out(db, c, principal.id)


@router.get("/challenges/{challenge_id}", response_model=ChallengeOut)
async def get_challenge(challenge_id: int, db: DbSession, principal: OptionalPrincipal) -> ChallengeOut:
    viewer = principal.id if principal else None
    return await svc.challenge_out(db, await svc.get_challenge(db, challenge_id, viewer), viewer)


@router.post("/challenges/{challenge_id}/entries", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
async def enter(challenge_id: int, body: EntryCreate, principal: Participant, db: DbSession) -> EntryOut:
    entry = await svc.enter(db, principal.id, challenge_id, body)
    return (await svc.entries_out(db, [entry], principal.id))[0]


@router.get("/challenges/{challenge_id}/entries", response_model=Page[EntryOut])
async def list_entries(challenge_id: int, db: DbSession, principal: OptionalPrincipal,
                       page: Pagination) -> Page[EntryOut]:
    return await svc.list_entries(db, challenge_id, principal.id if principal else None, page)


@router.get("/challenges/{challenge_id}/leaderboard", response_model=list[ChallengeLeaderboardRow])
async def challenge_leaderboard(challenge_id: int, db: DbSession, principal: OptionalPrincipal,
                                limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[ChallengeLeaderboardRow]:
    return await svc.leaderboard(db, challenge_id, principal.id if principal else None, limit=limit)


@router.post("/challenges/entries/{entry_id}/vote", response_model=ChallengeVoteOut)
async def vote(entry_id: int, principal: Participant, db: DbSession) -> ChallengeVoteOut:
    return await svc.vote(db, principal.user, entry_id)


@router.delete("/challenges/entries/{entry_id}/vote", status_code=status.HTTP_204_NO_CONTENT)
async def unvote(entry_id: int, principal: Participant, db: DbSession) -> Response:
    await svc.unvote(db, principal.id, entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/users/me/challenges", response_model=Page[MyChallengeEntry])
async def my_challenges(principal: Principal, db: DbSession, page: Pagination) -> Page[MyChallengeEntry]:
    return await svc.my_history(db, principal.id, page)
