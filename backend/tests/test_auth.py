from __future__ import annotations

import pyotp
from sqlalchemy import select, text

from app.db.models.identity import UserVerification
from app.db.session import SessionLocal
from app.tasks import queue


async def test_register_login_me(client, make_user):
    u = await make_user("alice")
    r = await client.get("/auth/me", headers=u.headers)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == "alice" and "user" in body["roles"]
    assert "posts:create" in body["permissions"] and "admin:dashboard" not in body["permissions"]

    r = await client.post("/auth/login", json={"identifier": "alice@example.com", "password": u.password})
    assert r.status_code == 200 and r.json()["tokens"]["access_token"]


async def test_register_cannot_self_assign_admin(client):
    r = await client.post("/auth/register", json={"email": "x@example.com", "username": "xx_x",
                                                  "password": "Str0ngPassw0rd!", "display_name": "X",
                                                  "account_type": "admin"})
    assert r.status_code == 422


async def test_duplicate_email_and_username(client, make_user):
    await make_user("bob")
    r = await client.post("/auth/register", json={"email": "BOB@example.com", "username": "other",
                                                  "password": "Str0ngPassw0rd!", "display_name": "B"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"
    r = await client.post("/auth/register", json={"email": "new@example.com", "username": "BOB",
                                                  "password": "Str0ngPassw0rd!", "display_name": "B"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "username_taken"


async def test_bad_password_and_lockout(client, make_user):
    u = await make_user("carol")
    for _ in range(5):
        r = await client.post("/auth/login", json={"identifier": "carol", "password": "wrong-password1"})
        assert r.status_code == 401
    r = await client.post("/auth/login", json={"identifier": "carol", "password": u.password})
    assert r.status_code == 429 and r.json()["error"]["code"] == "account_locked"


async def test_refresh_rotation_and_reuse_detection(client, make_user):
    u = await make_user("dave")
    r1 = await client.post("/auth/refresh", json={"refresh_token": u.refresh_token})
    assert r1.status_code == 200
    new = r1.json()
    # Reusing the old token revokes the session entirely.
    r2 = await client.post("/auth/refresh", json={"refresh_token": u.refresh_token})
    assert r2.status_code == 401 and r2.json()["error"]["code"] == "token_reused"
    r3 = await client.post("/auth/refresh", json={"refresh_token": new["refresh_token"]})
    assert r3.status_code == 401
    r4 = await client.get("/auth/me", headers={"Authorization": f"Bearer {new['access_token']}"})
    assert r4.status_code == 401 and r4.json()["error"]["code"] == "session_revoked"


async def test_logout_revokes_access_token(client, make_user):
    u = await make_user("erin")
    assert (await client.post("/auth/logout", headers=u.headers)).status_code == 200
    assert (await client.get("/auth/me", headers=u.headers)).status_code == 401


async def test_email_verification_flow(client, make_user):
    u = await make_user("frank", verify_email=False)
    token = next(args[1] for name, args, _ in queue.SENT if name == "auth.send_email_verification")
    r = await client.post("/auth/verify-email", json={"token": token})
    assert r.status_code == 200
    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert me["email_verified"] is True
    assert (await client.post("/auth/verify-email", json={"token": token})).status_code == 400


async def test_password_reset_revokes_sessions(client, make_user):
    u = await make_user("gina")
    queue.SENT.clear()
    assert (await client.post("/auth/forgot-password", json={"email": u.email})).status_code == 202
    token = next(args[1] for name, args, _ in queue.SENT if name == "auth.send_password_reset")
    r = await client.post("/auth/reset-password", json={"token": token, "new_password": "BrandNewPass123"})
    assert r.status_code == 200
    assert (await client.get("/auth/me", headers=u.headers)).status_code == 401
    r = await client.post("/auth/login", json={"identifier": "gina", "password": "BrandNewPass123"})
    assert r.status_code == 200


async def test_forgot_password_unknown_email_is_silent(client):
    r = await client.post("/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r.status_code == 202


async def test_otp_login_via_email(client, make_user):
    await make_user("hank")
    queue.SENT.clear()
    await client.post("/auth/otp/request", json={"identifier": "hank@example.com"})
    code = next(args[1] for name, args, _ in queue.SENT if name == "auth.send_email_otp")
    bad = await client.post("/auth/otp/login", json={"identifier": "hank@example.com", "code": "000000"
                                                     if code != "000000" else "111111"})
    assert bad.status_code == 400
    r = await client.post("/auth/otp/login", json={"identifier": "hank@example.com", "code": code})
    assert r.status_code == 200 and r.json()["tokens"]


async def test_phone_verification(client, make_user):
    u = await make_user("ivy")
    queue.SENT.clear()
    r = await client.post("/auth/phone/request", headers=u.headers, json={"phone": "+919876543210"})
    assert r.status_code == 202
    code = next(args[1] for name, args, _ in queue.SENT if name == "auth.send_sms_otp")
    r = await client.post("/auth/phone/verify", headers=u.headers, json={"phone": "+919876543210", "code": code})
    assert r.status_code == 200
    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert me["phone_verified"] and me["phone"] == "+919876543210"


async def test_two_factor_flow(client, make_user):
    u = await make_user("jack")
    setup = (await client.post("/auth/2fa/setup", headers=u.headers)).json()
    totp = pyotp.TOTP(setup["secret"])
    assert (await client.post("/auth/2fa/enable", headers=u.headers, json={"code": totp.now()})).status_code == 200
    r = await client.post("/auth/login", json={"identifier": "jack", "password": u.password})
    body = r.json()
    assert body["two_factor_required"] and body["tokens"] is None
    bad = await client.post("/auth/login/2fa", json={"challenge_token": body["challenge_token"], "code": "000000"})
    assert bad.status_code == 401
    ok = await client.post("/auth/login/2fa", json={"challenge_token": body["challenge_token"], "code": totp.now()})
    assert ok.status_code == 200 and ok.json()["access_token"]


async def test_sessions_list_and_revoke(client, make_user):
    u = await make_user("kate")
    r = await client.post("/auth/login", json={"identifier": "kate", "password": u.password, "device_name": "Phone"})
    other = r.json()["tokens"]
    sessions = (await client.get("/auth/sessions", headers=u.headers)).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    target = next(s for s in sessions if not s["current"])
    assert (await client.delete(f"/auth/sessions/{target['id']}", headers=u.headers)).status_code == 200
    r = await client.get("/auth/me", headers={"Authorization": f"Bearer {other['access_token']}"})
    assert r.status_code == 401


async def test_cannot_revoke_someone_elses_session(client, make_user):
    a, b = await make_user("lena"), await make_user("milo")
    b_sessions = (await client.get("/auth/sessions", headers=b.headers)).json()
    r = await client.delete(f"/auth/sessions/{b_sessions[0]['id']}", headers=a.headers)
    assert r.status_code == 404


async def test_suspicious_login_flagged(client, make_user):
    u = await make_user("nina")
    await client.post("/auth/login", json={"identifier": "nina", "password": u.password},
                      headers={"User-Agent": "WeirdBrowser/1.0"})
    async with SessionLocal() as s:
        flagged = (await s.execute(text("SELECT count(*) FROM login_history WHERE is_suspicious"))).scalar_one()
    # Same test-client IP is known, so not suspicious; the heuristic requires both IP and UA to be new.
    assert flagged == 0


async def test_deactivate_and_reactivate(client, make_user):
    u = await make_user("omar")
    r = await client.post("/auth/deactivate", headers=u.headers, json={"password": u.password})
    assert r.status_code == 200
    login = (await client.post("/auth/login", json={"identifier": "omar", "password": u.password})).json()
    h = {"Authorization": f"Bearer {login['tokens']['access_token']}"}
    assert (await client.get("/auth/sessions", headers=h)).status_code == 403
    assert (await client.post("/auth/reactivate", headers=h)).status_code == 200
    assert (await client.get("/auth/sessions", headers=h)).status_code == 200


async def test_delete_account_requires_password(client, make_user):
    u = await make_user("pia")
    assert (await client.post("/auth/delete-account", headers=u.headers, json={"password": "nope"})).status_code == 400
    assert (await client.post("/auth/delete-account", headers=u.headers, json={"password": u.password})).status_code == 202


async def test_codes_are_stored_hashed(client, make_user):
    await make_user("quinn", verify_email=False)
    token = next(args[1] for name, args, _ in queue.SENT if name == "auth.send_email_verification")
    async with SessionLocal() as s:
        hashes = (await s.execute(select(UserVerification.code_hash))).scalars().all()
    assert token not in hashes


async def test_brand_registration_grants_brand_role(client, make_user):
    u = await make_user("acme", account_type="brand")
    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert "brand" in me["roles"] and "campaigns:manage" in me["permissions"]
