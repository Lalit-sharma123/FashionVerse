from __future__ import annotations

import asyncio
import io
import json

from PIL import Image
from sqlalchemy import func, select, text

from app.core.redis import get_redis
from app.db.models.follows import Follow
from app.db.models.identity import BlockedUser, UserPrivacySettings
from app.db.models.messaging import ConversationMember
from app.db.models.notifications import Notification
from app.main import app
from app.realtime import ws as ws_module
from app.services import messaging as msg_svc
from app.services import presence
from app.services.platform_settings import set_setting


async def dm(client, a, b):
    return await client.post("/messages/conversations", headers=a.headers, json={"user_id": b.id})


async def send(client, user, conv_id, body):
    return await client.post(f"/messages/conversations/{conv_id}/messages", headers=user.headers,
                             json={"kind": "text", "body": body})


async def set_privacy(db, user_id, allow):
    row = await db.get(UserPrivacySettings, user_id)
    if row is None:
        db.add(UserPrivacySettings(user_id=user_id, allow_messages_from=allow))
    else:
        row.allow_messages_from = allow
    await db.commit()


async def message_notes(db, user_id):
    n = (await db.execute(select(func.count()).select_from(Notification).where(
        Notification.user_id == user_id, Notification.type == "message"))).scalar_one()
    await db.commit()
    return n


async def test_direct_message_unread_and_read_receipts(client, make_user, db):
    a, b = await make_user(), await make_user()
    r = await dm(client, a, b)
    assert r.status_code == 200, r.text
    conv = r.json()
    assert conv["kind"] == "direct" and {m["user_id"] for m in conv["members"]} == {a.id, b.id}
    assert (await dm(client, b, a)).json()["id"] == conv["id"]  # get-or-create

    pubsub = get_redis().pubsub()
    await pubsub.subscribe(f"user:{a.id}:events")
    m1 = (await send(client, a, conv["id"], "Hey, loved your look!")).json()
    m2 = (await send(client, a, conv["id"], "Where is the jacket from?")).json()
    inbox = (await client.get("/messages/conversations", headers=b.headers)).json()
    assert inbox["total"] == 1
    assert inbox["items"][0]["unread_count"] == 2 and inbox["items"][0]["last_message"]["id"] == m2["id"]
    assert (await client.get("/messages/conversations", headers=a.headers)).json()["items"][0]["unread_count"] == 0
    assert await message_notes(db, b.id) == 2

    r = await client.post(f"/messages/conversations/{conv['id']}/read", headers=b.headers, json={"message_id": m1["id"]})
    assert r.status_code == 200 and r.json()["last_read_message_id"] == m1["id"]
    assert (await client.get("/messages/conversations", headers=b.headers)).json()["items"][0]["unread_count"] == 1
    events = []
    for _ in range(20):
        m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
        if m:
            events.append(json.loads(m["data"]))
    await pubsub.aclose()
    assert {"event": "read", "conversation_id": conv["id"], "user_id": b.id, "message_id": m1["id"]} in events
    assert any(e["event"] == "message" and e["message"]["id"] == m2["id"] for e in events)

    page = (await client.get(f"/messages/conversations/{conv['id']}/messages", headers=b.headers,
                             params={"limit": 1})).json()
    assert [x["id"] for x in page["items"]] == [m2["id"]] and page["next_cursor"]
    page2 = (await client.get(f"/messages/conversations/{conv['id']}/messages", headers=b.headers,
                              params={"limit": 1, "cursor": page["next_cursor"]})).json()
    assert [x["id"] for x in page2["items"]] == [m1["id"]]
    stranger = await make_user()
    assert (await client.get(f"/messages/conversations/{conv['id']}/messages", headers=stranger.headers)).status_code == 404
    assert (await send(client, stranger, conv["id"], "hi")).status_code == 404


async def test_blocks_forbid_direct_messages(client, make_user, db):
    a, b = await make_user(), await make_user()
    conv = (await dm(client, a, b)).json()
    db.add(BlockedUser(blocker_id=b.id, blocked_id=a.id))
    await db.commit()
    assert (await send(client, a, conv["id"], "hello?")).status_code == 403
    c = await make_user()
    db.add(BlockedUser(blocker_id=c.id, blocked_id=a.id))
    await db.commit()
    r = await dm(client, a, c)
    assert r.status_code == 403
    assert (await dm(client, a, a)).status_code == 400


async def test_message_requests_flow(client, make_user, db):
    a, b = await make_user(), await make_user()
    await set_privacy(db, b.id, "following")
    conv = (await dm(client, a, b)).json()
    assert conv["my_request_status"] == "accepted"
    assert (await send(client, a, conv["id"], "Hi! Collab?")).status_code == 201
    r = await send(client, a, conv["id"], "Hello??")
    assert r.status_code == 403 and r.json()["error"]["code"] == "message_request_limit"
    assert (await client.get("/messages/conversations", headers=b.headers)).json()["total"] == 0
    reqs = (await client.get("/messages/requests", headers=b.headers)).json()
    assert reqs["total"] == 1 and reqs["items"][0]["unread_count"] == 1
    r = await send(client, b, conv["id"], "reply")
    assert r.status_code == 403 and r.json()["error"]["code"] == "message_request_pending"
    r = await client.post(f"/messages/requests/{conv['id']}/accept", headers=b.headers)
    assert r.status_code == 200 and r.json()["my_request_status"] == "accepted"
    assert (await client.get("/messages/conversations", headers=b.headers)).json()["total"] == 1
    assert (await send(client, a, conv["id"], "Thanks for accepting")).status_code == 201
    assert (await send(client, b, conv["id"], "Sure")).status_code == 201

    # Declined requests block further messages.
    c = await make_user()
    conv2 = (await dm(client, c, b)).json()
    await send(client, c, conv2["id"], "hey")
    assert (await client.post(f"/messages/requests/{conv2['id']}/decline", headers=b.headers)).status_code == 200
    assert (await client.get("/messages/requests", headers=b.headers)).json()["total"] == 0
    r = await send(client, c, conv2["id"], "please")
    assert r.status_code == 403


async def test_allow_messages_from_none_and_follow_exception(client, make_user, db):
    a, b = await make_user(), await make_user()
    await set_privacy(db, b.id, "none")
    r = await dm(client, a, b)
    assert r.status_code == 403 and r.json()["error"]["code"] == "messages_not_allowed"
    db.add(Follow(follower_id=b.id, followee_id=a.id, status="accepted"))
    await db.commit()
    r = await dm(client, a, b)
    assert r.status_code == 200
    me_b = next(m for m in r.json()["members"] if m["user_id"] == b.id)
    assert me_b["request_status"] == "accepted"


async def test_group_membership_rules(client, make_user, db):
    owner, m1, m2, blocker, outsider = [await make_user() for _ in range(5)]
    db.add(BlockedUser(blocker_id=blocker.id, blocked_id=owner.id))
    await db.commit()
    r = await client.post("/messages/groups", headers=owner.headers, json={
        "title": "Wedding squad", "member_ids": [m1.id, m2.id, blocker.id]})
    assert r.status_code == 201, r.text
    group = r.json()
    assert {m["user_id"] for m in group["members"]} == {owner.id, m1.id, m2.id}
    gid = group["id"]
    assert group["my_role"] == "owner"

    r = await client.post(f"/messages/groups/{gid}/members", headers=m1.headers, json={"user_ids": [outsider.id]})
    assert r.status_code == 403
    r = await client.post(f"/messages/groups/{gid}/members", headers=owner.headers, json={"user_ids": [outsider.id]})
    assert r.status_code == 200 and outsider.id in {m["user_id"] for m in r.json()["members"]}
    r = await client.put(f"/messages/groups/{gid}/members/{m1.id}/role", headers=owner.headers, params={"role": "admin"})
    assert r.status_code == 200
    # Admin cannot remove the owner; admin can remove a member.
    assert (await client.delete(f"/messages/groups/{gid}/members/{owner.id}", headers=m1.headers)).status_code == 403
    r = await client.delete(f"/messages/groups/{gid}/members/{outsider.id}", headers=m1.headers)
    assert r.status_code == 200
    assert (await send(client, outsider, gid, "still here?")).status_code == 404
    r = await client.patch(f"/messages/groups/{gid}", headers=m2.headers, json={"title": "Mine"})
    assert r.status_code == 403
    r = await client.patch(f"/messages/groups/{gid}", headers=m1.headers, json={"title": "Sangeet squad"})
    assert r.status_code == 200 and r.json()["title"] == "Sangeet squad"
    # Owner leaves -> the admin becomes owner.
    assert (await client.post(f"/messages/groups/{gid}/leave", headers=owner.headers)).status_code == 200
    role = (await db.execute(select(ConversationMember.role).where(
        ConversationMember.conversation_id == gid, ConversationMember.user_id == m1.id))).scalar_one()
    await db.commit()
    assert role == "owner"
    # Member limit comes from settings.
    await set_setting(db, "messaging.max_group_members", 3, updated_by_id=None)
    await db.commit()
    r = await client.post("/messages/groups", headers=owner.headers, json={
        "title": "Too big", "member_ids": [m1.id, m2.id, outsider.id]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "too_many_members"
    # Direct conversations cannot be left.
    conv = (await dm(client, m1, m2)).json()
    assert (await client.post(f"/messages/groups/{conv['id']}/leave", headers=m1.headers)).status_code == 400


async def test_edit_window_and_delete(client, make_user, db):
    a, b = await make_user(), await make_user()
    conv = (await dm(client, a, b)).json()
    m = (await send(client, a, conv["id"], "Typo here")).json()
    url = f"/messages/conversations/{conv['id']}/messages/{m['id']}"
    assert (await client.patch(url, headers=b.headers, json={"body": "hijack"})).status_code == 403
    r = await client.patch(url, headers=a.headers, json={"body": "Fixed it"})
    assert r.status_code == 200 and r.json()["body"] == "Fixed it" and r.json()["edited_at"]
    await db.execute(text("UPDATE messages SET created_at = now() - interval '16 minutes' WHERE id = :id"), {"id": m["id"]})
    await db.commit()
    r = await client.patch(url, headers=a.headers, json={"body": "Too late"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "edit_window_passed"
    assert (await client.delete(url, headers=b.headers)).status_code == 403
    assert (await client.delete(url, headers=a.headers)).status_code == 204
    items = (await client.get(f"/messages/conversations/{conv['id']}/messages", headers=b.headers)).json()["items"]
    assert items[0]["is_deleted"] is True and items[0]["body"] is None


async def test_search_scoped_to_own_conversations(client, make_user):
    a, b, c, d = [await make_user() for _ in range(4)]
    conv_ab = (await dm(client, a, b)).json()
    conv_cd = (await dm(client, c, d)).json()
    await send(client, a, conv_ab["id"], "Should I wear the ivory sherwani?")
    await send(client, c, conv_cd["id"], "My sherwani is maroon")
    r = await client.get("/messages/search", headers=a.headers, params={"q": "sherwani"})
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1 and items[0]["conversation_id"] == conv_ab["id"]
    assert (await client.get("/messages/search", headers=b.headers, params={"q": "maroon"})).json()["items"] == []
    assert len((await client.get("/messages/search", headers=d.headers, params={"q": "maroon"})).json()["items"]) == 1


async def test_moderation_block_and_flag(client, make_user):
    a, b = await make_user(), await make_user()
    conv = (await dm(client, a, b)).json()
    r = await send(client, a, conv["id"], "kys")
    assert r.status_code == 400 and r.json()["error"]["code"] == "message_blocked"
    r = await send(client, a, conv["id"], "THIS OUTFIT IS ABSOLUTELY AMAZING I LOVE IT SO MUCH")
    assert r.status_code == 201 and r.json()["moderation_status"] == "flagged"
    r = await client.post(f"/messages/conversations/{conv['id']}/messages", headers=a.headers,
                          json={"kind": "post"})
    assert r.status_code == 422


async def test_message_rate_limit(client, make_user, db):
    await set_setting(db, "messaging.messages_per_minute", 2, updated_by_id=None)
    await db.commit()
    a, b = await make_user(), await make_user()
    conv = (await dm(client, a, b)).json()
    assert (await send(client, a, conv["id"], "one")).status_code == 201
    assert (await send(client, a, conv["id"], "two")).status_code == 201
    assert (await send(client, a, conv["id"], "three")).status_code == 429


async def test_notifications_respect_presence_focus_and_mute(client, make_user, db):
    a, b = await make_user(), await make_user()
    conv = (await dm(client, a, b)).json()
    await send(client, a, conv["id"], "first")
    assert await message_notes(db, b.id) == 1
    await presence.set_focus(b.id, conv["id"])
    await send(client, a, conv["id"], "while you're looking")
    assert await message_notes(db, b.id) == 1
    await presence.clear_focus(b.id, conv["id"])
    r = await client.post(f"/messages/conversations/{conv['id']}/mute", headers=b.headers, json={"muted": True})
    assert r.status_code == 200 and r.json()["muted"] is True
    await send(client, a, conv["id"], "muted")
    assert await message_notes(db, b.id) == 1


async def test_presence_visibility(client, make_user, db):
    viewer, online, hidden, blocker = [await make_user() for _ in range(4)]
    for u in (online, hidden, blocker):
        await presence.connect(u.id)
    await set_privacy(db, hidden.id, "everyone")
    row = await db.get(UserPrivacySettings, hidden.id)
    row.show_activity_status = False
    db.add(BlockedUser(blocker_id=blocker.id, blocked_id=viewer.id))
    await db.commit()
    offline = await make_user()
    r = await client.get("/messages/presence", headers=viewer.headers,
                         params={"user_ids": f"{online.id},{hidden.id},{blocker.id},{offline.id}"})
    assert r.status_code == 200
    assert r.json() == [{"user_id": online.id, "online": True}, {"user_id": offline.id, "online": False}]
    await presence.disconnect(online.id)
    r = await client.get("/messages/presence", headers=viewer.headers, params={"user_ids": str(online.id)})
    assert r.json() == [{"user_id": online.id, "online": False}]
    assert (await client.get("/messages/presence", headers=viewer.headers, params={"user_ids": "a,b"})).status_code == 400


async def test_image_message(client, make_user):
    a, b = await make_user(), await make_user()
    conv = (await dm(client, a, b)).json()
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(buf, "JPEG")
    r = await client.post(f"/messages/conversations/{conv['id']}/images", headers=a.headers,
                          files={"image": ("fit.jpg", buf.getvalue(), "image/jpeg")}, data={"caption": "Thoughts?"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "image" and body["attachments"][0]["width"] == 20
    inbox = (await client.get("/messages/conversations", headers=b.headers)).json()
    assert inbox["items"][0]["last_message"]["attachments"][0]["url"] == body["attachments"][0]["url"]


async def test_collaboration_conversation_service(client, make_user, db):
    from tests.test_campaigns import make_brand, make_campaign, make_creator, start_collab

    brand, brand_profile = await make_brand(client, make_user)
    campaign = await make_campaign(client, brand, brand_profile["id"])
    creator = await make_creator(client, make_user)
    collab_id = (await start_collab(client, brand, creator, campaign["id"], 500_000))["collaboration_id"]
    conv = await msg_svc.get_or_create_collaboration_conversation(db, collab_id, [brand.id, creator.id], "Diwali campaign")
    again = await msg_svc.get_or_create_collaboration_conversation(db, collab_id, [brand.id, creator.id], None)
    await db.commit()
    assert conv.id == again.id and conv.kind == "collaboration"
    assert (await send(client, creator, conv.id, "Draft is ready")).status_code == 201
    assert (await client.post(f"/messages/groups/{conv.id}/leave", headers=creator.headers)).status_code == 400
    r = await client.post(f"/messages/groups/{conv.id}/members", headers=brand.headers, json={"user_ids": [creator.id]})
    assert r.status_code == 403


# ---------------------------------------------------------------- WebSocket (driven in-loop over raw ASGI)
class WSClient:
    def __init__(self) -> None:
        self.to_app: asyncio.Queue = asyncio.Queue()
        self.from_app: asyncio.Queue = asyncio.Queue()
        self.task: asyncio.Task | None = None

    async def connect(self) -> None:
        scope = {"type": "websocket", "asgi": {"version": "3.0", "spec_version": "2.3"}, "path": "/ws",
                 "raw_path": b"/ws", "root_path": "", "query_string": b"", "headers": [], "scheme": "ws",
                 "server": ("test", 80), "client": ("127.0.0.1", 5555), "subprotocols": [], "state": {}}
        self.task = asyncio.create_task(app(scope, self.to_app.get, self.from_app.put))
        await self.to_app.put({"type": "websocket.connect"})
        assert (await self.recv())["type"] == "websocket.accept"

    async def send(self, obj) -> None:
        await self.to_app.put({"type": "websocket.receive", "text": json.dumps(obj)})

    async def recv(self, wait: float = 5.0) -> dict:
        return await asyncio.wait_for(self.from_app.get(), wait)

    async def recv_json(self, wait: float = 5.0) -> dict:
        msg = await self.recv(wait)
        assert msg["type"] == "websocket.send", msg
        return json.loads(msg["text"])

    async def recv_event(self, event: str, wait: float = 5.0) -> dict:
        while True:
            data = await self.recv_json(wait)
            if data.get("event") == event or data.get("type") == event:
                return data

    async def disconnect(self) -> None:
        await self.to_app.put({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(self.task, 5)


async def test_ws_rejects_bad_token():
    ws = WSClient()
    await ws.connect()
    await ws.send({"type": "auth", "token": "not-a-jwt"})
    err = await ws.recv_json()
    assert err["type"] == "error" and err["code"] == "invalid_token"
    close = await ws.recv()
    assert close["type"] == "websocket.close" and close["code"] == ws_module.CLOSE_UNAUTHORIZED
    await asyncio.wait_for(ws.task, 5)


async def test_ws_rejects_non_auth_first_frame_and_timeout(monkeypatch, make_user):
    ws = WSClient()
    await ws.connect()
    await ws.send({"type": "ping"})
    assert (await ws.recv_json())["type"] == "error"
    assert (await ws.recv())["code"] == ws_module.CLOSE_UNAUTHORIZED
    await asyncio.wait_for(ws.task, 5)

    monkeypatch.setattr(ws_module, "AUTH_TIMEOUT", 0.1)
    ws = WSClient()
    await ws.connect()
    assert (await ws.recv_json())["code"] == "auth_timeout"
    assert (await ws.recv())["code"] == ws_module.CLOSE_UNAUTHORIZED
    await asyncio.wait_for(ws.task, 5)


async def test_ws_revoked_session_rejected(client, make_user):
    u = await make_user()
    assert (await client.post("/auth/logout", headers=u.headers)).status_code == 200
    ws = WSClient()
    await ws.connect()
    await ws.send({"type": "auth", "token": u.access_token})
    assert (await ws.recv_json())["code"] == "session_revoked"


async def test_ws_message_typing_and_presence(client, make_user):
    a, b = await make_user(), await make_user()
    conv = (await dm(client, a, b)).json()
    ws = WSClient()
    await ws.connect()
    await ws.send({"type": "auth", "token": b.access_token})
    assert await ws.recv_json() == {"type": "auth_ok", "user_id": b.id}
    online = await presence.online_map([b.id])
    assert online == {b.id: True}

    await ws.send({"type": "ping"})
    assert (await ws.recv_event("pong"))["type"] == "pong"

    # A message sent over HTTP by `a` is pushed to b's socket through Redis pub/sub.
    m = (await send(client, a, conv["id"], "Realtime hello")).json()
    event = await ws.recv_event("message")
    assert event["conversation_id"] == conv["id"] and event["message"]["id"] == m["id"]

    # b types -> a's channel receives a typing event; non-members cannot type.
    pubsub = get_redis().pubsub()
    await pubsub.subscribe(f"user:{a.id}:events")
    await ws.send({"type": "typing", "conversation_id": conv["id"]})
    await ws.send({"type": "ping"})
    await ws.recv_event("pong")
    got = None
    for _ in range(50):
        msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
        if msg:
            got = json.loads(msg["data"])
            break
    await pubsub.aclose()
    assert got == {"event": "typing", "conversation_id": conv["id"], "user_id": b.id}
    assert await presence.is_focused(b.id, conv["id"])

    # Read receipt over the socket.
    await ws.send({"type": "read", "conversation_id": conv["id"], "message_id": m["id"]})
    await ws.send({"type": "ping"})
    await ws.recv_event("pong")
    inbox = (await client.get("/messages/conversations", headers=b.headers)).json()
    assert inbox["items"][0]["unread_count"] == 0

    await ws.send({"type": "bogus"})
    assert (await ws.recv_json())["code"] == "unknown_event"
    await ws.disconnect()
    assert await presence.online_map([b.id]) == {b.id: False}
    assert not await presence.is_focused(b.id, conv["id"])
