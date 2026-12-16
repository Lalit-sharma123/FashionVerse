"""Read side of notifications for the recipient: feed, read state, preferences and push devices.

Notifications are *created* through `app.services.notifications.notify`; this module only lets a user
manage their own.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFound
from app.core.security import utcnow
from app.db.models.identity import User, UserProfile
from app.db.models.notifications import NOTIFICATION_TYPES, Notification, NotificationPreference, PushDevice
from app.schemas.common import CursorPage, decode_cursor, encode_cursor
from app.schemas.notifications import NotificationPreferenceItem
from app.services.notifications import _EMAIL_BY_DEFAULT


def _out(n: Notification, actor: tuple | None) -> dict[str, Any]:
    return {
        "id": n.id, "type": n.type, "title": n.title, "body": n.body, "data": n.data or {},
        "actor": ({"id": actor[0], "username": actor[1], "display_name": actor[2], "avatar_url": actor[3]}
                  if actor and actor[0] is not None else None),
        "read": n.read_at is not None, "read_at": n.read_at, "created_at": n.created_at,
    }


async def list_notifications(
    session: AsyncSession, user_id: int, *, cursor: str | None, limit: int, unread_only: bool, type: str | None
) -> CursorPage[dict]:
    stmt = (
        select(Notification, User.id, User.username, UserProfile.display_name, UserProfile.avatar_url)
        .outerjoin(User, (User.id == Notification.actor_id) & User.deleted_at.is_(None))
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(Notification.user_id == user_id)
    )
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    if type:
        stmt = stmt.where(Notification.type == type)
    pos = decode_cursor(cursor)
    if pos:
        stmt = stmt.where(tuple_(Notification.created_at, Notification.id) < (pos["t"], int(pos["i"])))
    rows = (
        await session.execute(stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1))
    ).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [_out(r[0], tuple(r[1:])) for r in rows]
    next_cursor = encode_cursor(t=rows[-1][0].created_at, i=rows[-1][0].id) if has_more and rows else None
    return CursorPage(items=items, next_cursor=next_cursor)


async def unread_count(session: AsyncSession, user_id: int) -> int:
    return (
        await session.execute(
            select(func.count()).select_from(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        )
    ).scalar_one()


async def _own(session: AsyncSession, user_id: int, notification_id: int) -> Notification:
    note = await session.get(Notification, notification_id)
    if note is None or note.user_id != user_id:
        raise NotFound("Notification not found")
    return note


async def mark_read(session: AsyncSession, user_id: int, notification_id: int) -> dict[str, Any]:
    note = await _own(session, user_id, notification_id)
    if note.read_at is None:
        note.read_at = utcnow()
        await session.flush()
    return _out(note, None)


async def mark_all_read(session: AsyncSession, user_id: int) -> int:
    result = await session.execute(
        update(Notification).where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    return result.rowcount or 0


async def delete_notification(session: AsyncSession, user_id: int, notification_id: int) -> None:
    note = await _own(session, user_id, notification_id)
    await session.delete(note)
    await session.flush()


# ---------------------------------------------------------------- preferences
def default_preference(type_: str) -> dict[str, Any]:
    return {"type": type_, "in_app": True, "email": type_ in _EMAIL_BY_DEFAULT, "push": True}


async def get_preferences(session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    stored = {
        p.type: p
        for p in (
            await session.execute(select(NotificationPreference).where(NotificationPreference.user_id == user_id))
        ).scalars()
    }
    out = []
    for t in NOTIFICATION_TYPES:
        p = stored.get(t)
        out.append({"type": t, "in_app": p.in_app, "email": p.email, "push": p.push} if p else default_preference(t))
    return out


async def update_preferences(
    session: AsyncSession, user_id: int, items: list[NotificationPreferenceItem]
) -> list[dict[str, Any]]:
    by_type = {i.type: i for i in items}  # last entry per type wins
    stmt = pg_insert(NotificationPreference).values(
        [{"user_id": user_id, "type": i.type, "in_app": i.in_app, "email": i.email, "push": i.push}
         for i in by_type.values()]
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["user_id", "type"],
            set_={"in_app": stmt.excluded.in_app, "email": stmt.excluded.email, "push": stmt.excluded.push},
        )
    )
    await session.flush()
    return await get_preferences(session, user_id)


# ---------------------------------------------------------------- push devices
async def register_push_device(session: AsyncSession, user_id: int, token: str, platform: str) -> PushDevice:
    """Register (or re-bind) a device token. A token moves to the latest signed-in user of that device."""
    stmt = pg_insert(PushDevice).values(user_id=user_id, token=token, platform=platform)
    device_id = (
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["token"],
                set_={"user_id": user_id, "platform": platform, "updated_at": func.now()},
            ).returning(PushDevice.id)
        )
    ).scalar_one()
    device = await session.get(PushDevice, device_id, populate_existing=True)
    return device  # type: ignore[return-value]


async def unregister_push_device(session: AsyncSession, user_id: int, token: str) -> None:
    result = await session.execute(delete(PushDevice).where(PushDevice.user_id == user_id, PushDevice.token == token))
    if not result.rowcount:
        raise NotFound("Device not registered")
