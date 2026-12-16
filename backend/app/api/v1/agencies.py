"""Agencies: profile, team, client brand relationships (+ brand-side approval/revocation)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import CurrentUser, DbSession, Principal, require_permissions
from app.db.models.business import AgencyProfile
from app.schemas.marketplace import (
    AgencyClientApprove,
    AgencyClientCreate,
    AgencyClientOut,
    AgencyCreate,
    AgencyOut,
    AgencyUpdate,
    MemberAdd,
    MemberOut,
    MemberUpdate,
    MyAgencyOut,
)
from app.services import agencies as svc

router = APIRouter(tags=["agencies"])

AgencyManager = Annotated[CurrentUser, Depends(require_permissions("agency:manage"))]


@router.post("/agencies", response_model=AgencyOut, status_code=status.HTTP_201_CREATED)
async def create_agency(body: AgencyCreate, principal: AgencyManager, db: DbSession) -> AgencyProfile:
    return await svc.create_agency(db, principal.id, body)


@router.get("/users/me/agencies", response_model=list[MyAgencyOut])
async def my_agencies(principal: Principal, db: DbSession) -> list[dict]:
    return await svc.my_agencies(db, principal.id)


@router.get("/agencies/{agency_id}", response_model=AgencyOut)
async def get_agency(agency_id: int, db: DbSession) -> AgencyProfile:
    return await svc.get_agency(db, agency_id)


@router.patch("/agencies/{agency_id}", response_model=AgencyOut)
async def update_agency(agency_id: int, body: AgencyUpdate, principal: Principal, db: DbSession) -> AgencyProfile:
    return await svc.update_agency(db, principal.id, agency_id, body)


# ---------------------------------------------------------------- team
@router.get("/agencies/{agency_id}/members", response_model=list[MemberOut])
async def list_members(agency_id: int, principal: Principal, db: DbSession) -> list[dict]:
    return await svc.members(db, principal.id, agency_id)


@router.post("/agencies/{agency_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(agency_id: int, body: MemberAdd, principal: Principal, db: DbSession) -> dict:
    return await svc.add_member(db, principal.id, agency_id, body.username, body.role)


@router.patch("/agencies/{agency_id}/members/{user_id}", response_model=MemberOut)
async def update_member(agency_id: int, user_id: int, body: MemberUpdate, principal: Principal, db: DbSession) -> dict:
    return await svc.update_member(db, principal.id, agency_id, user_id, body.role)


@router.delete("/agencies/{agency_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(agency_id: int, user_id: int, principal: Principal, db: DbSession) -> None:
    await svc.remove_member(db, principal.id, agency_id, user_id)


# ---------------------------------------------------------------- clients (agency side)
@router.get("/agencies/{agency_id}/clients", response_model=list[AgencyClientOut])
async def list_clients(agency_id: int, principal: Principal, db: DbSession) -> list[dict]:
    return await svc.agency_clients(db, principal.id, agency_id)


@router.post("/agencies/{agency_id}/clients", response_model=AgencyClientOut, status_code=status.HTTP_201_CREATED)
async def request_client(agency_id: int, body: AgencyClientCreate, principal: AgencyManager, db: DbSession) -> dict:
    return await svc.request_client(db, principal.id, agency_id, body.brand_id)


@router.delete("/agencies/{agency_id}/clients/{client_id}", response_model=AgencyClientOut)
async def end_client(agency_id: int, client_id: int, principal: Principal, db: DbSession) -> dict:
    return await svc.end_client(db, principal.id, agency_id, client_id)


# ---------------------------------------------------------------- clients (brand side)
@router.get("/brands/{brand_id}/agencies", response_model=list[AgencyClientOut])
async def brand_agencies(brand_id: int, principal: Principal, db: DbSession) -> list[dict]:
    return await svc.brand_agencies(db, principal.id, brand_id)


@router.post("/brands/{brand_id}/agencies/{client_id}/approve", response_model=AgencyClientOut)
async def approve_agency(brand_id: int, client_id: int, principal: Principal, db: DbSession,
                         body: AgencyClientApprove | None = None) -> dict:
    return await svc.approve_client(db, principal.id, brand_id, client_id, body.budget_cap_paise if body else None)


@router.post("/brands/{brand_id}/agencies/{client_id}/revoke", response_model=AgencyClientOut)
async def revoke_agency(brand_id: int, client_id: int, principal: Principal, db: DbSession) -> dict:
    return await svc.revoke_client(db, principal.id, brand_id, client_id)
