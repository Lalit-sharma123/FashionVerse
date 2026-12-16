"""Notification center endpoints (own notifications only)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import DbSession, Principal
from app.db.models.notifications import NOTIFICATION_TYPES
from app.schemas.common import CursorPage, Message
from app.schemas.notifications import (
    NotificationOut,
    NotificationPreferenceItem,
    NotificationPreferencesIn,
    PushDeviceIn,
    PushDeviceOut,
    ReadAllResult,
    UnreadCount,
)
from app.services import notification_center as svc

router = APIRouter(prefix="/notifications", tags=["notifications"])

NotificationType = Annotated[str | None, Query(pattern="^(" + "|".join(NOTIFICATION_TYPES) + ")$")]


@router.get("", response_model=CursorPage[NotificationOut])
async def list_notifications(
    principal: Principal, db: DbSession, type: NotificationType = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20, unread_only: bool = False,
) -> CursorPage:
    return await svc.list_notifications(db, principal.id, cursor=cursor, limit=limit, unread_only=unread_only,
                                        type=type)


@router.get("/unread-count", response_model=UnreadCount)
async def unread_count(principal: Principal, db: DbSession) -> UnreadCount:
    return UnreadCount(unread=await svc.unread_count(db, principal.id))


@router.post("/read-all", response_model=ReadAllResult)
async def read_all(principal: Principal, db: DbSession) -> ReadAllResult:
    return ReadAllResult(updated=await svc.mark_all_read(db, principal.id))


@router.get("/preferences", response_model=list[NotificationPreferenceItem])
async def get_preferences(principal: Principal, db: DbSession) -> list[dict]:
    return await svc.get_preferences(db, principal.id)


@router.put("/preferences", response_model=list[NotificationPreferenceItem])
async def update_preferences(body: NotificationPreferencesIn, principal: Principal, db: DbSession) -> list[dict]:
    return await svc.update_preferences(db, principal.id, body.preferences)


@router.post("/push-devices", response_model=PushDeviceOut, status_code=status.HTTP_201_CREATED)
async def register_push_device(body: PushDeviceIn, principal: Principal, db: DbSession) -> PushDeviceOut:
    return await svc.register_push_device(db, principal.id, body.token, body.platform)


@router.delete("/push-devices", response_model=Message)
async def unregister_push_device(
    principal: Principal, db: DbSession, token: Annotated[str, Query(min_length=8, max_length=512)]
) -> Message:
    await svc.unregister_push_device(db, principal.id, token)
    return Message(message="Device unregistered")


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(notification_id: int, principal: Principal, db: DbSession) -> dict:
    return await svc.mark_read(db, principal.id, notification_id)


@router.delete("/{notification_id}", response_model=Message)
async def delete_notification(notification_id: int, principal: Principal, db: DbSession) -> Message:
    await svc.delete_notification(db, principal.id, notification_id)
    return Message(message="Notification deleted")
