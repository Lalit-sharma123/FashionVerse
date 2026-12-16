"""Support tickets (users) and the staff support queue."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, Pagination, Principal, require_permissions
from app.core.exceptions import NotFound
from app.db.models.identity import User
from app.db.models.moderation import SupportTicket
from app.schemas.admin import TicketCreate, TicketDetail, TicketMessageCreate, TicketMessageOut, TicketOut, TicketUpdate
from app.schemas.common import Page
from app.services import support as svc
from app.services.audit import audit

router = APIRouter(tags=["support"])
Staff = Annotated[CurrentUser, Depends(require_permissions("support:handle"))]


async def _detail(db, ticket: SupportTicket, *, include_internal: bool) -> TicketDetail:
    msgs = await svc.messages(db, ticket, include_internal=include_internal)
    return TicketDetail(**TicketOut.model_validate(ticket).model_dump(),
                        messages=[TicketMessageOut.model_validate(m) for m in msgs])


@router.post("/support/tickets", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
async def create_ticket(body: TicketCreate, principal: Principal, db: DbSession) -> TicketDetail:
    ticket = await svc.create_ticket(db, principal.id, body.subject, body.category, body.message)
    return await _detail(db, ticket, include_internal=False)


@router.get("/support/tickets", response_model=Page[TicketOut])
async def my_tickets(principal: Principal, db: DbSession, page: Pagination) -> dict:
    where = SupportTicket.user_id == principal.id
    total = (await db.execute(select(func.count()).select_from(SupportTicket).where(where))).scalar_one()
    items = (await db.execute(select(SupportTicket).where(where).order_by(SupportTicket.updated_at.desc())
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/support/tickets/{ticket_id}", response_model=TicketDetail)
async def get_ticket(ticket_id: int, principal: Principal, db: DbSession) -> TicketDetail:
    ticket = await svc.get_ticket(db, ticket_id, principal.id, principal.permissions)
    is_staff = svc.STAFF in principal.permissions
    return await _detail(db, ticket, include_internal=is_staff)


@router.post("/support/tickets/{ticket_id}/messages", response_model=TicketMessageOut, status_code=201)
async def reply(ticket_id: int, body: TicketMessageCreate, principal: Principal, db: DbSession):
    ticket = await svc.get_ticket(db, ticket_id, principal.id, principal.permissions)
    is_staff = svc.STAFF in principal.permissions and ticket.user_id != principal.id
    return await svc.reply(db, ticket, principal.id, body.body, is_staff=is_staff, is_internal=body.is_internal)


@router.get("/admin/support/tickets", response_model=Page[TicketOut])
async def queue(db: DbSession, principal: Staff, page: Pagination,
                status_: str | None = Query(None, alias="status"), priority: str | None = None,
                category: str | None = None, mine: bool = False) -> dict:
    filters = []
    if status_:
        filters.append(SupportTicket.status == status_)
    if priority:
        filters.append(SupportTicket.priority == priority)
    if category:
        filters.append(SupportTicket.category == category)
    if mine:
        filters.append(SupportTicket.assigned_to_id == principal.id)
    total = (await db.execute(select(func.count()).select_from(SupportTicket).where(*filters))).scalar_one()
    items = (await db.execute(select(SupportTicket).where(*filters)
                              .order_by(SupportTicket.priority.desc(), SupportTicket.created_at)
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.patch("/admin/support/tickets/{ticket_id}", response_model=TicketOut)
async def update_ticket(ticket_id: int, body: TicketUpdate, db: DbSession, principal: Staff) -> SupportTicket:
    ticket = await db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise NotFound("Ticket not found")
    changes = body.model_dump(exclude_unset=True)
    if "assigned_to_id" in changes and changes["assigned_to_id"] is not None:
        if await db.get(User, changes["assigned_to_id"]) is None:
            raise NotFound("Assignee not found")
    before = {k: getattr(ticket, k) for k in changes}
    for k, v in changes.items():
        setattr(ticket, k, v)
    await db.flush()
    await audit(db, actor_id=principal.id, action="support.ticket.update", entity_type="support_ticket",
                entity_id=ticket.id, before=before, after=changes)
    return ticket
