"""Direct & group messaging, message requests, read receipts, search and presence."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status

from app.api.deps import CurrentUser, DbSession, Pagination, Principal, require_permissions
from app.core.exceptions import BadRequest
from app.schemas.common import CursorPage, Message, Page
from app.schemas.messaging import (
    ConversationOut,
    DirectConversationCreate,
    GroupCreate,
    GroupRename,
    MembersAdd,
    MessageCreate,
    MessageEdit,
    MessageOut,
    MuteRequest,
    PresenceOut,
    ReadRequest,
)
from app.services import messaging as svc
from app.services import presence

router = APIRouter(prefix="/messages", tags=["messages"])

Sender = Annotated[CurrentUser, Depends(require_permissions("messages:send"))]


# ---------------------------------------------------------------- conversations
@router.post("/conversations", response_model=ConversationOut)
async def start_direct(body: DirectConversationCreate, principal: Sender, db: DbSession) -> dict:
    """Get or create the direct conversation with a user (may create a message request)."""
    return await svc.start_direct(db, principal.user, body.user_id)


@router.get("/conversations", response_model=Page[ConversationOut])
async def inbox(principal: Principal, db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_conversations(db, principal.id, requests=False, limit=page.limit,
                                                offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/requests", response_model=Page[ConversationOut])
async def requests(principal: Principal, db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_conversations(db, principal.id, requests=True, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/requests/{conversation_id}/accept", response_model=ConversationOut)
async def accept_request(conversation_id: int, principal: Principal, db: DbSession) -> dict | None:
    return await svc.respond_to_request(db, principal.id, conversation_id, accept=True)


@router.post("/requests/{conversation_id}/decline", response_model=Message)
async def decline_request(conversation_id: int, principal: Principal, db: DbSession) -> Message:
    await svc.respond_to_request(db, principal.id, conversation_id, accept=False)
    return Message(message="Request declined")


@router.post("/groups", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_group(body: GroupCreate, principal: Sender, db: DbSession) -> dict:
    return await svc.create_group(db, principal.user, body.title, body.member_ids)


@router.post("/groups/{conversation_id}/members", response_model=ConversationOut)
async def add_members(conversation_id: int, body: MembersAdd, principal: Sender, db: DbSession) -> dict:
    return await svc.add_members(db, principal.user, conversation_id, body.user_ids)


@router.delete("/groups/{conversation_id}/members/{user_id}", response_model=ConversationOut)
async def remove_member(conversation_id: int, user_id: int, principal: Sender, db: DbSession) -> dict:
    return await svc.remove_member(db, principal.user, conversation_id, user_id)


@router.put("/groups/{conversation_id}/members/{user_id}/role", response_model=ConversationOut)
async def set_role(
    conversation_id: int, user_id: int, principal: Sender, db: DbSession, role: Literal["admin", "member"] = "member",
) -> dict:
    return await svc.set_member_role(db, principal.user, conversation_id, user_id, role)


@router.post("/groups/{conversation_id}/leave", response_model=Message)
async def leave(conversation_id: int, principal: Principal, db: DbSession) -> Message:
    await svc.leave(db, principal.user, conversation_id)
    return Message(message="You left the group")


@router.patch("/groups/{conversation_id}", response_model=ConversationOut)
async def rename(conversation_id: int, body: GroupRename, principal: Sender, db: DbSession) -> dict:
    return await svc.rename(db, principal.user, conversation_id, body.title)


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
async def get_conversation(conversation_id: int, principal: Principal, db: DbSession) -> dict:
    return await svc.get_conversation(db, conversation_id, principal.id)


@router.post("/conversations/{conversation_id}/mute", response_model=ConversationOut)
async def mute(conversation_id: int, principal: Principal, db: DbSession, body: MuteRequest | None = None) -> dict:
    return await svc.set_muted(db, principal.id, conversation_id, body.muted if body else True)


@router.post("/conversations/{conversation_id}/read")
async def mark_read(conversation_id: int, body: ReadRequest, principal: Principal, db: DbSession) -> dict:
    return await svc.mark_read(db, principal.id, conversation_id, body.message_id)


# ---------------------------------------------------------------- messages
@router.get("/conversations/{conversation_id}/messages", response_model=CursorPage[MessageOut])
async def list_messages(
    conversation_id: int, principal: Principal, db: DbSession,
    cursor: str | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> dict:
    return await svc.list_messages(db, principal.id, conversation_id, cursor=cursor, limit=limit)


@router.post("/conversations/{conversation_id}/messages", response_model=MessageOut,
             status_code=status.HTTP_201_CREATED)
async def send(conversation_id: int, body: MessageCreate, principal: Sender, db: DbSession) -> dict:
    return await svc.send_message(db, principal.user, conversation_id, body)


@router.post("/conversations/{conversation_id}/images", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
async def send_image(
    conversation_id: int, principal: Sender, db: DbSession,
    image: UploadFile = File(...), caption: str | None = Form(None, max_length=4000),
) -> dict:
    return await svc.send_image(db, principal.user, conversation_id, image, caption)


@router.patch("/conversations/{conversation_id}/messages/{message_id}", response_model=MessageOut)
async def edit(conversation_id: int, message_id: int, body: MessageEdit, principal: Principal, db: DbSession) -> dict:
    return await svc.edit_message(db, principal.id, conversation_id, message_id, body.body)


@router.delete("/conversations/{conversation_id}/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT,
               response_model=None)
async def delete(conversation_id: int, message_id: int, principal: Principal, db: DbSession) -> None:
    await svc.delete_message(db, principal.id, conversation_id, message_id)


@router.get("/search", response_model=CursorPage[MessageOut])
async def search(
    principal: Principal, db: DbSession, q: Annotated[str, Query(min_length=2, max_length=200)],
    cursor: str | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict:
    return await svc.search(db, principal.id, q, cursor=cursor, limit=limit)


@router.get("/presence", response_model=list[PresenceOut])
async def get_presence(
    principal: Principal, db: DbSession, user_ids: Annotated[str, Query(max_length=1200, description="Comma-separated")],
) -> list[dict]:
    try:
        ids = [int(x) for x in user_ids.split(",") if x.strip()]
    except ValueError as exc:
        raise BadRequest("user_ids must be comma-separated integers") from exc
    return await presence.visible_presence(db, principal.id, ids)
