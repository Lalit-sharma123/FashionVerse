from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.communities import CommunityThread
from app.db.session import SessionLocal
from app.services import registries
from tests.test_wardrobe import make_image


async def _community(client, owner, **overrides) -> dict:
    body = {"name": "Street Style Delhi", "description": "Streetwear from Delhi", "category": "Streetwear",
            "visibility": "public", **overrides}
    r = await client.post("/communities", headers=owner.headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _upload(client, user) -> str:
    r = await client.post("/communities/media", headers=user.headers,
                          files={"image": ("x.jpg", make_image(), "image/jpeg")})
    assert r.status_code == 201, r.text
    return r.json()["url"]


async def _thread(client, user, cid, **body) -> dict:
    r = await client.post(f"/communities/{cid}/threads", headers=user.headers,
                          json={"title": "Thoughts?", "body": "What do you think", **body})
    assert r.status_code == 201, r.text
    return r.json()


async def test_create_discover_and_slug(client, make_user):
    owner = await make_user("cm_owner")
    c = await _community(client, owner)
    assert c["slug"] == "street-style-delhi" and c["members_count"] == 1
    assert c["membership"] == {"status": "member", "role": "owner"}
    c2 = await _community(client, owner, name="Street Style Delhi!", category="Minimalist")
    assert c2["slug"] == "street-style-delhi-2"
    r = await client.post("/communities", headers=owner.headers, json={"name": "Taken", "slug": "street-style-delhi"})
    assert r.status_code == 409
    r = await client.post("/communities", headers=owner.headers, json={"name": "Kill yourself club"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "content_blocked"

    page = (await client.get("/communities", params={"q": "street"})).json()
    assert page["total"] == 2
    page = (await client.get("/communities", params={"category": "minimalist"})).json()
    assert [x["id"] for x in page["items"]] == [c2["id"]]
    detail = (await client.get(f"/communities/{c['slug']}")).json()
    assert detail["owner"]["username"] == "cm_owner" and detail["membership"] is None
    assert (await client.get("/communities/nope")).status_code == 404

    # Without the communities:create permission (role stripped) creation is forbidden.
    nobody = await make_user("cm_noperm")
    async with SessionLocal() as s:
        await s.execute(text("DELETE FROM user_roles WHERE user_id = :u"), {"u": nobody.id})
        await s.commit()
    assert (await client.post("/communities", headers=nobody.headers, json={"name": "Mine"})).status_code == 403


async def test_public_join_leave_and_owner_rules(client, make_user):
    owner = await make_user("cm_pub_owner")
    u = await make_user("cm_pub_user")
    c = await _community(client, owner)
    r = await client.post(f"/communities/{c['id']}/join", headers=u.headers)
    assert r.json()["status"] == "joined"
    assert (await client.post(f"/communities/{c['id']}/join", headers=u.headers)).status_code == 409
    assert (await client.get(f"/communities/{c['slug']}", headers=u.headers)).json()["members_count"] == 2
    assert (await client.post(f"/communities/{c['id']}/leave", headers=owner.headers)).status_code == 409
    assert (await client.post(f"/communities/{c['id']}/leave", headers=u.headers)).status_code == 204
    d = (await client.get(f"/communities/{c['slug']}", headers=u.headers)).json()
    assert d["members_count"] == 1 and d["membership"]["status"] == "none"


async def test_private_community_requests_and_access(client, make_user):
    owner = await make_user("cm_priv_owner")
    applicant = await make_user("cm_priv_app")
    outsider = await make_user("cm_priv_out")
    c = await _community(client, owner, name="Secret Closet", visibility="private")
    t = await _thread(client, owner, c["id"])

    # Outsiders can see the community exists, but not its content.
    assert (await client.get(f"/communities/{c['slug']}", headers=outsider.headers)).status_code == 200
    r = await client.get(f"/communities/{c['id']}/threads", headers=outsider.headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "private_community"
    assert (await client.get(f"/communities/threads/{t['id']}", headers=outsider.headers)).status_code == 403
    assert (await client.get(f"/communities/{c['id']}/members")).status_code == 403
    assert (await client.post(f"/communities/{c['id']}/threads", headers=outsider.headers,
                              json={"title": "Hello there"})).status_code == 403

    r = await client.post(f"/communities/{c['id']}/join", headers=applicant.headers, json={"message": "Pls"})
    assert r.json()["status"] == "requested"
    assert (await client.post(f"/communities/{c['id']}/join", headers=applicant.headers)).status_code == 409
    assert (await client.get(f"/communities/{c['id']}/join-requests", headers=applicant.headers)).status_code == 403
    reqs = (await client.get(f"/communities/{c['id']}/join-requests", headers=owner.headers)).json()
    assert len(reqs) == 1 and reqs[0]["message"] == "Pls"
    r = await client.post(f"/communities/{c['id']}/join-requests/{reqs[0]['id']}/approve", headers=owner.headers)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert (await client.post(f"/communities/{c['id']}/join-requests/{reqs[0]['id']}/approve",
                              headers=owner.headers)).status_code == 409
    assert (await client.get(f"/communities/{c['id']}/threads", headers=applicant.headers)).json()["total"] == 1

    await client.post(f"/communities/{c['id']}/join", headers=outsider.headers)
    req_id = (await client.get(f"/communities/{c['id']}/join-requests", headers=owner.headers)).json()[0]["id"]
    r = await client.post(f"/communities/{c['id']}/join-requests/{req_id}/reject", headers=owner.headers)
    assert r.json()["status"] == "rejected"
    assert (await client.get(f"/communities/{c['id']}/threads", headers=outsider.headers)).status_code == 403
    # A rejected user may ask again.
    assert (await client.post(f"/communities/{c['id']}/join", headers=outsider.headers)).json()["status"] == "requested"


async def test_moderators_bans_and_rules(client, make_user):
    owner = await make_user("cm_mod_owner")
    mod = await make_user("cm_mod_mod")
    member = await make_user("cm_mod_member")
    c = await _community(client, owner)
    for u in (mod, member):
        await client.post(f"/communities/{c['id']}/join", headers=u.headers)
    # Only the owner promotes.
    assert (await client.post(f"/communities/{c['id']}/members/{member.id}/role", headers=mod.headers,
                              json={"role": "moderator"})).status_code == 403
    r = await client.post(f"/communities/{c['id']}/members/{mod.id}/role", headers=owner.headers,
                          json={"role": "moderator"})
    assert r.json()["role"] == "moderator"
    mods = (await client.get(f"/communities/{c['id']}/members", params={"role": "moderator"})).json()
    assert [m["user"]["id"] for m in mods["items"]] == [mod.id]

    # Rules are moderator-managed.
    assert (await client.post(f"/communities/{c['id']}/rules", headers=member.headers,
                              json={"title": "Be kind"})).status_code == 403
    r1 = (await client.post(f"/communities/{c['id']}/rules", headers=mod.headers, json={"title": "Be kind"})).json()
    r2 = (await client.post(f"/communities/{c['id']}/rules", headers=mod.headers, json={"title": "No spam"})).json()
    assert (r1["position"], r2["position"]) == (0, 1)
    await client.patch(f"/communities/{c['id']}/rules/{r2['id']}", headers=mod.headers, json={"position": 0,
                                                                                             "title": "No spam!"})
    await client.patch(f"/communities/{c['id']}/rules/{r1['id']}", headers=mod.headers, json={"position": 1})
    rules = (await client.get(f"/communities/{c['id']}/rules")).json()
    assert [r["title"] for r in rules] == ["No spam!", "Be kind"]
    assert (await client.delete(f"/communities/{c['id']}/rules/{r1['id']}", headers=mod.headers)).status_code == 204

    # Ban: mods can ban members, not the owner; banned can't rejoin or post.
    assert (await client.post(f"/communities/{c['id']}/members/{owner.id}/ban", headers=mod.headers)).status_code == 403
    assert (await client.post(f"/communities/{c['id']}/members/{mod.id}/ban",
                              headers=member.headers)).status_code == 403
    r = await client.post(f"/communities/{c['id']}/members/{member.id}/ban", headers=mod.headers,
                          json={"reason": "spam"})
    assert r.status_code == 204
    assert (await client.post(f"/communities/{c['id']}/join", headers=member.headers)).status_code == 403
    assert (await client.post(f"/communities/{c['id']}/threads", headers=member.headers,
                              json={"title": "Hello again"})).status_code == 403
    banned = (await client.get(f"/communities/{c['id']}/members", headers=mod.headers, params={"banned": True})).json()
    assert [m["user"]["id"] for m in banned["items"]] == [member.id]
    assert (await client.get(f"/communities/{c['slug']}")).json()["members_count"] == 2
    assert (await client.post(f"/communities/{c['id']}/members/{member.id}/unban",
                              headers=mod.headers)).status_code == 204
    assert (await client.post(f"/communities/{c['id']}/join", headers=member.headers)).json()["status"] == "joined"

    # Only owner may change visibility; mods may edit description.
    assert (await client.patch(f"/communities/{c['id']}", headers=mod.headers,
                               json={"visibility": "private"})).status_code == 403
    r = await client.patch(f"/communities/{c['id']}", headers=mod.headers, json={"description": "Updated"})
    assert r.json()["description"] == "Updated"


async def test_threads_comments_moderation_and_points(client, make_user, db):
    owner = await make_user("cm_th_owner")
    member = await make_user("cm_th_member")
    outsider = await make_user("cm_th_out")
    c = await _community(client, owner)
    await client.post(f"/communities/{c['id']}/join", headers=member.headers)

    # Posting requires membership even in public communities.
    assert (await client.post(f"/communities/{c['id']}/threads", headers=outsider.headers,
                              json={"title": "Drive-by"})).status_code == 403
    t = await _thread(client, member, c["id"], title="Sneaker advice", thread_type="advice")
    assert t["author"]["id"] == member.id
    r = await client.post(f"/communities/{c['id']}/threads", headers=member.headers,
                          json={"title": "Free followers here", "body": "crypto giveaway now"})
    assert r.status_code == 400
    # Image URLs must be own uploads.
    own_url = await _upload(client, member)
    other_url = await _upload(client, owner)
    assert (await client.post(f"/communities/{c['id']}/threads", headers=member.headers,
                              json={"title": "Look", "image_urls": [other_url]})).status_code == 403
    assert (await client.post(f"/communities/{c['id']}/threads", headers=member.headers,
                              json={"title": "Look", "image_urls": ["https://evil.example/x.jpg"]})).status_code == 400
    await _thread(client, member, c["id"], title="My look", image_urls=[own_url])

    r = await client.post(f"/communities/threads/{t['id']}/comments", headers=owner.headers,
                          json={"body": "Try white sneakers"})
    assert r.status_code == 201
    cm = r.json()
    r = await client.post(f"/communities/threads/{t['id']}/comments", headers=member.headers,
                          json={"body": "Thanks!", "parent_id": cm["id"]})
    assert r.status_code == 201
    assert (await client.post(f"/communities/threads/{t['id']}/comments", headers=outsider.headers,
                              json={"body": "hi"})).status_code == 403
    comments = (await client.get(f"/communities/threads/{t['id']}/comments")).json()
    assert comments["total"] == 2
    assert (await client.get(f"/communities/threads/{t['id']}")).json()["comment_count"] == 2

    # Lock prevents comments; pin floats to the top. Only mods.
    assert (await client.post(f"/communities/threads/{t['id']}/lock", headers=member.headers)).status_code == 403
    await client.post(f"/communities/threads/{t['id']}/lock", headers=owner.headers, json={"value": True})
    assert (await client.post(f"/communities/threads/{t['id']}/comments", headers=member.headers,
                              json={"body": "more"})).status_code == 403
    await client.post(f"/communities/threads/{t['id']}/pin", headers=owner.headers)
    listing = (await client.get(f"/communities/{c['id']}/threads")).json()
    assert listing["items"][0]["id"] == t["id"] and listing["items"][0]["pinned"]

    # Mod removal hides the comment and thread; author can delete own.
    assert (await client.post(f"/communities/comments/{cm['id']}/remove", headers=member.headers,
                              json={"reason": "nope"})).status_code == 403
    assert (await client.post(f"/communities/comments/{cm['id']}/remove", headers=owner.headers,
                              json={"reason": "off-topic"})).status_code == 204
    assert (await client.get(f"/communities/threads/{t['id']}/comments")).json()["total"] == 1
    assert (await client.post(f"/communities/threads/{t['id']}/remove", headers=owner.headers,
                              json={"reason": "duplicate"})).status_code == 204
    assert (await client.get(f"/communities/threads/{t['id']}")).status_code == 404
    assert (await client.get(f"/communities/threads/{t['id']}", headers=owner.headers)).status_code == 200
    assert (await client.get(f"/communities/{c['slug']}")).json()["posts_count"] == 1

    # Moderation registry restore brings it back.
    target = registries.MODERATION_TARGETS["community_thread"]
    async with SessionLocal() as s:
        assert await target.owner_of(s, t["id"]) == member.id
        await target.restore(s, t["id"])
        await s.commit()
    assert (await client.get(f"/communities/threads/{t['id']}")).status_code == 200
    assert "community_comment" in registries.MODERATION_TARGETS

    # Points with community scope -> community leaderboard.
    board = (await client.get(f"/communities/{c['id']}/leaderboard")).json()
    assert board["scope"] == "community" and board["items"][0]["user"]["id"] == member.id
    rows = (await db.execute(text("SELECT action, community_id FROM points_events WHERE user_id = :u"),
                             {"u": member.id})).all()
    assert ("community_thread", c["id"]) in [tuple(r) for r in rows]

    # Author edit / delete.
    assert (await client.patch(f"/communities/threads/{t['id']}", headers=owner.headers,
                               json={"title": "Hijack"})).status_code == 403
    assert (await client.delete(f"/communities/threads/{t['id']}", headers=outsider.headers)).status_code == 403
    assert (await client.delete(f"/communities/threads/{t['id']}", headers=member.headers)).status_code == 204
    gone = (await db.execute(select(CommunityThread.deleted_at).where(CommunityThread.id == t["id"]))).scalar_one()
    assert gone is not None


async def test_blocked_authors_hidden(client, make_user, db):
    owner = await make_user("cm_blk_owner")
    viewer = await make_user("cm_blk_viewer")
    c = await _community(client, owner)
    t = await _thread(client, owner, c["id"])
    await db.execute(text("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)"),
                     {"a": viewer.id, "b": owner.id})
    await db.commit()
    assert (await client.get(f"/communities/{c['id']}/threads", headers=viewer.headers)).json()["total"] == 0
    assert (await client.get(f"/communities/threads/{t['id']}", headers=viewer.headers)).status_code == 404


async def test_polls_this_or_that_and_color_vote(client, make_user):
    owner = await make_user("cm_poll_owner")
    a = await make_user("cm_poll_a")
    b = await make_user("cm_poll_b")
    c = await _community(client, owner)
    for u in (a, b):
        await client.post(f"/communities/{c['id']}/join", headers=u.headers)

    r = await client.post(f"/communities/{c['id']}/threads", headers=owner.headers,
                          json={"title": "Best denim?", "thread_type": "poll"})
    assert r.status_code == 422
    poll = await _thread(client, owner, c["id"], title="Best denim?", thread_type="poll",
                         options=[{"label": "Raw"}, {"label": "Washed"}, {"label": "Black"}])
    opts = [o["id"] for o in poll["poll"]["options"]]
    assert (await client.post(f"/communities/threads/{poll['id']}/vote", headers=a.headers,
                              json={"option_ids": opts[:2]})).status_code == 400  # single choice
    r = await client.post(f"/communities/threads/{poll['id']}/vote", headers=a.headers, json={"option_ids": [opts[0]]})
    assert r.status_code == 200 and r.json()["options"][0]["votes_count"] == 1 and r.json()["my_option_ids"] == [opts[0]]
    assert (await client.post(f"/communities/threads/{poll['id']}/vote", headers=a.headers,
                              json={"option_ids": [opts[1]]})).status_code == 409
    await client.post(f"/communities/threads/{poll['id']}/vote", headers=b.headers, json={"option_ids": [opts[0]]})
    res = (await client.get(f"/communities/threads/{poll['id']}/poll")).json()
    assert res["voters_count"] == 2 and res["options"][0]["percent"] == 100.0
    assert (await client.post(f"/communities/threads/{poll['id']}/vote", headers=b.headers,
                              json={"option_ids": [999999]})).status_code in (400, 409)

    # this_or_that needs two images and auto-creates A/B options.
    img_a, img_b = await _upload(client, owner), await _upload(client, owner)
    r = await client.post(f"/communities/{c['id']}/threads", headers=owner.headers,
                          json={"title": "Which?", "thread_type": "this_or_that", "option_a_image_url": img_a})
    assert r.status_code == 422
    tot = await _thread(client, owner, c["id"], title="Which?", thread_type="this_or_that",
                        option_a_image_url=img_a, option_b_image_url=img_b)
    assert [o["label"] for o in tot["poll"]["options"]] == ["A", "B"]

    # color_vote requires hex colours; closed polls reject votes.
    r = await client.post(f"/communities/{c['id']}/threads", headers=owner.headers, json={
        "title": "Colour of the season", "thread_type": "color_vote", "options": [{"label": "Sage"}, {"label": "Rust"}]})
    assert r.status_code == 422
    cv = await _thread(client, owner, c["id"], title="Colour of the season", thread_type="color_vote",
                       options=[{"label": "Sage", "color_hex": "#9CAF88"}, {"label": "Rust", "color_hex": "#B7410E"}],
                       closes_at=(utcnow() + timedelta(hours=1)).isoformat())
    assert cv["poll"]["options"][0]["color_hex"] == "#9caf88"
    async with SessionLocal() as s:
        await s.execute(text("UPDATE community_polls SET closes_at = now() - interval '1 minute' WHERE thread_id = :t"),
                        {"t": cv["id"]})
        await s.commit()
    r = await client.post(f"/communities/threads/{cv['id']}/vote", headers=a.headers,
                          json={"option_ids": [cv["poll"]["options"][0]["id"]]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "poll_closed"


async def test_rate_my_outfit(client, make_user):
    owner = await make_user("cm_rate_owner")
    a = await make_user("cm_rate_a")
    b = await make_user("cm_rate_b")
    c = await _community(client, owner)
    for u in (a, b):
        await client.post(f"/communities/{c['id']}/join", headers=u.headers)
    img = await _upload(client, owner)
    t = await _thread(client, owner, c["id"], title="Rate my fit", thread_type="rate_my_outfit", image_urls=[img])
    assert (await client.post(f"/communities/threads/{t['id']}/rate", headers=owner.headers,
                              json={"rating": 10})).status_code == 403
    await client.post(f"/communities/threads/{t['id']}/rate", headers=a.headers, json={"rating": 8})
    r = await client.post(f"/communities/threads/{t['id']}/rate", headers=b.headers, json={"rating": 5})
    assert r.json() == {"thread_id": t["id"], "average": 6.5, "count": 2, "my_rating": 5}
    r = await client.post(f"/communities/threads/{t['id']}/rate", headers=b.headers, json={"rating": 9})
    assert r.json()["average"] == 8.5 and r.json()["count"] == 2
    assert (await client.post(f"/communities/threads/{t['id']}/rate", headers=b.headers,
                              json={"rating": 11})).status_code == 422
    got = (await client.get(f"/communities/threads/{t['id']}", headers=a.headers)).json()
    assert got["rating_average"] == 8.5 and got["my_rating"] == 8
    plain = await _thread(client, owner, c["id"], title="Just chat")
    assert (await client.post(f"/communities/threads/{plain['id']}/rate", headers=a.headers,
                              json={"rating": 5})).status_code == 400


async def test_events_and_rsvp(client, make_user):
    owner = await make_user("cm_ev_owner")
    member = await make_user("cm_ev_member")
    outsider = await make_user("cm_ev_out")
    c = await _community(client, owner)
    await client.post(f"/communities/{c['id']}/join", headers=member.headers)
    starts = utcnow() + timedelta(days=3)
    body = {"title": "Thrift walk", "starts_at": starts.isoformat(),
            "ends_at": (starts + timedelta(hours=2)).isoformat(), "location": "Sarojini Nagar"}
    assert (await client.post(f"/communities/{c['id']}/events", headers=member.headers, json=body)).status_code == 403
    r = await client.post(f"/communities/{c['id']}/events", headers=owner.headers, json=body)
    assert r.status_code == 201
    ev = r.json()
    bad = {**body, "ends_at": (starts - timedelta(hours=1)).isoformat()}
    assert (await client.post(f"/communities/{c['id']}/events", headers=owner.headers, json=bad)).status_code == 422

    r = await client.post(f"/communities/events/{ev['id']}/rsvp", headers=member.headers, json={"status": "going"})
    assert r.json()["rsvp_counts"]["going"] == 1 and r.json()["my_rsvp"] == "going"
    r = await client.post(f"/communities/events/{ev['id']}/rsvp", headers=member.headers,
                          json={"status": "interested"})
    assert r.json()["rsvp_counts"] == {"going": 0, "interested": 1, "not_going": 0}
    assert (await client.post(f"/communities/events/{ev['id']}/rsvp", headers=outsider.headers,
                              json={"status": "going"})).status_code == 403
    r = await client.patch(f"/communities/events/{ev['id']}", headers=owner.headers, json={"title": "Thrift walk 2"})
    assert r.json()["title"] == "Thrift walk 2"
    events = (await client.get(f"/communities/{c['id']}/events")).json()
    assert [e["id"] for e in events] == [ev["id"]]
    assert (await client.delete(f"/communities/events/{ev['id']}", headers=owner.headers)).status_code == 204
    assert (await client.get(f"/communities/{c['id']}/events")).json() == []


async def test_recommended_by_interests(client, make_user, db):
    owner = await make_user("cm_rec_owner")
    u = await make_user("cm_rec_user")
    street = await _community(client, owner, name="Streetwear Hub", category="Streetwear")
    ethnic = await _community(client, owner, name="Saree Stories", category="Ethnic Wear")
    joined = await _community(client, owner, name="Joined Streetwear", category="Streetwear")
    await client.post(f"/communities/{joined['id']}/join", headers=u.headers)
    await db.execute(text("UPDATE user_preferences SET fashion_interests = ARRAY['ethnic wear'] WHERE user_id = :u"),
                     {"u": u.id})
    await db.commit()
    rec = (await client.get("/communities/recommended", headers=u.headers)).json()
    ids = [x["id"] for x in rec]
    assert ids[0] == ethnic["id"] and joined["id"] not in ids and street["id"] in ids


async def test_community_builder_badge(client, make_user, db):
    owner = await make_user("cm_badge_owner")
    c = await _community(client, owner)
    await db.execute(text("UPDATE badges SET criteria = '{\"type\": \"community_members\", \"min\": 3}' "
                          "WHERE code = 'community_builder'"))
    await db.commit()
    for i in range(2):
        u = await make_user(f"cm_badge_u{i}")
        await client.post(f"/communities/{c['id']}/join", headers=u.headers)
    codes = [b["badge"]["code"] for b in (await client.get(f"/users/{owner.id}/badges")).json()]
    assert "community_builder" in codes
