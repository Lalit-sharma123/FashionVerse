"""Outfit planner: calendar entries with availability/repeat warnings, wear logging, reminders, trips with
packing lists and suggestions, and weather-aware outfit suggestions. Everything is private to the user."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, NotFound
from app.core.security import utcnow
from app.db.models.outfits import Outfit, OutfitCalendarEntry, OutfitItem, PlannerTrip, PlannerTripItem
from app.db.models.wardrobe import WardrobeItem
from app.integrations import weather
from app.schemas.outfits import OutfitSummary
from app.schemas.planner import (
    EntryCreate,
    EntryOut,
    EntryUpdate,
    PackListOut,
    PackSuggestion,
    PlannerWarning,
    TripCreate,
    TripDetail,
    TripItemOut,
    TripItemUpdate,
    TripOut,
    TripUpdate,
    WeatherSuggestionOut,
    WornOut,
)
from app.services import outfits as outfits_svc
from app.services import wardrobe as wardrobe_svc
from app.services.notifications import notify

MAX_RANGE_DAYS = 62
# Materials that suffer in rain, and heavy materials to skip in heat.
RAIN_AVOID_MATERIALS = ("suede", "silk", "velvet", "nubuck", "satin")
HEAT_AVOID_MATERIALS = ("wool", "fleece", "velvet", "leather", "cashmere")
TRIP_OCCASIONS = {
    "vacation": {"casual", "beach", "travel", "vacation", "holiday"},
    "business": {"work", "office", "formal", "business", "meeting"},
    "wedding": {"wedding", "festive", "party", "traditional", "ethnic"},
    "other": {"casual", "travel"},
}


def season_for(day: date) -> str:
    """Default season by month (Indian calendar: monsoon June–September)."""
    m = day.month
    if m in (12, 1, 2):
        return "winter"
    if m in (3, 4, 5):
        return "summer"
    if m in (6, 7, 8, 9):
        return "monsoon"
    return "autumn"


# ------------------------------------------------------------------ entries
async def _get_entry(session: AsyncSession, user_id: int, entry_id: int, *, lock: bool = False) -> OutfitCalendarEntry:
    stmt = select(OutfitCalendarEntry).where(OutfitCalendarEntry.id == entry_id, OutfitCalendarEntry.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update()
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        raise NotFound("Planner entry not found")
    return entry


async def _outfit_item_ids(session: AsyncSession, outfit_ids: list[int]) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {i: set() for i in outfit_ids}
    if not outfit_ids:
        return out
    rows = (await session.execute(select(OutfitItem.outfit_id, OutfitItem.wardrobe_item_id).where(
        OutfitItem.outfit_id.in_(outfit_ids), OutfitItem.wardrobe_item_id.is_not(None)))).all()
    for oid, iid in rows:
        out[oid].add(iid)
    return out


async def warnings_for(session: AsyncSession, entry: OutfitCalendarEntry) -> list[PlannerWarning]:
    """Non-blocking checks: unavailable/deleted items, and items also planned on an adjacent day."""
    if entry.outfit_id is None:
        return []
    warnings: list[PlannerWarning] = []
    item_ids = (await _outfit_item_ids(session, [entry.outfit_id]))[entry.outfit_id]
    if item_ids:
        items = (await session.execute(select(WardrobeItem).where(WardrobeItem.id.in_(item_ids)))).scalars().all()
        for it in sorted(items, key=lambda i: i.id):
            if it.deleted_at is not None:
                warnings.append(PlannerWarning(code="item_deleted", item_id=it.id,
                                               message=f"'{it.name}' was removed from your wardrobe"))
            elif not it.is_available:
                warnings.append(PlannerWarning(code="item_unavailable", item_id=it.id,
                                               message=f"'{it.name}' is unavailable ({it.unavailable_reason})"))
    neighbours = (await session.execute(select(OutfitCalendarEntry).where(
        OutfitCalendarEntry.user_id == entry.user_id, OutfitCalendarEntry.id != entry.id,
        OutfitCalendarEntry.outfit_id.is_not(None), OutfitCalendarEntry.status != "skipped",
        OutfitCalendarEntry.date.in_([entry.date - timedelta(days=1), entry.date + timedelta(days=1)]),
    ))).scalars().all()
    if neighbours and item_ids:
        other_items = await _outfit_item_ids(session, list({n.outfit_id for n in neighbours if n.outfit_id}))
        names = dict((await session.execute(select(WardrobeItem.id, WardrobeItem.name)
                                             .where(WardrobeItem.id.in_(item_ids)))).all())
        for n in sorted(neighbours, key=lambda e: (e.date, e.id)):
            for iid in sorted(item_ids & other_items.get(n.outfit_id, set())):
                warnings.append(PlannerWarning(
                    code="repeat_adjacent_day", item_id=iid, other_date=n.date,
                    message=f"'{names.get(iid, 'This item')}' is also planned for {n.date.isoformat()}"))
    return warnings


async def entries_out(session: AsyncSession, entries: list[OutfitCalendarEntry], *,
                      with_warnings: bool = False) -> list[EntryOut]:
    outfit_ids = {e.outfit_id for e in entries if e.outfit_id}
    outfits = {o.id: o for o in (await session.execute(select(Outfit).where(Outfit.id.in_(outfit_ids)))).scalars()} \
        if outfit_ids else {}
    result = []
    for e in entries:
        o = outfits.get(e.outfit_id) if e.outfit_id else None
        result.append(EntryOut(
            id=e.id, date=e.date, outfit_id=e.outfit_id,
            outfit=OutfitSummary.model_validate(o) if o is not None and o.deleted_at is None else None,
            occasion=e.occasion, event_name=e.event_name, notes=e.notes, reminder_at=e.reminder_at,
            reminded_at=e.reminded_at, status=e.status, created_at=e.created_at,
            warnings=await warnings_for(session, e) if with_warnings else [],
        ))
    return result


async def entry_out(session: AsyncSession, entry: OutfitCalendarEntry) -> EntryOut:
    return (await entries_out(session, [entry], with_warnings=True))[0]


async def create_entry(session: AsyncSession, user_id: int, body: EntryCreate) -> OutfitCalendarEntry:
    if body.outfit_id is not None:
        await outfits_svc.get_own_outfit(session, user_id, body.outfit_id)
    entry = OutfitCalendarEntry(user_id=user_id, date=body.date, outfit_id=body.outfit_id,
                                occasion=body.occasion.lower() if body.occasion else None, event_name=body.event_name,
                                notes=body.notes, reminder_at=body.reminder_at, status="planned")
    session.add(entry)
    await session.flush()
    await session.refresh(entry)
    return entry


async def update_entry(session: AsyncSession, user_id: int, entry_id: int, body: EntryUpdate) -> OutfitCalendarEntry:
    entry = await _get_entry(session, user_id, entry_id, lock=True)
    changes = body.model_dump(exclude_unset=True)
    if "date" in changes and changes["date"] is None:
        raise BadRequest("'date' cannot be null")
    if changes.get("outfit_id") is not None:
        await outfits_svc.get_own_outfit(session, user_id, changes["outfit_id"])
    if "reminder_at" in changes and changes["reminder_at"] != entry.reminder_at:
        entry.reminded_at = None
    if "status" in changes and changes["status"] is None:
        changes.pop("status")
    if "occasion" in changes and changes["occasion"]:
        changes["occasion"] = changes["occasion"].lower()
    for k, v in changes.items():
        setattr(entry, k, v)
    await session.flush()
    await session.refresh(entry)
    return entry


async def delete_entry(session: AsyncSession, user_id: int, entry_id: int) -> None:
    await session.delete(await _get_entry(session, user_id, entry_id, lock=True))
    await session.flush()


async def list_range(session: AsyncSession, user_id: int, start: date, end: date) -> list[EntryOut]:
    if end < start:
        raise BadRequest("end must be on or after start")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise BadRequest(f"The range can span at most {MAX_RANGE_DAYS} days")
    rows = (await session.execute(select(OutfitCalendarEntry).where(
        OutfitCalendarEntry.user_id == user_id, OutfitCalendarEntry.date >= start, OutfitCalendarEntry.date <= end
    ).order_by(OutfitCalendarEntry.date, OutfitCalendarEntry.id))).scalars().all()
    return await entries_out(session, list(rows))


async def get_entry(session: AsyncSession, user_id: int, entry_id: int) -> EntryOut:
    return await entry_out(session, await _get_entry(session, user_id, entry_id))


async def mark_worn(session: AsyncSession, user_id: int, entry_id: int) -> WornOut:
    entry = await _get_entry(session, user_id, entry_id, lock=True)
    if entry.date > utcnow().date():
        raise BadRequest("You can only mark today's or past plans as worn")
    logged: list[int] = []
    if entry.outfit_id is not None:
        live = (await outfits_svc.outfit_wardrobe_items(session, [entry.outfit_id]))[entry.outfit_id]
        if live:
            logged = await wardrobe_svc.log_wear(session, user_id, [i.id for i in live], worn_on=entry.date,
                                                 outfit_id=entry.outfit_id)
    entry.status = "worn"
    await session.flush()
    await session.refresh(entry)
    return WornOut(entry=await entry_out(session, entry), logged_item_ids=logged)


async def send_due_reminders(session: AsyncSession, now: datetime | None = None) -> int:
    """Scheduler: notify users of planned outfits whose reminder time has passed. Returns notifications sent."""
    now = now or utcnow()
    entries = (await session.execute(select(OutfitCalendarEntry).where(
        OutfitCalendarEntry.reminder_at <= now, OutfitCalendarEntry.reminded_at.is_(None),
        OutfitCalendarEntry.status == "planned",
    ).order_by(OutfitCalendarEntry.reminder_at).limit(1000).with_for_update(skip_locked=True))).scalars().all()
    titles = {}
    ids = {e.outfit_id for e in entries if e.outfit_id}
    if ids:
        titles = dict((await session.execute(select(Outfit.id, Outfit.title).where(Outfit.id.in_(ids)))).all())
    for e in entries:
        what = titles.get(e.outfit_id) or "your planned outfit"
        when = "today" if e.date == now.date() else e.date.strftime("%a %d %b")
        title = f"Outfit reminder: {what} for {when}"
        body = e.event_name or e.occasion or None
        await notify(session, user_id=e.user_id, type="planner", title=title[:200], body=body,
                     data={"entry_id": e.id, "date": e.date.isoformat(), "outfit_id": e.outfit_id})
        e.reminded_at = now
    await session.flush()
    return len(entries)


# ------------------------------------------------------------------ trips
async def _get_trip(session: AsyncSession, user_id: int, trip_id: int) -> PlannerTrip:
    trip = await session.get(PlannerTrip, trip_id)
    if trip is None or trip.user_id != user_id:
        raise NotFound("Trip not found")
    return trip


async def _trip_items(session: AsyncSession, trip_id: int) -> list[tuple[PlannerTripItem, WardrobeItem]]:
    rows = (await session.execute(
        select(PlannerTripItem, WardrobeItem).join(WardrobeItem, WardrobeItem.id == PlannerTripItem.wardrobe_item_id)
        .where(PlannerTripItem.trip_id == trip_id, WardrobeItem.deleted_at.is_(None))
        .order_by(PlannerTripItem.added_at, WardrobeItem.id)
    )).all()
    return [(ti, wi) for ti, wi in rows]


async def trip_out(session: AsyncSession, trip: PlannerTrip, *, detail: bool = False) -> TripOut | TripDetail:
    items = await _trip_items(session, trip.id)
    base = dict(id=trip.id, name=trip.name, destination=trip.destination, start_date=trip.start_date,
                end_date=trip.end_date, trip_type=trip.trip_type, notes=trip.notes,
                days=(trip.end_date - trip.start_date).days + 1, items_count=len(items),
                packed_count=sum(1 for ti, _ in items if ti.packed), created_at=trip.created_at)
    if detail:
        return TripDetail(**base, items=[TripItemOut(item=wardrobe_svc.item_out(wi), packed=ti.packed,
                                                     quantity=ti.quantity) for ti, wi in items])
    return TripOut(**base)


async def create_trip(session: AsyncSession, user_id: int, body: TripCreate) -> TripDetail:
    trip = PlannerTrip(user_id=user_id, **body.model_dump())
    session.add(trip)
    await session.flush()
    await session.refresh(trip)
    return await trip_out(session, trip, detail=True)


async def list_trips(session: AsyncSession, user_id: int, *, upcoming_only: bool = False) -> list[TripOut]:
    stmt = select(PlannerTrip).where(PlannerTrip.user_id == user_id)
    if upcoming_only:
        stmt = stmt.where(PlannerTrip.end_date >= utcnow().date())
    trips = (await session.execute(stmt.order_by(PlannerTrip.start_date.desc(), PlannerTrip.id.desc()))).scalars()
    return [await trip_out(session, t) for t in trips]


async def get_trip(session: AsyncSession, user_id: int, trip_id: int) -> TripDetail:
    return await trip_out(session, await _get_trip(session, user_id, trip_id), detail=True)


async def update_trip(session: AsyncSession, user_id: int, trip_id: int, body: TripUpdate) -> TripDetail:
    trip = await _get_trip(session, user_id, trip_id)
    changes = body.model_dump(exclude_unset=True)
    for key in ("name", "start_date", "end_date", "trip_type"):
        if key in changes and changes[key] is None:
            raise BadRequest(f"'{key}' cannot be null")
    start = changes.get("start_date", trip.start_date)
    end = changes.get("end_date", trip.end_date)
    if end < start or (end - start).days > 90:
        raise BadRequest("Trip dates must be ordered and span at most 90 days")
    for k, v in changes.items():
        setattr(trip, k, v)
    await session.flush()
    await session.refresh(trip)
    return await trip_out(session, trip, detail=True)


async def delete_trip(session: AsyncSession, user_id: int, trip_id: int) -> None:
    await session.delete(await _get_trip(session, user_id, trip_id))
    await session.flush()


async def add_trip_items(session: AsyncSession, user_id: int, trip_id: int, item_ids: list[int]) -> TripDetail:
    trip = await _get_trip(session, user_id, trip_id)
    items = await wardrobe_svc.get_own_items(session, user_id, item_ids)
    await session.execute(pg_insert(PlannerTripItem).values(
        [{"trip_id": trip.id, "wardrobe_item_id": i} for i in items]).on_conflict_do_nothing())
    await session.flush()
    return await trip_out(session, trip, detail=True)


async def update_trip_item(session: AsyncSession, user_id: int, trip_id: int, item_id: int,
                           body: TripItemUpdate) -> TripDetail:
    trip = await _get_trip(session, user_id, trip_id)
    row = await session.get(PlannerTripItem, (trip.id, item_id), with_for_update=True)
    if row is None:
        raise NotFound("Item is not on this packing list")
    if body.packed is not None:
        row.packed = body.packed
    if body.quantity is not None:
        row.quantity = body.quantity
    await session.flush()
    return await trip_out(session, trip, detail=True)


async def remove_trip_item(session: AsyncSession, user_id: int, trip_id: int, item_id: int) -> None:
    trip = await _get_trip(session, user_id, trip_id)
    res = await session.execute(delete(PlannerTripItem).where(PlannerTripItem.trip_id == trip.id,
                                                              PlannerTripItem.wardrobe_item_id == item_id))
    if res.rowcount == 0:
        raise NotFound("Item is not on this packing list")
    await session.flush()


def pack_targets(trip_type: str, days: int) -> dict[str, int]:
    """How many pieces per slot to pack. Tops cap at a week (plan on laundry for longer trips)."""
    week = min(days, 7)
    half = math.ceil(week / 2)
    if trip_type == "wedding":
        return {"one_piece": min(days, 4), "top": half, "bottom": math.ceil(week / 3), "footwear": 2,
                "accessory": 3, "bag": 1}
    targets = {"top": week, "bottom": half, "footwear": 1 if days <= 2 else 2, "outerwear": 1, "bag": 1,
               "accessory": 1 if trip_type == "business" else 2}
    if trip_type == "vacation":
        targets["one_piece"] = week // 3
    return {k: v for k, v in targets.items() if v > 0}


async def pack_suggestions(session: AsyncSession, user_id: int, trip_id: int) -> PackListOut:
    trip = await _get_trip(session, user_id, trip_id)
    days = (trip.end_date - trip.start_date).days + 1
    targets = pack_targets(trip.trip_type, days)
    wanted_occasions = TRIP_OCCASIONS.get(trip.trip_type, set())
    already = {wi.id for _, wi in await _trip_items(session, trip.id)}
    pool = [i for i in await outfits_svc.available_items(session, user_id) if i.id not in already]

    def rank(it: WardrobeItem) -> tuple:
        return (bool(wanted_occasions & set(it.occasions)),
                trip.trip_type == "wedding" and it.category == "ethnic_wear", it.is_favorite, it.wear_count, -it.id)

    by_slot: dict[str, list[WardrobeItem]] = {}
    for it in sorted(pool, key=rank, reverse=True):
        by_slot.setdefault(wardrobe_svc.slot_for(it.category), []).append(it)
    chosen: list[PackSuggestion] = []
    shortfall: dict[str, int] = {}
    for slot, n in targets.items():
        picks = by_slot.get(slot, [])[:n]
        for it in picks:
            matched = sorted(wanted_occasions & set(it.occasions))
            if matched:
                reason = f"tagged for {', '.join(matched)}"
            elif it.is_favorite:
                reason = "one of your favourites"
            elif it.wear_count:
                reason = f"a proven piece (worn {it.wear_count}x)"
            else:
                reason = "rounds out the packing list"
            chosen.append(PackSuggestion(item=wardrobe_svc.item_out(it), slot=slot, reason=reason))
        if len(picks) < n:
            shortfall[slot] = n - len(picks)
    return PackListOut(trip_id=trip.id, days=days, targets=targets, items=chosen, shortfall=shortfall)


# ------------------------------------------------------------------ weather
async def weather_suggestion(session: AsyncSession, user_id: int, city: str, day: date, *,
                             occasion: str | None = None, limit: int = 3) -> WeatherSuggestionOut:
    forecast = await weather.get_forecast(city, day)
    season = season_for(day)
    rules: list[str] = []
    require_outerwear = exclude_outerwear = False
    avoid: list[str] = []
    if forecast is not None:
        if forecast.get("is_cold") or forecast.get("is_snowy"):
            require_outerwear = True
            season = "winter"
            rules.append(f"Cold ({forecast['temp_min_c']}°C low): a jacket or coat is required")
        elif forecast.get("is_hot"):
            exclude_outerwear = True
            season = "summer"
            avoid.extend(HEAT_AVOID_MATERIALS)
            rules.append(f"Hot ({forecast['temp_max_c']}°C high): skipping layers and heavy fabrics")
        if forecast.get("is_rainy"):
            avoid.extend(RAIN_AVOID_MATERIALS)
            rules.append("Rain expected: avoiding suede, silk and other delicate materials")
            if season != "winter":
                season = "monsoon"
    else:
        rules.append(f"No forecast available; using typical {season} weather")
        if season == "winter":
            require_outerwear = True
    items = await outfits_svc.available_items(session, user_id)
    combos = outfits_svc.build_combinations(
        items, occasion=occasion.lower() if occasion else None, season=season, require_outerwear=require_outerwear,
        exclude_outerwear=exclude_outerwear, avoid_materials=dict.fromkeys(avoid), limit=limit)
    return WeatherSuggestionOut(city=city, date=day, forecast=forecast, season=season, rules=rules,
                                suggestions=[outfits_svc.combination_out(c) for c in combos])

