"""Outfit planner / calendar, trips and weather-aware suggestions."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, DbSession, require_permissions
from app.schemas.planner import (
    EntryCreate,
    EntryOut,
    EntryUpdate,
    PackListOut,
    TripCreate,
    TripDetail,
    TripItemsRequest,
    TripItemUpdate,
    TripOut,
    TripUpdate,
    WeatherSuggestionOut,
    WornOut,
)
from app.services import planner as svc

router = APIRouter(prefix="/planner", tags=["planner"])

PlannerUser = Annotated[CurrentUser, Depends(require_permissions("wardrobe:manage"))]


@router.get("", response_model=list[EntryOut])
async def calendar(principal: PlannerUser, db: DbSession, start: date, end: date) -> list[EntryOut]:
    """Entries between `start` and `end` inclusive (daily/weekly/monthly views; max 62 days)."""
    return await svc.list_range(db, principal.id, start, end)


@router.post("/entries", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
async def create_entry(body: EntryCreate, principal: PlannerUser, db: DbSession) -> EntryOut:
    return await svc.entry_out(db, await svc.create_entry(db, principal.id, body))


@router.get("/entries/{entry_id}", response_model=EntryOut)
async def get_entry(entry_id: int, principal: PlannerUser, db: DbSession) -> EntryOut:
    return await svc.get_entry(db, principal.id, entry_id)


@router.patch("/entries/{entry_id}", response_model=EntryOut)
async def update_entry(entry_id: int, body: EntryUpdate, principal: PlannerUser, db: DbSession) -> EntryOut:
    return await svc.entry_out(db, await svc.update_entry(db, principal.id, entry_id, body))


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_entry(entry_id: int, principal: PlannerUser, db: DbSession) -> Response:
    await svc.delete_entry(db, principal.id, entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/entries/{entry_id}/worn", response_model=WornOut)
async def mark_worn(entry_id: int, principal: PlannerUser, db: DbSession) -> WornOut:
    return await svc.mark_worn(db, principal.id, entry_id)


@router.get("/weather-suggestion", response_model=WeatherSuggestionOut)
async def weather_suggestion(principal: PlannerUser, db: DbSession,
                             city: Annotated[str, Query(min_length=1, max_length=80)],
                             date_: Annotated[date, Query(alias="date")],
                             occasion: str | None = Query(None, max_length=40),
                             limit: Annotated[int, Query(ge=1, le=10)] = 3) -> WeatherSuggestionOut:
    return await svc.weather_suggestion(db, principal.id, city, date_, occasion=occasion, limit=limit)


# ------------------------------------------------------------------ trips
@router.get("/trips", response_model=list[TripOut])
async def list_trips(principal: PlannerUser, db: DbSession, upcoming: bool = False) -> list[TripOut]:
    return await svc.list_trips(db, principal.id, upcoming_only=upcoming)


@router.post("/trips", response_model=TripDetail, status_code=status.HTTP_201_CREATED)
async def create_trip(body: TripCreate, principal: PlannerUser, db: DbSession) -> TripDetail:
    return await svc.create_trip(db, principal.id, body)


@router.get("/trips/{trip_id}", response_model=TripDetail)
async def get_trip(trip_id: int, principal: PlannerUser, db: DbSession) -> TripDetail:
    return await svc.get_trip(db, principal.id, trip_id)


@router.patch("/trips/{trip_id}", response_model=TripDetail)
async def update_trip(trip_id: int, body: TripUpdate, principal: PlannerUser, db: DbSession) -> TripDetail:
    return await svc.update_trip(db, principal.id, trip_id, body)


@router.delete("/trips/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trip(trip_id: int, principal: PlannerUser, db: DbSession) -> Response:
    await svc.delete_trip(db, principal.id, trip_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/trips/{trip_id}/items", response_model=TripDetail)
async def add_trip_items(trip_id: int, body: TripItemsRequest, principal: PlannerUser, db: DbSession) -> TripDetail:
    return await svc.add_trip_items(db, principal.id, trip_id, body.wardrobe_item_ids)


@router.patch("/trips/{trip_id}/items/{item_id}", response_model=TripDetail)
async def update_trip_item(trip_id: int, item_id: int, body: TripItemUpdate, principal: PlannerUser,
                           db: DbSession) -> TripDetail:
    return await svc.update_trip_item(db, principal.id, trip_id, item_id, body)


@router.delete("/trips/{trip_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_trip_item(trip_id: int, item_id: int, principal: PlannerUser, db: DbSession) -> Response:
    await svc.remove_trip_item(db, principal.id, trip_id, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/trips/{trip_id}/suggestions", response_model=PackListOut)
async def trip_suggestions(trip_id: int, principal: PlannerUser, db: DbSession) -> PackListOut:
    return await svc.pack_suggestions(db, principal.id, trip_id)
