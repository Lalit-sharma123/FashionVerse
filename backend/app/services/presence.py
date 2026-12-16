"""Online presence and per-conversation focus, stored in Redis so every API replica sees the same state.

  presence:user:{id}            "1" with TTL, refreshed by WebSocket pings (online while it exists)
  presence:conns:{id}           number of open sockets for the user (TTL-guarded against crashed replicas)
  presence:focus:{id}:{conv}    the user has the conversation open on some device (suppresses push/in-app
                                notifications for new messages in it)
"""

from __future__ import annotations

from collections.abc import Iterable

from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.redis import get_redis
from app.db.models.identity import BlockedUser, UserPrivacySettings

log = get_logger(__name__)

PRESENCE_TTL_SECONDS = 60
_CONNS_TTL_SECONDS = PRESENCE_TTL_SECONDS * 3


def _online_key(user_id: int) -> str:
    return f"presence:user:{user_id}"


def _conns_key(user_id: int) -> str:
    return f"presence:conns:{user_id}"


def _focus_key(user_id: int, conversation_id: int) -> str:
    return f"presence:focus:{user_id}:{conversation_id}"


def user_channel(user_id: int) -> str:
    return f"user:{user_id}:events"


async def connect(user_id: int) -> None:
    r = get_redis()
    async with r.pipeline(transaction=True) as pipe:
        pipe.incr(_conns_key(user_id))
        pipe.expire(_conns_key(user_id), _CONNS_TTL_SECONDS)
        pipe.set(_online_key(user_id), "1", ex=PRESENCE_TTL_SECONDS)
        await pipe.execute()


async def refresh(user_id: int) -> None:
    r = get_redis()
    async with r.pipeline(transaction=True) as pipe:
        pipe.set(_online_key(user_id), "1", ex=PRESENCE_TTL_SECONDS)
        pipe.expire(_conns_key(user_id), _CONNS_TTL_SECONDS)
        await pipe.execute()


async def disconnect(user_id: int, focused_conversations: Iterable[int] = ()) -> None:
    try:
        r = get_redis()
        remaining = int(await r.decr(_conns_key(user_id)))
        if remaining <= 0:
            await r.delete(_conns_key(user_id), _online_key(user_id))
        for conversation_id in focused_conversations:
            await r.delete(_focus_key(user_id, conversation_id))
    except RedisError:
        log.warning("presence_disconnect_failed", user_id=user_id)


async def set_focus(user_id: int, conversation_id: int) -> None:
    await get_redis().set(_focus_key(user_id, conversation_id), "1", ex=PRESENCE_TTL_SECONDS)


async def clear_focus(user_id: int, conversation_id: int) -> None:
    await get_redis().delete(_focus_key(user_id, conversation_id))


async def is_focused(user_id: int, conversation_id: int) -> bool:
    try:
        return bool(await get_redis().exists(_focus_key(user_id, conversation_id)))
    except RedisError:
        return False


async def online_map(user_ids: list[int]) -> dict[int, bool]:
    if not user_ids:
        return {}
    values = await get_redis().mget([_online_key(u) for u in user_ids])
    return {u: v is not None for u, v in zip(user_ids, values, strict=True)}


async def visible_presence(session: AsyncSession, viewer_id: int, user_ids: list[int]) -> list[dict]:
    """Online status for users who share activity status and have not blocked the viewer."""
    ids = list(dict.fromkeys(u for u in user_ids if u != viewer_id))[:100]
    if not ids:
        return []
    hidden = set((
        await session.execute(
            select(UserPrivacySettings.user_id).where(UserPrivacySettings.user_id.in_(ids),
                                                      UserPrivacySettings.show_activity_status.is_(False))
        )
    ).scalars().all())
    hidden |= set((
        await session.execute(
            select(BlockedUser.blocker_id).where(BlockedUser.blocker_id.in_(ids), BlockedUser.blocked_id == viewer_id)
        )
    ).scalars().all())
    visible = [u for u in ids if u not in hidden]
    online = await online_map(visible)
    return [{"user_id": u, "online": online[u]} for u in visible]
