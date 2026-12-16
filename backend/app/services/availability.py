"""Stylist availability and bookable-slot computation.

Weekly rules and date exceptions are wall-clock times in the stylist's IANA timezone. Slots are the
service's duration long and start on a 15-minute local grid. A slot is free when it lies inside an
available window, outside every blocked exception window, does not overlap a slot-blocking booking
(confirmed/completed/no_show/disputed, or pending_payment whose hold has not expired), is at least
`booking.min_notice_hours` away and no further than `booking.max_advance_days` ahead.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict
from app.db.models.stylists import (
    SLOT_BLOCKING_STATUSES,
    Booking,
    StylingService,
    Stylist,
    StylistAvailabilityException,
    StylistAvailabilityRule,
)
from app.services.platform_settings import get_setting

GRID = timedelta(minutes=15)


@dataclass(frozen=True)
class Slot:
    start: datetime  # UTC
    end: datetime  # UTC


def _local(day: date, t: time, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, t, tzinfo=tz)


def _ceil_to_grid(local_dt: datetime) -> datetime:
    """Round a local wall-clock time up to the next 15-minute boundary."""
    minute_of_day = local_dt.hour * 60 + local_dt.minute
    extra = (-minute_of_day) % 15
    if extra == 0 and local_dt.second == 0 and local_dt.microsecond == 0:
        return local_dt
    if extra == 0:
        extra = 15
    return local_dt.replace(second=0, microsecond=0) + timedelta(minutes=extra)


def blocking_booking_clause(now: datetime):
    return or_(
        Booking.status.in_(SLOT_BLOCKING_STATUSES),
        and_(Booking.status == "pending_payment", Booking.hold_expires_at > now),
    )


async def has_conflict(
    session: AsyncSession, stylist_id: int, start: datetime, end: datetime, now: datetime, *,
    exclude_booking_id: int | None = None,
) -> bool:
    stmt = select(
        exists().where(
            Booking.stylist_id == stylist_id, Booking.start_at < end, Booking.end_at > start,
            blocking_booking_clause(now),
            *([Booking.id != exclude_booking_id] if exclude_booking_id is not None else []),
        )
    )
    return bool((await session.execute(stmt)).scalar())


def _overlaps(start: datetime, end: datetime, intervals: Iterable[tuple[datetime, datetime]]) -> bool:
    return any(start < b_end and end > b_start for b_start, b_end in intervals)


async def compute_slots(
    session: AsyncSession, stylist: Stylist, service: StylingService, day: date, now: datetime, *,
    exclude_booking_id: int | None = None, enforce_notice: bool = True,
) -> list[Slot]:
    tz = ZoneInfo(stylist.timezone)
    duration = timedelta(minutes=service.duration_minutes)

    rules = (
        await session.execute(
            select(StylistAvailabilityRule).where(StylistAvailabilityRule.stylist_id == stylist.user_id,
                                                  StylistAvailabilityRule.weekday == day.weekday())
        )
    ).scalars().all()
    exceptions = (
        await session.execute(
            select(StylistAvailabilityException).where(StylistAvailabilityException.stylist_id == stylist.user_id,
                                                       StylistAvailabilityException.date == day)
        )
    ).scalars().all()
    if any(e.is_unavailable and e.start_time is None for e in exceptions):
        return []

    windows = [(r.start_time, r.end_time) for r in rules]
    windows += [(e.start_time, e.end_time) for e in exceptions if not e.is_unavailable]
    blocked = [
        (_local(day, e.start_time, tz).astimezone(UTC), _local(day, e.end_time, tz).astimezone(UTC))
        for e in exceptions if e.is_unavailable and e.start_time is not None and e.end_time is not None
    ]
    if not windows:
        return []

    day_start = _local(day, time(0), tz).astimezone(UTC)
    day_end = _local(day + timedelta(days=1), time(0), tz).astimezone(UTC)
    busy = (
        await session.execute(
            select(Booking.start_at, Booking.end_at).where(
                Booking.stylist_id == stylist.user_id, Booking.start_at < day_end + duration,
                Booking.end_at > day_start, blocking_booking_clause(now),
                *([Booking.id != exclude_booking_id] if exclude_booking_id is not None else []),
            )
        )
    ).all()
    blocked += [(s, e) for s, e in busy]

    earliest = now
    if enforce_notice:
        earliest = now + timedelta(hours=int(await get_setting(session, "booking.min_notice_hours")))
    latest = now + timedelta(days=int(await get_setting(session, "booking.max_advance_days")))

    starts: set[datetime] = set()
    for w_start, w_end in windows:
        cursor = _ceil_to_grid(_local(day, w_start, tz)).astimezone(UTC)
        end_utc = _local(day, w_end, tz).astimezone(UTC)
        while cursor + duration <= end_utc:
            if cursor >= earliest and cursor <= latest and not _overlaps(cursor, cursor + duration, blocked):
                starts.add(cursor)
            cursor += GRID
    return [Slot(s, s + duration) for s in sorted(starts)]


async def validate_slot(
    session: AsyncSession, stylist: Stylist, service: StylingService, start_at: datetime, now: datetime,
) -> Slot:
    """Raise unless `start_at` is a currently bookable slot for this service. Returns the slot."""
    start_utc = start_at.astimezone(UTC)
    end_utc = start_utc + timedelta(minutes=service.duration_minutes)
    if start_utc <= now:
        raise BadRequest("That time is in the past", code="slot_in_past")
    local_day = start_utc.astimezone(ZoneInfo(stylist.timezone)).date()
    slots = await compute_slots(session, stylist, service, local_day, now)
    if any(s.start == start_utc for s in slots):
        return Slot(start_utc, end_utc)
    if await has_conflict(session, stylist.user_id, start_utc, end_utc, now):
        raise Conflict("That slot has just been booked. Please pick another time.", code="slot_taken")
    raise BadRequest("The stylist is not available at that time", code="slot_unavailable")
