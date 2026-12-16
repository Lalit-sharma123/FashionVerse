"""Stylist profiles, discovery, portfolio, services and availability management."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import UploadFile
from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, NotFound
from app.core.security import utcnow
from app.db.models.identity import BlockedUser, User, UserProfile
from app.db.models.stylists import (
    BookingReview,
    StylingService,
    Stylist,
    StylistAvailabilityException,
    StylistAvailabilityRule,
    StylistPortfolioItem,
)
from app.integrations import storage
from app.schemas.stylists import (
    AvailabilityExceptionIn,
    AvailabilityRuleIn,
    PortfolioItemUpdate,
    ServiceCreate,
    ServiceUpdate,
    StylistUpsert,
)
from app.services.availability import compute_slots
from app.services.text_moderation import moderate_text

MAX_PORTFOLIO_ITEMS = 60
MAX_SERVICES = 30


# ---------------------------------------------------------------- helpers
async def blocked_between(session: AsyncSession, a: int, b: int) -> bool:
    stmt = select(exists().where(or_(
        and_(BlockedUser.blocker_id == a, BlockedUser.blocked_id == b),
        and_(BlockedUser.blocker_id == b, BlockedUser.blocked_id == a),
    )))
    return bool((await session.execute(stmt)).scalar())


def _active_user_clause():
    return and_(User.deleted_at.is_(None), User.status == "active")


async def get_stylist(session: AsyncSession, user_id: int, *, lock: bool = False) -> Stylist:
    stmt = select(Stylist).where(Stylist.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update()
    stylist = (await session.execute(stmt)).scalar_one_or_none()
    if stylist is None:
        raise NotFound("Stylist profile not found")
    return stylist


async def get_public_stylist(session: AsyncSession, user_id: int, viewer_id: int | None) -> tuple[Stylist, User]:
    row = (
        await session.execute(
            select(Stylist, User).join(User, User.id == Stylist.user_id)
            .where(Stylist.user_id == user_id, _active_user_clause())
        )
    ).first()
    if row is None or (viewer_id is not None and viewer_id != user_id
                       and await blocked_between(session, viewer_id, user_id)):
        raise NotFound("Stylist not found")
    return row[0], row[1]


def _check_text(*values: str | None) -> None:
    for value in values:
        if value and not moderate_text(value).allowed:
            raise BadRequest("This text breaks our community guidelines", code="content_blocked")


# ---------------------------------------------------------------- profile
async def upsert_profile(session: AsyncSession, user: User, data: StylistUpsert) -> Stylist:
    _check_text(data.headline, data.bio)
    stylist = (
        await session.execute(select(Stylist).where(Stylist.user_id == user.id).with_for_update())
    ).scalar_one_or_none()
    values = data.model_dump()
    if stylist is None:
        stylist = Stylist(user_id=user.id, **values)
        session.add(stylist)
    else:
        for key, value in values.items():
            setattr(stylist, key, value)
    stylist.is_verified = user.is_verified
    await session.flush()
    await session.refresh(stylist)
    return stylist


async def discover(
    session: AsyncSession, *, viewer_id: int | None, specialization: str | None, city: str | None,
    mode: str | None, min_price: int | None, max_price: int | None, min_rating: float | None,
    language: str | None, verified: bool | None, sort: str, limit: int, offset: int,
) -> tuple[list[dict[str, Any]], int]:
    min_price_sq = (
        select(func.min(StylingService.price_paise))
        .where(StylingService.stylist_id == Stylist.user_id, StylingService.is_active.is_(True),
               StylingService.deleted_at.is_(None))
        .correlate(Stylist).scalar_subquery()
    )
    conditions: list[Any] = [_active_user_clause()]
    if specialization:
        conditions.append(Stylist.specializations.any(specialization))
    if language:
        conditions.append(Stylist.languages.any(language))
    if city:
        conditions.append(func.lower(Stylist.city) == city.strip().lower())
    if mode == "online":
        conditions.append(Stylist.offers_online.is_(True))
    elif mode == "in_person":
        conditions.append(Stylist.offers_in_person.is_(True))
    if min_rating is not None:
        conditions.append(Stylist.rating_avg >= min_rating)
    if verified is not None:
        conditions.append(User.is_verified.is_(verified))
    if min_price is not None or max_price is not None:
        price_conds = [StylingService.stylist_id == Stylist.user_id, StylingService.is_active.is_(True),
                       StylingService.deleted_at.is_(None)]
        if min_price is not None:
            price_conds.append(StylingService.price_paise >= min_price)
        if max_price is not None:
            price_conds.append(StylingService.price_paise <= max_price)
        conditions.append(exists().where(*price_conds))
    if viewer_id is not None:
        conditions.append(~exists().where(or_(
            and_(BlockedUser.blocker_id == viewer_id, BlockedUser.blocked_id == Stylist.user_id),
            and_(BlockedUser.blocker_id == Stylist.user_id, BlockedUser.blocked_id == viewer_id),
        )))

    base = select(Stylist).join(User, User.id == Stylist.user_id).where(*conditions)
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()

    order: list[Any]
    if sort == "price":
        order = [min_price_sq.asc().nulls_last(), Stylist.rating_avg.desc()]
    elif sort == "experience":
        order = [Stylist.experience_years.desc(), Stylist.rating_avg.desc()]
    elif sort == "newest":
        order = [Stylist.created_at.desc()]
    else:
        order = [Stylist.rating_avg.desc(), Stylist.rating_count.desc()]
    rows = (
        await session.execute(
            select(Stylist, User.username, User.is_verified, UserProfile.display_name, UserProfile.avatar_url,
                   min_price_sq.label("min_price"))
            .join(User, User.id == Stylist.user_id)
            .outerjoin(UserProfile, UserProfile.user_id == Stylist.user_id)
            .where(*conditions)
            .order_by(*order, Stylist.user_id)
            .limit(limit).offset(offset)
        )
    ).all()
    items = [
        {
            "user_id": s.user_id, "username": username, "display_name": display_name, "avatar_url": avatar_url,
            "headline": s.headline, "specializations": s.specializations, "experience_years": s.experience_years,
            "city": s.city, "country": s.country, "offers_online": s.offers_online,
            "offers_in_person": s.offers_in_person, "rating_avg": s.rating_avg, "rating_count": s.rating_count,
            "completed_bookings": s.completed_bookings, "is_verified": is_verified,
            "is_accepting_bookings": s.is_accepting_bookings, "min_price_paise": min_price,
        }
        for s, username, is_verified, display_name, avatar_url, min_price in rows
    ]
    return items, int(total)


async def review_summary(session: AsyncSession, stylist: Stylist, *, recent: int = 5) -> dict[str, Any]:
    dist_rows = (
        await session.execute(
            select(BookingReview.rating, func.count()).where(BookingReview.stylist_id == stylist.user_id)
            .group_by(BookingReview.rating)
        )
    ).all()
    distribution = {i: 0 for i in range(1, 6)}
    for rating, count in dist_rows:
        distribution[int(rating)] = int(count)
    return {
        "rating_avg": stylist.rating_avg, "rating_count": stylist.rating_count, "distribution": distribution,
        "recent": await list_reviews(session, stylist.user_id, limit=recent, offset=0),
    }


async def list_reviews(session: AsyncSession, stylist_id: int, *, limit: int, offset: int) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(BookingReview, User.username).outerjoin(User, User.id == BookingReview.customer_id)
            .where(BookingReview.stylist_id == stylist_id)
            .order_by(BookingReview.created_at.desc(), BookingReview.id.desc()).limit(limit).offset(offset)
        )
    ).all()
    return [
        {"id": r.id, "booking_id": r.booking_id, "customer_id": r.customer_id, "customer_username": username,
         "rating": r.rating, "comment": r.comment, "stylist_reply": r.stylist_reply, "replied_at": r.replied_at,
         "created_at": r.created_at}
        for r, username in rows
    ]


async def detail(session: AsyncSession, user_id: int, viewer_id: int | None) -> dict[str, Any]:
    stylist, user = await get_public_stylist(session, user_id, viewer_id)
    profile = await session.get(UserProfile, user_id)
    services = (
        await session.execute(
            select(StylingService).where(StylingService.stylist_id == user_id, StylingService.is_active.is_(True),
                                         StylingService.deleted_at.is_(None))
            .order_by(StylingService.price_paise, StylingService.id)
        )
    ).scalars().all()
    stylist.is_verified = user.is_verified
    return {
        "profile": stylist, "username": user.username,
        "display_name": profile.display_name if profile else None,
        "avatar_url": profile.avatar_url if profile else None,
        "services": services,
        "portfolio": await list_portfolio(session, user_id),
        "reviews": await review_summary(session, stylist),
    }


# ---------------------------------------------------------------- portfolio
async def list_portfolio(session: AsyncSession, stylist_id: int) -> list[StylistPortfolioItem]:
    return list((
        await session.execute(
            select(StylistPortfolioItem).where(StylistPortfolioItem.stylist_id == stylist_id)
            .order_by(StylistPortfolioItem.position, StylistPortfolioItem.id)
        )
    ).scalars().all())


async def add_portfolio_item(
    session: AsyncSession, stylist_id: int, *, title: str, description: str | None, image: UploadFile,
) -> StylistPortfolioItem:
    stylist = await get_stylist(session, stylist_id, lock=True)
    title = title.strip()
    if not 1 <= len(title) <= 120:
        raise BadRequest("Title must be 1-120 characters")
    if description is not None and len(description) > 2000:
        raise BadRequest("Description must be at most 2000 characters")
    _check_text(title, description)
    count = (
        await session.execute(
            select(func.count()).select_from(StylistPortfolioItem)
            .where(StylistPortfolioItem.stylist_id == stylist.user_id)
        )
    ).scalar_one()
    if count >= MAX_PORTFOLIO_ITEMS:
        raise Conflict(f"A portfolio can hold at most {MAX_PORTFOLIO_ITEMS} items")
    stored = await storage.save_image(image, folder="stylist-portfolio", owner_id=stylist.user_id)
    item = StylistPortfolioItem(stylist_id=stylist.user_id, title=title, description=description,
                                image_url=stored.url, image_key=stored.key, position=int(count))
    session.add(item)
    await session.flush()
    await session.refresh(item)
    return item


async def _own_portfolio_item(session: AsyncSession, stylist_id: int, item_id: int) -> StylistPortfolioItem:
    item = await session.get(StylistPortfolioItem, item_id)
    if item is None or item.stylist_id != stylist_id:
        raise NotFound("Portfolio item not found")
    return item


async def update_portfolio_item(
    session: AsyncSession, stylist_id: int, item_id: int, data: PortfolioItemUpdate,
) -> StylistPortfolioItem:
    item = await _own_portfolio_item(session, stylist_id, item_id)
    changes = data.model_dump(exclude_unset=True)
    _check_text(changes.get("title"), changes.get("description"))
    for key, value in changes.items():
        if key == "title" and value is None:
            continue
        setattr(item, key, value)
    await session.flush()
    await session.refresh(item)
    return item


async def delete_portfolio_item(session: AsyncSession, stylist_id: int, item_id: int) -> None:
    item = await _own_portfolio_item(session, stylist_id, item_id)
    key = item.image_key
    await session.delete(item)
    await session.flush()
    if key:
        try:
            await storage.delete(key)
        except Exception:  # orphaned media is cleaned up by storage lifecycle rules
            pass


# ---------------------------------------------------------------- services
def _check_service_mode(stylist: Stylist, mode: str) -> None:
    if mode in ("online", "both") and not stylist.offers_online:
        raise BadRequest("Enable online sessions on your profile to offer an online service")
    if mode in ("in_person", "both") and not stylist.offers_in_person:
        raise BadRequest("Enable in-person sessions on your profile to offer an in-person service")


async def list_own_services(session: AsyncSession, stylist_id: int) -> list[StylingService]:
    await get_stylist(session, stylist_id)
    return list((
        await session.execute(
            select(StylingService).where(StylingService.stylist_id == stylist_id, StylingService.deleted_at.is_(None))
            .order_by(StylingService.created_at, StylingService.id)
        )
    ).scalars().all())


async def create_service(session: AsyncSession, stylist_id: int, data: ServiceCreate) -> StylingService:
    stylist = await get_stylist(session, stylist_id, lock=True)
    _check_service_mode(stylist, data.mode)
    _check_text(data.title, data.description)
    count = (
        await session.execute(
            select(func.count()).select_from(StylingService)
            .where(StylingService.stylist_id == stylist_id, StylingService.deleted_at.is_(None))
        )
    ).scalar_one()
    if count >= MAX_SERVICES:
        raise Conflict(f"You can offer at most {MAX_SERVICES} services")
    service = StylingService(stylist_id=stylist_id, **data.model_dump())
    session.add(service)
    await session.flush()
    await session.refresh(service)
    return service


async def get_own_service(session: AsyncSession, stylist_id: int, service_id: int) -> StylingService:
    service = await session.get(StylingService, service_id)
    if service is None or service.deleted_at is not None or service.stylist_id != stylist_id:
        raise NotFound("Service not found")
    return service


async def update_service(
    session: AsyncSession, stylist_id: int, service_id: int, data: ServiceUpdate,
) -> StylingService:
    service = await get_own_service(session, stylist_id, service_id)
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None or k == "description"}
    if "mode" in changes:
        _check_service_mode(await get_stylist(session, stylist_id), changes["mode"])
    _check_text(changes.get("title"), changes.get("description"))
    # Existing bookings keep their snapshot price/duration; changes apply to new bookings only.
    for key, value in changes.items():
        setattr(service, key, value)
    await session.flush()
    await session.refresh(service)
    return service


async def delete_service(session: AsyncSession, stylist_id: int, service_id: int) -> None:
    service = await get_own_service(session, stylist_id, service_id)
    service.deleted_at = utcnow()
    service.is_active = False
    await session.flush()


# ---------------------------------------------------------------- availability
async def get_availability(session: AsyncSession, stylist_id: int) -> dict[str, Any]:
    stylist = await get_stylist(session, stylist_id)
    rules = (
        await session.execute(
            select(StylistAvailabilityRule).where(StylistAvailabilityRule.stylist_id == stylist_id)
            .order_by(StylistAvailabilityRule.weekday, StylistAvailabilityRule.start_time)
        )
    ).scalars().all()
    return {"timezone": stylist.timezone, "rules": rules,
            "exceptions": await list_exceptions(session, stylist_id, from_date=None)}


async def replace_rules(session: AsyncSession, stylist_id: int, rules: list[AvailabilityRuleIn]) -> dict[str, Any]:
    await get_stylist(session, stylist_id, lock=True)
    by_day: dict[int, list[AvailabilityRuleIn]] = {}
    for rule in rules:
        by_day.setdefault(rule.weekday, []).append(rule)
    for weekday, day_rules in by_day.items():
        day_rules.sort(key=lambda r: r.start_time)
        for prev, nxt in zip(day_rules, day_rules[1:], strict=False):
            if nxt.start_time < prev.end_time:
                raise BadRequest("Availability windows on the same day must not overlap",
                                 code="overlapping_windows", details={"weekday": weekday})
    await session.execute(delete(StylistAvailabilityRule).where(StylistAvailabilityRule.stylist_id == stylist_id))
    session.add_all(
        StylistAvailabilityRule(stylist_id=stylist_id, weekday=r.weekday, start_time=r.start_time, end_time=r.end_time)
        for r in rules
    )
    await session.flush()
    return await get_availability(session, stylist_id)


async def list_exceptions(
    session: AsyncSession, stylist_id: int, *, from_date: date | None,
) -> list[StylistAvailabilityException]:
    stmt = select(StylistAvailabilityException).where(StylistAvailabilityException.stylist_id == stylist_id)
    if from_date is not None:
        stmt = stmt.where(StylistAvailabilityException.date >= from_date)
    stmt = stmt.order_by(StylistAvailabilityException.date, StylistAvailabilityException.start_time.nulls_first())
    return list((await session.execute(stmt)).scalars().all())


async def add_exception(
    session: AsyncSession, stylist_id: int, data: AvailabilityExceptionIn,
) -> StylistAvailabilityException:
    await get_stylist(session, stylist_id, lock=True)
    if data.date < (utcnow() - timedelta(days=1)).date():
        raise BadRequest("Exceptions cannot be added for past dates")
    existing = await list_exceptions(session, stylist_id, from_date=data.date)
    for e in existing:
        if e.date != data.date:
            break
        if e.start_time is None and data.start_time is None:
            raise Conflict("An all-day exception already exists for this date")
        if (e.start_time is not None and data.start_time is not None and data.end_time is not None
                and e.end_time is not None and data.start_time < e.end_time and data.end_time > e.start_time):
            raise Conflict("This window overlaps another exception on the same date")
    exc = StylistAvailabilityException(stylist_id=stylist_id, **data.model_dump())
    session.add(exc)
    await session.flush()
    await session.refresh(exc)
    return exc


async def delete_exception(session: AsyncSession, stylist_id: int, exception_id: int) -> None:
    exc = await session.get(StylistAvailabilityException, exception_id)
    if exc is None or exc.stylist_id != stylist_id:
        raise NotFound("Exception not found")
    await session.delete(exc)
    await session.flush()


async def slots(
    session: AsyncSession, stylist_id: int, service_id: int, day: date, viewer_id: int | None,
    *, now: datetime | None = None,
) -> dict[str, Any]:
    stylist, _ = await get_public_stylist(session, stylist_id, viewer_id)
    service = await session.get(StylingService, service_id)
    if (service is None or service.stylist_id != stylist_id or service.deleted_at is not None
            or not service.is_active):
        raise NotFound("Service not found")
    found = []
    if stylist.is_accepting_bookings:
        found = await compute_slots(session, stylist, service, day, now or utcnow())
    tz = ZoneInfo(stylist.timezone)
    return {
        "stylist_id": stylist_id, "service_id": service_id, "date": day, "timezone": stylist.timezone,
        "duration_minutes": service.duration_minutes,
        "slots": [{"start_at": s.start, "end_at": s.end, "local_start": s.start.astimezone(tz),
                   "local_end": s.end.astimezone(tz)} for s in found],
    }
