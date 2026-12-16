from __future__ import annotations

import io
from datetime import timedelta

from PIL import Image
from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.business import CreatorProfile
from app.db.models.identity import LoginHistory, User, UserProfile, UserSession
from app.db.models.notifications import PushDevice
from app.db.session import SessionLocal
from app.services.privacy import erase_user, process_due_deletions


async def sql(stmt: str, **params):
    async with SessionLocal() as s:
        res = await s.execute(text(stmt), params)
        await s.commit()
        return res


def png_bytes(color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- own profile
async def test_get_and_update_my_profile(client, make_user):
    u = await make_user("pia")
    r = await client.get("/profiles/me", headers=u.headers)
    assert r.status_code == 200 and r.json()["display_name"] == "Pia"

    r = await client.put("/profiles/me", headers=u.headers, json={
        "display_name": "Pia S", "bio": "Thrift lover", "website": "https://pia.example.com",
        "gender": "female", "city": "Pune", "region": "Maharashtra", "country": "in",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["display_name"] == "Pia S" and body["country"] == "IN" and body["city"] == "Pune"
    assert body["website"].startswith("https://pia.example.com")

    # Partial update leaves other fields alone; empty string clears.
    r = await client.put("/profiles/me", headers=u.headers, json={"bio": ""})
    assert r.json()["bio"] is None and r.json()["city"] == "Pune"


async def test_profile_validation(client, make_user):
    u = await make_user("val")
    assert (await client.put("/profiles/me", headers=u.headers, json={"country": "India"})).status_code == 422
    assert (await client.put("/profiles/me", headers=u.headers, json={"website": "not a url"})).status_code == 422
    assert (await client.put("/profiles/me", headers=u.headers, json={"bio": "x" * 501})).status_code == 422
    assert (await client.get("/profiles/me")).status_code == 401


async def test_avatar_and_cover_upload(client, make_user):
    u = await make_user("ava")
    r = await client.post("/profiles/me/avatar", headers=u.headers,
                          files={"file": ("a.png", png_bytes(), "image/png")})
    assert r.status_code == 200, r.text
    first = r.json()["avatar_url"]
    assert first and "/avatars/" in first
    r = await client.post("/profiles/me/avatar", headers=u.headers,
                          files={"file": ("b.png", png_bytes((1, 2, 3)), "image/png")})
    assert r.json()["avatar_url"] != first
    r = await client.post("/profiles/me/cover", headers=u.headers,
                          files={"file": ("c.png", png_bytes(), "image/png")})
    assert "/covers/" in r.json()["cover_url"]
    r = await client.post("/profiles/me/avatar", headers=u.headers,
                          files={"file": ("x.png", b"definitely not an image", "image/png")})
    assert r.status_code == 400


# ---------------------------------------------------------------- public profile
async def test_public_profile_never_leaks_contact_details(client, make_user):
    owner = await make_user("open_owner")
    await client.put("/profiles/me", headers=owner.headers, json={"bio": "hello", "city": "Delhi"})
    r = await client.get("/profiles/OPEN_OWNER")
    assert r.status_code == 200
    body = r.json()
    assert body["bio"] == "hello" and body["city"] == "Delhi" and body["is_limited"] is False
    assert body["follow_status"] is None and body["is_self"] is False
    raw = r.text
    assert "open_owner@example.com" not in raw and "email" not in body and "phone" not in body
    me = (await client.get("/profiles/open_owner", headers=owner.headers)).json()
    assert me["is_self"] is True
    assert (await client.get("/profiles/nobody_here")).status_code == 404


async def test_private_profile_limited_until_follow_accepted(client, make_user):
    owner = await make_user("priv_owner")
    viewer = await make_user("priv_viewer")
    await client.put("/profiles/me", headers=owner.headers, json={"bio": "secret bio", "city": "Goa"})
    await client.put("/users/me/privacy", headers=owner.headers, json={"is_private": True})

    body = (await client.get("/profiles/priv_owner", headers=viewer.headers)).json()
    assert body["is_private"] is True and body["is_limited"] is True
    assert body["bio"] is None and body["city"] is None and body["followers_count"] == 0

    r = await client.post(f"/users/{owner.id}/follow", headers=viewer.headers)
    assert r.json()["status"] == "pending"
    body = (await client.get("/profiles/priv_owner", headers=viewer.headers)).json()
    assert body["follow_status"] == "pending" and body["is_limited"] is True

    await client.post(f"/users/me/follow-requests/{viewer.id}/accept", headers=owner.headers)
    body = (await client.get("/profiles/priv_owner", headers=viewer.headers)).json()
    assert body["is_limited"] is False and body["bio"] == "secret bio" and body["is_following"] is True
    assert body["followers_count"] == 1
    # Anonymous viewers still get the limited view.
    assert (await client.get("/profiles/priv_owner")).json()["is_limited"] is True


async def test_blocked_profile_is_404_both_directions(client, make_user):
    a = await make_user("blk_a")
    b = await make_user("blk_b")
    assert (await client.post(f"/users/{b.id}/block", headers=a.headers)).status_code == 200
    assert (await client.get("/profiles/blk_b", headers=a.headers)).status_code == 404
    assert (await client.get("/profiles/blk_a", headers=b.headers)).status_code == 404
    assert (await client.post("/profiles/blk_a/view", headers=b.headers)).status_code == 404
    assert (await client.get("/profiles/blk_a")).status_code == 200


async def test_follows_you_and_creator_block(client, make_user):
    creator = await make_user("cre8", account_type="creator")
    fan = await make_user("fan1")
    async with SessionLocal() as s:
        s.add(CreatorProfile(user_id=creator.id, category="Streetwear", niches=["sneakers"], headline="Hi"))
        await s.commit()
    await client.post(f"/users/{fan.id}/follow", headers=creator.headers)
    body = (await client.get("/profiles/cre8", headers=fan.headers)).json()
    assert body["follows_you"] is True and body["is_following"] is False
    assert body["creator"]["category"] == "Streetwear" and body["creator"]["niches"] == ["sneakers"]
    assert body["creator"]["is_verified"] is False


async def test_hidden_accounts_are_404(client, make_user):
    u = await make_user("gone_soon")
    await sql("UPDATE users SET status='deactivated' WHERE id=:id", id=u.id)
    assert (await client.get("/profiles/gone_soon")).status_code == 404
    await sql("UPDATE users SET status='banned' WHERE id=:id", id=u.id)
    assert (await client.get("/profiles/gone_soon")).status_code == 404


# ---------------------------------------------------------------- profile views & analytics
async def test_profile_views_dedupe_and_self(client, make_user):
    owner = await make_user("viewed")
    v1 = await make_user("viewer1")
    v2 = await make_user("viewer2")
    assert (await client.post("/profiles/viewed/view", headers=owner.headers)).json()["counted"] is False
    assert (await client.post("/profiles/viewed/view", headers=v1.headers)).json()["counted"] is True
    assert (await client.post("/profiles/viewed/view", headers=v1.headers)).json()["counted"] is False
    assert (await client.post("/profiles/viewed/view", headers=v2.headers)).json()["counted"] is True
    assert (await client.post("/profiles/viewed/view")).json()["counted"] is True  # anonymous, by IP
    assert (await client.post("/profiles/viewed/view")).json()["counted"] is False
    r = await client.get("/profiles/me/analytics", headers=owner.headers)
    assert r.json()["profile_views"] == 3


async def test_analytics_follower_growth(client, make_user):
    owner = await make_user("grow")
    fans = [await make_user(f"grow_fan{i}") for i in range(3)]
    for f in fans:
        await client.post(f"/users/{owner.id}/follow", headers=f.headers)
    await sql("UPDATE follows SET created_at = now() - interval '3 days' WHERE follower_id=:id", id=fans[0].id)
    await sql("UPDATE follows SET created_at = now() - interval '40 days' WHERE follower_id=:id", id=fans[1].id)
    body = (await client.get("/profiles/me/analytics", headers=owner.headers)).json()
    assert body["followers_count"] == 3 and body["following_count"] == 0
    assert len(body["follower_growth"]) == 30
    assert body["new_followers_30d"] == 2
    today = utcnow().date()
    by_date = {g["date"]: g["new_followers"] for g in body["follower_growth"]}
    assert by_date[today.isoformat()] == 1
    assert by_date[(today - timedelta(days=3)).isoformat()] == 1


# ---------------------------------------------------------------- preferences & onboarding
async def test_preferences_caps_and_dedupe(client, make_user):
    u = await make_user("prefs")
    r = await client.put("/users/me/preferences", headers=u.headers,
                         json={"fashion_interests": ["Streetwear", "streetwear ", "  Boho  "],
                               "preferred_colors": ["black"]})
    assert r.status_code == 200, r.text
    assert r.json()["fashion_interests"] == ["Streetwear", "Boho"] and r.json()["preferred_colors"] == ["black"]
    r = await client.put("/users/me/preferences", headers=u.headers,
                         json={"categories": [f"c{i}" for i in range(21)]})
    assert r.status_code == 422
    r = await client.put("/users/me/preferences", headers=u.headers, json={"style_preferences": ["x" * 51]})
    assert r.status_code == 422
    r = await client.get("/users/me/preferences", headers=u.headers)
    assert r.json()["fashion_interests"] == ["Streetwear", "Boho"] and r.json()["onboarding_completed_at"] is None


async def test_onboarding_sets_everything(client, make_user):
    u = await make_user("newbie")
    r = await client.post("/users/me/onboarding", headers=u.headers, json={
        "display_name": "New Bie", "username": "NewBie_Style", "bio": "hi", "interests": ["Minimalist"],
        "categories": ["Ethnic Wear"], "brands": ["FabIndia"], "colors": ["beige"],
        "style_preferences": ["classic"], "location": {"city": "Jaipur", "country": "IN"},
        "account_type": "creator",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["profile"]["username"] == "newbie_style" and body["profile"]["account_type"] == "creator"
    assert body["profile"]["city"] == "Jaipur" and body["preferences"]["favorite_brands"] == ["FabIndia"]
    assert body["preferences"]["onboarding_completed_at"] is not None
    assert "creator" in body["roles"] and "admin" not in body["roles"]
    async with SessionLocal() as s:
        assert await s.get(CreatorProfile, u.id) is not None
    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert me["onboarding_completed"] is True and "creator:dashboard" in me["permissions"]


async def test_onboarding_username_conflict_and_staff_types(client, make_user):
    await make_user("taken_name")
    u = await make_user("onb2")
    r = await client.post("/users/me/onboarding", headers=u.headers,
                          json={"display_name": "X", "username": "TAKEN_NAME"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "username_taken"
    r = await client.post("/users/me/onboarding", headers=u.headers,
                          json={"display_name": "X", "account_type": "admin"})
    assert r.status_code == 422
    r = await client.post("/users/me/onboarding", headers=u.headers, json={"display_name": "X", "username": "a b"})
    assert r.status_code == 422
    # Keeping one's own username (different case) is fine.
    r = await client.post("/users/me/onboarding", headers=u.headers, json={"display_name": "X", "username": "ONB2"})
    assert r.status_code == 200 and r.json()["profile"]["username"] == "onb2"


async def test_onboarding_never_changes_staff_account_type(client, make_user):
    mod = await make_user("mod_user", account_type="user", roles=("moderator",))
    await sql("UPDATE users SET account_type='moderator' WHERE id=:id", id=mod.id)
    r = await client.post("/users/me/onboarding", headers=mod.headers,
                          json={"display_name": "Mod", "account_type": "brand"})
    assert r.status_code == 200 and r.json()["profile"]["account_type"] == "moderator"
    assert "brand" not in r.json()["roles"]


# ---------------------------------------------------------------- privacy settings
async def test_privacy_settings_roundtrip(client, make_user):
    u = await make_user("privset")
    r = await client.get("/users/me/privacy", headers=u.headers)
    assert r.json()["is_private"] is False and r.json()["allow_messages_from"] == "everyone"
    r = await client.put("/users/me/privacy", headers=u.headers,
                         json={"allow_messages_from": "following", "show_activity_status": False})
    assert r.status_code == 200 and r.json()["allow_messages_from"] == "following"
    assert r.json()["show_activity_status"] is False
    r = await client.put("/users/me/privacy", headers=u.headers, json={"allow_messages_from": "friends"})
    assert r.status_code == 422


# ---------------------------------------------------------------- search
async def test_user_search(client, make_user):
    a = await make_user("stylequeen")
    b = await make_user("stylebro")
    c = await make_user("stylebanned")
    await make_user("other")
    await client.put("/profiles/me", headers=b.headers, json={"display_name": "Zed"})
    await sql("UPDATE users SET status='banned' WHERE id=:id", id=c.id)
    r = await client.get("/users/search", params={"q": "STYLE"})
    names = {u["username"] for u in r.json()}
    assert names == {"stylequeen", "stylebro"}
    assert all("email" not in u for u in r.json())
    r = await client.get("/users/search", params={"q": "ze"})
    assert [u["username"] for u in r.json()] == ["stylebro"]
    await client.post(f"/users/{b.id}/block", headers=a.headers)
    r = await client.get("/users/search", params={"q": "style"}, headers=a.headers)
    assert {u["username"] for u in r.json()} == {"stylequeen"}
    # Wildcards are literal.
    assert (await client.get("/users/search", params={"q": "%"})).json() == []


# ---------------------------------------------------------------- data rights
async def test_export_contains_own_data_without_secrets(client, make_user):
    u = await make_user("exporter")
    other = await make_user("exp_friend")
    await client.post(f"/users/{other.id}/follow", headers=u.headers)
    await client.post("/notifications/push-devices", headers=u.headers,
                      json={"token": "device-token-123456", "platform": "ios"})
    r = await client.get("/users/me/export", headers=u.headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["account"]["email"] == "exporter@example.com"
    assert "password_hash" not in data["account"] and "totp_secret_encrypted" not in data["account"]
    assert data["profile"]["display_name"] == "Exporter"
    assert data["sessions"] and "token_hash" not in r.text
    assert data["login_history"][0]["method"] == "password"
    assert data["following"][0]["username"] == "exp_friend"
    assert data["push_devices"][0]["platform"] == "ios" and "token" not in data["push_devices"][0]
    assert "device-token-123456" not in r.text
    assert data["roles"] == ["user"]
    assert "Str0ngPassw0rd" not in r.text


async def test_erase_user_anonymises_and_fixes_counts(client, make_user):
    victim = await make_user("eraseme")
    friend = await make_user("erase_friend")
    await client.put("/profiles/me", headers=victim.headers, json={"bio": "pii", "city": "Mumbai"})
    await client.post(f"/users/{friend.id}/follow", headers=victim.headers)
    await client.post(f"/users/{victim.id}/follow", headers=friend.headers)
    await client.post("/notifications/push-devices", headers=victim.headers,
                      json={"token": "victim-device-token", "platform": "android"})
    # A failed login against the email (no user id) must also be scrubbed.
    await client.post("/auth/login", json={"identifier": "eraseme@example.com", "password": "wrong-password1"})

    async with SessionLocal() as s:
        await erase_user(s, victim.id)
        await s.commit()
    async with SessionLocal() as s:
        user = await s.get(User, victim.id)
        assert user.email == f"deleted+{victim.id}@invalid" and user.username == f"deleted_{victim.id}"
        assert user.password_hash is None and user.phone is None and user.status == "deleted"
        assert user.deleted_at is not None
        prof = await s.get(UserProfile, victim.id)
        assert prof.bio is None and prof.city is None and prof.display_name == "Deleted user"
        assert prof.followers_count == 0 and prof.following_count == 0
        fprof = await s.get(UserProfile, friend.id)
        assert fprof.followers_count == 0 and fprof.following_count == 0
        sessions = (await s.execute(select(UserSession).where(UserSession.user_id == victim.id))).scalars().all()
        assert sessions and all(x.revoked_at is not None and x.ip_address is None for x in sessions)
        assert (await s.execute(select(PushDevice).where(PushDevice.user_id == victim.id))).first() is None
        leaks = (await s.execute(
            select(LoginHistory).where(LoginHistory.identifier.ilike("eraseme%")))).first()
        assert leaks is None
        audit_row = (await s.execute(text(
            "SELECT action FROM audit_logs WHERE entity_type='user' AND entity_id=:id"), {"id": str(victim.id)}
        )).scalar_one()
        assert audit_row == "user.erased"
        await erase_user(s, victim.id)  # idempotent
    # Token no longer works, profile is gone.
    assert (await client.get("/auth/me", headers=victim.headers)).status_code in (401, 403)
    assert (await client.get("/profiles/eraseme")).status_code == 404


async def test_process_due_deletions(client, make_user):
    due = await make_user("due_del")
    recent = await make_user("recent_del")
    await make_user("active_keep")
    await sql("UPDATE users SET status='pending_deletion', deletion_requested_at=now() - interval '31 days' "
              "WHERE id=:id", id=due.id)
    await sql("UPDATE users SET status='pending_deletion', deletion_requested_at=now() - interval '2 days' "
              "WHERE id=:id", id=recent.id)
    async with SessionLocal() as s:
        assert await process_due_deletions(s, utcnow()) == 1
        await s.commit()
    async with SessionLocal() as s:
        assert (await s.get(User, due.id)).status == "deleted"
        assert (await s.get(User, recent.id)).status == "pending_deletion"
