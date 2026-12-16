from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

from PIL import Image
from sqlalchemy import select, text

from app.db.models.business import BrandProfile
from app.db.models.notifications import Notification
from app.db.models.social import ContentFlag, Hashtag, Mention, Post
from app.db.session import SessionLocal
from app.services.posts import parse_hashtags, parse_mentions, publish_due_posts
from app.services.registries import MODERATION_TARGETS
from tests.conftest import make_product


# ---------------------------------------------------------------- helpers (imported by other test modules)
def png_bytes(color: tuple[int, int, int] = (200, 30, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(buf, "PNG")
    return buf.getvalue()


async def upload(client, user) -> int:
    r = await client.post("/media/uploads", headers=user.headers,
                          files={"file": ("a.png", png_bytes(), "image/png")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def make_post(client, user, **fields) -> dict:
    body = {"caption": "hello world", **fields}
    if "media" not in body and body.get("status", "published") != "draft":
        body["media"] = [{"upload_id": await upload(client, user)}]
    r = await client.post("/posts", headers=user.headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def sql(stmt: str, **params) -> None:
    async with SessionLocal() as s:
        await s.execute(text(stmt), params)
        await s.commit()


async def follow(a, b, status: str = "accepted") -> None:
    await sql("INSERT INTO follows (follower_id, followee_id, status) VALUES (:a, :b, :s)", a=a.id, b=b.id, s=status)


async def block(a, b) -> None:
    await sql("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)", a=a.id, b=b.id)


async def mute(a, b) -> None:
    await sql("INSERT INTO muted_users (muter_id, muted_id) VALUES (:a, :b)", a=a.id, b=b.id)


async def set_private(u, value: bool = True) -> None:
    await sql("UPDATE user_privacy_settings SET is_private = :v WHERE user_id = :u", v=value, u=u.id)


async def posts_count(user) -> int:
    async with SessionLocal() as s:
        return (await s.execute(text("SELECT posts_count FROM user_profiles WHERE user_id = :u"),
                                {"u": user.id})).scalar_one()


# ---------------------------------------------------------------- parsing
def test_parse_hashtags_and_mentions():
    assert parse_hashtags("Love #OOTD and #ootd #Street_Style! #123 a#b") == ["ootd", "street_style"]
    assert parse_mentions("hi @Alice, @bob. and mail@x.com @alice") == ["alice", "bob"]


# ---------------------------------------------------------------- create / read
async def test_create_post_full(client, make_user, db):
    author = await make_user("author1")
    friend = await make_user("friend1")
    jacket = await make_product("Bomber jacket")
    p = await make_post(client, author, caption="Fit check #OOTD #streetwear with @friend1",
                        hashtags=["#Summer"], categories=["Streetwear"], colors=["Black"], occasion="Party",
                        season="Summer", outfit_details={"pieces": [{"label": "Jacket", "brand": "Zara",
                                                                     "price_paise": 499900}]},
                        user_tags=[{"user_id": friend.id, "x_pct": 10, "y_pct": 20}],
                        product_tags=[{"product_id": jacket, "x_pct": 50, "y_pct": 50, "label": "Jacket"}])
    assert p["status"] == "published" and p["published_at"]
    assert sorted(p["hashtags"]) == ["ootd", "streetwear", "summer"]
    assert p["mentions"] == ["friend1"]
    assert p["categories"] == ["streetwear"] and p["colors"] == ["black"] and p["occasion"] == "party"
    assert p["user_tags"][0]["user"]["username"] == "friend1"
    assert p["product_tags"][0]["product_id"] == jacket
    assert p["media"][0]["media_type"] == "image" and p["post_type"] == "outfit"
    assert p["viewer"]["is_author"] is True
    assert await posts_count(author) == 1
    tag = (await db.execute(select(Hashtag).where(Hashtag.name == "ootd"))).scalar_one()
    assert tag.post_count == 1
    notes = (await db.execute(select(Notification).where(Notification.user_id == friend.id))).scalars().all()
    assert {n.type for n in notes} == {"mention"} and len(notes) == 1  # tag + mention deduped

    r = await client.get(f"/posts/{p['id']}")
    assert r.status_code == 200 and r.json()["viewer"]["liked"] is False


async def test_upload_ownership_and_single_use(client, make_user):
    a = await make_user("upa")
    b = await make_user("upb")
    up = await upload(client, a)
    r = await client.post("/posts", headers=b.headers, json={"caption": "x", "media": [{"upload_id": up}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_upload"
    await make_post(client, a, media=[{"upload_id": up}])
    r = await client.post("/posts", headers=a.headers, json={"caption": "x", "media": [{"upload_id": up}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "upload_attached"
    r = await client.post("/posts", headers=a.headers, json={"caption": "no media"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "media_required"
    bad = await client.post("/media/uploads", headers=a.headers, files={"file": ("a.png", b"notimage", "image/png")})
    assert bad.status_code == 400


async def test_text_moderation_block_and_flag(client, make_user, db):
    u = await make_user("modu")
    up = await upload(client, u)
    r = await client.post("/posts", headers=u.headers, json={"caption": "crypto giveaway now", "media": [{"upload_id": up}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "content_rejected"
    p = await make_post(client, u, caption="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA look")
    flags = (await db.execute(select(ContentFlag).where(ContentFlag.target_id == p["id"]))).scalars().all()
    assert flags and "repeated_characters" in flags[0].reasons and flags[0].target_type == "post"
    # flagged posts are still published and visible directly
    assert (await client.get(f"/posts/{p['id']}")).status_code == 200


async def test_sponsored_requires_brand_and_gets_disclosure(client, make_user, db):
    u = await make_user("spon")
    brand = BrandProfile(owner_user_id=u.id, name="Acme", slug="acme")
    db.add(brand)
    await db.commit()
    up = await upload(client, u)
    r = await client.post("/posts", headers=u.headers, json={"caption": "x", "is_sponsored": True,
                                                             "media": [{"upload_id": up}]})
    assert r.status_code == 422
    p = await make_post(client, u, is_sponsored=True, sponsor_brand_id=brand.id)
    assert p["disclosure_label"] == "Paid partnership with Acme"
    assert p["brand_tags"][0]["brand_id"] == brand.id
    r = await client.patch(f"/posts/{p['id']}", headers=u.headers, json={"is_sponsored": False})
    assert r.status_code == 400 and r.json()["error"]["code"] == "disclosure_locked"


async def test_visibility_privacy_and_blocks(client, make_user):
    author = await make_user("vauthor")
    fan = await make_user("vfan")
    stranger = await make_user("vstranger")
    await follow(fan, author)
    pub = await make_post(client, author, visibility="public")
    fol = await make_post(client, author, visibility="followers")
    prv = await make_post(client, author, visibility="private")

    assert (await client.get(f"/posts/{pub['id']}")).status_code == 200
    assert (await client.get(f"/posts/{fol['id']}")).status_code == 404
    assert (await client.get(f"/posts/{fol['id']}", headers=fan.headers)).status_code == 200
    assert (await client.get(f"/posts/{fol['id']}", headers=stranger.headers)).status_code == 404
    assert (await client.get(f"/posts/{prv['id']}", headers=fan.headers)).status_code == 404
    assert (await client.get(f"/posts/{prv['id']}", headers=author.headers)).status_code == 200

    await set_private(author)
    assert (await client.get(f"/posts/{pub['id']}", headers=stranger.headers)).status_code == 404
    assert (await client.get(f"/posts/{pub['id']}", headers=fan.headers)).status_code == 200
    r = await client.get(f"/users/{author.id}/posts", headers=stranger.headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "private_account"
    r = await client.get(f"/users/{author.id}/posts", headers=fan.headers)
    assert {p["id"] for p in r.json()["items"]} == {pub["id"], fol["id"]}
    r = await client.get(f"/users/{author.id}/posts", headers=author.headers)
    assert len(r.json()["items"]) == 3

    await block(author, fan)
    assert (await client.get(f"/posts/{pub['id']}", headers=fan.headers)).status_code == 404
    assert (await client.get(f"/users/{author.id}/posts", headers=fan.headers)).status_code == 404


async def test_user_posts_cursor(client, make_user):
    u = await make_user("pager")
    ids = [(await make_post(client, u, caption=f"post {i}"))["id"] for i in range(5)]
    seen, cursor = [], None
    while True:
        r = await client.get(f"/users/{u.id}/posts", params={"limit": 2, **({"cursor": cursor} if cursor else {})})
        body = r.json()
        seen += [p["id"] for p in body["items"]]
        cursor = body["next_cursor"]
        if not cursor:
            break
    assert seen == list(reversed(ids))


# ---------------------------------------------------------------- edit / delete
async def test_update_resyncs_hashtags_and_mentions(client, make_user, db):
    u = await make_user("editor")
    await make_user("newguy")
    p = await make_post(client, u, caption="old #alpha", hashtags=["keep"])
    r = await client.patch(f"/posts/{p['id']}", headers=u.headers, json={"caption": "new #beta hi @newguy"})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["hashtags"]) == ["beta", "keep"] and r.json()["mentions"] == ["newguy"]
    counts = dict((await db.execute(select(Hashtag.name, Hashtag.post_count))).all())
    assert counts == {"alpha": 0, "beta": 1, "keep": 1}
    other = await make_user("notauthor")
    assert (await client.patch(f"/posts/{p['id']}", headers=other.headers, json={"caption": "x"})).status_code == 403


async def test_delete_post_fixes_counters(client, make_user, db):
    u = await make_user("deleter")
    p = await make_post(client, u, caption="bye #gone")
    assert await posts_count(u) == 1
    other = await make_user("nodel")
    assert (await client.delete(f"/posts/{p['id']}", headers=other.headers)).status_code == 403
    assert (await client.delete(f"/posts/{p['id']}", headers=u.headers)).status_code == 204
    assert await posts_count(u) == 0
    assert (await db.execute(select(Hashtag.post_count).where(Hashtag.name == "gone"))).scalar_one() == 0
    assert (await client.get(f"/posts/{p['id']}", headers=u.headers)).status_code == 404


# ---------------------------------------------------------------- drafts / scheduling
async def test_drafts_and_publish(client, make_user, db):
    u = await make_user("drafter")
    tagged = await make_user("draftmention")
    d = await make_post(client, u, status="draft", caption="wip @draftmention")
    assert d["status"] == "draft" and d["published_at"] is None
    assert (await client.get(f"/posts/{d['id']}")).status_code == 404
    assert await posts_count(u) == 0
    assert not (await db.execute(select(Notification).where(Notification.user_id == tagged.id))).first()
    r = await client.get("/posts/drafts", headers=u.headers)
    assert r.json()["total"] == 1
    r = await client.post(f"/posts/{d['id']}/publish", headers=u.headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "media_required"
    up = await upload(client, u)
    assert (await client.patch(f"/posts/{d['id']}", headers=u.headers,
                               json={"media": [{"upload_id": up, "alt_text": "red"}]})).status_code == 200
    r = await client.post(f"/posts/{d['id']}/publish", headers=u.headers)
    assert r.status_code == 200 and r.json()["status"] == "published"
    assert await posts_count(u) == 1
    assert (await db.execute(select(Notification).where(Notification.user_id == tagged.id))).first()
    assert (await client.post(f"/posts/{d['id']}/publish", headers=u.headers)).status_code == 409


async def test_scheduled_publishing(client, make_user):
    u = await make_user("scheduler")
    past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    up = await upload(client, u)
    r = await client.post("/posts", headers=u.headers, json={"caption": "x", "status": "scheduled",
                                                             "scheduled_at": past, "media": [{"upload_id": up}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_schedule"
    future = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    p = await make_post(client, u, status="scheduled", scheduled_at=future)
    assert p["status"] == "scheduled"
    assert (await client.get("/posts/scheduled", headers=u.headers)).json()["total"] == 1
    async with SessionLocal() as s:
        assert await publish_due_posts(s, datetime.now(UTC)) == 0
        assert await publish_due_posts(s, datetime.now(UTC) + timedelta(hours=2)) == 1
        await s.commit()
    r = await client.get(f"/posts/{p['id']}")
    assert r.status_code == 200 and r.json()["status"] == "published"
    assert await posts_count(u) == 1


# ---------------------------------------------------------------- reposts
async def test_repost_rules(client, make_user, db):
    a = await make_user("orig")
    b = await make_user("reposter")
    pub = await make_post(client, a)
    fol = await make_post(client, a, visibility="followers")
    await follow(b, a)
    r = await client.post(f"/posts/{pub['id']}/repost", headers=b.headers, json={"caption": "so good"})
    assert r.status_code == 201, r.text
    rp = r.json()
    assert rp["post_type"] == "repost" and rp["repost_of"]["id"] == pub["id"]
    assert rp["repost_of"]["author"]["username"] == "orig"
    assert (await client.post(f"/posts/{pub['id']}/repost", headers=b.headers)).status_code == 409
    # reposting a repost attributes the root
    c = await make_user("third")
    r = await client.post(f"/posts/{rp['id']}/repost", headers=c.headers)
    assert r.status_code == 201 and r.json()["repost_of_id"] == pub["id"]
    assert (await client.get(f"/posts/{pub['id']}")).json()["repost_count"] == 2
    assert (await client.post(f"/posts/{fol['id']}/repost", headers=b.headers)).status_code == 403
    assert (await client.post(f"/posts/{pub['id']}/repost", headers=a.headers)).status_code == 400
    note = (await db.execute(select(Notification).where(Notification.user_id == a.id,
                                                        Notification.type == "repost"))).scalars().all()
    assert len(note) == 2
    assert (await client.delete(f"/posts/{rp['id']}", headers=b.headers)).status_code == 204
    assert (await client.get(f"/posts/{pub['id']}")).json()["repost_count"] == 1


# ---------------------------------------------------------------- mentions respect privacy & blocks
async def test_mentions_respect_settings_and_blocks(client, make_user, db):
    a = await make_user("mentioner")
    quiet = await make_user("quiet")
    blocker = await make_user("blockerx")
    await sql("UPDATE user_privacy_settings SET allow_mentions = false WHERE user_id = :u", u=quiet.id)
    await block(blocker, a)
    p = await make_post(client, a, caption="hey @quiet @blockerx")
    rows = (await db.execute(select(Mention).where(Mention.post_id == p["id"]))).scalars().all()
    assert rows == []
    await sql("UPDATE user_privacy_settings SET allow_tagging = false WHERE user_id = :u", u=quiet.id)
    up = await upload(client, a)
    r = await client.post("/posts", headers=a.headers, json={"caption": "x", "media": [{"upload_id": up}],
                                                             "user_tags": [{"user_id": quiet.id}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "tagging_not_allowed"


# ---------------------------------------------------------------- moderation registry
async def test_moderation_hide_and_restore_post(client, make_user, db):
    u = await make_user("modtarget")
    p = await make_post(client, u, caption="#modtag")
    target = MODERATION_TARGETS["post"]
    async with SessionLocal() as s:
        assert await target.owner_of(s, p["id"]) == u.id
        await target.hide(s, p["id"], "nudity")
        await s.commit()
    assert (await client.get(f"/posts/{p['id']}")).status_code == 404
    author_view = await client.get(f"/posts/{p['id']}", headers=u.headers)
    assert author_view.json()["status"] == "removed" and author_view.json()["hidden_reason"] == "nudity"
    assert await posts_count(u) == 0
    async with SessionLocal() as s:
        await target.restore(s, p["id"])
        await s.commit()
    r = await client.get(f"/posts/{p['id']}")
    assert r.status_code == 200 and r.json()["status"] == "published"
    assert await posts_count(u) == 1
    post = (await db.execute(select(Post).where(Post.id == p["id"]))).scalar_one()
    assert post.hidden_reason is None


async def test_post_stats_impressions_unique(client, make_user):
    a = await make_user("statauthor")
    v = await make_user("statviewer")
    p = await make_post(client, a)
    for _ in range(2):
        r = await client.post(f"/posts/{p['id']}/impressions", headers=v.headers, json={"count": 3})
        assert r.status_code == 202 and r.json()["accepted"] == 3
    r = await client.post("/posts/impressions", json={"events": [{"post_id": p["id"]},
                                                                 {"post_id": p["id"], "kind": "product_click"}]})
    assert r.json()["accepted"] == 2
    assert (await client.get(f"/posts/{p['id']}/stats", headers=v.headers)).status_code == 403
    stats = (await client.get(f"/posts/{p['id']}/stats", headers=a.headers)).json()
    assert stats[0]["impressions"] == 7 and stats[0]["unique_viewers"] == 2 and stats[0]["product_clicks"] == 1
    assert (await client.get(f"/posts/{p['id']}")).json()["view_count"] == 2


async def test_post_references_are_checked(client, make_user):
    """Community posts need membership; outfits must be the author's own; tagged products must exist."""
    from tests.test_communities import _community

    owner, outsider = await make_user("refowner"), await make_user("refoutsider")
    community = await _community(client, owner, name="Ref Checks")
    r = await client.post("/posts", headers=outsider.headers,
                          json={"caption": "sneaking in", "community_id": community["id"],
                                "media": [{"upload_id": await upload(client, outsider)}]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_member"
    assert (await client.post(f"/communities/{community['id']}/join", headers=outsider.headers)).status_code == 200
    post = await make_post(client, outsider, community_id=community["id"])
    assert post["community_id"] == community["id"]

    outfit = await client.post("/outfits", headers=owner.headers,
                               json={"title": "Mine", "items": [{"image_url": "https://cdn.example.com/a.png"}]})
    assert outfit.status_code == 201, outfit.text
    r = await client.post("/posts", headers=outsider.headers,
                          json={"caption": "not my outfit", "outfit_id": outfit.json()["id"],
                                "media": [{"upload_id": await upload(client, outsider)}]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "outfit_not_owned"

    r = await client.post("/posts", headers=owner.headers,
                          json={"caption": "ghost product", "product_tags": [{"product_id": 999_999, "x_pct": 1, "y_pct": 1}],
                                "media": [{"upload_id": await upload(client, owner)}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_products"
