from __future__ import annotations

from sqlalchemy import select, text

from app.db.models.follows import Follow
from app.db.models.identity import UserProfile
from app.db.models.notifications import Notification
from app.db.session import SessionLocal
from app.services.follows import can_view_user_content, is_blocked_either
from app.services.platform_settings import set_setting


async def counts(user_id: int) -> tuple[int, int]:
    async with SessionLocal() as s:
        p = await s.get(UserProfile, user_id)
        return p.followers_count, p.following_count


async def notes(user_id: int, type_: str) -> list[Notification]:
    async with SessionLocal() as s:
        return list((await s.execute(
            select(Notification).where(Notification.user_id == user_id, Notification.type == type_)
        )).scalars())


async def make_private(client, user) -> None:
    r = await client.put("/users/me/privacy", headers=user.headers, json={"is_private": True})
    assert r.status_code == 200


async def test_follow_public_account_and_counts(client, make_user):
    a = await make_user("fa_u")
    b = await make_user("fb_u")
    r = await client.post(f"/users/{b.id}/follow", headers=a.headers)
    assert r.status_code == 200 and r.json() == {"user_id": b.id, "status": "accepted"}
    assert await counts(b.id) == (1, 0) and await counts(a.id) == (0, 1)
    assert len(await notes(b.id, "follow")) == 1
    # Idempotent: no double counting or duplicate notification.
    r = await client.post(f"/users/{b.id}/follow", headers=a.headers)
    assert r.json()["status"] == "accepted"
    assert await counts(b.id) == (1, 0) and len(await notes(b.id, "follow")) == 1

    assert (await client.delete(f"/users/{b.id}/follow", headers=a.headers)).status_code == 200
    assert await counts(b.id) == (0, 0) and await counts(a.id) == (0, 0)
    assert (await client.delete(f"/users/{b.id}/follow", headers=a.headers)).status_code == 200
    assert await counts(b.id) == (0, 0)


async def test_follow_validation(client, make_user):
    a = await make_user("fv_u")
    assert (await client.post(f"/users/{a.id}/follow", headers=a.headers)).status_code == 400
    assert (await client.post("/users/999999/follow", headers=a.headers)).status_code == 404
    assert (await client.post(f"/users/{a.id}/follow")).status_code == 401


async def test_private_account_request_flow(client, make_user):
    owner = await make_user("po_u")
    f1 = await make_user("pf1")
    f2 = await make_user("pf2")
    await make_private(client, owner)
    for f in (f1, f2):
        assert (await client.post(f"/users/{owner.id}/follow", headers=f.headers)).json()["status"] == "pending"
    assert await counts(owner.id) == (0, 0) and await counts(f1.id) == (0, 0)
    assert len(await notes(owner.id, "follow_request")) == 2

    r = await client.get("/users/me/follow-requests", headers=owner.headers)
    assert r.json()["total"] == 2 and {i["username"] for i in r.json()["items"]} == {"pf1", "pf2"}

    assert (await client.post(f"/users/me/follow-requests/{f1.id}/accept", headers=owner.headers)).status_code == 200
    assert await counts(owner.id) == (1, 0) and await counts(f1.id) == (0, 1)
    assert len(await notes(f1.id, "follow")) == 1
    # Accepting twice is a 404 (no longer pending) and does not double count.
    assert (await client.post(f"/users/me/follow-requests/{f1.id}/accept", headers=owner.headers)).status_code == 404
    assert await counts(owner.id) == (1, 0)

    assert (await client.post(f"/users/me/follow-requests/{f2.id}/reject", headers=owner.headers)).status_code == 200
    assert (await client.get("/users/me/follow-requests", headers=owner.headers)).json()["total"] == 0
    assert await counts(f2.id) == (0, 0)

    # Cancelling a pending request does not touch counters.
    await client.post(f"/users/{owner.id}/follow", headers=f2.headers)
    await client.delete(f"/users/{owner.id}/follow", headers=f2.headers)
    assert await counts(owner.id) == (1, 0)


async def test_switching_to_public_accepts_pending(client, make_user):
    owner = await make_user("sw_u")
    fans = [await make_user(f"swf{i}") for i in range(3)]
    await make_private(client, owner)
    for f in fans:
        await client.post(f"/users/{owner.id}/follow", headers=f.headers)
    await client.put("/users/me/privacy", headers=owner.headers, json={"is_private": False})
    assert await counts(owner.id) == (3, 0)
    for f in fans:
        assert await counts(f.id) == (0, 1)
    async with SessionLocal() as s:
        statuses = (await s.execute(select(Follow.status).where(Follow.followee_id == owner.id))).scalars().all()
    assert set(statuses) == {"accepted"}


async def test_remove_follower(client, make_user):
    owner = await make_user("rmo")
    fan = await make_user("rmf")
    await client.post(f"/users/{owner.id}/follow", headers=fan.headers)
    assert (await client.delete(f"/users/me/followers/{fan.id}", headers=owner.headers)).status_code == 200
    assert await counts(owner.id) == (0, 0) and await counts(fan.id) == (0, 0)
    assert (await client.delete(f"/users/me/followers/{fan.id}", headers=owner.headers)).status_code == 404


async def test_followers_lists_and_private_visibility(client, make_user):
    owner = await make_user("lo_u")
    fan = await make_user("lf_u")
    stranger = await make_user("ls_u")
    await client.post(f"/users/{owner.id}/follow", headers=fan.headers)
    r = await client.get(f"/users/{owner.id}/followers")
    assert r.status_code == 200 and r.json()["total"] == 1 and r.json()["items"][0]["username"] == "lf_u"
    assert "email" not in r.json()["items"][0]
    r = await client.get(f"/users/{fan.id}/following")
    assert r.json()["items"][0]["username"] == "lo_u"

    await make_private(client, owner)
    assert (await client.get(f"/users/{owner.id}/followers")).status_code == 403
    assert (await client.get(f"/users/{owner.id}/following", headers=stranger.headers)).status_code == 403
    assert (await client.get(f"/users/{owner.id}/followers", headers=fan.headers)).status_code == 200
    assert (await client.get(f"/users/{owner.id}/followers", headers=owner.headers)).status_code == 200

    # Pagination
    for i in range(3):
        u = await make_user(f"lp{i}")
        await client.post(f"/users/{stranger.id}/follow", headers=u.headers)
    r = await client.get(f"/users/{stranger.id}/followers", params={"limit": 2, "offset": 0})
    assert r.json()["total"] == 3 and len(r.json()["items"]) == 2
    r = await client.get(f"/users/{stranger.id}/followers", params={"limit": 2, "offset": 2})
    assert len(r.json()["items"]) == 1


async def test_block_removes_follows_both_ways(client, make_user):
    a = await make_user("ba_u")
    b = await make_user("bb_u")
    await client.post(f"/users/{b.id}/follow", headers=a.headers)
    await client.post(f"/users/{a.id}/follow", headers=b.headers)
    assert await counts(a.id) == (1, 1) and await counts(b.id) == (1, 1)

    assert (await client.post(f"/users/{b.id}/block", headers=a.headers)).status_code == 200
    assert await counts(a.id) == (0, 0) and await counts(b.id) == (0, 0)
    # Blocked user cannot follow the blocker (looks like the account does not exist)...
    assert (await client.post(f"/users/{a.id}/follow", headers=b.headers)).status_code == 404
    # ...and the blocker must unblock first.
    r = await client.post(f"/users/{b.id}/follow", headers=a.headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "user_blocked"
    assert (await client.get(f"/users/{a.id}/followers", headers=b.headers)).status_code == 404

    r = await client.get("/users/me/blocked", headers=a.headers)
    assert r.json()["total"] == 1 and r.json()["items"][0]["id"] == b.id
    assert (await client.post(f"/users/{b.id}/block", headers=a.headers)).status_code == 200  # idempotent
    assert (await client.post(f"/users/{a.id}/block", headers=a.headers)).status_code == 400

    async with SessionLocal() as s:
        assert await is_blocked_either(s, a.id, b.id) and await is_blocked_either(s, b.id, a.id)
        assert not await can_view_user_content(s, b.id, a.id)
        assert await can_view_user_content(s, None, a.id)

    assert (await client.delete(f"/users/{b.id}/block", headers=a.headers)).status_code == 200
    assert (await client.post(f"/users/{a.id}/follow", headers=b.headers)).json()["status"] == "accepted"
    async with SessionLocal() as s:
        assert not await is_blocked_either(s, a.id, b.id)


async def test_blocked_user_does_not_notify(client, make_user):
    a = await make_user("bn_a")
    b = await make_user("bn_b")
    await client.post(f"/users/{b.id}/block", headers=a.headers)
    await client.delete(f"/users/{b.id}/block", headers=a.headers)
    await client.post(f"/users/{a.id}/follow", headers=b.headers)
    assert len(await notes(a.id, "follow")) == 1


async def test_can_view_user_content_rules(client, make_user):
    owner = await make_user("cv_owner")
    fan = await make_user("cv_fan")
    other = await make_user("cv_other")
    await make_private(client, owner)
    await client.post(f"/users/{owner.id}/follow", headers=fan.headers)
    async with SessionLocal() as s:
        assert await can_view_user_content(s, owner.id, owner.id)
        assert not await can_view_user_content(s, None, owner.id)
        assert not await can_view_user_content(s, fan.id, owner.id)  # still pending
    await client.post(f"/users/me/follow-requests/{fan.id}/accept", headers=owner.headers)
    async with SessionLocal() as s:
        assert await can_view_user_content(s, fan.id, owner.id)
        assert not await can_view_user_content(s, other.id, owner.id)
        await s.execute(text("UPDATE users SET status='banned' WHERE id=:id"), {"id": owner.id})
        assert not await can_view_user_content(s, fan.id, owner.id)


async def test_mutes(client, make_user):
    a = await make_user("ma_u")
    b = await make_user("mb_u")
    assert (await client.post(f"/users/{b.id}/mute", headers=a.headers)).status_code == 200
    assert (await client.post(f"/users/{b.id}/mute", headers=a.headers)).status_code == 200
    r = await client.get("/users/me/muted", headers=a.headers)
    assert r.json()["total"] == 1 and r.json()["items"][0]["username"] == "mb_u"
    assert (await client.post(f"/users/{a.id}/mute", headers=a.headers)).status_code == 400
    assert (await client.post("/users/999999/mute", headers=a.headers)).status_code == 404
    assert (await client.delete(f"/users/{b.id}/mute", headers=a.headers)).status_code == 200
    assert (await client.get("/users/me/muted", headers=a.headers)).json()["total"] == 0
    # Muting does not affect follow relationships.
    await client.post(f"/users/{b.id}/follow", headers=a.headers)
    await client.post(f"/users/{b.id}/mute", headers=a.headers)
    assert await counts(b.id) == (1, 0)


async def test_follow_rate_limit(client, make_user):
    async with SessionLocal() as s:
        await set_setting(s, "social.follows_per_hour", 2, updated_by_id=None)
        await s.commit()
    actor = await make_user("rl_u")
    targets = [await make_user(f"rlt{i}") for i in range(3)]
    assert (await client.post(f"/users/{targets[0].id}/follow", headers=actor.headers)).status_code == 200
    assert (await client.post(f"/users/{targets[1].id}/follow", headers=actor.headers)).status_code == 200
    r = await client.post(f"/users/{targets[2].id}/follow", headers=actor.headers)
    assert r.status_code == 429
    assert await counts(actor.id) == (0, 2)


async def test_follow_requires_social_permission(client, make_user):
    a = await make_user("np_a")
    b = await make_user("np_b")
    async with SessionLocal() as s:
        await s.execute(text("DELETE FROM user_roles WHERE user_id=:id"), {"id": a.id})
        await s.commit()
    assert (await client.post(f"/users/{b.id}/follow", headers=a.headers)).status_code == 403
