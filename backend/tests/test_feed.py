from __future__ import annotations

from collections import Counter

from sqlalchemy import select

from app.db.models.social import UserInterestScore
from app.db.session import SessionLocal
from app.services import registries
from app.services.feed import _slot_indices, diversify
from tests.test_posts import block, follow, make_post, mute, set_private, sql, upload

FAKE_MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 200


async def _ids(client, path, user=None, **params) -> list[int]:
    r = await client.get(path, headers=user.headers if user else None, params=params)
    assert r.status_code == 200, r.text
    return [p["id"] for p in r.json()["items"]]


async def test_following_feed_privacy_blocks_mutes(client, make_user):
    me = await make_user("feedme")
    friend = await make_user("feedfriend")
    priv = await make_user("feedpriv")
    pending = await make_user("feedpending")
    stranger = await make_user("feedstranger")
    muted = await make_user("feedmuted")
    await set_private(priv)
    await set_private(pending)
    for u in (friend, priv, muted):
        await follow(me, u)
    await follow(me, pending, status="pending")
    own = await make_post(client, me)
    f1 = await make_post(client, friend)
    f_followers = await make_post(client, friend, visibility="followers")
    f_private = await make_post(client, friend, visibility="private")
    p1 = await make_post(client, priv)
    await make_post(client, pending)
    await make_post(client, stranger)
    await make_post(client, muted)
    await mute(me, muted)

    ids = await _ids(client, "/feed/following", me)
    assert set(ids) == {own["id"], f1["id"], f_followers["id"], p1["id"]}
    assert f_private["id"] not in ids

    await block(priv, me)
    ids = await _ids(client, "/feed/following", me)
    assert p1["id"] not in ids
    assert (await client.get("/feed/following")).status_code == 401


async def test_latest_feed_exclusions_and_cursor(client, make_user, db):
    viewer = await make_user("latestv")
    a = await make_user("latesta")
    b = await make_user("latestb")
    blocked_me = await make_user("latestblk")
    priv = await make_user("latestpriv")
    await set_private(priv)
    posts = [await make_post(client, a, caption=f"a{i}") for i in range(3)]
    pb = await make_post(client, b)
    await make_post(client, blocked_me)
    await make_post(client, priv)
    await block(blocked_me, viewer)
    gone = await make_post(client, a)
    await client.delete(f"/posts/{gone['id']}", headers=a.headers)
    removed = await make_post(client, b)
    async with SessionLocal() as s:
        await registries.MODERATION_TARGETS["post"].hide(s, removed["id"], "spam")
        await s.commit()
    banned = await make_user("latestbanned")
    await make_post(client, banned)
    await sql("UPDATE users SET status = 'banned' WHERE id = :u", u=banned.id)

    ids = await _ids(client, "/feed/latest", viewer)
    assert ids == [pb["id"], *[p["id"] for p in reversed(posts)]]

    r = await client.post("/feed/feedback", headers=viewer.headers, json={"post_id": pb["id"], "event": "hide"})
    assert r.status_code == 200
    ids = await _ids(client, "/feed/latest", viewer)
    assert pb["id"] not in ids
    # paging
    first = (await client.get("/feed/latest", headers=viewer.headers, params={"limit": 2})).json()
    second = (await client.get("/feed/latest", headers=viewer.headers,
                               params={"limit": 2, "cursor": first["next_cursor"]})).json()
    assert [p["id"] for p in first["items"] + second["items"]] == [p["id"] for p in reversed(posts)]
    assert (await client.get("/feed/latest", params={"cursor": "garbage!!"})).status_code == 400


async def test_videos_feed(client, make_user):
    u = await make_user("vidmaker")
    r = await client.post("/media/uploads", headers=u.headers, files={"file": ("v.mp4", FAKE_MP4, "video/mp4")})
    assert r.status_code == 201, r.text
    assert r.json()["media_type"] == "video"
    vid = await make_post(client, u, media=[{"upload_id": r.json()["id"]}])
    assert vid["post_type"] == "video"
    await make_post(client, u)
    assert await _ids(client, "/feed/videos") == [vid["id"]]


async def test_trending_feed_orders_by_velocity_and_excludes_flags(client, make_user):
    a = await make_user("trenda")
    fans = [await make_user(f"trendfan{i}") for i in range(3)]
    quiet = await make_post(client, a, caption="quiet")
    hot = await make_post(client, a, caption="hot")
    warm = await make_post(client, a, caption="warm")
    for f in fans:
        await client.post(f"/posts/{hot['id']}/like", headers=f.headers)
        await client.post(f"/posts/{hot['id']}/bookmark", headers=f.headers)
    await client.post(f"/posts/{warm['id']}/like", headers=fans[0].headers)
    flagged = await make_post(client, a, caption="AAAAAAAAAAAAAAAAAAAAAAAAAA spam")
    for f in fans:
        await client.post(f"/posts/{flagged['id']}/like", headers=f.headers)
    ids = await _ids(client, "/feed/trending", fans[0])
    assert ids[:2] == [hot["id"], warm["id"]] and quiet["id"] in ids
    assert flagged["id"] not in ids
    assert all(p["reasons"] == ["trending"] for p in (await client.get("/feed/trending")).json()["items"])


def test_diversify_constraints():
    ranked = [(i, 1, []) for i in range(10)] + [(100 + i, 100 + i, []) for i in range(25)]
    out = diversify(ranked, max_consecutive=2, max_per_page=3, page_size=20)
    authors = [a for _, a, _ in out]
    assert Counter(authors[:20])[1] == 3
    assert all(not (authors[i] == authors[i + 1] == authors[i + 2]) for i in range(18))
    assert len(out) == len(ranked)


def test_slot_indices():
    assert _slot_indices(20, 4, 8) == [3, 11, 19]
    assert _slot_indices(3, 4, 8) == []
    assert _slot_indices(4, 4, 8) == [3]


async def test_for_you_reasons_diversity_feedback(client, make_user, db):
    me = await make_user("fyme")
    await sql("UPDATE user_preferences SET categories = ARRAY['Streetwear'] WHERE user_id = :u", u=me.id)
    followed = await make_user("fyfollowed")
    await follow(me, followed)
    spammer = await make_user("fyspammer")
    others = [await make_user(f"fyother{i}") for i in range(6)]
    f_post = await make_post(client, followed, caption="followed post")
    street = await make_post(client, others[0], categories=["streetwear"], caption="street style")
    for i in range(8):
        await make_post(client, spammer, caption=f"spam {i}", categories=["streetwear"])
    for o in others:
        for i in range(3 if o is not others[0] else 2):
            await make_post(client, o, caption=f"filler {i}")
    mine = await make_post(client, me)

    r = await client.get("/feed/for-you", headers=me.headers, params={"limit": 20})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    by_id = {p["id"]: p for p in items}
    assert mine["id"] not in by_id
    assert "followed_author" in by_id[f_post["id"]]["reasons"]
    assert "matches:streetwear" in by_id[street["id"]]["reasons"]
    authors = [p["author"]["id"] for p in items]
    assert Counter(authors)[spammer.id] <= 3
    assert all(not (authors[i] == authors[i + 1] == authors[i + 2]) for i in range(len(authors) - 2))
    assert all(p["reasons"] for p in items)

    # paging through the snapshot never repeats
    first = (await client.get("/feed/for-you", headers=me.headers, params={"limit": 5})).json()
    second = (await client.get("/feed/for-you", headers=me.headers,
                               params={"limit": 5, "cursor": first["next_cursor"]})).json()
    assert not {p["id"] for p in first["items"]} & {p["id"] for p in second["items"]}

    # not_interested removes immediately (even from the cached snapshot) and teaches the profile
    r = await client.post("/feed/feedback", headers=me.headers,
                          json={"post_id": street["id"], "event": "not_interested", "source": "for-you"})
    assert r.status_code == 200
    ids = await _ids(client, "/feed/for-you", me, limit=50)
    assert street["id"] not in ids
    score = (await db.execute(select(UserInterestScore.score).where(
        UserInterestScore.user_id == me.id, UserInterestScore.key == f"author:{others[0].id}"))).scalar_one()
    assert score < 0

    # likes build positive interest
    target = next(p for p in items if p["author"]["id"] == others[1].id)
    await client.post(f"/posts/{target['id']}/like", headers=me.headers)
    score = (await db.execute(select(UserInterestScore.score).where(
        UserInterestScore.user_id == me.id, UserInterestScore.key == f"author:{others[1].id}"))).scalar_one()
    assert score > 0


async def test_for_you_respects_personalization_opt_out(client, make_user, db):
    me = await make_user("fyoptout")
    await sql("UPDATE user_preferences SET categories = ARRAY['streetwear'] WHERE user_id = :u", u=me.id)
    await sql("UPDATE user_privacy_settings SET personalized_recommendations = false WHERE user_id = :u", u=me.id)
    other = await make_user("fyoptother")
    p = await make_post(client, other, categories=["streetwear"])
    items = (await client.get("/feed/for-you", headers=me.headers)).json()["items"]
    reasons = next(i["reasons"] for i in items if i["id"] == p["id"])
    assert not any(r.startswith("matches:") for r in reasons)
    await client.post(f"/posts/{p['id']}/like", headers=me.headers)
    assert (await db.execute(select(UserInterestScore).where(UserInterestScore.user_id == me.id))).first() is None


async def test_for_you_excludes_blocked_private_and_flagged(client, make_user):
    me = await make_user("fyx")
    blocked = await make_user("fyxblocked")
    priv = await make_user("fyxpriv")
    ok = await make_user("fyxok")
    await set_private(priv)
    pb = await make_post(client, blocked)
    pp = await make_post(client, priv)
    flagged = await make_post(client, ok, caption="BBBBBBBBBBBBBBBBBBBBBBBBBBBB")
    good = await make_post(client, ok)
    await block(me, blocked)
    ids = await _ids(client, "/feed/for-you", me, refresh=True)
    assert good["id"] in ids
    assert not {pb["id"], pp["id"], flagged["id"]} & set(ids)


async def test_sponsored_injection_and_failing_injector(client, make_user):
    me = await make_user("adviewer")
    brand_user = await make_user("adbrand")
    creators = [await make_user(f"adc{i}") for i in range(6)]
    for c in creators:
        await make_post(client, c)
    ad_post = await make_post(client, brand_user, caption="buy now")
    calls = []

    async def injector(session, req):
        calls.append(req)
        return [{"post_id": ad_post["id"], "ad_creative_id": 42, "label": "Sponsored · AdBrand", "sponsor_brand_id": 1}]

    async def broken(session, req):
        raise RuntimeError("ad server down")

    registries.FEED_INJECTORS.extend([broken, injector])
    try:
        items = (await client.get("/feed/for-you", headers=me.headers, params={"limit": 20})).json()["items"]
    finally:
        registries.FEED_INJECTORS.remove(broken)
        registries.FEED_INJECTORS.remove(injector)
    assert calls and calls[0].placement == "feed" and calls[0].user_id == me.id
    sponsored = [(i, p) for i, p in enumerate(items) if p["sponsored"]]
    assert len(sponsored) == 1
    idx, ad = sponsored[0]
    assert idx == 3 and ad["sponsored_label"] == "Sponsored · AdBrand" and ad["ad_creative_id"] == 42
    assert sum(1 for p in items if p["id"] == ad_post["id"]) == 1


async def test_recommended_creators(client, make_user):
    me = await make_user("rcme")
    c1 = await make_user("rcone", account_type="creator")
    c2 = await make_user("rctwo", account_type="creator")
    c3 = await make_user("rcthree", account_type="creator")
    await make_user("rcplain")
    await follow(me, c1)
    await block(c2, me)
    r = await client.get("/feed/recommended-creators", headers=me.headers)
    assert r.status_code == 200
    names = [c["user"]["username"] for c in r.json()]
    assert names == ["rcthree"]
    assert "new_creator" in r.json()[0]["reasons"]
    anon = [c["user"]["id"] for c in (await client.get("/feed/recommended-creators")).json()]
    assert set(anon) == {c1.id, c2.id, c3.id}


async def test_hashtags_trending_search_and_posts(client, make_user):
    u = await make_user("tagger")
    priv = await make_user("tagpriv")
    await set_private(priv)
    for _ in range(3):
        await make_post(client, u, caption="#ootd daily")
    await make_post(client, u, caption="#ootw weekly")
    await make_post(client, priv, caption="#secretlook")
    trending = (await client.get("/hashtags/trending")).json()
    assert [t["name"] for t in trending][:2] == ["ootd", "ootw"]
    assert "secretlook" not in [t["name"] for t in trending]
    assert trending[0]["recent_count"] == 3 and trending[0]["post_count"] == 3
    search = (await client.get("/hashtags/search", params={"q": "#oot"})).json()
    assert [h["name"] for h in search] == ["ootd", "ootw"]
    assert (await client.get("/hashtags/search", params={"q": "%"})).json() == []
    page = (await client.get("/hashtags/OOTD/posts", params={"limit": 2})).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    assert (await client.get("/hashtags/ootd")).json()["post_count"] == 3
    assert (await client.get("/hashtags/nope/posts")).status_code == 404


async def test_explore_search_filters_and_sections(client, make_user):
    u = await make_user("explorer")
    c = await make_user("excreator", account_type="creator")
    red = await make_post(client, u, caption="Red velvet party dress", categories=["Ethnic Wear"], colors=["red"],
                          occasion="party", season="winter")
    blue = await make_post(client, u, caption="Blue denim jacket", description="casual streetwear look",
                           categories=["streetwear"], colors=["blue"], occasion="casual", season="summer")
    await make_post(client, u, caption="#denimday tagged", categories=["streetwear"])

    async def ids(**params):
        return await _ids(client, "/explore/posts", **params)

    assert await ids(q="velvet dress") == [red["id"]]
    assert await ids(q="streetwear") == [blue["id"]]  # matches description
    assert await ids(color="RED") == [red["id"]]
    assert await ids(category="ethnic wear") == [red["id"]]
    assert await ids(occasion="casual", season="summer") == [blue["id"]]
    assert len(await ids(q="#denimday")) == 1

    cats = {c["name"]: c for c in (await client.get("/explore/categories")).json()}
    assert cats["streetwear"]["post_count"] == 2 and cats["streetwear"]["featured"] is True
    assert cats["minimalist"]["post_count"] == 0

    await client.post(f"/posts/{blue['id']}/like", headers=c.headers)
    ex = (await client.get("/explore", headers=u.headers)).json()
    assert ex["trending_posts"][0]["id"] == blue["id"]
    assert [x["user"]["username"] for x in ex["recommended_creators"]] == ["excreator"]
    assert {f["name"] for f in ex["featured_categories"]} >= {"streetwear", "ethnic wear"}
    assert isinstance(ex["trending_hashtags"], list)


async def test_upload_listing_and_delete(client, make_user):
    u = await make_user("uplister")
    other = await make_user("uplother")
    up = await upload(client, u)
    assert [x["id"] for x in (await client.get("/media/uploads", headers=u.headers)).json()] == [up]
    assert (await client.delete(f"/media/uploads/{up}", headers=other.headers)).status_code == 404
    assert (await client.delete(f"/media/uploads/{up}", headers=u.headers)).status_code == 204
    up2 = await upload(client, u)
    await make_post(client, u, media=[{"upload_id": up2}])
    assert (await client.delete(f"/media/uploads/{up2}", headers=u.headers)).status_code == 409
