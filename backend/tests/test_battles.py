"""Style battles, plus badges and leaderboards (gamification across the module)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.challenges import BattleVote
from app.db.models.notifications import Notification
from app.db.session import SessionLocal
from app.services import gamification
from app.services.badges import check_and_award_badges
from app.services.battles import close_due_battles
from app.services.platform_settings import set_setting
from tests.test_challenges import make_eligible, upload


async def _battle(client, challenger, opponent, *, duration_hours=24) -> dict:
    r = await client.post("/battles", headers=challenger.headers, json={
        "opponent_id": opponent.id, "theme": "Denim on denim", "duration_hours": duration_hours,
        "entry": {"image_url": await upload(client, challenger)}})
    assert r.status_code == 201, r.text
    return r.json()


async def _active_battle(client, challenger, opponent) -> dict:
    b = await _battle(client, challenger, opponent)
    r = await client.post(f"/battles/{b['id']}/accept", headers=opponent.headers,
                          json={"entry": {"image_url": await upload(client, opponent)}})
    assert r.status_code == 200, r.text
    return r.json()


async def test_create_accept_decline_cancel(client, make_user, db):
    a = await make_user("bt_a")
    b = await make_user("bt_b")
    c = await make_user("bt_c")
    r = await client.post("/battles", headers=a.headers, json={"opponent_id": a.id, "theme": "Self",
                                                               "entry": {"image_url": await upload(client, a)}})
    assert r.status_code == 400
    r = await client.post("/battles", headers=a.headers, json={"opponent_id": b.id, "theme": "Too long",
                                                               "duration_hours": 24 * 8,
                                                               "entry": {"image_url": await upload(client, a)}})
    assert r.status_code == 400 and r.json()["error"]["code"] == "duration_too_long"
    r = await client.post("/battles", headers=a.headers, json={"opponent_id": b.id, "theme": "Stolen pic",
                                                               "entry": {"image_url": await upload(client, c)}})
    assert r.status_code == 403

    battle = await _battle(client, a, b)
    assert battle["status"] == "pending" and battle["entry_b"] is None
    note = (await db.execute(select(Notification).where(Notification.user_id == b.id,
                                                        Notification.type == "battle"))).scalar_one()
    assert note.data["battle_id"] == battle["id"]
    # Only one open battle per pair.
    r = await client.post("/battles", headers=b.headers, json={"opponent_id": a.id, "theme": "Again",
                                                               "entry": {"image_url": await upload(client, b)}})
    assert r.status_code == 409
    # Pending battles are private to the players.
    assert (await client.get(f"/battles/{battle['id']}", headers=c.headers)).status_code == 404
    assert (await client.post(f"/battles/{battle['id']}/accept", headers=c.headers,
                              json={"entry": {"image_url": await upload(client, c)}})).status_code == 403
    assert (await client.post(f"/battles/{battle['id']}/decline", headers=b.headers)).json()["status"] == "declined"
    assert (await client.post(f"/battles/{battle['id']}/accept", headers=b.headers,
                              json={"entry": {"image_url": await upload(client, b)}})).status_code == 409

    b2 = await _battle(client, a, b)
    assert (await client.post(f"/battles/{b2['id']}/cancel", headers=b.headers)).status_code == 403
    assert (await client.post(f"/battles/{b2['id']}/cancel", headers=a.headers)).json()["status"] == "cancelled"

    active = await _active_battle(client, a, b)
    assert active["status"] == "active" and active["entry_b"]["user"]["id"] == b.id
    assert active["ends_at"] and active["starts_at"]

    # Blocked users cannot be challenged.
    await db.execute(text("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)"), {"a": c.id, "b": a.id})
    await db.commit()
    r = await client.post("/battles", headers=a.headers, json={"opponent_id": c.id, "theme": "Nope",
                                                               "entry": {"image_url": await upload(client, a)}})
    assert r.status_code == 403


async def test_vote_rules_and_abuse(client, make_user, db):
    a = await make_user("bt_v_a")
    b = await make_user("bt_v_b")
    voters = [await make_user(f"bt_v_{i}") for i in range(3)]
    newbie = await make_user("bt_v_new")
    unverified = await make_user("bt_v_unver", verify_email=False)
    blocked_voter = await make_user("bt_v_blocked")
    await make_eligible(*voters, unverified, blocked_voter)
    pending = await _battle(client, a, voters[2])
    battle = await _active_battle(client, a, b)
    bid = battle["id"]

    assert (await client.post(f"/battles/{pending['id']}/vote", headers=voters[0].headers,
                              json={"side": "a"})).status_code == 404
    assert (await client.post(f"/battles/{bid}/vote", headers=a.headers, json={"side": "a"})).status_code == 403
    assert (await client.post(f"/battles/{bid}/vote", headers=b.headers, json={"side": "b"})).status_code == 403
    assert (await client.post(f"/battles/{bid}/vote", headers=voters[0].headers, json={"side": "c"})).status_code == 422
    r = await client.post(f"/battles/{bid}/vote", headers=voters[0].headers, json={"side": "a"})
    assert r.status_code == 200 and r.json()["votes_a"] == 1 and r.json()["my_vote"] == {"side": "a", "counted": True}
    r = await client.post(f"/battles/{bid}/vote", headers=voters[0].headers, json={"side": "b"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_voted"
    await client.post(f"/battles/{bid}/vote", headers=voters[1].headers, json={"side": "a"})

    # Ineligible voters are recorded but not tallied.
    for u in (newbie, unverified):
        r = await client.post(f"/battles/{bid}/vote", headers=u.headers, json={"side": "b"})
        assert r.status_code == 200 and r.json()["my_vote"]["counted"] is False
    await db.execute(text("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)"),
                     {"a": b.id, "b": blocked_voter.id})
    await db.commit()
    r = await client.post(f"/battles/{bid}/vote", headers=blocked_voter.headers, json={"side": "b"})
    assert r.json()["my_vote"]["counted"] is False
    detail = (await client.get(f"/battles/{bid}", headers=voters[0].headers)).json()
    assert detail["votes_a"] == 2 and detail["votes_b"] == 0 and detail["total_votes"] == 2
    stored = (await db.execute(select(BattleVote).where(BattleVote.battle_id == bid))).scalars().all()
    assert len(stored) == 5 and sum(v.counted for v in stored) == 2

    # Hourly rate limit from settings.
    async with SessionLocal() as s:
        await set_setting(s, "battles.max_votes_per_hour", 1, updated_by_id=None)
        await s.commit()
    other_battle = await _active_battle(client, voters[1], voters[2])
    r = await client.post(f"/battles/{other_battle['id']}/vote", headers=voters[0].headers, json={"side": "a"})
    assert r.status_code == 429


async def test_close_due_battles_winner_points_badge(client, make_user, db):
    a = await make_user("bt_c_a")
    b = await make_user("bt_c_b")
    voters = [await make_user(f"bt_c_{i}") for i in range(3)]
    await make_eligible(*voters)
    battle = await _active_battle(client, a, b)
    draw = await _active_battle(client, voters[0], voters[1])
    for v, side in ((voters[0], "b"), (voters[1], "b"), (voters[2], "a")):
        await client.post(f"/battles/{battle['id']}/vote", headers=v.headers, json={"side": side})

    async with SessionLocal() as s:
        assert await close_due_battles(s, utcnow()) == 0
        assert await close_due_battles(s, utcnow() + timedelta(hours=25)) == 2
        await s.commit()
    done = (await client.get(f"/battles/{battle['id']}")).json()
    assert done["status"] == "closed" and done["winner_id"] == b.id and done["is_draw"] is False
    d = (await client.get(f"/battles/{draw['id']}")).json()
    assert d["winner_id"] is None and d["is_draw"] is True
    assert (await client.post(f"/battles/{battle['id']}/vote", headers=voters[2].headers,
                              json={"side": "a"})).status_code == 409

    pts = (await db.execute(text("SELECT sum(points) FROM points_events WHERE user_id = :u AND action = 'battle_win'"),
                            {"u": b.id})).scalar_one()
    assert pts == 50
    codes = [x["badge"]["code"] for x in (await client.get(f"/users/{b.id}/badges")).json()]
    assert "battle_winner" in codes
    notes = (await db.execute(select(Notification.title).where(Notification.user_id == a.id,
                                                               Notification.type == "battle"))).scalars().all()
    assert any("is over" in t for t in notes)

    hist = (await client.get(f"/users/{b.id}/battles")).json()
    assert hist["total"] == 1 and hist["items"][0]["id"] == battle["id"]
    mine = (await client.get("/battles", headers=a.headers, params={"filter": "mine"})).json()
    assert mine["total"] == 1
    closed = (await client.get("/battles", params={"filter": "closed"})).json()
    assert closed["total"] == 2


async def test_pending_invites_expire(client, make_user):
    a = await make_user("bt_e_a")
    b = await make_user("bt_e_b")
    battle = await _battle(client, a, b)
    async with SessionLocal() as s:
        await close_due_battles(s, utcnow() + timedelta(hours=73))
        await s.commit()
    assert (await client.get(f"/battles/{battle['id']}", headers=a.headers)).json()["status"] == "cancelled"


async def test_trending_and_active_lists(client, make_user):
    a, b, c, d = [await make_user(f"bt_t_{i}") for i in range(4)]
    voters = [await make_user(f"bt_t_v{i}") for i in range(2)]
    await make_eligible(*voters)
    quiet = await _active_battle(client, a, b)
    hot = await _active_battle(client, c, d)
    for v in voters:
        await client.post(f"/battles/{hot['id']}/vote", headers=v.headers, json={"side": "a"})
    trending = (await client.get("/battles", params={"filter": "trending"})).json()
    assert [x["id"] for x in trending["items"]] == [hot["id"], quiet["id"]]
    assert (await client.get("/battles")).json()["total"] == 2


# ------------------------------------------------------------------ badges & leaderboards
async def test_badge_catalogue_and_points_based_badges(client, make_user):
    u = await make_user("gm_badges")
    cat = (await client.get("/badges")).json()
    codes = {b["code"] for b in cat}
    assert {"first_post", "wardrobe_10", "wardrobe_50", "streak_7", "streak_30", "battle_winner", "challenge_winner",
            "community_builder", "top_voter"} <= codes
    async with SessionLocal() as s:
        await gamification.award_points(s, u.id, "post")
        await s.execute(text("UPDATE users SET streak_days = 7, last_streak_date = current_date WHERE id = :u"),
                        {"u": u.id})
        awarded = {b.code for b in await check_and_award_badges(s, u.id)}
        again = await check_and_award_badges(s, u.id)
        await s.commit()
    assert {"first_post", "streak_7"} <= awarded and "streak_30" not in awarded and again == []
    mine = [b["badge"]["code"] for b in (await client.get(f"/users/{u.id}/badges")).json()]
    assert set(mine) == awarded
    assert (await client.get("/users/999999/badges")).status_code == 404


async def test_leaderboards_and_gamification(client, make_user):
    a = await make_user("gm_lb_a")
    b = await make_user("gm_lb_b")
    c = await make_user("gm_lb_c")
    async with SessionLocal() as s:
        await gamification.award_points(s, a.id, "battle_win")  # 50 (+5 streak bonus)
        await gamification.award_points(s, b.id, "challenge_entry")  # 15 (+5)
        await gamification.award_points(s, c.id, "post")  # 10 (+5)
        # An old event only counts for the all-time board.
        await s.execute(text("INSERT INTO points_events (user_id, action, points, created_at) "
                             "VALUES (:u, 'post', 500, now() - interval '40 days')"), {"u": c.id})
        await s.execute(text("UPDATE users SET points = points + 500 WHERE id = :u"), {"u": c.id})
        await s.commit()

    week = (await client.get("/leaderboards", params={"period": "week"}, headers=b.headers)).json()
    assert [r["user"]["username"] for r in week["items"]] == ["gm_lb_a", "gm_lb_b", "gm_lb_c"]
    assert week["items"][0]["points"] == 55 and week["items"][0]["rank"] == 1
    assert week["me"]["rank"] == 2 and week["items"][0]["user"]["display_name"] == "Gm_Lb_A"
    month = (await client.get("/leaderboards", params={"period": "month"})).json()
    assert month["items"][0]["user"]["id"] == a.id and month["me"] is None
    alltime = (await client.get("/leaderboards", params={"period": "all"})).json()
    assert alltime["items"][0]["user"]["id"] == c.id and alltime["items"][0]["points"] == 515
    assert (await client.get("/leaderboards", params={"period": "year"})).status_code == 422

    g = (await client.get("/users/me/gamification", headers=a.headers)).json()
    assert g["points"] == 55 and g["level"] == 1 and g["next_level_points"] == 300
    assert g["points_to_next_level"] == 245 and g["streak_days"] == 1 and g["weekly_points"] == 55
    assert g["rank"] == 2  # c has 515 all-time
    assert (await client.get("/users/me/gamification")).status_code == 401
