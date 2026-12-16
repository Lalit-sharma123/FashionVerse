from __future__ import annotations

from sqlalchemy import select

from app.db.models.identity import User
from app.db.models.notifications import Notification
from app.db.session import SessionLocal
from app.services.registries import MODERATION_TARGETS
from tests.test_posts import block, follow, make_post, mute, set_private


async def _notes(db, user, type_: str) -> list[Notification]:
    return list((await db.execute(select(Notification).where(Notification.user_id == user.id,
                                                             Notification.type == type_))).scalars().all())


async def test_like_is_idempotent_and_notifies(client, make_user, db):
    a = await make_user("likeauthor")
    b = await make_user("liker")
    p = await make_post(client, a)
    for _ in range(2):
        r = await client.post(f"/posts/{p['id']}/like", headers=b.headers)
        assert r.status_code == 200 and r.json() == {"liked": True, "like_count": 1}
    assert len(await _notes(db, a, "like")) == 1
    post = (await client.get(f"/posts/{p['id']}", headers=b.headers)).json()
    assert post["like_count"] == 1 and post["viewer"]["liked"] is True
    likers = (await client.get(f"/posts/{p['id']}/likes")).json()
    assert [x["user"]["username"] for x in likers["items"]] == ["liker"]
    for _ in range(2):
        r = await client.delete(f"/posts/{p['id']}/like", headers=b.headers)
        assert r.json() == {"liked": False, "like_count": 0}


async def test_muted_actor_does_not_notify(client, make_user, db):
    a = await make_user("muteauthor")
    b = await make_user("mutedliker")
    await mute(a, b)
    p = await make_post(client, a)
    await client.post(f"/posts/{p['id']}/like", headers=b.headers)
    assert await _notes(db, a, "like") == []


async def test_blocked_user_cannot_engage(client, make_user):
    a = await make_user("blkauthor")
    b = await make_user("blkd")
    p = await make_post(client, a)
    await block(a, b)
    assert (await client.post(f"/posts/{p['id']}/like", headers=b.headers)).status_code == 404
    assert (await client.post(f"/posts/{p['id']}/comments", headers=b.headers, json={"body": "hi"})).status_code == 404


async def test_reactions(client, make_user):
    a = await make_user("reactauthor")
    b = await make_user("reactor")
    p = await make_post(client, a)
    assert (await client.put(f"/posts/{p['id']}/reaction", headers=b.headers, json={"emoji": "💩"})).status_code == 400
    r = await client.put(f"/posts/{p['id']}/reaction", headers=b.headers, json={"emoji": "🔥"})
    assert r.json() == {"reaction": "🔥"}
    await client.put(f"/posts/{p['id']}/reaction", headers=b.headers, json={"emoji": "😍"})
    assert (await client.get(f"/posts/{p['id']}", headers=b.headers)).json()["viewer"]["reaction"] == "😍"
    await client.delete(f"/posts/{p['id']}/reaction", headers=b.headers)
    assert (await client.get(f"/posts/{p['id']}", headers=b.headers)).json()["viewer"]["reaction"] is None


async def test_nested_comments_counts_and_notifications(client, make_user, db):
    a = await make_user("cauthor")
    b = await make_user("commenter")
    c = await make_user("replier")
    p = await make_post(client, a)
    r = await client.post(f"/posts/{p['id']}/comments", headers=b.headers, json={"body": "Nice @replier"})
    assert r.status_code == 201, r.text
    top = r.json()
    assert top["depth"] == 1
    r1 = (await client.post(f"/posts/{p['id']}/comments", headers=c.headers,
                            json={"body": "thanks", "parent_id": top["id"]})).json()
    r2 = (await client.post(f"/posts/{p['id']}/comments", headers=a.headers,
                            json={"body": "deeper", "parent_id": r1["id"]})).json()
    assert r2["depth"] == 3
    r = await client.post(f"/posts/{p['id']}/comments", headers=b.headers, json={"body": "too deep", "parent_id": r2["id"]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "max_depth"
    for i in range(3):
        await client.post(f"/posts/{p['id']}/comments", headers=c.headers, json={"body": f"r{i}", "parent_id": top["id"]})

    assert (await client.get(f"/posts/{p['id']}")).json()["comment_count"] == 6
    listing = (await client.get(f"/posts/{p['id']}/comments")).json()
    assert len(listing["items"]) == 1
    first = listing["items"][0]
    assert first["reply_count"] == 4 and len(first["replies"]) == 2 and first["replies"][0]["body"] == "thanks"
    replies = (await client.get(f"/comments/{top['id']}/replies", params={"limit": 3})).json()
    assert len(replies["items"]) == 3 and replies["next_cursor"]
    more = (await client.get(f"/comments/{top['id']}/replies", params={"limit": 3, "cursor": replies["next_cursor"]})).json()
    assert len(more["items"]) == 1

    assert len(await _notes(db, a, "comment")) == 5  # every comment on the post by someone else
    assert len(await _notes(db, c, "reply")) == 1  # a replied to c
    assert len(await _notes(db, b, "reply")) == 4
    assert len(await _notes(db, c, "mention")) == 1


async def test_comment_edit_delete_permissions(client, make_user):
    a = await make_user("perma")
    b = await make_user("permb")
    x = await make_user("permx")
    p = await make_post(client, a)
    cm = (await client.post(f"/posts/{p['id']}/comments", headers=b.headers, json={"body": "first"})).json()
    reply = (await client.post(f"/posts/{p['id']}/comments", headers=x.headers,
                               json={"body": "reply", "parent_id": cm["id"]})).json()
    assert (await client.patch(f"/comments/{cm['id']}", headers=x.headers, json={"body": "hack"})).status_code == 403
    r = await client.patch(f"/comments/{cm['id']}", headers=b.headers, json={"body": "edited"})
    assert r.status_code == 200 and r.json()["body"] == "edited"
    assert (await client.delete(f"/comments/{cm['id']}", headers=x.headers)).status_code == 403
    # post author may delete others' comments
    assert (await client.delete(f"/comments/{cm['id']}", headers=a.headers)).status_code == 204
    listing = (await client.get(f"/posts/{p['id']}/comments")).json()["items"]
    assert listing[0]["is_deleted"] is True and listing[0]["body"] is None and listing[0]["author"] is None
    assert listing[0]["replies"][0]["id"] == reply["id"]
    assert (await client.get(f"/posts/{p['id']}")).json()["comment_count"] == 1
    assert (await client.delete(f"/comments/{reply['id']}", headers=x.headers)).status_code == 204
    assert (await client.get(f"/posts/{p['id']}/comments")).json()["items"] == []


async def test_comment_likes_idempotent_and_moderation(client, make_user):
    a = await make_user("cla")
    b = await make_user("clb")
    p = await make_post(client, a)
    cm = (await client.post(f"/posts/{p['id']}/comments", headers=b.headers, json={"body": "first"})).json()
    for _ in range(2):
        r = await client.post(f"/comments/{cm['id']}/like", headers=a.headers)
        assert r.json() == {"liked": True, "like_count": 1}
    listing = (await client.get(f"/posts/{p['id']}/comments", headers=a.headers)).json()["items"]
    assert listing[0]["liked"] is True and listing[0]["my_reaction"] == "❤️"
    r = await client.delete(f"/comments/{cm['id']}/like", headers=a.headers)
    assert r.json() == {"liked": False, "like_count": 0}

    target = MODERATION_TARGETS["comment"]
    async with SessionLocal() as s:
        assert await target.owner_of(s, cm["id"]) == b.id
        await target.hide(s, cm["id"], "harassment")
        await target.hide(s, cm["id"], "harassment")  # idempotent
        await s.commit()
    assert (await client.get(f"/posts/{p['id']}/comments")).json()["items"] == []
    assert (await client.get(f"/posts/{p['id']}")).json()["comment_count"] == 0
    async with SessionLocal() as s:
        await target.restore(s, cm["id"])
        await s.commit()
    assert len((await client.get(f"/posts/{p['id']}/comments")).json()["items"]) == 1
    assert (await client.get(f"/posts/{p['id']}")).json()["comment_count"] == 1


async def test_comments_hidden_from_blocked_viewers(client, make_user):
    a = await make_user("cba")
    b = await make_user("cbb")
    v = await make_user("cbv")
    p = await make_post(client, a)
    await client.post(f"/posts/{p['id']}/comments", headers=b.headers, json={"body": "from b"})
    await block(v, b)
    assert (await client.get(f"/posts/{p['id']}/comments", headers=v.headers)).json()["items"] == []
    assert len((await client.get(f"/posts/{p['id']}/comments")).json()["items"]) == 1


async def test_comment_points_awarded(client, make_user, db):
    a = await make_user("pta")
    b = await make_user("ptb")
    p = await make_post(client, a)
    await client.post(f"/posts/{p['id']}/comments", headers=b.headers, json={"body": "points"})
    pts_a = (await db.execute(select(User.points).where(User.id == a.id))).scalar_one()
    pts_b = (await db.execute(select(User.points).where(User.id == b.id))).scalar_one()
    assert pts_a > 0 and pts_b > 0


async def test_bookmarks_idempotent_and_listing(client, make_user):
    a = await make_user("bma")
    b = await make_user("bmb")
    p1 = await make_post(client, a)
    p2 = await make_post(client, a)
    for _ in range(2):
        r = await client.post(f"/posts/{p1['id']}/bookmark", headers=b.headers)
        assert r.json() == {"saved": True, "save_count": 1}
    await client.post(f"/posts/{p2['id']}/bookmark", headers=b.headers)
    r = (await client.get("/users/me/bookmarks", headers=b.headers, params={"limit": 1})).json()
    assert r["items"][0]["id"] == p2["id"] and r["items"][0]["viewer"]["saved"] is True and r["next_cursor"]
    r2 = (await client.get("/users/me/bookmarks", headers=b.headers, params={"limit": 1, "cursor": r["next_cursor"]})).json()
    assert r2["items"][0]["id"] == p1["id"]
    # posts that become invisible drop out of bookmarks
    await set_private(a)
    assert (await client.get("/users/me/bookmarks", headers=b.headers)).json()["items"] == []
    assert (await client.delete(f"/posts/{p1['id']}/bookmark", headers=b.headers)).json()["save_count"] == 0


async def test_share_counts_and_stats(client, make_user):
    a = await make_user("sha")
    b = await make_user("shb")
    p = await make_post(client, a)
    r = await client.post(f"/posts/{p['id']}/share", headers=b.headers, json={"channel": "whatsapp"})
    assert r.status_code == 200 and r.json()["share_count"] == 1 and r.json()["url"].endswith(f"/p/{p['id']}")
    assert (await client.post(f"/posts/{p['id']}/share", headers=b.headers, json={"channel": "fax"})).status_code == 422
    await client.post(f"/posts/{p['id']}/bookmark", headers=b.headers)
    stats = (await client.get(f"/posts/{p['id']}/stats", headers=a.headers)).json()
    assert stats[0]["shares"] == 1 and stats[0]["saves"] == 1


async def test_collections(client, make_user):
    a = await make_user("cola")
    b = await make_user("colb")
    p = await make_post(client, a)
    pub = (await client.post("/collections", headers=b.headers, json={"name": "Summer fits"})).json()
    priv = (await client.post("/collections", headers=b.headers, json={"name": "Secret", "is_private": True})).json()
    assert (await client.post("/collections", headers=b.headers, json={"name": "summer FITS"})).status_code == 409
    for _ in range(2):
        r = await client.post(f"/collections/{pub['id']}/items/{p['id']}", headers=b.headers)
        assert r.status_code == 200 and r.json()["items_count"] == 1
    assert r.json()["cover_url"]
    assert (await client.post(f"/collections/{pub['id']}/items/{p['id']}", headers=a.headers)).status_code == 403
    assert (await client.post(f"/collections/{priv['id']}/items/{p['id']}", headers=a.headers)).status_code == 404

    detail = (await client.get(f"/collections/{pub['id']}")).json()
    assert detail["items"][0]["id"] == p["id"]
    assert (await client.get(f"/collections/{priv['id']}", headers=a.headers)).status_code == 404
    assert (await client.get(f"/collections/{priv['id']}", headers=b.headers)).status_code == 200
    others = (await client.get(f"/users/{b.id}/collections", headers=a.headers)).json()
    assert [c["name"] for c in others["items"]] == ["Summer fits"]
    mine = (await client.get("/collections", headers=b.headers)).json()
    assert mine["total"] == 2

    r = await client.patch(f"/collections/{pub['id']}", headers=b.headers, json={"name": "Renamed", "is_private": True})
    assert r.json()["name"] == "Renamed" and r.json()["is_private"] is True
    # deleting the post removes it from collections and fixes counts
    await client.delete(f"/posts/{p['id']}", headers=a.headers)
    assert (await client.get(f"/collections/{pub['id']}", headers=b.headers)).json()["items_count"] == 0
    assert (await client.delete(f"/collections/{pub['id']}", headers=a.headers)).status_code == 404
    assert (await client.delete(f"/collections/{pub['id']}", headers=b.headers)).status_code == 204


async def test_followers_only_post_engagement(client, make_user):
    a = await make_user("foa")
    fan = await make_user("fofan")
    other = await make_user("foother")
    await follow(fan, a)
    p = await make_post(client, a, visibility="followers")
    assert (await client.post(f"/posts/{p['id']}/like", headers=fan.headers)).status_code == 200
    assert (await client.post(f"/posts/{p['id']}/like", headers=other.headers)).status_code == 404
