from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.business import BrandMember, BrandProfile
from app.db.models.challenges import ChallengeVote
from app.db.models.notifications import Notification
from app.db.session import SessionLocal
from app.services.challenges import advance_challenges
from tests.test_wardrobe import make_image


async def make_eligible(*users) -> None:
    """Age accounts past the vote-eligibility threshold (make_user already verifies email)."""
    async with SessionLocal() as s:
        for u in users:
            await s.execute(text("UPDATE users SET created_at = now() - interval '3 days' WHERE id = :u"), {"u": u.id})
        await s.commit()


async def upload(client, user) -> str:
    r = await client.post("/communities/media", headers=user.headers,
                          files={"image": ("x.jpg", make_image(), "image/jpeg")})
    assert r.status_code == 201, r.text
    return r.json()["url"]


def _times(start_offset=timedelta(minutes=-1), open_for=timedelta(hours=1), vote_for=timedelta(hours=1)):
    starts = utcnow() + start_offset
    return {"starts_at": starts.isoformat(), "ends_at": (starts + open_for).isoformat(),
            "voting_ends_at": (starts + open_for + vote_for).isoformat()}


async def create_challenge(client, admin, **overrides) -> dict:
    body = {"title": "Monsoon Layers", "theme": "rain-ready", "cadence": "weekly", **_times(), **overrides}
    r = await client.post("/challenges", headers=admin.headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def set_phase(challenge_id: int, phase: str) -> None:
    """Shift a challenge's clock so it is in `phase` right now."""
    sql = {
        "voting": "starts_at = now() - interval '2 hours', ends_at = now() - interval '1 second', "
                  "voting_ends_at = now() + interval '1 hour'",
        "closed": "starts_at = now() - interval '3 hours', ends_at = now() - interval '2 hours', "
                  "voting_ends_at = now() - interval '1 second'",
    }[phase]
    async with SessionLocal() as s:
        await s.execute(text(f"UPDATE fashion_challenges SET {sql} WHERE id = :c"), {"c": challenge_id})
        await s.commit()


async def test_who_can_create_challenges(client, make_user):
    admin = await make_user("ch_admin", roles=("admin",))
    user = await make_user("ch_user")
    body = {"title": "Global thing", **_times()}
    r = await client.post("/challenges", headers=user.headers, json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_admin"
    c = await create_challenge(client, admin)
    assert c["status"] == "open" and c["is_sponsored"] is False

    # Community owners/moderators create community challenges.
    comm = (await client.post("/communities", headers=user.headers, json={"name": "Thrift Club"})).json()
    r = await client.post("/challenges", headers=user.headers, json={**body, "community_id": comm["id"]})
    assert r.status_code == 201 and r.json()["community_id"] == comm["id"]
    other = await make_user("ch_other")
    r = await client.post("/challenges", headers=other.headers, json={**body, "community_id": comm["id"]})
    assert r.status_code == 403

    bad = {"title": "Bad times", **_times(), "voting_ends_at": utcnow().isoformat()}
    assert (await client.post("/challenges", headers=admin.headers, json=bad)).status_code == 422
    upcoming = await create_challenge(client, admin, title="Later", **_times(start_offset=timedelta(days=1)))
    assert upcoming["status"] == "upcoming"
    lst = (await client.get("/challenges", params={"status": "upcoming"})).json()
    assert [x["id"] for x in lst["items"]] == [upcoming["id"]]


async def test_sponsored_challenge_requires_brand_access_and_is_labelled(client, make_user):
    brand_user = await make_user("ch_brand", account_type="brand")
    stranger = await make_user("ch_brand_stranger")
    async with SessionLocal() as s:
        brand = BrandProfile(owner_user_id=brand_user.id, name="Urban Loom", slug="urban-loom")
        s.add(brand)
        await s.flush()
        s.add(BrandMember(brand_id=brand.id, user_id=brand_user.id, role="owner"))
        await s.commit()
        brand_id = brand.id
    comm = (await client.post("/communities", headers=brand_user.headers, json={"name": "Loom Lovers"})).json()
    body = {"title": "Loom Week", "community_id": comm["id"], "sponsor_brand_id": brand_id,
            "prize_description": "Gift card", **_times()}
    r = await client.post("/challenges", headers=brand_user.headers, json=body)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["is_sponsored"] and c["sponsor_label"] == "Sponsored by Urban Loom" and c["sponsor"]["slug"] == "urban-loom"
    comm2 = (await client.post("/communities", headers=stranger.headers, json={"name": "Stranger Things"})).json()
    r = await client.post("/challenges", headers=stranger.headers,
                          json={**body, "community_id": comm2["id"]})
    assert r.status_code == 403
    assert (await client.get("/challenges", params={"sponsored": True})).json()["total"] == 1


async def test_entries_rules(client, make_user):
    admin = await make_user("ch_e_admin", roles=("admin",))
    a = await make_user("ch_e_a")
    b = await make_user("ch_e_b")
    c = await create_challenge(client, admin)
    img_a = await upload(client, a)
    r = await client.post(f"/challenges/{c['id']}/entries", headers=a.headers, json={"image_url": img_a,
                                                                                     "caption": "Rain-proof"})
    assert r.status_code == 201
    assert (await client.post(f"/challenges/{c['id']}/entries", headers=a.headers,
                              json={"image_url": img_a})).status_code == 409
    # Someone else's image is refused; so is someone else's outfit.
    assert (await client.post(f"/challenges/{c['id']}/entries", headers=b.headers,
                              json={"image_url": img_a})).status_code == 403
    outfit = (await client.post("/outfits", headers=a.headers, json={"title": "Fit"})).json()
    assert (await client.post(f"/challenges/{c['id']}/entries", headers=b.headers,
                              json={"outfit_id": outfit["id"]})).status_code == 404
    own_outfit = (await client.post("/outfits", headers=b.headers, json={"title": "No cover"})).json()
    r = await client.post(f"/challenges/{c['id']}/entries", headers=b.headers, json={"outfit_id": own_outfit["id"]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "outfit_without_cover"
    assert (await client.post(f"/challenges/{c['id']}/entries", headers=b.headers, json={})).status_code == 422

    detail = (await client.get(f"/challenges/{c['id']}", headers=a.headers)).json()
    assert detail["entries_count"] == 1 and detail["my_entry_id"] is not None

    # Entries close once voting starts.
    await set_phase(c["id"], "voting")
    r = await client.post(f"/challenges/{c['id']}/entries", headers=b.headers, json={"image_url": await upload(client, b)})
    assert r.status_code == 409 and r.json()["error"]["code"] == "challenge_not_open"
    assert (await client.get(f"/challenges/{c['id']}")).json()["status"] == "voting"


async def test_voting_eligibility_limits_and_close(client, make_user, db):
    admin = await make_user("ch_v_admin", roles=("admin",))
    entrants = [await make_user(f"ch_v_e{i}") for i in range(4)]
    voters = [await make_user(f"ch_v_v{i}") for i in range(3)]
    newbie = await make_user("ch_v_new")
    unverified = await make_user("ch_v_unverified", verify_email=False)
    await make_eligible(*entrants, *voters, unverified)
    c = await create_challenge(client, admin)
    entries = []
    for u in entrants:
        r = await client.post(f"/challenges/{c['id']}/entries", headers=u.headers,
                              json={"image_url": await upload(client, u)})
        entries.append(r.json())

    # No voting while open.
    r = await client.post(f"/challenges/entries/{entries[0]['id']}/vote", headers=voters[0].headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "voting_closed"
    await set_phase(c["id"], "voting")

    # Stable but viewer-specific shuffle while voting.
    order1 = [e["id"] for e in (await client.get(f"/challenges/{c['id']}/entries", headers=voters[0].headers)).json()["items"]]
    order1b = [e["id"] for e in (await client.get(f"/challenges/{c['id']}/entries", headers=voters[0].headers)).json()["items"]]
    assert order1 == order1b and sorted(order1) == sorted(e["id"] for e in entries)

    e0, e1, e2, e3 = (e["id"] for e in entries)
    assert (await client.post(f"/challenges/entries/{e0}/vote", headers=entrants[0].headers)).status_code == 403
    r = await client.post(f"/challenges/entries/{e0}/vote", headers=voters[0].headers)
    assert r.status_code == 200 and r.json()["counted"] is True and r.json()["votes_count"] == 1
    assert r.json()["votes_remaining"] == 2
    assert (await client.post(f"/challenges/entries/{e0}/vote", headers=voters[0].headers)).status_code == 409
    for eid in (e1, e2):
        assert (await client.post(f"/challenges/entries/{eid}/vote", headers=voters[0].headers)).status_code == 200
    r = await client.post(f"/challenges/entries/{e3}/vote", headers=voters[0].headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "vote_limit_reached"
    # Retract one and re-vote elsewhere.
    assert (await client.delete(f"/challenges/entries/{e2}/vote", headers=voters[0].headers)).status_code == 204
    assert (await client.post(f"/challenges/entries/{e3}/vote", headers=voters[0].headers)).status_code == 200

    await client.post(f"/challenges/entries/{e0}/vote", headers=voters[1].headers)
    await client.post(f"/challenges/entries/{e0}/vote", headers=voters[2].headers)
    await client.post(f"/challenges/entries/{e1}/vote", headers=voters[1].headers)
    # Ineligible voters: stored, not counted.
    r = await client.post(f"/challenges/entries/{e3}/vote", headers=newbie.headers)
    assert r.status_code == 200 and r.json()["counted"] is False
    r = await client.post(f"/challenges/entries/{e3}/vote", headers=unverified.headers)
    assert r.json()["counted"] is False
    # Blocked by the entrant: not counted.
    await db.execute(text("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)"),
                     {"a": entrants[3].id, "b": voters[2].id})
    await db.commit()
    r = await client.post(f"/challenges/entries/{e3}/vote", headers=voters[2].headers)
    assert r.json()["counted"] is False and r.json()["votes_count"] == 1
    stored = (await db.execute(select(ChallengeVote).where(ChallengeVote.entry_id == e3))).scalars().all()
    assert len(stored) == 4 and sum(v.counted for v in stored) == 1

    board = (await client.get(f"/challenges/{c['id']}/leaderboard")).json()
    assert [row["entry_id"] for row in board[:2]] == [e0, e1] and board[0]["votes_count"] == 3

    # Close via the scheduler entry point.
    await set_phase(c["id"], "closed")
    async with SessionLocal() as s:
        counts = await advance_challenges(s)
        await s.commit()
    assert counts == {"closed": 1}
    detail = (await client.get(f"/challenges/{c['id']}")).json()
    assert detail["status"] == "closed"
    ranked = (await client.get(f"/challenges/{c['id']}/entries")).json()["items"]
    assert [(e["id"], e["rank"]) for e in ranked] == [(e0, 1), (e1, 2), (e3, 3), (e2, 4)]
    assert (await client.post(f"/challenges/entries/{e2}/vote", headers=voters[1].headers)).status_code == 409

    # Winner: points (3x challenge_winner), badge, notifications for every entrant.
    pts = dict((await db.execute(text("SELECT user_id, sum(points) FROM points_events WHERE action = 'challenge_winner' "
                                      "GROUP BY user_id"))).all())
    assert pts[entrants[0].id] == 90 and pts[entrants[1].id] == 60 and pts[entrants[3].id] == 30
    assert entrants[2].id not in pts
    codes = [b["badge"]["code"] for b in (await client.get(f"/users/{entrants[0].id}/badges")).json()]
    assert "challenge_winner" in codes
    notes = (await db.execute(select(Notification.user_id).where(Notification.type == "challenge"))).scalars().all()
    assert set(notes) == {u.id for u in entrants}

    hist = (await client.get("/users/me/challenges", headers=entrants[0].headers)).json()
    assert hist["total"] == 1 and hist["items"][0]["entry"]["rank"] == 1
    assert hist["items"][0]["challenge"]["status"] == "closed"


async def test_lifecycle_advance_from_upcoming(client, make_user):
    admin = await make_user("ch_l_admin", roles=("admin",))
    c = await create_challenge(client, admin, **_times(start_offset=timedelta(hours=1)))
    assert c["status"] == "upcoming"
    async with SessionLocal() as s:
        assert await advance_challenges(s, utcnow()) == {}
        assert await advance_challenges(s, utcnow() + timedelta(hours=1, minutes=5)) == {"open": 1}
        assert await advance_challenges(s, utcnow() + timedelta(hours=2, minutes=5)) == {"voting": 1}
        assert await advance_challenges(s, utcnow() + timedelta(hours=4)) == {"closed": 1}
        await s.commit()


async def test_private_community_challenge_hidden(client, make_user):
    owner = await make_user("ch_p_owner")
    outsider = await make_user("ch_p_out")
    comm = (await client.post("/communities", headers=owner.headers,
                              json={"name": "Hidden Gems", "visibility": "private"})).json()
    c = (await client.post("/challenges", headers=owner.headers,
                           json={"title": "Members only", "community_id": comm["id"], **_times()})).json()
    assert (await client.get(f"/challenges/{c['id']}", headers=outsider.headers)).status_code == 403
    assert (await client.get("/challenges")).json()["total"] == 0
    r = await client.post(f"/challenges/{c['id']}/entries", headers=outsider.headers,
                          json={"image_url": await upload(client, outsider)})
    assert r.status_code == 403
