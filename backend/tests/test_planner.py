from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.core.config import settings
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.notifications import Notification
from app.db.session import SessionLocal
from app.integrations import weather
from app.services.planner import pack_targets, season_for, send_due_reminders
from tests.test_wardrobe import add_item, wardrobe_user


async def _outfit(client, u, title, item_ids):
    r = await client.post("/outfits", headers=u.headers,
                          json={"title": title, "items": [{"wardrobe_item_id": i} for i in item_ids]})
    assert r.status_code == 201, r.text
    return r.json()


async def test_entries_crud_range_and_ownership(client, make_user):
    u = await wardrobe_user(make_user, "pl_owner")
    other = await wardrobe_user(make_user, "pl_other")
    shirt = await add_item(client, u, name="Shirt", category="shirts")
    o = await _outfit(client, u, "Look", [shirt["id"]])
    foreign_outfit = await _outfit(client, other, "Theirs", [])

    d = date(2026, 3, 10)
    r = await client.post("/planner/entries", headers=u.headers,
                          json={"date": d.isoformat(), "outfit_id": o["id"], "occasion": "Work",
                                "event_name": "Pitch meeting"})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["outfit"]["title"] == "Look" and e["occasion"] == "work" and e["warnings"] == []
    r = await client.post("/planner/entries", headers=u.headers,
                          json={"date": d.isoformat(), "outfit_id": foreign_outfit["id"]})
    assert r.status_code == 404
    r = await client.post("/planner/entries", headers=u.headers,
                          json={"date": d.isoformat(), "reminder_at": "2026-03-10T08:00:00"})
    assert r.status_code == 422  # naive datetime

    assert (await client.get(f"/planner/entries/{e['id']}", headers=other.headers)).status_code == 404
    assert (await client.patch(f"/planner/entries/{e['id']}", headers=other.headers,
                               json={"notes": "x"})).status_code == 404

    await client.post("/planner/entries", headers=u.headers, json={"date": "2026-04-30", "event_name": "Later"})
    rng = (await client.get("/planner", headers=u.headers, params={"start": "2026-03-01", "end": "2026-03-31"})).json()
    assert [x["id"] for x in rng] == [e["id"]]
    r = await client.get("/planner", headers=u.headers, params={"start": "2026-03-01", "end": "2026-05-15"})
    assert r.status_code == 400
    r = await client.get("/planner", headers=u.headers, params={"start": "2026-03-10", "end": "2026-03-01"})
    assert r.status_code == 400
    assert (await client.get("/planner", headers=other.headers,
                             params={"start": "2026-03-01", "end": "2026-03-31"})).json() == []

    r = await client.patch(f"/planner/entries/{e['id']}", headers=u.headers, json={"status": "skipped", "notes": "ill"})
    assert r.json()["status"] == "skipped" and r.json()["notes"] == "ill"
    assert (await client.delete(f"/planner/entries/{e['id']}", headers=u.headers)).status_code == 204
    assert (await client.get(f"/planner/entries/{e['id']}", headers=u.headers)).status_code == 404


async def test_availability_and_adjacent_day_warnings(client, make_user):
    u = await wardrobe_user(make_user, "pl_warn")
    shirt = await add_item(client, u, name="Blue shirt", category="shirts")
    jeans = await add_item(client, u, name="Jeans", category="jeans")
    o1 = await _outfit(client, u, "Mon", [shirt["id"], jeans["id"]])
    o2 = await _outfit(client, u, "Tue", [shirt["id"]])

    await client.post("/planner/entries", headers=u.headers, json={"date": "2026-05-04", "outfit_id": o1["id"]})
    r = await client.post("/planner/entries", headers=u.headers, json={"date": "2026-05-05", "outfit_id": o2["id"]})
    assert r.status_code == 201  # warnings never block
    warnings = r.json()["warnings"]
    assert [(w["code"], w["item_id"], w["other_date"]) for w in warnings] == [
        ("repeat_adjacent_day", shirt["id"], "2026-05-04")]

    await client.post(f"/wardrobe/items/{jeans['id']}/availability", headers=u.headers,
                      json={"is_available": False, "reason": "repair"})
    r = await client.post("/planner/entries", headers=u.headers, json={"date": "2026-05-20", "outfit_id": o1["id"]})
    codes = {(w["code"], w["item_id"]) for w in r.json()["warnings"]}
    assert codes == {("item_unavailable", jeans["id"])}
    assert "repair" in r.json()["warnings"][0]["message"]


async def test_mark_worn_logs_each_item(client, make_user):
    u = await wardrobe_user(make_user, "pl_worn")
    shirt = await add_item(client, u, name="Shirt", category="shirts")
    shoes = await add_item(client, u, name="Shoes", category="shoes")
    o = await _outfit(client, u, "Today", [shirt["id"], shoes["id"]])
    today = utcnow().date()
    e = (await client.post("/planner/entries", headers=u.headers,
                           json={"date": today.isoformat(), "outfit_id": o["id"]})).json()
    r = await client.post(f"/planner/entries/{e['id']}/worn", headers=u.headers)
    assert r.status_code == 200
    assert r.json()["entry"]["status"] == "worn" and sorted(r.json()["logged_item_ids"]) == sorted([shirt["id"],
                                                                                                     shoes["id"]])
    item = (await client.get(f"/wardrobe/items/{shirt['id']}", headers=u.headers)).json()
    assert item["wear_count"] == 1 and item["last_worn_at"]
    # Idempotent per day.
    r = await client.post(f"/planner/entries/{e['id']}/worn", headers=u.headers)
    assert r.json()["logged_item_ids"] == []
    future = (await client.post("/planner/entries", headers=u.headers,
                                json={"date": (today + timedelta(days=3)).isoformat(), "outfit_id": o["id"]})).json()
    assert (await client.post(f"/planner/entries/{future['id']}/worn", headers=u.headers)).status_code == 400


async def test_due_reminders_sent_once(client, make_user):
    u = await wardrobe_user(make_user, "pl_remind")
    o = await _outfit(client, u, "Date night", [])
    now = utcnow()
    due = (await client.post("/planner/entries", headers=u.headers, json={
        "date": now.date().isoformat(), "outfit_id": o["id"], "event_name": "Dinner",
        "reminder_at": (now - timedelta(minutes=5)).isoformat()})).json()
    await client.post("/planner/entries", headers=u.headers, json={
        "date": now.date().isoformat(), "reminder_at": (now + timedelta(hours=5)).isoformat()})
    async with SessionLocal() as s:
        assert await send_due_reminders(s, now) == 1
        await s.commit()
    async with SessionLocal() as s:
        assert await send_due_reminders(s, now) == 0
        notes = (await s.execute(select(Notification).where(Notification.user_id == u.id))).scalars().all()
        assert len(notes) == 1 and notes[0].type == "planner" and "Date night" in notes[0].title
        assert notes[0].data["entry_id"] == due["id"]
    # Changing the reminder time re-arms it.
    r = await client.patch(f"/planner/entries/{due['id']}", headers=u.headers,
                           json={"reminder_at": (now - timedelta(minutes=1)).isoformat()})
    assert r.json()["reminded_at"] is None
    async with SessionLocal() as s:
        assert await send_due_reminders(s, now) == 1
        await s.commit()


async def test_trips_packing_and_suggestions(client, make_user):
    u = await wardrobe_user(make_user, "pl_trip")
    other = await wardrobe_user(make_user, "pl_trip2")
    tees = [await add_item(client, u, name=f"Tee {i}", category="t_shirts", occasions=["beach"] if i < 2 else [])
            for i in range(4)]
    shorts = await add_item(client, u, name="Shorts", category="trousers", occasions=["beach"])
    sandals = await add_item(client, u, name="Sandals", category="shoes")
    dirty = await add_item(client, u, name="Dirty tee", category="t_shirts")
    await client.post(f"/wardrobe/items/{dirty['id']}/availability", headers=u.headers,
                      json={"is_available": False, "reason": "laundry"})
    foreign = await add_item(client, other, name="X", category="shirts")

    r = await client.post("/planner/trips", headers=u.headers, json={
        "name": "Goa", "destination": "Goa", "start_date": "2026-12-20", "end_date": "2026-12-24",
        "trip_type": "vacation"})
    assert r.status_code == 201
    trip = r.json()
    assert trip["days"] == 5
    assert (await client.post("/planner/trips", headers=u.headers, json={
        "name": "Bad", "start_date": "2026-12-20", "end_date": "2026-12-19"})).status_code == 422
    assert (await client.get(f"/planner/trips/{trip['id']}", headers=other.headers)).status_code == 404

    r = await client.post(f"/planner/trips/{trip['id']}/items", headers=u.headers,
                          json={"wardrobe_item_ids": [sandals["id"]]})
    assert r.json()["items_count"] == 1
    assert (await client.post(f"/planner/trips/{trip['id']}/items", headers=u.headers,
                              json={"wardrobe_item_ids": [foreign["id"]]})).status_code == 404
    r = await client.patch(f"/planner/trips/{trip['id']}/items/{sandals['id']}", headers=u.headers,
                           json={"packed": True})
    assert r.json()["packed_count"] == 1

    s = (await client.get(f"/planner/trips/{trip['id']}/suggestions", headers=u.headers)).json()
    assert s["days"] == 5 and s["targets"]["top"] == 5 and s["targets"]["bottom"] == 3
    ids = [x["item"]["id"] for x in s["items"]]
    assert dirty["id"] not in ids and sandals["id"] not in ids  # unavailable / already packed
    tops = [x for x in s["items"] if x["slot"] == "top"]
    assert {t["item"]["id"] for t in tops[:2]} == {tees[0]["id"], tees[1]["id"]}  # beach-tagged first
    assert "beach" in tops[0]["reason"]
    assert s["shortfall"]["top"] == 1 and s["shortfall"]["bottom"] == 2 and shorts["id"] in ids

    lst = (await client.get("/planner/trips", headers=u.headers)).json()
    assert len(lst) == 1
    r = await client.patch(f"/planner/trips/{trip['id']}", headers=u.headers, json={"trip_type": "business"})
    assert r.json()["trip_type"] == "business"
    assert (await client.delete(f"/planner/trips/{trip['id']}/items/{sandals['id']}",
                                headers=u.headers)).status_code == 204
    assert (await client.delete(f"/planner/trips/{trip['id']}", headers=u.headers)).status_code == 204


def test_pack_targets_and_seasons():
    assert pack_targets("wedding", 3)["one_piece"] == 3
    assert pack_targets("business", 10)["top"] == 7
    assert "one_piece" not in pack_targets("business", 4)
    assert season_for(date(2026, 7, 1)) == "monsoon" and season_for(date(2026, 1, 5)) == "winter"


def test_weather_summarise_forecast_payload():
    day = date(2026, 12, 20)
    base = int(datetime(2026, 12, 20, 0, 0, tzinfo=UTC).timestamp())
    payload = {"city": {"name": "Delhi", "timezone": 0}, "list": [
        {"dt": base + 3 * 3600, "main": {"temp_min": 8.2, "temp_max": 12.0}, "weather": [{"main": "Clouds"}],
         "pop": 0.1},
        {"dt": base + 12 * 3600, "main": {"temp_min": 11.0, "temp_max": 19.5}, "weather": [{"main": "Rain"}],
         "pop": 0.7, "rain": {"3h": 2.5}},
        {"dt": base + 30 * 3600, "main": {"temp_min": 30, "temp_max": 40}, "weather": [{"main": "Clear"}], "pop": 0},
    ]}
    s = weather.summarise(payload, day)
    assert s["temp_min_c"] == 8.2 and s["temp_max_c"] == 19.5 and s["is_cold"] and s["is_rainy"]
    assert s["rain_mm"] == 2.5 and s["city"] == "Delhi" and not s["is_hot"]
    assert weather.summarise(payload, date(2026, 12, 25)) is None


async def test_get_forecast_without_key_returns_none():
    original = settings.OPENWEATHER_API_KEY
    settings.OPENWEATHER_API_KEY = ""
    try:
        assert await weather.get_forecast("Delhi", date(2026, 12, 20)) is None
    finally:
        settings.OPENWEATHER_API_KEY = original


async def test_weather_suggestion_cold_rain_rules(client, make_user):
    u = await wardrobe_user(make_user, "pl_weather")
    await add_item(client, u, name="Grey sweater", category="shirts", colors=["grey"])
    await add_item(client, u, name="Black jeans", category="jeans", colors=["black"])
    suede = await add_item(client, u, name="Suede boots", category="shoes", colors=["tan"], material="Suede")
    sneakers = await add_item(client, u, name="White sneakers", category="shoes", colors=["white"],
                              material="canvas")
    coat = await add_item(client, u, name="Camel coat", category="coats", colors=["camel"])

    day = date(2026, 12, 20)
    # No key configured: season fallback (December → winter → outerwear required).
    r = await client.get("/planner/weather-suggestion", headers=u.headers, params={"city": "Delhi", "date": "2026-12-20"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["forecast"] is None and body["season"] == "winter"
    assert body["suggestions"] and all(coat["id"] in {i["id"] for i in s["items"]} for s in body["suggestions"])

    # A cached provider forecast (as get_forecast stores it) drives the rules.
    forecast = {"city": "Delhi", "date": day.isoformat(), "temp_min_c": 6.0, "temp_max_c": 14.0,
                "condition": "Rain", "precipitation_probability": 0.8, "rain_mm": 4.0, "is_rainy": True,
                "is_snowy": False, "is_cold": True, "is_hot": False, "source": "openweather"}
    await get_redis().set("weather:delhi:2026-12-20", json.dumps(forecast))
    original = settings.OPENWEATHER_API_KEY
    settings.OPENWEATHER_API_KEY = "configured-for-test"
    try:
        body = (await client.get("/planner/weather-suggestion", headers=u.headers,
                                 params={"city": "Delhi", "date": "2026-12-20"})).json()
    finally:
        settings.OPENWEATHER_API_KEY = original
    assert body["forecast"]["is_rainy"] is True and len(body["rules"]) == 2
    for s in body["suggestions"]:
        ids = {i["id"] for i in s["items"]}
        assert coat["id"] in ids and suede["id"] not in ids
    assert sneakers["id"] in {i["id"] for i in body["suggestions"][0]["items"]}
