"""Create notifications, honouring per-type preferences and fanning out to realtime/email/push."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.redis import get_redis
from app.db.models.identity import BlockedUser
from app.db.models.notifications import Notification, NotificationPreference
from app.tasks.queue import enqueue

log = get_logger(__name__)

# Email is opt-in except for these transactional types.
_EMAIL_BY_DEFAULT = {"payment_update", "payout_update", "subscription", "booking"}


async def notify(
    session: AsyncSession,
    *,
    user_id: int,
    type: str,
    title: str,
    body: str | None = None,
    data: dict[str, Any] | None = None,
    actor_id: int | None = None,
) -> Notification | None:
    if actor_id is not None and actor_id == user_id:
        return None
    if actor_id is not None:
        blocked = (
            await session.execute(
                select(BlockedUser).where(BlockedUser.blocker_id == user_id, BlockedUser.blocked_id == actor_id)
            )
        ).first()
        if blocked:
            return None
    pref = await session.get(NotificationPreference, (user_id, type))
    in_app = pref.in_app if pref else True
    email = pref.email if pref else type in _EMAIL_BY_DEFAULT
    push = pref.push if pref else True

    note: Notification | None = None
    if in_app:
        note = Notification(user_id=user_id, actor_id=actor_id, type=type, title=title, body=body, data=data or {})
        session.add(note)
        await session.flush()
        try:
            await get_redis().publish(
                f"user:{user_id}:events",
                json.dumps({"event": "notification", "id": note.id, "type": type, "title": title}),
            )
        except Exception:
            log.debug("notify_realtime_publish_failed", user_id=user_id)
    if email:
        enqueue("notifications.send_email", user_id, title, body or "")
    if push:
        enqueue("notifications.send_push", user_id, title, body or "", data or {})
    return note
