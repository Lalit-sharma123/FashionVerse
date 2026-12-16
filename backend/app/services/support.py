"""Support tickets: user-facing threads plus staff assignment, internal notes and status workflow."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Conflict, NotFound
from app.core.rate_limit import hit
from app.db.models.moderation import SupportTicket, SupportTicketMessage
from app.services.notifications import notify

STAFF = "support:handle"


async def create_ticket(session: AsyncSession, user_id: int, subject: str, category: str, message: str) -> SupportTicket:
    await hit(f"tickets:{user_id}", limit=10, window_seconds=86_400)
    priority = "high" if category in ("payments", "payouts", "safety") else "normal"
    ticket = SupportTicket(user_id=user_id, subject=subject, category=category, priority=priority)
    session.add(ticket)
    await session.flush()
    session.add(SupportTicketMessage(ticket_id=ticket.id, author_id=user_id, body=message))
    await session.flush()
    return ticket


async def get_ticket(session: AsyncSession, ticket_id: int, user_id: int, permissions: set[str]) -> SupportTicket:
    ticket = await session.get(SupportTicket, ticket_id)
    if ticket is None or (ticket.user_id != user_id and STAFF not in permissions):
        raise NotFound("Ticket not found")
    return ticket


async def messages(session: AsyncSession, ticket: SupportTicket, *, include_internal: bool) -> list[SupportTicketMessage]:
    stmt = select(SupportTicketMessage).where(SupportTicketMessage.ticket_id == ticket.id)
    if not include_internal:
        stmt = stmt.where(SupportTicketMessage.is_internal.is_(False))
    return list((await session.execute(stmt.order_by(SupportTicketMessage.id))).scalars())


async def reply(session: AsyncSession, ticket: SupportTicket, author_id: int, body: str, *, is_staff: bool,
                is_internal: bool) -> SupportTicketMessage:
    if ticket.status == "closed":
        raise Conflict("Ticket is closed")
    msg = SupportTicketMessage(ticket_id=ticket.id, author_id=author_id, body=body, is_internal=is_staff and is_internal)
    session.add(msg)
    if is_staff and not msg.is_internal:
        ticket.status = "pending"  # awaiting the customer
        await notify(session, user_id=ticket.user_id, type="system", title=f"Support replied: {ticket.subject}",
                     data={"ticket_id": ticket.id}, actor_id=author_id)
    elif not is_staff:
        ticket.status = "open"
    await session.flush()
    return msg
