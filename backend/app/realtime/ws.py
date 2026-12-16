"""Real-time WebSocket gateway.

Protocol (JSON text frames):
  client -> {"type": "auth", "token": "<access token>"}   must be the first frame, within AUTH_TIMEOUT seconds
  server -> {"type": "auth_ok", "user_id": n}              then forwards every event published to the
                                                           user's Redis channel `user:{id}:events`
  client -> {"type": "ping"}                               -> {"type": "pong"}; refreshes presence
  client -> {"type": "typing", "conversation_id": n}       -> "typing" event to the other members
  client -> {"type": "focus" | "blur", "conversation_id": n}  conversation open/closed (suppresses notifications)
  client -> {"type": "read", "conversation_id": n, "message_id": m}  read receipt

Tokens never travel in the URL. Events go through Redis pub/sub so any API replica can serve any socket.
Sessions are re-validated periodically so revoked sessions are disconnected.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from redis.exceptions import RedisError
from sqlalchemy import select

from app.core.exceptions import AppError, RateLimited, Unauthorized
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.redis import get_redis
from app.core.security import decode_access_token, utcnow
from app.db.models.identity import User, UserSession
from app.db.session import SessionLocal
from app.services import messaging, presence

log = get_logger(__name__)

ws_router = APIRouter()

AUTH_TIMEOUT = 10.0
REVALIDATE_SECONDS = 300.0
CLOSE_UNAUTHORIZED = 4401
CLOSE_POLICY = 1008
MAX_FRAME_CHARS = 4096
TYPING_LIMIT_PER_10S = 20


async def authenticate(token: str) -> int:
    """Same rules as the HTTP auth dependency: valid access token, live session, current token_version,
    account active. Returns the user id or raises Unauthorized."""
    payload = decode_access_token(token)
    user_id, session_id = int(payload["sub"]), int(payload["sid"])
    async with SessionLocal() as db:
        row = (
            await db.execute(
                select(User, UserSession).join(UserSession, UserSession.user_id == User.id)
                .where(User.id == user_id, UserSession.id == session_id)
            )
        ).first()
    if row is None:
        raise Unauthorized("Session not found", code="invalid_token")
    user, sess = row
    if sess.revoked_at is not None:
        raise Unauthorized("Session has been revoked", code="session_revoked")
    if payload.get("tv") != user.token_version:
        raise Unauthorized("Token is no longer valid", code="token_revoked")
    if user.deleted_at is not None or user.status in ("banned", "deleted", "deactivated"):
        raise Unauthorized("This account is not available", code="account_disabled")
    if user.status == "suspended" and (user.suspended_until is None or user.suspended_until > utcnow()):
        raise Unauthorized("This account is suspended", code="account_suspended")
    return user_id


async def _forward(pubsub: Any, ws: WebSocket) -> None:
    while True:
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
        if message is None:
            await asyncio.sleep(0.01)
            continue
        if message.get("type") != "message":
            continue
        data = message["data"]
        if isinstance(data, bytes):
            data = data.decode()
        await ws.send_text(data)


def _conversation_id(event: dict[str, Any]) -> int | None:
    value = event.get("conversation_id")
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


async def _handle_event(ws: WebSocket, user_id: int, event: dict[str, Any], focused: set[int]) -> None:
    kind = event.get("type")
    if kind == "ping":
        await presence.refresh(user_id)
        for conversation_id in focused:
            await presence.set_focus(user_id, conversation_id)
        await ws.send_json({"type": "pong"})
        return
    conversation_id = _conversation_id(event)
    if kind in ("typing", "focus", "blur", "read") and conversation_id is None:
        await ws.send_json({"type": "error", "code": "invalid_event", "message": "conversation_id is required"})
        return
    if kind == "typing":
        try:
            await hit(f"typing:u{user_id}", limit=TYPING_LIMIT_PER_10S, window_seconds=10)
        except RateLimited:
            return
        async with SessionLocal() as db:
            allowed = await messaging.publish_typing(db, user_id, conversation_id)
        if allowed:
            focused.add(conversation_id)
            await presence.set_focus(user_id, conversation_id)
        return
    if kind == "focus":
        async with SessionLocal() as db:
            allowed = await messaging.is_active_member(db, user_id, conversation_id)
        if allowed:
            focused.add(conversation_id)
            await presence.set_focus(user_id, conversation_id)
        return
    if kind == "blur":
        focused.discard(conversation_id)
        await presence.clear_focus(user_id, conversation_id)
        return
    if kind == "read":
        message_id = event.get("message_id")
        if not isinstance(message_id, int):
            await ws.send_json({"type": "error", "code": "invalid_event", "message": "message_id is required"})
            return
        async with SessionLocal() as db:
            try:
                await messaging.mark_read(db, user_id, conversation_id, message_id)
                await db.commit()
            except AppError as exc:
                await db.rollback()
                await ws.send_json({"type": "error", "code": exc.code, "message": exc.message})
        return
    await ws.send_json({"type": "error", "code": "unknown_event", "message": f"Unknown event type {kind!r}"})


@ws_router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=AUTH_TIMEOUT)
        frame = json.loads(raw)
        if not isinstance(frame, dict) or frame.get("type") != "auth" or not isinstance(frame.get("token"), str):
            raise Unauthorized("First frame must be an auth frame")
        user_id = await authenticate(frame["token"])
    except WebSocketDisconnect:
        return
    except (TimeoutError, ValueError, Unauthorized, AppError) as exc:
        code = getattr(exc, "code", "auth_timeout" if isinstance(exc, TimeoutError) else "invalid_auth")
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "error", "code": code})
            await ws.close(code=CLOSE_UNAUTHORIZED)
        return

    redis = get_redis()
    pubsub = redis.pubsub()
    channel = presence.user_channel(user_id)
    focused: set[int] = set()
    listener: asyncio.Task | None = None
    try:
        await pubsub.subscribe(channel)
        await presence.connect(user_id)
        await ws.send_json({"type": "auth_ok", "user_id": user_id})
        listener = asyncio.create_task(_forward(pubsub, ws))
        token = frame["token"]
        last_check = time.monotonic()
        while True:
            receive = asyncio.create_task(ws.receive_text())
            done, _ = await asyncio.wait({receive, listener}, return_when=asyncio.FIRST_COMPLETED)
            if listener in done:
                receive.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await receive
                listener.result()  # re-raise why the forwarder stopped (e.g. socket closed)
                break
            raw = receive.result()
            if time.monotonic() - last_check > REVALIDATE_SECONDS:
                try:
                    await authenticate(token)
                except (Unauthorized, AppError):
                    await ws.close(code=CLOSE_UNAUTHORIZED)
                    break
                last_check = time.monotonic()
            if len(raw) > MAX_FRAME_CHARS:
                await ws.close(code=CLOSE_POLICY)
                break
            try:
                event = json.loads(raw)
            except ValueError:
                await ws.send_json({"type": "error", "code": "invalid_json"})
                continue
            if not isinstance(event, dict):
                await ws.send_json({"type": "error", "code": "invalid_event"})
                continue
            await _handle_event(ws, user_id, event, focused)
    except WebSocketDisconnect:
        pass
    except RedisError:
        log.warning("ws_redis_error", user_id=user_id)
        with contextlib.suppress(Exception):
            await ws.close(code=1011)
    except Exception:
        log.exception("ws_error", user_id=user_id)
        with contextlib.suppress(Exception):
            await ws.close(code=1011)
    finally:
        if listener is not None:
            listener.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await listener
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe(channel)
        with contextlib.suppress(Exception):
            await pubsub.aclose()
        await presence.disconnect(user_id, focused)
