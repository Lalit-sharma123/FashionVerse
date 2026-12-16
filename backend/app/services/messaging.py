"""Direct/group/collaboration messaging with message requests, read receipts, moderation, search and
real-time fan-out over Redis pub/sub (`user:{id}:events`, consumed by app.realtime.ws on any replica).

Privacy rules for starting a conversation with someone (recipient's `allow_messages_from`):
  everyone  -> accepted
  following -> accepted if the recipient follows the sender, otherwise a message *request* (pending)
  none      -> only if the recipient follows the sender, otherwise 403
Blocks in either direction forbid direct conversations. A sender whose request is pending may send one
message until the recipient accepts.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from fastapi import UploadFile
from redis.exceptions import RedisError
from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.follows import Follow
from app.db.models.identity import User, UserPrivacySettings, UserProfile
from app.db.models.messaging import Conversation, ConversationMember, Message, MessageAttachment
from app.integrations import storage
from app.schemas.common import decode_cursor, encode_cursor
from app.schemas.messaging import MessageCreate
from app.services import presence
from app.services.notifications import notify
from app.services.platform_settings import get_setting
from app.services.registries import ModerationTarget, register_moderation_target
from app.services.stylists import blocked_between
from app.services.text_moderation import moderate_text

log = get_logger(__name__)

MANAGER_ROLES = ("owner", "admin")
# Content a message can point at; existence is checked once the owning module's table is installed.
_REF_TABLES = {"outfit": "outfits", "product": "products", "post": "posts"}


# ---------------------------------------------------------------- helpers
def _direct_key(a: int, b: int) -> str:
    lo, hi = sorted((a, b))
    return f"{lo}:{hi}"


async def _publish(user_ids: list[int] | set[int], payload: dict[str, Any]) -> None:
    data = json.dumps(payload, default=str)
    try:
        r = get_redis()
        for uid in user_ids:
            await r.publish(presence.user_channel(uid), data)
    except RedisError:
        log.warning("realtime_publish_failed", event=payload.get("event"))


async def _follows(session: AsyncSession, follower_id: int, followee_id: int) -> bool:
    row = (
        await session.execute(
            select(Follow.status).where(Follow.follower_id == follower_id, Follow.followee_id == followee_id)
        )
    ).scalar_one_or_none()
    return row == "accepted"


async def _request_status_for(session: AsyncSession, recipient_id: int, sender_id: int) -> str | None:
    """'accepted', 'pending' (message request) or None (recipient does not accept messages from sender)."""
    privacy = await session.get(UserPrivacySettings, recipient_id)
    allow = privacy.allow_messages_from if privacy else "everyone"
    if allow == "everyone" or await _follows(session, recipient_id, sender_id):
        return "accepted"
    if allow == "following":
        return "pending"
    return None


async def _active_user(session: AsyncSession, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None or user.deleted_at is not None or user.status != "active":
        raise NotFound("User not found")
    return user


async def _member(
    session: AsyncSession, conversation_id: int, user_id: int, *, lock: bool = False,
) -> ConversationMember | None:
    stmt = select(ConversationMember).where(ConversationMember.conversation_id == conversation_id,
                                            ConversationMember.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def _require_member(
    session: AsyncSession, conversation_id: int, user_id: int, *, allow_pending: bool = True, lock: bool = False,
) -> tuple[Conversation, ConversationMember]:
    member = await _member(session, conversation_id, user_id, lock=lock)
    if member is None or member.state != "active" or member.request_status == "declined" \
            or (member.request_status == "pending" and not allow_pending):
        raise NotFound("Conversation not found")
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFound("Conversation not found")
    return conversation, member


async def _active_member_ids(session: AsyncSession, conversation_id: int, *, include_declined: bool = False) -> list[int]:
    conds = [ConversationMember.conversation_id == conversation_id, ConversationMember.state == "active"]
    if not include_declined:
        conds.append(ConversationMember.request_status != "declined")
    return list((await session.execute(select(ConversationMember.user_id).where(*conds))).scalars().all())


async def _attachments(session: AsyncSession, message_ids: list[int]) -> dict[int, list[MessageAttachment]]:
    out: dict[int, list[MessageAttachment]] = {}
    if not message_ids:
        return out
    rows = (
        await session.execute(select(MessageAttachment).where(MessageAttachment.message_id.in_(message_ids))
                              .order_by(MessageAttachment.id))
    ).scalars().all()
    for att in rows:
        out.setdefault(att.message_id, []).append(att)
    return out


def message_out(msg: Message, attachments: list[MessageAttachment] | None = None) -> dict[str, Any]:
    hidden = msg.deleted_at is not None or msg.moderation_status == "blocked"
    return {
        "id": msg.id, "conversation_id": msg.conversation_id, "sender_id": msg.sender_id, "kind": msg.kind,
        "body": None if hidden else msg.body, "ref_id": None if hidden else msg.ref_id,
        "moderation_status": msg.moderation_status, "is_deleted": msg.deleted_at is not None,
        "edited_at": msg.edited_at, "created_at": msg.created_at,
        "attachments": [] if hidden else [
            {"id": a.id, "url": a.url, "media_type": a.media_type, "width": a.width, "height": a.height}
            for a in (attachments or [])
        ],
    }


async def _message_out_one(session: AsyncSession, msg: Message) -> dict[str, Any]:
    return message_out(msg, (await _attachments(session, [msg.id])).get(msg.id, []))


def _event_payload(out: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in out.items()}


async def _conversations_out(
    session: AsyncSession, conversations: list[Conversation], viewer_id: int,
) -> list[dict[str, Any]]:
    if not conversations:
        return []
    ids = [c.id for c in conversations]
    member_rows = (
        await session.execute(
            select(ConversationMember, User.username, UserProfile.display_name, UserProfile.avatar_url)
            .join(User, User.id == ConversationMember.user_id)
            .outerjoin(UserProfile, UserProfile.user_id == ConversationMember.user_id)
            .where(ConversationMember.conversation_id.in_(ids), ConversationMember.state == "active")
            .order_by(ConversationMember.joined_at)
        )
    ).all()
    members: dict[int, list[dict[str, Any]]] = {}
    mine: dict[int, ConversationMember] = {}
    for m, username, display_name, avatar_url in member_rows:
        if m.user_id == viewer_id:
            mine[m.conversation_id] = m
        members.setdefault(m.conversation_id, []).append({
            "user_id": m.user_id, "username": username, "display_name": display_name, "avatar_url": avatar_url,
            "role": m.role, "request_status": m.request_status,
        })
    last_rows = (
        await session.execute(
            select(Message).distinct(Message.conversation_id)
            .where(Message.conversation_id.in_(ids), Message.deleted_at.is_(None))
            .order_by(Message.conversation_id, Message.id.desc())
        )
    ).scalars().all()
    atts = await _attachments(session, [m.id for m in last_rows])
    last = {m.conversation_id: message_out(m, atts.get(m.id, [])) for m in last_rows}
    unread_rows = (
        await session.execute(
            select(ConversationMember.conversation_id, func.count(Message.id))
            .join(Message, and_(Message.conversation_id == ConversationMember.conversation_id,
                                Message.id > func.coalesce(ConversationMember.last_read_message_id, 0)))
            .where(ConversationMember.user_id == viewer_id, ConversationMember.conversation_id.in_(ids),
                   Message.deleted_at.is_(None), Message.moderation_status != "blocked",
                   or_(Message.sender_id.is_(None), Message.sender_id != viewer_id))
            .group_by(ConversationMember.conversation_id)
        )
    ).all()
    unread = {cid: int(n) for cid, n in unread_rows}
    out = []
    for c in conversations:
        me = mine.get(c.id)
        out.append({
            "id": c.id, "kind": c.kind, "title": c.title, "created_by_id": c.created_by_id,
            "collaboration_id": c.collaboration_id, "members": members.get(c.id, []), "last_message": last.get(c.id),
            "last_message_at": c.last_message_at, "unread_count": unread.get(c.id, 0),
            "muted": bool(me and me.muted), "my_role": me.role if me else "member",
            "my_request_status": me.request_status if me else "accepted", "created_at": c.created_at,
        })
    return out


async def conversation_out(session: AsyncSession, conversation: Conversation, viewer_id: int) -> dict[str, Any]:
    return (await _conversations_out(session, [conversation], viewer_id))[0]


async def get_conversation(session: AsyncSession, conversation_id: int, user_id: int) -> dict[str, Any]:
    conversation, _ = await _require_member(session, conversation_id, user_id)
    return await conversation_out(session, conversation, user_id)


async def _system_message(session: AsyncSession, conversation: Conversation, actor_id: int, body: str) -> Message:
    msg = Message(conversation_id=conversation.id, sender_id=actor_id, kind="system", body=body[:4000])
    session.add(msg)
    conversation.last_message_at = utcnow()
    await session.flush()
    await session.refresh(msg)
    return msg


# ---------------------------------------------------------------- conversations
async def start_direct(session: AsyncSession, sender: User, recipient_id: int) -> dict[str, Any]:
    if recipient_id == sender.id:
        raise BadRequest("You cannot message yourself")
    recipient = await _active_user(session, recipient_id)
    if await blocked_between(session, sender.id, recipient.id):
        raise Forbidden("You cannot message this account", code="blocked")
    key = _direct_key(sender.id, recipient.id)
    existing = (await session.execute(select(Conversation).where(Conversation.direct_key == key))).scalar_one_or_none()
    if existing is not None:
        return await conversation_out(session, existing, sender.id)

    status = await _request_status_for(session, recipient.id, sender.id)
    if status is None:
        raise Forbidden("This account does not accept messages from you", code="messages_not_allowed")
    conv_id = (
        await session.execute(
            pg_insert(Conversation).values(kind="direct", direct_key=key, created_by_id=sender.id)
            .on_conflict_do_nothing(index_elements=["direct_key"]).returning(Conversation.id)
        )
    ).scalar_one_or_none()
    conversation = (await session.execute(select(Conversation).where(Conversation.direct_key == key))).scalar_one()
    if conv_id is not None:  # we created it (a concurrent request may have won the race)
        session.add_all([
            ConversationMember(conversation_id=conversation.id, user_id=sender.id, role="member",
                               request_status="accepted"),
            ConversationMember(conversation_id=conversation.id, user_id=recipient.id, role="member",
                               request_status=status),
        ])
        await session.flush()
    return await conversation_out(session, conversation, sender.id)


async def _addable_status(session: AsyncSession, actor_id: int, user_id: int) -> str | None:
    """Request status for adding `user_id` to a group by `actor_id`, or None to skip them."""
    try:
        await _active_user(session, user_id)
    except NotFound:
        return None
    if await blocked_between(session, actor_id, user_id):
        return None
    return await _request_status_for(session, user_id, actor_id)


async def create_group(session: AsyncSession, creator: User, title: str, member_ids: list[int]) -> dict[str, Any]:
    if not moderate_text(title).allowed:
        raise BadRequest("This title breaks our community guidelines", code="content_blocked")
    max_members = int(await get_setting(session, "messaging.max_group_members"))
    others = [u for u in dict.fromkeys(member_ids) if u != creator.id]
    if not others:
        raise BadRequest("Add at least one other member")
    if len(others) + 1 > max_members:
        raise BadRequest(f"Groups can have at most {max_members} members", code="too_many_members")
    conversation = Conversation(kind="group", title=title, created_by_id=creator.id)
    session.add(conversation)
    await session.flush()
    session.add(ConversationMember(conversation_id=conversation.id, user_id=creator.id, role="owner",
                                   request_status="accepted"))
    added = 0
    for uid in others:
        status = await _addable_status(session, creator.id, uid)
        if status is None:
            continue
        session.add(ConversationMember(conversation_id=conversation.id, user_id=uid, role="member",
                                       request_status=status))
        added += 1
    if added == 0:
        raise BadRequest("None of these people can be added to a group by you", code="no_addable_members")
    await session.flush()
    await _system_message(session, conversation, creator.id, f"@{creator.username} created the group")
    await session.refresh(conversation)
    await _publish(await _active_member_ids(session, conversation.id),
                   {"event": "conversation_updated", "conversation_id": conversation.id})
    return await conversation_out(session, conversation, creator.id)


async def _require_manager(session: AsyncSession, conversation_id: int, actor_id: int) -> tuple[Conversation, ConversationMember]:
    conversation, me = await _require_member(session, conversation_id, actor_id, allow_pending=False)
    if conversation.kind != "group":
        raise Forbidden("Membership of this conversation cannot be changed here")
    if me.role not in MANAGER_ROLES:
        raise Forbidden("Only group admins can do that")
    return conversation, me


async def add_members(session: AsyncSession, actor: User, conversation_id: int, user_ids: list[int]) -> dict[str, Any]:
    conversation, _ = await _require_manager(session, conversation_id, actor.id)
    max_members = int(await get_setting(session, "messaging.max_group_members"))
    current = await _active_member_ids(session, conversation.id, include_declined=True)
    new_ids = [u for u in dict.fromkeys(user_ids) if u not in current]
    if len(current) + len(new_ids) > max_members:
        raise BadRequest(f"Groups can have at most {max_members} members", code="too_many_members")
    added: list[int] = []
    for uid in new_ids:
        status = await _addable_status(session, actor.id, uid)
        if status is None:
            continue
        existing = await _member(session, conversation.id, uid, lock=True)
        if existing is not None:
            existing.state, existing.role, existing.request_status, existing.left_at = "active", "member", status, None
            existing.joined_at = utcnow()
        else:
            session.add(ConversationMember(conversation_id=conversation.id, user_id=uid, role="member",
                                           request_status=status))
        added.append(uid)
    await session.flush()
    if added:
        await _system_message(session, conversation, actor.id, f"@{actor.username} added {len(added)} member(s)")
        await _publish(await _active_member_ids(session, conversation.id),
                       {"event": "conversation_updated", "conversation_id": conversation.id})
    return await conversation_out(session, conversation, actor.id)


async def remove_member(session: AsyncSession, actor: User, conversation_id: int, user_id: int) -> dict[str, Any]:
    if user_id == actor.id:
        raise BadRequest("Use leave to exit a group")
    conversation, me = await _require_manager(session, conversation_id, actor.id)
    target = await _member(session, conversation.id, user_id, lock=True)
    if target is None or target.state != "active":
        raise NotFound("Member not found")
    if target.role == "owner" or (target.role == "admin" and me.role != "owner"):
        raise Forbidden("You cannot remove this member")
    target.state, target.left_at = "removed", utcnow()
    await session.flush()
    await _system_message(session, conversation, actor.id, f"@{actor.username} removed a member")
    await _publish({*await _active_member_ids(session, conversation.id), user_id},
                   {"event": "conversation_updated", "conversation_id": conversation.id})
    return await conversation_out(session, conversation, actor.id)


async def set_member_role(session: AsyncSession, actor: User, conversation_id: int, user_id: int, role: str) -> dict:
    conversation, me = await _require_manager(session, conversation_id, actor.id)
    if me.role != "owner":
        raise Forbidden("Only the group owner can change roles")
    if role not in ("admin", "member"):
        raise BadRequest("Role must be admin or member")
    target = await _member(session, conversation.id, user_id, lock=True)
    if target is None or target.state != "active" or target.user_id == actor.id:
        raise NotFound("Member not found")
    target.role = role
    await session.flush()
    return await conversation_out(session, conversation, actor.id)


async def leave(session: AsyncSession, user: User, conversation_id: int) -> None:
    conversation, me = await _require_member(session, conversation_id, user.id, lock=True)
    if conversation.kind != "group":
        raise BadRequest("Only group conversations can be left")
    me.state, me.left_at = "left", utcnow()
    if me.role == "owner":
        me.role = "member"
        successor = (
            await session.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == conversation.id, ConversationMember.state == "active",
                    ConversationMember.user_id != user.id, ConversationMember.request_status == "accepted",
                ).order_by((ConversationMember.role == "admin").desc(), ConversationMember.joined_at).limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if successor is not None:
            successor.role = "owner"
    await session.flush()
    await _system_message(session, conversation, user.id, f"@{user.username} left the group")
    await _publish(await _active_member_ids(session, conversation.id),
                   {"event": "conversation_updated", "conversation_id": conversation.id})


async def rename(session: AsyncSession, actor: User, conversation_id: int, title: str) -> dict[str, Any]:
    conversation, _ = await _require_manager(session, conversation_id, actor.id)
    if not moderate_text(title).allowed:
        raise BadRequest("This title breaks our community guidelines", code="content_blocked")
    conversation.title = title
    await session.flush()
    await _system_message(session, conversation, actor.id, f"@{actor.username} renamed the group to \"{title}\"")
    await _publish(await _active_member_ids(session, conversation.id),
                   {"event": "conversation_updated", "conversation_id": conversation.id})
    return await conversation_out(session, conversation, actor.id)


async def list_conversations(
    session: AsyncSession, user_id: int, *, requests: bool, limit: int, offset: int,
) -> tuple[list[dict[str, Any]], int]:
    conds = [ConversationMember.user_id == user_id, ConversationMember.state == "active",
             ConversationMember.request_status == ("pending" if requests else "accepted")]
    base = select(Conversation).join(ConversationMember, ConversationMember.conversation_id == Conversation.id).where(*conds)
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await session.execute(
            base.order_by(func.coalesce(Conversation.last_message_at, Conversation.created_at).desc(),
                          Conversation.id.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()
    return await _conversations_out(session, list(rows), user_id), int(total)


async def respond_to_request(session: AsyncSession, user_id: int, conversation_id: int, accept: bool) -> dict | None:
    member = await _member(session, conversation_id, user_id, lock=True)
    if member is None or member.state != "active" or member.request_status != "pending":
        raise NotFound("Message request not found")
    member.request_status = "accepted" if accept else "declined"
    await session.flush()
    conversation = await session.get(Conversation, conversation_id)
    others = [u for u in await _active_member_ids(session, conversation_id) if u != user_id]
    if accept:
        await _publish(others, {"event": "request_accepted", "conversation_id": conversation_id, "user_id": user_id})
        return await conversation_out(session, conversation, user_id)
    return None


async def set_muted(session: AsyncSession, user_id: int, conversation_id: int, muted: bool) -> dict[str, Any]:
    conversation, member = await _require_member(session, conversation_id, user_id, lock=True)
    member.muted = muted
    await session.flush()
    return await conversation_out(session, conversation, user_id)


async def get_or_create_collaboration_conversation(
    session: AsyncSession, collaboration_id: int, member_ids: list[int], title: str | None,
) -> Conversation:
    """For the marketplace module: one conversation per collaboration; ensures every given user is an
    active, accepted member (membership is controlled by the collaboration, not by group admins)."""
    await session.execute(
        pg_insert(Conversation).values(kind="collaboration", collaboration_id=collaboration_id, title=title)
        .on_conflict_do_nothing(index_elements=["collaboration_id"], index_where=text("collaboration_id IS NOT NULL"))
    )
    conversation = (
        await session.execute(select(Conversation).where(Conversation.collaboration_id == collaboration_id))
    ).scalar_one()
    if title and conversation.title != title:
        conversation.title = title
    for uid in dict.fromkeys(member_ids):
        await session.execute(
            pg_insert(ConversationMember)
            .values(conversation_id=conversation.id, user_id=uid, role="member", state="active",
                    request_status="accepted")
            .on_conflict_do_update(index_elements=["conversation_id", "user_id"],
                                   set_={"state": "active", "request_status": "accepted", "left_at": None})
        )
    await session.flush()
    return conversation


# ---------------------------------------------------------------- messages
async def list_messages(
    session: AsyncSession, user_id: int, conversation_id: int, *, cursor: str | None, limit: int,
) -> dict[str, Any]:
    await _require_member(session, conversation_id, user_id)
    stmt = select(Message).where(Message.conversation_id == conversation_id)
    decoded = decode_cursor(cursor)
    if decoded and "before" in decoded:
        stmt = stmt.where(Message.id < int(decoded["before"]))
    rows = list((await session.execute(stmt.order_by(Message.id.desc()).limit(limit + 1))).scalars().all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    atts = await _attachments(session, [m.id for m in rows])
    return {"items": [message_out(m, atts.get(m.id, [])) for m in rows],
            "next_cursor": encode_cursor(before=rows[-1].id) if has_more and rows else None}


async def _check_ref(session: AsyncSession, kind: str, ref_id: int) -> None:
    table = _REF_TABLES[kind]
    installed = (await session.execute(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"})).scalar()
    if installed is None:
        return
    found = (await session.execute(text(f"SELECT 1 FROM {table} WHERE id = :id"), {"id": ref_id})).first()  # noqa: S608
    if found is None:
        raise BadRequest(f"That {kind} does not exist", code="invalid_ref")


async def _authorize_send(
    session: AsyncSession, sender_id: int, conversation_id: int,
) -> tuple[Conversation, list[ConversationMember]]:
    member = await _member(session, conversation_id, sender_id)
    if member is None or member.state != "active" or member.request_status == "declined":
        raise NotFound("Conversation not found")
    if member.request_status == "pending":
        raise Forbidden("Accept the message request before replying", code="message_request_pending")
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFound("Conversation not found")
    others = list((
        await session.execute(
            select(ConversationMember).where(ConversationMember.conversation_id == conversation_id,
                                             ConversationMember.user_id != sender_id,
                                             ConversationMember.state == "active")
        )
    ).scalars().all())
    if conversation.kind == "direct":
        other = others[0] if others else None
        if other is None:
            raise NotFound("Conversation not found")
        if await blocked_between(session, sender_id, other.user_id):
            raise Forbidden("You cannot message this account", code="blocked")
        if other.request_status == "declined":
            raise Forbidden("This account is not accepting your messages", code="request_declined")
        if other.request_status == "pending":
            sent = (
                await session.execute(
                    select(func.count()).select_from(Message).where(Message.conversation_id == conversation_id,
                                                                    Message.sender_id == sender_id)
                )
            ).scalar_one()
            if sent >= 1:
                raise Forbidden("You can send more messages once your request is accepted",
                                code="message_request_limit")
    return conversation, others


async def _deliver(
    session: AsyncSession, sender: User, conversation: Conversation, others: list[ConversationMember], msg: Message,
) -> dict[str, Any]:
    out = await _message_out_one(session, msg)
    recipients = [m for m in others if m.request_status != "declined"]
    await _publish([sender.id, *[m.user_id for m in recipients]],
                   {"event": "message", "conversation_id": conversation.id, "message": _event_payload(out)})
    preview = (msg.body or {"image": "Sent a photo"}.get(msg.kind, f"Shared a {msg.kind}"))[:120]
    for m in recipients:
        if m.muted or await presence.is_focused(m.user_id, conversation.id):
            continue
        title = "New message request" if m.request_status == "pending" else f"@{sender.username}"
        if conversation.kind != "direct" and conversation.title:
            title = f"{title} in {conversation.title}"
        await notify(session, user_id=m.user_id, type="message", title=title, body=preview,
                     data={"conversation_id": conversation.id, "message_id": msg.id}, actor_id=sender.id)
    return out


async def _store(
    session: AsyncSession, sender: User, conversation: Conversation, *, kind: str, body: str | None,
    ref_id: int | None, moderation_status: str,
) -> Message:
    msg = Message(conversation_id=conversation.id, sender_id=sender.id, kind=kind, body=body, ref_id=ref_id,
                  moderation_status=moderation_status)
    session.add(msg)
    await session.flush()
    conversation.last_message_at = utcnow()
    await session.execute(
        update(ConversationMember).where(ConversationMember.conversation_id == conversation.id,
                                         ConversationMember.user_id == sender.id)
        .values(last_read_message_id=msg.id)
    )
    await session.flush()
    await session.refresh(msg)
    return msg


def _moderate(body: str | None) -> str:
    if not body:
        return "ok"
    verdict = moderate_text(body)
    if not verdict.allowed:
        raise BadRequest("This message breaks our community guidelines", code="message_blocked",
                         details={"reasons": verdict.reasons})
    return "flagged" if verdict.action == "flag" else "ok"


async def _rate_limit(session: AsyncSession, user_id: int) -> None:
    limit = int(await get_setting(session, "messaging.messages_per_minute"))
    await hit(f"messages:u{user_id}", limit=limit, window_seconds=60)


async def send_message(session: AsyncSession, sender: User, conversation_id: int, data: MessageCreate) -> dict[str, Any]:
    await _rate_limit(session, sender.id)
    conversation, others = await _authorize_send(session, sender.id, conversation_id)
    status = _moderate(data.body)
    if data.kind in _REF_TABLES and data.ref_id is not None:
        await _check_ref(session, data.kind, data.ref_id)
    msg = await _store(session, sender, conversation, kind=data.kind, body=data.body, ref_id=data.ref_id,
                       moderation_status=status)
    return await _deliver(session, sender, conversation, others, msg)


async def send_image(
    session: AsyncSession, sender: User, conversation_id: int, image: UploadFile, caption: str | None,
) -> dict[str, Any]:
    await _rate_limit(session, sender.id)
    if caption is not None and len(caption) > 4000:
        raise BadRequest("Caption is too long")
    conversation, others = await _authorize_send(session, sender.id, conversation_id)
    status = _moderate(caption)
    stored = await storage.save_image(image, folder="messages", owner_id=sender.id)
    msg = await _store(session, sender, conversation, kind="image", body=caption or None, ref_id=None,
                       moderation_status=status)
    session.add(MessageAttachment(message_id=msg.id, url=stored.url, key=stored.key, media_type=stored.content_type,
                                  width=stored.width, height=stored.height))
    await session.flush()
    return await _deliver(session, sender, conversation, others, msg)


async def _own_message(session: AsyncSession, user_id: int, conversation_id: int, message_id: int) -> Message:
    await _require_member(session, conversation_id, user_id)
    msg = (
        await session.execute(select(Message).where(Message.id == message_id).with_for_update())
    ).scalar_one_or_none()
    if msg is None or msg.conversation_id != conversation_id or msg.deleted_at is not None:
        raise NotFound("Message not found")
    if msg.sender_id != user_id or msg.kind == "system":
        raise Forbidden("You can only change your own messages")
    return msg


async def edit_message(
    session: AsyncSession, user_id: int, conversation_id: int, message_id: int, body: str,
) -> dict[str, Any]:
    msg = await _own_message(session, user_id, conversation_id, message_id)
    if msg.moderation_status == "blocked":
        raise Forbidden("This message was removed by moderators")
    window = int(await get_setting(session, "messaging.edit_window_minutes"))
    if utcnow() - msg.created_at > timedelta(minutes=window):
        raise Conflict(f"Messages can only be edited within {window} minutes", code="edit_window_passed")
    status = _moderate(body)
    msg.body = body
    msg.edited_at = utcnow()
    if status == "flagged":
        msg.moderation_status = "flagged"
    await session.flush()
    out = await _message_out_one(session, msg)
    await _publish(await _active_member_ids(session, conversation_id),
                   {"event": "message_updated", "conversation_id": conversation_id, "message": _event_payload(out)})
    return out


async def delete_message(session: AsyncSession, user_id: int, conversation_id: int, message_id: int) -> None:
    msg = await _own_message(session, user_id, conversation_id, message_id)
    msg.deleted_at = utcnow()
    await session.flush()
    await _publish(await _active_member_ids(session, conversation_id),
                   {"event": "message_deleted", "conversation_id": conversation_id, "message_id": msg.id})


async def mark_read(session: AsyncSession, user_id: int, conversation_id: int, message_id: int) -> dict[str, Any]:
    _, member = await _require_member(session, conversation_id, user_id, lock=True)
    exists_ = (
        await session.execute(select(Message.id).where(Message.id == message_id,
                                                       Message.conversation_id == conversation_id))
    ).first()
    if exists_ is None:
        raise NotFound("Message not found")
    if member.last_read_message_id is None or message_id > member.last_read_message_id:
        member.last_read_message_id = message_id
        await session.flush()
        others = [u for u in await _active_member_ids(session, conversation_id) if u != user_id]
        await _publish(others, {"event": "read", "conversation_id": conversation_id, "user_id": user_id,
                                "message_id": message_id})
    return {"conversation_id": conversation_id, "last_read_message_id": member.last_read_message_id}


async def search(
    session: AsyncSession, user_id: int, q: str, *, cursor: str | None, limit: int,
) -> dict[str, Any]:
    q = q.strip()
    if len(q) < 2:
        raise BadRequest("Search for at least 2 characters")
    tsq = func.websearch_to_tsquery("simple", q)
    my_convs = select(ConversationMember.conversation_id).where(
        ConversationMember.user_id == user_id, ConversationMember.state == "active",
        ConversationMember.request_status != "declined",
    )
    stmt = select(Message).where(
        Message.conversation_id.in_(my_convs), Message.deleted_at.is_(None), Message.moderation_status != "blocked",
        Message.kind != "system", Message.search_vector.op("@@")(tsq),
    )
    decoded = decode_cursor(cursor)
    if decoded and "before" in decoded:
        stmt = stmt.where(Message.id < int(decoded["before"]))
    rows = list((await session.execute(stmt.order_by(Message.id.desc()).limit(limit + 1))).scalars().all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    atts = await _attachments(session, [m.id for m in rows])
    return {"items": [message_out(m, atts.get(m.id, [])) for m in rows],
            "next_cursor": encode_cursor(before=rows[-1].id) if has_more and rows else None}


# ---------------------------------------------------------------- realtime helpers
async def is_active_member(session: AsyncSession, user_id: int, conversation_id: int) -> bool:
    member = await _member(session, conversation_id, user_id)
    return member is not None and member.state == "active" and member.request_status == "accepted"


async def publish_typing(session: AsyncSession, user_id: int, conversation_id: int) -> bool:
    """Fan out a typing indicator to the other members. Returns False if the user may not type here."""
    if not await is_active_member(session, user_id, conversation_id):
        return False
    others = [u for u in await _active_member_ids(session, conversation_id) if u != user_id]
    await _publish(others, {"event": "typing", "conversation_id": conversation_id, "user_id": user_id})
    return True


# ---------------------------------------------------------------- moderation target
async def _owner_of(session: AsyncSession, message_id: int) -> int | None:
    return (await session.execute(select(Message.sender_id).where(Message.id == message_id))).scalar_one_or_none()


async def _hide(session: AsyncSession, message_id: int, reason: str) -> None:
    await session.execute(update(Message).where(Message.id == message_id).values(moderation_status="blocked"))


async def _restore(session: AsyncSession, message_id: int) -> None:
    await session.execute(update(Message).where(Message.id == message_id).values(moderation_status="ok"))


register_moderation_target("message", ModerationTarget(owner_of=_owner_of, hide=_hide, restore=_restore))
