from __future__ import annotations

from sqlalchemy import select

from app.db.models.notifications import NOTIFICATION_TYPES, Notification, PushDevice
from app.db.session import SessionLocal
from app.services.notifications import notify


async def seed(user_id: int, n: int, *, type_: str = "system", actor_id: int | None = None) -> None:
    async with SessionLocal() as s:
        for i in range(n):
            await notify(s, user_id=user_id, type=type_, title=f"{type_} {i}", actor_id=actor_id)
        await s.commit()


async def test_list_with_cursor_pagination(client, make_user):
    u = await make_user("nlist")
    await seed(u.id, 5)
    r = await client.get("/notifications", headers=u.headers, params={"limit": 2})
    assert r.status_code == 200
    page1 = r.json()
    assert len(page1["items"]) == 2 and page1["next_cursor"]
    seen = [i["id"] for i in page1["items"]]
    cursor = page1["next_cursor"]
    while cursor:
        page = (await client.get("/notifications", headers=u.headers, params={"limit": 2, "cursor": cursor})).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
    assert len(seen) == 5 and len(set(seen)) == 5 and seen == sorted(seen, reverse=True)
    assert (await client.get("/notifications", headers=u.headers, params={"cursor": "!!bad"})).status_code == 400


async def test_actor_and_type_filter(client, make_user):
    u = await make_user("nactor")
    fan = await make_user("nfan")
    await client.post(f"/users/{u.id}/follow", headers=fan.headers)
    await seed(u.id, 2)
    r = await client.get("/notifications", headers=u.headers, params={"type": "follow"})
    items = r.json()["items"]
    assert len(items) == 1 and items[0]["actor"]["username"] == "nfan" and "email" not in items[0]["actor"]
    assert (await client.get("/notifications", headers=u.headers, params={"type": "bogus"})).status_code == 422


async def test_read_state(client, make_user):
    u = await make_user("nread")
    await seed(u.id, 3)
    assert (await client.get("/notifications/unread-count", headers=u.headers)).json() == {"unread": 3}
    first = (await client.get("/notifications", headers=u.headers)).json()["items"][0]
    r = await client.post(f"/notifications/{first['id']}/read", headers=u.headers)
    assert r.status_code == 200 and r.json()["read"] is True
    assert (await client.get("/notifications/unread-count", headers=u.headers)).json() == {"unread": 2}
    unread = (await client.get("/notifications", headers=u.headers, params={"unread_only": True})).json()
    assert len(unread["items"]) == 2
    assert (await client.post("/notifications/read-all", headers=u.headers)).json() == {"updated": 2}
    assert (await client.get("/notifications/unread-count", headers=u.headers)).json() == {"unread": 0}


async def test_only_own_notifications(client, make_user):
    owner = await make_user("nown")
    other = await make_user("nother")
    await seed(owner.id, 1)
    nid = (await client.get("/notifications", headers=owner.headers)).json()["items"][0]["id"]
    assert (await client.post(f"/notifications/{nid}/read", headers=other.headers)).status_code == 404
    assert (await client.delete(f"/notifications/{nid}", headers=other.headers)).status_code == 404
    assert (await client.get("/notifications", headers=other.headers)).json()["items"] == []
    assert (await client.delete(f"/notifications/{nid}", headers=owner.headers)).status_code == 200
    async with SessionLocal() as s:
        assert await s.get(Notification, nid) is None
    assert (await client.get("/notifications")).status_code == 401


async def test_preferences(client, make_user):
    u = await make_user("nprefs")
    r = await client.get("/notifications/preferences", headers=u.headers)
    prefs = {p["type"]: p for p in r.json()}
    assert set(prefs) == set(NOTIFICATION_TYPES)
    assert prefs["payment_update"]["email"] is True and prefs["like"]["email"] is False
    r = await client.put("/notifications/preferences", headers=u.headers, json={"preferences": [
        {"type": "system", "in_app": False, "email": False, "push": False},
    ]})
    assert r.status_code == 200
    assert {p["type"]: p for p in r.json()}["system"]["in_app"] is False
    # Preference is honoured by notify().
    await seed(u.id, 1)
    assert (await client.get("/notifications/unread-count", headers=u.headers)).json() == {"unread": 0}
    # Updating again overwrites.
    await client.put("/notifications/preferences", headers=u.headers, json={"preferences": [
        {"type": "system", "in_app": True, "email": True, "push": False}]})
    sys_pref = {p["type"]: p for p in (await client.get("/notifications/preferences", headers=u.headers)).json()}
    assert sys_pref["system"]["in_app"] is True and sys_pref["system"]["email"] is True
    r = await client.put("/notifications/preferences", headers=u.headers, json={"preferences": [
        {"type": "nope", "in_app": True, "email": True, "push": True}]})
    assert r.status_code == 422


async def test_push_devices(client, make_user):
    a = await make_user("npush_a")
    b = await make_user("npush_b")
    r = await client.post("/notifications/push-devices", headers=a.headers,
                          json={"token": "shared-device-token", "platform": "android"})
    assert r.status_code == 201 and r.json()["platform"] == "android" and "token" not in r.json()
    assert (await client.post("/notifications/push-devices", headers=a.headers,
                              json={"token": "shared-device-token", "platform": "pager"})).status_code == 422
    # Same device, new user: token is re-bound, not duplicated.
    r = await client.post("/notifications/push-devices", headers=b.headers,
                          json={"token": "shared-device-token", "platform": "ios"})
    assert r.status_code == 201
    async with SessionLocal() as s:
        rows = (await s.execute(select(PushDevice))).scalars().all()
        assert len(rows) == 1 and rows[0].user_id == b.id and rows[0].platform == "ios"
    r = await client.delete("/notifications/push-devices", headers=a.headers, params={"token": "shared-device-token"})
    assert r.status_code == 404
    r = await client.delete("/notifications/push-devices", headers=b.headers, params={"token": "shared-device-token"})
    assert r.status_code == 200
