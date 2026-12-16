"""Style battle endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, require_permissions
from app.schemas.challenges import BattleAccept, BattleCreate, BattleOut, BattleVoteIn
from app.schemas.common import Page
from app.services import battles as svc

router = APIRouter(tags=["battles"])

Player = Annotated[CurrentUser, Depends(require_permissions("challenges:participate"))]


@router.get("/battles", response_model=Page[BattleOut])
async def list_battles(db: DbSession, principal: OptionalPrincipal, page: Pagination,
                       filter: Literal["active", "trending", "closed", "mine"] = "active") -> Page[BattleOut]:
    return await svc.list_battles(db, page, filter_=filter, viewer_id=principal.id if principal else None)


@router.post("/battles", response_model=BattleOut, status_code=201)
async def create_battle(body: BattleCreate, principal: Player, db: DbSession) -> BattleOut:
    return await svc.battle_out(db, await svc.create(db, principal.id, body), principal.id)


@router.get("/battles/{battle_id}", response_model=BattleOut)
async def get_battle(battle_id: int, db: DbSession, principal: OptionalPrincipal) -> BattleOut:
    viewer = principal.id if principal else None
    return await svc.battle_out(db, await svc.get(db, battle_id, viewer), viewer)


@router.post("/battles/{battle_id}/accept", response_model=BattleOut)
async def accept(battle_id: int, body: BattleAccept, principal: Player, db: DbSession) -> BattleOut:
    return await svc.battle_out(db, await svc.accept(db, principal.id, battle_id, body.entry), principal.id)


@router.post("/battles/{battle_id}/decline", response_model=BattleOut)
async def decline(battle_id: int, principal: Player, db: DbSession) -> BattleOut:
    return await svc.battle_out(db, await svc.decline(db, principal.id, battle_id), principal.id)


@router.post("/battles/{battle_id}/cancel", response_model=BattleOut)
async def cancel(battle_id: int, principal: Player, db: DbSession) -> BattleOut:
    return await svc.battle_out(db, await svc.cancel(db, principal.id, battle_id), principal.id)


@router.post("/battles/{battle_id}/vote", response_model=BattleOut)
async def vote(battle_id: int, body: BattleVoteIn, principal: Player, db: DbSession) -> BattleOut:
    return await svc.battle_out(db, await svc.vote(db, principal.user, battle_id, body.side), principal.id)


@router.get("/users/{user_id}/battles", response_model=Page[BattleOut])
async def user_battles(user_id: int, db: DbSession, principal: OptionalPrincipal, page: Pagination) -> Page[BattleOut]:
    return await svc.user_history(db, user_id, page, principal.id if principal else None)
