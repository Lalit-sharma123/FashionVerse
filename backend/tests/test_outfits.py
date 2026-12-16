from __future__ import annotations

import io
from datetime import timedelta

from PIL import Image
from sqlalchemy import text

from app.core.security import utcnow
from app.db.session import SessionLocal
from app.integrations import storage
from app.services.outfits import publish_due_outfits
from tests.conftest import make_product
from tests.test_wardrobe import add_item, make_image, wardrobe_user


async def _basic_wardrobe(client, u) -> dict[str, dict]:
    return {
        "shirt": await add_item(client, u, name="White shirt", category="shirts", colors=["white"],
                                occasions=["work"], seasons=["summer"]),
        "trousers": await add_item(client, u, name="Navy trousers", category="trousers", colors=["navy"],
                                   occasions=["work"], seasons=["all"]),
        "shoes": await add_item(client, u, name="Tan loafers", category="shoes", colors=["tan"], occasions=["work"]),
        "dress": await add_item(client, u, rgb=(240, 150, 180), name="Pink dress", category="dresses",
                                colors=["pink"], occasions=["party"], seasons=["summer"]),
        "jacket": await add_item(client, u, name="Black jacket", category="jackets", colors=["black"],
                                 material="leather", occasions=["party"]),
    }


async def test_outfit_crud_and_ownership(client, make_user):
    u = await wardrobe_user(make_user, "of_owner")
    other = await wardrobe_user(make_user, "of_other")
    w = await _basic_wardrobe(client, u)
    foreign = await add_item(client, other, name="Other's tee", category="t_shirts")

    body = {
        "title": "Office Monday", "occasion": "Work", "season": "summer", "style_tags": ["Smart", "smart"],
        "items": [{"wardrobe_item_id": w["shirt"]["id"]}, {"wardrobe_item_id": w["trousers"]["id"]},
                  {"product_id": await make_product()}, {"image_url": "https://cdn.example.com/belt.png", "slot": "accessory"}],
        "canvas": {"background": "#fafafa", "elements": [
            {"element_id": "e1", "kind": "wardrobe_item", "ref_id": w["shirt"]["id"], "x": 10, "y": 10, "w": 200,
             "h": 300, "z": 1},
            {"element_id": "t1", "kind": "text", "text": "Monday!", "x": 0, "y": 0, "w": 100, "h": 40,
             "color": "#000000"},
        ]},
    }
    r = await client.post("/outfits", headers=u.headers, json=body)
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["status"] == "draft" and o["visibility"] == "private" and o["occasion"] == "work"
    assert o["style_tags"] == ["smart"]
    slots = {i["slot"] for i in o["items"]}
    assert {"top", "bottom", "accessory"} <= slots
    assert o["items"][0]["wardrobe_item"]["id"] == w["shirt"]["id"]
    assert len(o["canvas"]["elements"]) == 2

    # Validation: foreign wardrobe item, duplicate element ids, bad source counts.
    bad = {"title": "x", "items": [{"wardrobe_item_id": foreign["id"]}]}
    assert (await client.post("/outfits", headers=u.headers, json=bad)).status_code == 404
    bad = {"title": "x", "canvas": {"elements": [
        {"element_id": "a", "kind": "text", "text": "a", "x": 0, "y": 0, "w": 1, "h": 1},
        {"element_id": "a", "kind": "text", "text": "b", "x": 0, "y": 0, "w": 1, "h": 1}]}}
    assert (await client.post("/outfits", headers=u.headers, json=bad)).status_code == 422
    bad = {"title": "x", "items": [{"wardrobe_item_id": w["shirt"]["id"], "product_id": 3}]}
    assert (await client.post("/outfits", headers=u.headers, json=bad)).status_code == 422
    bad = {"title": "x", "canvas": {"elements": [
        {"element_id": "a", "kind": "wardrobe_item", "ref_id": foreign["id"], "x": 0, "y": 0, "w": 1, "h": 1}]}}
    assert (await client.post("/outfits", headers=u.headers, json=bad)).status_code == 404
    bad = {"title": "x", "items": [{"image_url": "javascript:alert(1)"}]}
    assert (await client.post("/outfits", headers=u.headers, json=bad)).status_code == 400

    # Drafts are owner-only.
    assert (await client.get(f"/outfits/{o['id']}", headers=other.headers)).status_code == 404
    assert (await client.patch(f"/outfits/{o['id']}", headers=other.headers, json={"title": "x"})).status_code == 404
    assert (await client.delete(f"/outfits/{o['id']}", headers=other.headers)).status_code == 404

    r = await client.patch(f"/outfits/{o['id']}", headers=u.headers,
                           json={"title": "Office Tuesday", "items": [{"wardrobe_item_id": w["dress"]["id"]}]})
    assert r.status_code == 200 and r.json()["title"] == "Office Tuesday" and len(r.json()["items"]) == 1
    lst = (await client.get("/outfits", headers=u.headers, params={"status": "draft"})).json()
    assert lst["total"] == 1
    assert (await client.delete(f"/outfits/{o['id']}", headers=u.headers)).status_code == 204
    assert (await client.get(f"/outfits/{o['id']}", headers=u.headers)).status_code == 404


async def test_publish_schedule_visibility_and_ratings(client, make_user, db):
    u = await wardrobe_user(make_user, "of_pub")
    fan = await make_user("of_fan")
    stranger = await make_user("of_stranger")
    w = await _basic_wardrobe(client, u)
    o = (await client.post("/outfits", headers=u.headers, json={"title": "Party",
                                                                 "items": [{"wardrobe_item_id": w["dress"]["id"]}]})).json()
    empty = (await client.post("/outfits", headers=u.headers, json={"title": "Empty"})).json()
    r = await client.post(f"/outfits/{empty['id']}/publish", headers=u.headers, json={})
    assert r.status_code == 400 and r.json()["error"]["code"] == "outfit_empty"

    # Followers-only: stranger can't see, follower can.
    r = await client.post(f"/outfits/{o['id']}/publish", headers=u.headers, json={"visibility": "followers"})
    assert r.json()["status"] == "published" and r.json()["visibility"] == "followers"
    await db.execute(text("INSERT INTO follows (follower_id, followee_id, status) VALUES (:a, :b, 'accepted')"),
                     {"a": fan.id, "b": u.id})
    await db.commit()
    assert (await client.get(f"/outfits/{o['id']}", headers=stranger.headers)).status_code == 404
    seen = await client.get(f"/outfits/{o['id']}", headers=fan.headers)
    assert seen.status_code == 200
    assert seen.json()["items"][0]["wardrobe_item"] is None  # wardrobe details stay private
    assert seen.json()["items"][0]["preview_url"]
    # Ratings only on public outfits.
    r = await client.post(f"/outfits/{o['id']}/ratings", headers=fan.headers, json={"rating": 4})
    assert r.status_code == 403

    await client.post(f"/outfits/{o['id']}/publish", headers=u.headers, json={"visibility": "public"})
    assert (await client.get(f"/outfits/{o['id']}")).status_code == 200  # anonymous
    assert (await client.post(f"/outfits/{o['id']}/ratings", headers=u.headers,
                              json={"rating": 5})).status_code == 403  # own outfit
    r = await client.post(f"/outfits/{o['id']}/ratings", headers=fan.headers, json={"rating": 4, "feedback": "Nice"})
    assert r.status_code == 200 and r.json()["count"] == 1
    await client.post(f"/outfits/{o['id']}/ratings", headers=stranger.headers, json={"rating": 2})
    r = await client.post(f"/outfits/{o['id']}/ratings", headers=fan.headers, json={"rating": 5})  # update, no dup
    assert r.json()["count"] == 2 and r.json()["average"] == 3.5 and r.json()["my_rating"] == 5
    assert (await client.post(f"/outfits/{o['id']}/ratings", headers=fan.headers,
                              json={"rating": 6})).status_code == 422
    agg = (await client.get(f"/outfits/{o['id']}/ratings")).json()
    assert agg["distribution"]["5"] == 1 and agg["distribution"]["2"] == 1

    # Blocking hides the outfit.
    await db.execute(text("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)"),
                     {"a": u.id, "b": stranger.id})
    await db.commit()
    assert (await client.get(f"/outfits/{o['id']}", headers=stranger.headers)).status_code == 404

    # Scheduling.
    o2 = (await client.post("/outfits", headers=u.headers,
                            json={"title": "Later", "items": [{"wardrobe_item_id": w["shirt"]["id"]}]})).json()
    when = (utcnow() + timedelta(hours=2)).isoformat()
    r = await client.post(f"/outfits/{o2['id']}/publish", headers=u.headers, json={"scheduled_at": when})
    assert r.json()["status"] == "scheduled"
    assert (await client.get(f"/outfits/{o2['id']}", headers=fan.headers)).status_code == 404
    async with SessionLocal() as s:
        assert await publish_due_outfits(s, utcnow()) == 0
        assert await publish_due_outfits(s, utcnow() + timedelta(hours=3)) == 1
        await s.commit()
    assert (await client.get(f"/outfits/{o2['id']}", headers=fan.headers)).json()["status"] == "published"


async def test_auto_collage_generates_cover(client, make_user):
    u = await wardrobe_user(make_user, "of_collage")
    other = await wardrobe_user(make_user, "of_collage2")
    w = await _basic_wardrobe(client, u)
    ids = [w["shoes"]["id"], w["shirt"]["id"], w["trousers"]["id"], w["jacket"]["id"]]
    r = await client.post("/outfits/auto-collage", headers=u.headers, json={"item_ids": ids, "occasion": "Work"})
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["source"] == "auto_collage" and o["cover_url"] and o["title"] == "Work look"
    assert [i["slot"] for i in o["items"]] == ["outerwear", "top", "bottom", "footwear"]
    assert len(o["canvas"]["elements"]) == 4 and o["canvas"]["width"] == 800 and o["canvas"]["height"] == 800
    key = o["cover_url"].split("/media/", 1)[1]
    img = Image.open(io.BytesIO(await storage.read_bytes(key)))
    assert img.size == (800, 800)
    assert img.convert("RGB").getpixel((2, 2)) == (255, 255, 255) or sum(img.convert("RGB").getpixel((2, 2))) > 740
    # Item colours appear inside their cells.
    jacket_el = o["canvas"]["elements"][0]
    cx, cy = int(jacket_el["x"] + jacket_el["w"] / 2), int(jacket_el["y"] + jacket_el["h"] / 2)
    assert sum(img.convert("RGB").getpixel((cx, cy))) < 760

    foreign = await add_item(client, other, name="X", category="shirts")
    r = await client.post("/outfits/auto-collage", headers=u.headers, json={"item_ids": [foreign["id"]]})
    assert r.status_code == 404
    assert (await client.post("/outfits/auto-collage", headers=u.headers, json={"item_ids": []})).status_code == 422


async def test_cover_upload(client, make_user):
    u = await wardrobe_user(make_user, "of_cover")
    o = (await client.post("/outfits", headers=u.headers, json={"title": "Cover"})).json()
    r = await client.post(f"/outfits/{o['id']}/cover", headers=u.headers,
                          files={"image": ("c.png", make_image(fmt="PNG"), "image/png")})
    assert r.status_code == 200 and r.json()["cover_url"].endswith(".png")


async def test_colors_compare_describe(client, make_user):
    u = await wardrobe_user(make_user, "of_analyse")
    w = await _basic_wardrobe(client, u)
    work = (await client.post("/outfits", headers=u.headers, json={
        "title": "Work", "occasion": "work", "season": "summer",
        "items": [{"wardrobe_item_id": w[k]["id"]} for k in ("shirt", "trousers", "shoes")]})).json()
    half = (await client.post("/outfits", headers=u.headers, json={
        "title": "Half", "items": [{"wardrobe_item_id": w["dress"]["id"]}, {"wardrobe_item_id": w["shirt"]["id"]}]})).json()

    c = (await client.get(f"/outfits/{work['id']}/colors", headers=u.headers)).json()
    assert c["scheme"] == "neutral" and set(c["palette"]) == {"white", "navy", "tan"} and len(c["items"]) == 3

    r = await client.post("/outfits/compare", headers=u.headers,
                          json={"outfit_a": work["id"], "outfit_b": half["id"], "occasion": "work"})
    assert r.status_code == 200
    cmp = r.json()
    assert cmp["winner_outfit_id"] == work["id"] and cmp["shared_item_ids"] == [w["shirt"]["id"]]
    assert cmp["outfit_a"]["missing_slots"] == [] and "footwear" in cmp["outfit_b"]["missing_slots"]
    assert cmp["outfit_a"]["occasion_fit"] == 100 and "Work" in cmp["recommendation"]
    assert (await client.post("/outfits/compare", headers=u.headers,
                              json={"outfit_a": work["id"], "outfit_b": work["id"]})).status_code == 400

    d = (await client.post(f"/outfits/{work['id']}/describe", headers=u.headers)).json()
    assert "white shirts" in d["description"] and "summer work look" in d["description"] and d["saved"] is False
    d = (await client.post(f"/outfits/{work['id']}/describe", headers=u.headers, params={"save": True})).json()
    got = (await client.get(f"/outfits/{work['id']}", headers=u.headers)).json()
    assert got["description"] == d["description"]


async def test_rule_based_suggestions(client, make_user):
    u = await wardrobe_user(make_user, "of_suggest")
    w = await _basic_wardrobe(client, u)
    r = await client.get("/outfits/suggestions", headers=u.headers, params={"occasion": "work"})
    assert r.status_code == 200
    sugg = r.json()
    assert sugg, "expected at least one combination"
    first = sugg[0]
    ids = {i["id"] for i in first["items"]}
    assert {w["shirt"]["id"], w["trousers"]["id"], w["shoes"]["id"]} <= ids
    assert w["dress"]["id"] not in ids  # party-only piece excluded for work
    assert first["slots"]["top"] == w["shirt"]["id"] and first["score"] > 0

    # Unavailable items are never suggested.
    await client.post(f"/wardrobe/items/{w['trousers']['id']}/availability", headers=u.headers,
                      json={"is_available": False, "reason": "laundry"})
    sugg = (await client.get("/outfits/suggestions", headers=u.headers, params={"occasion": "work"})).json()
    assert all(w["trousers"]["id"] not in {i["id"] for i in s["items"]} for s in sugg)
    party = (await client.get("/outfits/suggestions", headers=u.headers, params={"occasion": "party"})).json()
    assert party[0]["slots"].get("one_piece") == w["dress"]["id"]


async def test_outfit_collections(client, make_user):
    u = await wardrobe_user(make_user, "of_coll")
    other = await wardrobe_user(make_user, "of_coll2")
    o1 = (await client.post("/outfits", headers=u.headers, json={"title": "One"})).json()
    o2 = (await client.post("/outfits", headers=u.headers, json={"title": "Two"})).json()
    foreign = (await client.post("/outfits", headers=other.headers, json={"title": "Theirs"})).json()
    c = (await client.post("/outfits/collections", headers=u.headers, json={"name": "Summer"})).json()
    r = await client.post(f"/outfits/collections/{c['id']}/outfits", headers=u.headers,
                          json={"outfit_ids": [o1["id"], o2["id"]]})
    assert r.status_code == 200 and r.json()["outfits_count"] == 2
    r = await client.post(f"/outfits/collections/{c['id']}/outfits", headers=u.headers,
                          json={"outfit_ids": [foreign["id"]]})
    assert r.status_code == 404
    assert (await client.get(f"/outfits/collections/{c['id']}", headers=other.headers)).status_code == 404
    assert (await client.delete(f"/outfits/collections/{c['id']}/outfits/{o1['id']}",
                                headers=u.headers)).status_code == 204
    assert (await client.patch(f"/outfits/collections/{c['id']}", headers=u.headers,
                               json={"name": "Hot days"})).json()["outfits_count"] == 1
    assert (await client.get("/outfits/collections", headers=u.headers)).json()[0]["name"] == "Hot days"
    assert (await client.delete(f"/outfits/collections/{c['id']}", headers=u.headers)).status_code == 204
