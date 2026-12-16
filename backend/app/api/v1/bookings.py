"""Customer and stylist booking actions: book & pay, cancel, complete, no-show, reviews, disputes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, Pagination, Principal, require_permissions
from app.schemas.bookings import (
    BookingCheckout,
    BookingCreate,
    BookingOut,
    CancelRequest,
    DisputeCreate,
    DisputeOut,
    MeetingUpdate,
    ReviewCreate,
    ReviewReply,
)
from app.schemas.common import Page
from app.schemas.stylists import ReviewOut
from app.services import bookings as svc
from app.services.payments import checkout_payload

router = APIRouter(prefix="/bookings", tags=["bookings"])

Customer = Annotated[CurrentUser, Depends(require_permissions("bookings:create"))]
StylistPrincipal = Annotated[CurrentUser, Depends(require_permissions("stylist:manage"))]


@router.post("", response_model=BookingCheckout, status_code=status.HTTP_201_CREATED)
async def create_booking(body: BookingCreate, principal: Customer, db: DbSession) -> dict:
    booking, payment = await svc.create_booking(db, principal.user, body)
    return {"booking": booking, "checkout": checkout_payload(payment)}


@router.get("", response_model=Page[BookingOut])
async def my_bookings(
    principal: Principal, db: DbSession, page: Pagination,
    status_: Annotated[str | None, Query(alias="status", max_length=20)] = None,
) -> dict:
    items, total = await svc.list_customer_bookings(db, principal.id, status=status_, limit=page.limit,
                                                    offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/{booking_id}", response_model=BookingOut)
async def get_booking(booking_id: int, principal: Principal, db: DbSession):
    return await svc.get_booking(db, booking_id, principal.id)


@router.post("/{booking_id}/checkout")
async def checkout(booking_id: int, principal: Principal, db: DbSession) -> dict:
    """Re-open the payment checkout for a booking still holding its slot."""
    return await svc.checkout(db, booking_id, principal.id)


@router.post("/{booking_id}/meeting", response_model=BookingOut)
async def set_meeting(booking_id: int, body: MeetingUpdate, principal: StylistPrincipal, db: DbSession):
    return await svc.set_meeting(db, booking_id, principal.id, body)


@router.post("/{booking_id}/cancel", response_model=BookingOut)
async def cancel(booking_id: int, principal: Principal, db: DbSession, body: CancelRequest | None = None):
    return await svc.cancel_booking(db, booking_id, principal.id, body.reason if body else None)


@router.post("/{booking_id}/complete", response_model=BookingOut)
async def complete(booking_id: int, principal: StylistPrincipal, db: DbSession):
    return await svc.complete_booking(db, booking_id, principal.id)


@router.post("/{booking_id}/no-show", response_model=BookingOut)
async def no_show(booking_id: int, principal: StylistPrincipal, db: DbSession):
    return await svc.mark_no_show(db, booking_id, principal.id)


@router.post("/{booking_id}/confirm", response_model=BookingOut)
async def confirm(booking_id: int, principal: Principal, db: DbSession):
    """Customer confirms the session took place (completes it immediately once it has ended)."""
    return await svc.customer_confirm(db, booking_id, principal.id)


@router.post("/{booking_id}/review", response_model=ReviewOut, status_code=status.HTTP_201_CREATED)
async def review(booking_id: int, body: ReviewCreate, principal: Customer, db: DbSession):
    return await svc.create_review(db, booking_id, principal.id, body)


@router.post("/{booking_id}/review/reply", response_model=ReviewOut)
async def reply(booking_id: int, body: ReviewReply, principal: StylistPrincipal, db: DbSession):
    return await svc.reply_review(db, booking_id, principal.id, body.reply)


@router.post("/{booking_id}/dispute", response_model=DisputeOut, status_code=status.HTTP_201_CREATED)
async def dispute(booking_id: int, body: DisputeCreate, principal: Principal, db: DbSession):
    return await svc.open_dispute(db, booking_id, principal.id, body)
