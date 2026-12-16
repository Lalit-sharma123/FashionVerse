from __future__ import annotations

import io
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from PIL import Image

from app.services.platform_settings import set_setting


async def make_stylist(client, make_user, *, tz="Asia/Kolkata", city="Mumbai", specs=("wedding",), price=100_000,
                       duration=60, rules=None, name=None):
    s = await make_user(name, account_type="stylist")
    r = await client.post("/stylists/me", headers=s.headers, json={
        "headline": "Bridal & occasion stylist", "bio": "Ten years styling weddings.", "timezone": tz,
        "city": city, "country": "in", "specializations": list(specs), "languages": ["Hindi", "English"],
        "experience_years": 8, "offers_online": True, "offers_in_person": True,
    })
    assert r.status_code == 200, r.text
    if rules is None:
        rules = [{"weekday": d, "start_time": "09:00", "end_time": "18:00"} for d in range(7)]
    r = await client.put("/stylists/me/availability", headers=s.headers, json={"rules": rules})
    assert r.status_code == 200, r.text
    r = await client.post("/stylists/me/services", headers=s.headers, json={
        "title": "Wedding look consultation", "category": "wedding", "duration_minutes": duration,
        "price_paise": price, "mode": "both",
    })
    assert r.status_code == 201, r.text
    return s, r.json()


def next_weekday(weekday: int, min_days: int, tz: str) -> date:
    d = datetime.now(ZoneInfo(tz)).date() + timedelta(days=min_days)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


async def test_profile_requires_stylist_permission(client, make_user):
    u = await make_user()
    r = await client.post("/stylists/me", headers=u.headers, json={"headline": "Hello there"})
    assert r.status_code == 403


async def test_profile_validation_and_public_view(client, make_user):
    s, service = await make_stylist(client, make_user)
    r = await client.post("/stylists/me", headers=s.headers, json={"headline": "abc", "timezone": "Mars/Base"})
    assert r.status_code == 422
    me = (await client.get("/stylists/me", headers=s.headers)).json()
    assert me["timezone"] == "Asia/Kolkata" and me["country"] == "IN"

    viewer = await make_user()
    r = await client.get(f"/stylists/{s.id}", headers=viewer.headers)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == s.username
    assert [x["id"] for x in body["services"]] == [service["id"]]
    assert body["reviews"]["rating_count"] == 0 and body["reviews"]["distribution"]["5"] == 0
    assert (await client.get("/stylists/999999")).status_code == 404


async def test_services_crud_ownership(client, make_user):
    s, service = await make_stylist(client, make_user)
    other, _ = await make_stylist(client, make_user)
    r = await client.patch(f"/stylists/me/services/{service['id']}", headers=other.headers, json={"price_paise": 1})
    assert r.status_code == 404
    r = await client.patch(f"/stylists/me/services/{service['id']}", headers=s.headers, json={"price_paise": 150_000})
    assert r.status_code == 200 and r.json()["price_paise"] == 150_000
    r = await client.post("/stylists/me/services", headers=s.headers, json={
        "title": "Odd length", "category": "other", "duration_minutes": 50, "price_paise": 100})
    assert r.status_code == 422
    r = await client.post("/stylists/me/services", headers=s.headers, json={
        "title": "Free", "category": "other", "duration_minutes": 30, "price_paise": 0})
    assert r.status_code == 422
    assert (await client.delete(f"/stylists/me/services/{service['id']}", headers=s.headers)).status_code == 204
    assert (await client.get("/stylists/me/services", headers=s.headers)).json() == []
    assert (await client.get(f"/stylists/{s.id}")).json()["services"] == []


async def test_availability_rejects_overlap(client, make_user):
    s, _ = await make_stylist(client, make_user)
    r = await client.put("/stylists/me/availability", headers=s.headers, json={"rules": [
        {"weekday": 0, "start_time": "09:00", "end_time": "12:00"},
        {"weekday": 0, "start_time": "11:00", "end_time": "13:00"},
    ]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "overlapping_windows"
    r = await client.put("/stylists/me/availability", headers=s.headers, json={"rules": [
        {"weekday": 0, "start_time": "12:00", "end_time": "09:00"}]})
    assert r.status_code == 422
    r = await client.put("/stylists/me/availability", headers=s.headers, json={"rules": [
        {"weekday": 0, "start_time": "09:00", "end_time": "12:00"},
        {"weekday": 0, "start_time": "12:00", "end_time": "13:00"},
    ]})
    assert r.status_code == 200 and len(r.json()["rules"]) == 2


async def test_slots_in_stylist_timezone_and_exceptions(client, make_user):
    tz = "America/New_York"
    s, service = await make_stylist(client, make_user, tz=tz, rules=[
        {"weekday": 0, "start_time": "09:00", "end_time": "11:00"}])
    monday = next_weekday(0, 10, tz)
    r = await client.get(f"/stylists/{s.id}/slots", params={"service_id": service["id"], "date": monday.isoformat()})
    assert r.status_code == 200, r.text
    slots = r.json()["slots"]
    local = [time(9, 0), time(9, 15), time(9, 30), time(9, 45), time(10, 0)]
    expected = [datetime.combine(monday, t, tzinfo=ZoneInfo(tz)).astimezone(UTC) for t in local]
    assert [datetime.fromisoformat(x["start_at"]) for x in slots] == expected
    assert datetime.fromisoformat(slots[0]["local_start"]).utcoffset() == expected[0].astimezone(ZoneInfo(tz)).utcoffset()

    # Tuesday has no rule.
    tuesday = monday + timedelta(days=1)
    r = await client.get(f"/stylists/{s.id}/slots", params={"service_id": service["id"], "date": tuesday.isoformat()})
    assert r.json()["slots"] == []

    # Block 09:30-10:00 on Monday: only 10:00 remains for a 60-minute service.
    r = await client.post("/stylists/me/availability/exceptions", headers=s.headers, json={
        "date": monday.isoformat(), "is_unavailable": True, "start_time": "09:30", "end_time": "10:00"})
    assert r.status_code == 201, r.text
    blocked_id = r.json()["id"]
    slots = (await client.get(f"/stylists/{s.id}/slots",
                              params={"service_id": service["id"], "date": monday.isoformat()})).json()["slots"]
    assert [datetime.fromisoformat(x["start_at"]) for x in slots] == [expected[-1]]

    # Extra window on Tuesday.
    r = await client.post("/stylists/me/availability/exceptions", headers=s.headers, json={
        "date": tuesday.isoformat(), "is_unavailable": False, "start_time": "14:00", "end_time": "15:00"})
    assert r.status_code == 201
    slots = (await client.get(f"/stylists/{s.id}/slots",
                              params={"service_id": service["id"], "date": tuesday.isoformat()})).json()["slots"]
    assert [datetime.fromisoformat(x["start_at"]) for x in slots] == [
        datetime.combine(tuesday, time(14), tzinfo=ZoneInfo(tz)).astimezone(UTC)]

    # Whole day off.
    assert (await client.delete(f"/stylists/me/availability/exceptions/{blocked_id}", headers=s.headers)).status_code == 204
    r = await client.post("/stylists/me/availability/exceptions", headers=s.headers, json={"date": monday.isoformat()})
    assert r.status_code == 201
    slots = (await client.get(f"/stylists/{s.id}/slots",
                              params={"service_id": service["id"], "date": monday.isoformat()})).json()["slots"]
    assert slots == []
    # Duplicate all-day exception conflicts.
    r = await client.post("/stylists/me/availability/exceptions", headers=s.headers, json={"date": monday.isoformat()})
    assert r.status_code == 409


async def test_slots_respect_min_notice(client, make_user, db):
    tz = "Asia/Kolkata"
    s, service = await make_stylist(client, make_user, tz=tz, rules=[
        {"weekday": d, "start_time": "00:00", "end_time": "23:45"} for d in range(7)])
    tomorrow = datetime.now(ZoneInfo(tz)).date() + timedelta(days=1)
    params = {"service_id": service["id"], "date": tomorrow.isoformat()}
    slots = (await client.get(f"/stylists/{s.id}/slots", params=params)).json()["slots"]
    earliest = datetime.now(UTC) + timedelta(hours=12)
    assert slots and all(datetime.fromisoformat(x["start_at"]) >= earliest - timedelta(minutes=1) for x in slots)
    await set_setting(db, "booking.min_notice_hours", 48, updated_by_id=None)
    await db.commit()
    assert (await client.get(f"/stylists/{s.id}/slots", params=params)).json()["slots"] == []


async def test_discover_filters_and_sort(client, make_user):
    a, _ = await make_stylist(client, make_user, city="Mumbai", specs=("wedding",), price=200_000)
    b, _ = await make_stylist(client, make_user, city="Delhi", specs=("streetwear",), price=50_000)
    r = await client.get("/stylists", params={"city": "mumbai"})
    assert [x["user_id"] for x in r.json()["items"]] == [a.id]
    r = await client.get("/stylists", params={"specialization": "streetwear"})
    assert [x["user_id"] for x in r.json()["items"]] == [b.id]
    r = await client.get("/stylists", params={"max_price_paise": 100_000})
    assert [x["user_id"] for x in r.json()["items"]] == [b.id]
    r = await client.get("/stylists", params={"sort": "price"})
    body = r.json()
    assert body["total"] == 2 and [x["user_id"] for x in body["items"]] == [b.id, a.id]
    assert body["items"][0]["min_price_paise"] == 50_000
    r = await client.get("/stylists", params={"min_rating": 4})
    assert r.json()["total"] == 0


async def test_portfolio_upload_and_crud(client, make_user):
    s, _ = await make_stylist(client, make_user)
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buf, "PNG")
    r = await client.post("/stylists/me/portfolio", headers=s.headers,
                          files={"image": ("look.png", buf.getvalue(), "image/png")},
                          data={"title": "Sangeet look", "description": "Pastel lehenga"})
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["image_url"].endswith(".png")
    r = await client.post("/stylists/me/portfolio", headers=s.headers,
                          files={"image": ("x.png", b"not an image", "image/png")}, data={"title": "Bad"})
    assert r.status_code == 400
    r = await client.patch(f"/stylists/me/portfolio/{item['id']}", headers=s.headers, json={"position": 3})
    assert r.status_code == 200 and r.json()["position"] == 3
    assert len((await client.get(f"/stylists/{s.id}")).json()["portfolio"]) == 1
    other, _ = await make_stylist(client, make_user)
    assert (await client.delete(f"/stylists/me/portfolio/{item['id']}", headers=other.headers)).status_code == 404
    assert (await client.delete(f"/stylists/me/portfolio/{item['id']}", headers=s.headers)).status_code == 204


async def test_blocked_viewer_cannot_see_stylist(client, make_user, db):
    from app.db.models.identity import BlockedUser

    s, _ = await make_stylist(client, make_user)
    viewer = await make_user()
    db.add(BlockedUser(blocker_id=s.id, blocked_id=viewer.id))
    await db.commit()
    assert (await client.get(f"/stylists/{s.id}", headers=viewer.headers)).status_code == 404
    assert (await client.get("/stylists", headers=viewer.headers)).json()["total"] == 0
