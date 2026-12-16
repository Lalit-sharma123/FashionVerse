"""Stylist marketplace: profiles, discovery, portfolio, services, availability, slots and the
stylist-side booking views."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, require_permissions
from app.schemas.bookings import BookingOut, DashboardOut
from app.schemas.common import Page
from app.schemas.stylists import (
    AvailabilityExceptionIn,
    AvailabilityExceptionOut,
    AvailabilityOut,
    AvailabilityReplace,
    PortfolioItemOut,
    PortfolioItemUpdate,
    ReviewOut,
    ServiceCreate,
    ServiceOut,
    ServiceUpdate,
    SlotsOut,
    StylistCard,
    StylistDetail,
    StylistOut,
    StylistUpsert,
)
from app.services import bookings as booking_svc
from app.services import stylists as svc

router = APIRouter(prefix="/stylists", tags=["stylists"])

StylistPrincipal = Annotated[CurrentUser, Depends(require_permissions("stylist:manage"))]


# ---------------------------------------------------------------- own profile
@router.post("/me", response_model=StylistOut)
async def upsert_me(body: StylistUpsert, principal: StylistPrincipal, db: DbSession):
    return await svc.upsert_profile(db, principal.user, body)


@router.get("/me", response_model=StylistOut)
async def get_me(principal: StylistPrincipal, db: DbSession):
    return await svc.get_stylist(db, principal.id)


@router.get("/me/dashboard", response_model=DashboardOut)
async def dashboard(principal: StylistPrincipal, db: DbSession):
    return await booking_svc.dashboard(db, principal.id)


@router.get("/me/bookings", response_model=Page[BookingOut])
async def my_stylist_bookings(
    principal: StylistPrincipal, db: DbSession, page: Pagination,
    scope: Literal["upcoming", "past"] | None = None,
    status_: Annotated[str | None, Query(alias="status", max_length=20)] = None,
) -> dict:
    items, total = await booking_svc.list_stylist_bookings(db, principal.id, scope=scope, status=status_,
                                                           limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


# ---------------------------------------------------------------- services
@router.get("/me/services", response_model=list[ServiceOut])
async def list_my_services(principal: StylistPrincipal, db: DbSession):
    return await svc.list_own_services(db, principal.id)


@router.post("/me/services", response_model=ServiceOut, status_code=status.HTTP_201_CREATED)
async def create_service(body: ServiceCreate, principal: StylistPrincipal, db: DbSession):
    return await svc.create_service(db, principal.id, body)


@router.patch("/me/services/{service_id}", response_model=ServiceOut)
async def update_service(service_id: int, body: ServiceUpdate, principal: StylistPrincipal, db: DbSession):
    return await svc.update_service(db, principal.id, service_id, body)


@router.delete("/me/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_service(service_id: int, principal: StylistPrincipal, db: DbSession) -> None:
    await svc.delete_service(db, principal.id, service_id)


# ---------------------------------------------------------------- portfolio
@router.post("/me/portfolio", response_model=PortfolioItemOut, status_code=status.HTTP_201_CREATED)
async def add_portfolio_item(
    principal: StylistPrincipal, db: DbSession,
    image: UploadFile = File(...),
    title: str = Form(..., max_length=120),
    description: str | None = Form(None, max_length=2000),
):
    return await svc.add_portfolio_item(db, principal.id, title=title, description=description, image=image)


@router.patch("/me/portfolio/{item_id}", response_model=PortfolioItemOut)
async def update_portfolio_item(item_id: int, body: PortfolioItemUpdate, principal: StylistPrincipal, db: DbSession):
    return await svc.update_portfolio_item(db, principal.id, item_id, body)


@router.delete("/me/portfolio/{item_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_portfolio_item(item_id: int, principal: StylistPrincipal, db: DbSession) -> None:
    await svc.delete_portfolio_item(db, principal.id, item_id)


# ---------------------------------------------------------------- availability
@router.get("/me/availability", response_model=AvailabilityOut)
async def get_availability(principal: StylistPrincipal, db: DbSession):
    return await svc.get_availability(db, principal.id)


@router.put("/me/availability", response_model=AvailabilityOut)
async def replace_availability(body: AvailabilityReplace, principal: StylistPrincipal, db: DbSession):
    return await svc.replace_rules(db, principal.id, body.rules)


@router.get("/me/availability/exceptions", response_model=list[AvailabilityExceptionOut])
async def list_exceptions(principal: StylistPrincipal, db: DbSession, from_date: date | None = None):
    await svc.get_stylist(db, principal.id)
    return await svc.list_exceptions(db, principal.id, from_date=from_date)


@router.post("/me/availability/exceptions", response_model=AvailabilityExceptionOut,
             status_code=status.HTTP_201_CREATED)
async def add_exception(body: AvailabilityExceptionIn, principal: StylistPrincipal, db: DbSession):
    return await svc.add_exception(db, principal.id, body)


@router.delete("/me/availability/exceptions/{exception_id}", status_code=status.HTTP_204_NO_CONTENT,
               response_model=None)
async def delete_exception(exception_id: int, principal: StylistPrincipal, db: DbSession) -> None:
    await svc.delete_exception(db, principal.id, exception_id)


# ---------------------------------------------------------------- public
@router.get("", response_model=Page[StylistCard])
async def discover(
    principal: OptionalPrincipal, db: DbSession, page: Pagination,
    specialization: Annotated[str | None, Query(max_length=50)] = None,
    city: Annotated[str | None, Query(max_length=80)] = None,
    mode: Literal["online", "in_person"] | None = None,
    min_price_paise: Annotated[int | None, Query(ge=0)] = None,
    max_price_paise: Annotated[int | None, Query(ge=0)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    language: Annotated[str | None, Query(max_length=40)] = None,
    verified: bool | None = None,
    sort: Literal["rating", "price", "experience", "newest"] = "rating",
) -> dict:
    items, total = await svc.discover(
        db, viewer_id=principal.id if principal else None, specialization=specialization, city=city, mode=mode,
        min_price=min_price_paise, max_price=max_price_paise, min_rating=min_rating, language=language,
        verified=verified, sort=sort, limit=page.limit, offset=page.offset,
    )
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/{user_id}", response_model=StylistDetail)
async def get_stylist(user_id: int, principal: OptionalPrincipal, db: DbSession):
    return await svc.detail(db, user_id, principal.id if principal else None)


@router.get("/{user_id}/reviews", response_model=Page[ReviewOut])
async def stylist_reviews(user_id: int, principal: OptionalPrincipal, db: DbSession, page: Pagination) -> dict:
    stylist, _ = await svc.get_public_stylist(db, user_id, principal.id if principal else None)
    items = await svc.list_reviews(db, user_id, limit=page.limit, offset=page.offset)
    return {"items": items, "total": stylist.rating_count, "limit": page.limit, "offset": page.offset}


@router.get("/{user_id}/slots", response_model=SlotsOut)
async def stylist_slots(
    user_id: int, service_id: int, principal: OptionalPrincipal, db: DbSession,
    date_: Annotated[date, Query(alias="date", description="Local date in the stylist's timezone (YYYY-MM-DD)")],
):
    return await svc.slots(db, user_id, service_id, date_, principal.id if principal else None)
