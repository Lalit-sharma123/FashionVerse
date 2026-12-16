from __future__ import annotations

import io
import json
from datetime import timedelta
from itertools import count

from PIL import Image, ImageDraw
from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.subscriptions import Subscription, SubscriptionPlan
from app.db.models.wardrobe import WardrobeItem
from app.db.session import SessionLocal
from app.tasks import queue

_plan_seq = count(1)


# ------------------------------------------------------------------ helpers (also used by other module tests)
def make_image(rgb: tuple[int, int, int] = (200, 30, 40), *, size: int = 64, fmt: str = "JPEG",
               background: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    """A garment-like test image: a solid colour block on a plain studio background."""
    img = Image.new("RGB", (size, size), background)
    ImageDraw.Draw(img).rectangle([size // 6, size // 6, size - size // 6, size - size // 6], fill=rgb)
    buf = io.BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


async def set_plan(user_id: int, limits: dict) -> None:
    """Give the user a live subscription to a plan with the given limits."""
    async with SessionLocal() as s:
        plan = SubscriptionPlan(code=f"test-plan-{user_id}-{next(_plan_seq)}", name="Test plan", audience="user",
                                limits=limits, features=[])
        s.add(plan)
        await s.flush()
        await s.execute(text("UPDATE subscriptions SET status = 'cancelled' WHERE user_id = :u "
                             "AND status IN ('trialing','active','past_due')"), {"u": user_id})
        s.add(Subscription(user_id=user_id, plan_id=plan.id, status="active", billing_cycle="monthly", price_paise=0,
                           current_period_start=utcnow(), current_period_end=utcnow() + timedelta(days=30)))
        await s.commit()


async def wardrobe_user(make_user, username: str | None = None, *, limit: int | None = None):
    user = await make_user(username)
    await set_plan(user.id, {"wardrobe_items": limit})
    return user


async def add_item(client, user, *, rgb=(200, 30, 40), fmt="JPEG", expect: int = 201, **fields) -> dict:
    files = {"image": (f"item.{fmt.lower()}", make_image(rgb, fmt=fmt), f"image/{fmt.lower()}")}
    r = await client.post("/wardrobe/items", headers=user.headers, files=files,
                          data={"data": json.dumps(fields, default=str)})
    assert r.status_code == expect, r.text
    return r.json()


# ------------------------------------------------------------------ tests
async def test_create_item_extracts_colours_and_enqueues_ai(client, make_user):
    u = await wardrobe_user(make_user, "wa_alice")
    item = await add_item(client, u, rgb=(200, 30, 40), fmt="PNG", name="Red tee", category="t_shirts",
                          tags=["Basics", "cotton"], seasons=["summer"], price_paise=99_900)
    assert item["color_primary"] == "red" and "red" in item["colors"]
    assert item["slot"] == "top" and item["ai_status"] == "pending" and item["user_corrected"] is False
    assert item["tags"] == ["basics", "cotton"]
    assert item["image_url"]
    assert ("ai.classify_wardrobe_item", (item["id"],), {}) in queue.SENT

    # Colours chosen by the user win over extraction.
    item2 = await add_item(client, u, rgb=(200, 30, 40), name="Navy jeans", category="jeans", colors=["navy"])
    assert item2["colors"] == ["navy"] and item2["color_primary"] == "navy"


async def test_create_item_requires_valid_image_and_fields(client, make_user):
    u = await wardrobe_user(make_user, "wa_val")
    r = await client.post("/wardrobe/items", headers=u.headers,
                          files={"image": ("x.jpg", b"not an image", "image/jpeg")}, data={"data": "{}"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_image"
    await add_item(client, u, category="hats", expect=422)
    await add_item(client, u, price_paise=-5, expect=422)
    r = await client.post("/wardrobe/items", headers=u.headers,
                          files={"image": ("x.jpg", make_image(), "image/jpeg")}, data={"data": "{bad json"})
    assert r.status_code == 422


async def test_plan_limit_returns_402(client, make_user):
    u = await wardrobe_user(make_user, "wa_limited", limit=2)
    await add_item(client, u, name="One")
    second = await add_item(client, u, name="Two")
    r = await client.post("/wardrobe/items", headers=u.headers,
                          files={"image": ("x.jpg", make_image(), "image/jpeg")}, data={"data": "{}"})
    assert r.status_code == 402 and r.json()["error"]["code"] == "plan_limit_reached"
    assert r.json()["error"]["details"]["limit"] == 2
    # Deleting frees a slot.
    assert (await client.delete(f"/wardrobe/items/{second['id']}", headers=u.headers)).status_code == 204
    await add_item(client, u, name="Three")

    # A plan without the wardrobe feature (missing key) allows nothing.
    v = await make_user("wa_noplan")
    await set_plan(v.id, {})
    r = await client.post("/wardrobe/items", headers=v.headers,
                          files={"image": ("x.jpg", make_image(), "image/jpeg")}, data={"data": "{}"})
    assert r.status_code == 402


async def test_items_are_private_to_owner(client, make_user):
    owner = await wardrobe_user(make_user, "wa_owner")
    other = await wardrobe_user(make_user, "wa_other")
    item = await add_item(client, owner, name="Secret jacket", category="jackets")
    for method, path in [("get", f"/wardrobe/items/{item['id']}"), ("delete", f"/wardrobe/items/{item['id']}"),
                         ("post", f"/wardrobe/items/{item['id']}/favorite"),
                         ("get", f"/wardrobe/items/{item['id']}/matches")]:
        r = await getattr(client, method)(path, headers=other.headers)
        assert r.status_code == 404, (method, path, r.text)
    r = await client.patch(f"/wardrobe/items/{item['id']}", headers=other.headers, json={"name": "Mine now"})
    assert r.status_code == 404
    listing = (await client.get("/wardrobe", headers=other.headers)).json()
    assert listing["total"] == 0
    assert (await client.get("/wardrobe")).status_code == 401


async def test_patch_marks_user_corrected_and_list_filters(client, make_user):
    u = await wardrobe_user(make_user, "wa_filters")
    tee = await add_item(client, u, name="White tee", category="t_shirts", colors=["white"], tags=["basic"],
                         brand_name="Uniqlo", occasions=["casual"], seasons=["summer"])
    jeans = await add_item(client, u, name="Blue jeans", category="jeans", colors=["denim"], brand_name="Levis",
                           occasions=["casual"], seasons=["all"])
    await add_item(client, u, name="Black boots", category="shoes", colors=["black"], occasions=["party"])

    r = await client.patch(f"/wardrobe/items/{tee['id']}", headers=u.headers, json={"notes": "soft"})
    assert r.json()["user_corrected"] is False
    r = await client.patch(f"/wardrobe/items/{tee['id']}", headers=u.headers,
                           json={"category": "shirts", "colors": ["cream", "white"]})
    body = r.json()
    assert body["user_corrected"] is True and body["category"] == "shirts" and body["color_primary"] == "cream"
    assert (await client.patch(f"/wardrobe/items/{tee['id']}", headers=u.headers,
                               json={"name": None})).status_code == 400

    async def ids(**params):
        r = await client.get("/wardrobe", headers=u.headers, params=params)
        assert r.status_code == 200, r.text
        return {i["id"] for i in r.json()["items"]}

    assert await ids(category="jeans") == {jeans["id"]}
    assert await ids(color="white") == {tee["id"]}
    assert await ids(brand="levi") == {jeans["id"]}
    assert await ids(season="summer") == {tee["id"], jeans["id"]}  # "all" matches any season
    assert await ids(occasion="party") == {i for i in await ids() if i not in (tee["id"], jeans["id"])}
    assert await ids(tag="basic") == {tee["id"]}
    assert await ids(q="boots") == await ids(occasion="party")
    assert await ids(q="uniq") == {tee["id"]}
    page = (await client.get("/wardrobe", headers=u.headers, params={"limit": 2, "sort": "name"})).json()
    assert page["total"] == 3 and len(page["items"]) == 2 and page["items"][0]["name"] == "Black boots"
    assert (await client.get("/wardrobe", headers=u.headers, params={"sort": "bogus"})).status_code == 400


async def test_favorite_availability_wear_and_stats(client, make_user):
    u = await wardrobe_user(make_user, "wa_stats")
    tee = await add_item(client, u, name="Tee", category="t_shirts", price_paise=100_000)
    jeans = await add_item(client, u, name="Jeans", category="jeans", price_paise=300_000)
    await add_item(client, u, name="Scarf", category="accessories")

    r = await client.post(f"/wardrobe/items/{tee['id']}/favorite", headers=u.headers)
    assert r.json()["is_favorite"] is True
    r = await client.post(f"/wardrobe/items/{jeans['id']}/availability", headers=u.headers,
                          json={"is_available": False, "reason": "laundry"})
    assert r.json()["is_available"] is False and r.json()["unavailable_reason"] == "laundry"
    assert (await client.get("/wardrobe", headers=u.headers, params={"available": False})).json()["total"] == 1

    today = utcnow().date()
    for d in (today, today - timedelta(days=1), today - timedelta(days=2)):
        r = await client.post(f"/wardrobe/items/{tee['id']}/worn", headers=u.headers,
                              json={"worn_on": d.isoformat()})
        assert r.status_code == 200
    # Same day twice counts once.
    r = await client.post(f"/wardrobe/items/{tee['id']}/worn", headers=u.headers, json={})
    assert r.json()["wear_count"] == 3 and r.json()["cost_per_wear_paise"] == 33_333
    r = await client.post(f"/wardrobe/items/{jeans['id']}/worn", headers=u.headers, json={})
    assert r.json()["wear_count"] == 1
    r = await client.post(f"/wardrobe/items/{jeans['id']}/worn", headers=u.headers,
                          json={"worn_on": (today + timedelta(days=1)).isoformat()})
    assert r.status_code == 400

    s = (await client.get("/wardrobe/stats", headers=u.headers)).json()
    assert s["total_items"] == 3 and s["favorites"] == 1 and s["unavailable_items"] == 1
    assert s["total_value_paise"] == 400_000 and s["total_wears"] == 4
    assert s["average_cost_per_wear_paise"] == 100_000  # 400000 / 4 wears
    assert s["most_worn"][0]["id"] == tee["id"] and s["least_worn"][0]["id"] == jeans["id"]
    assert s["never_worn_count"] == 1 and s["never_worn"][0]["name"] == "Scarf"
    assert {c["category"]: c["count"] for c in s["by_category"]} == {"t_shirts": 1, "jeans": 1, "accessories": 1}
    assert s["best_value"][0]["id"] == tee["id"]


async def test_categories_seeded(client, make_user):
    u = await make_user("wa_cats")
    cats = (await client.get("/wardrobe/categories", headers=u.headers)).json()
    by_code = {c["code"]: c for c in cats}
    assert len(cats) == 15 and by_code["dresses"]["slot"] == "one_piece" and by_code["shoes"]["slot"] == "footwear"


async def test_matches_by_slot_and_colour_harmony(client, make_user):
    u = await wardrobe_user(make_user, "wa_match")
    shirt = await add_item(client, u, name="White shirt", category="shirts", colors=["white"],
                           occasions=["work"], seasons=["summer"])
    navy = await add_item(client, u, name="Navy trousers", category="trousers", colors=["navy"],
                          occasions=["work"], seasons=["summer"])
    await add_item(client, u, name="Magenta skirt", category="skirts", colors=["magenta"], occasions=["party"],
                   seasons=["winter"])
    loafers = await add_item(client, u, name="Tan loafers", category="shoes", colors=["tan"], occasions=["work"])
    other_top = await add_item(client, u, name="Black tee", category="t_shirts", colors=["black"])
    lent = await add_item(client, u, name="Grey chinos", category="trousers", colors=["grey"])
    await client.post(f"/wardrobe/items/{lent['id']}/availability", headers=u.headers,
                      json={"is_available": False, "reason": "lent"})

    r = await client.get(f"/wardrobe/items/{shirt['id']}/matches", headers=u.headers)
    assert r.status_code == 200
    body = r.json()
    assert body["slot"] == "top" and body["suggested_colors"]
    ids = [m["item"]["id"] for m in body["matches"]]
    assert other_top["id"] not in ids  # same slot never suggested
    assert lent["id"] not in ids  # unavailable excluded by default
    assert ids[0] == navy["id"]  # neutral + shared occasion & season ranks first
    assert loafers["id"] in ids
    top = body["matches"][0]
    assert top["score"] > body["matches"][-1]["score"] and any("work" in r for r in top["reasons"])
    r = await client.get(f"/wardrobe/items/{shirt['id']}/matches", headers=u.headers,
                         params={"include_unavailable": True})
    assert lent["id"] in [m["item"]["id"] for m in r.json()["matches"]]


async def test_collections_crud(client, make_user):
    u = await wardrobe_user(make_user, "wa_coll")
    other = await wardrobe_user(make_user, "wa_coll2")
    a = await add_item(client, u, name="A", category="shirts")
    b = await add_item(client, u, name="B", category="jeans")
    foreign = await add_item(client, other, name="X", category="shirts")

    r = await client.post("/wardrobe/collections", headers=u.headers, json={"name": "Office", "description": "M-F"})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert (await client.post("/wardrobe/collections", headers=u.headers,
                              json={"name": "Office"})).status_code == 409
    r = await client.post(f"/wardrobe/collections/{cid}/items", headers=u.headers,
                          json={"item_ids": [a["id"], b["id"], a["id"]]})
    assert r.status_code == 200 and r.json()["items_count"] == 2
    r = await client.post(f"/wardrobe/collections/{cid}/items", headers=u.headers, json={"item_ids": [foreign["id"]]})
    assert r.status_code == 404
    assert (await client.get(f"/wardrobe/collections/{cid}", headers=other.headers)).status_code == 404
    r = await client.patch(f"/wardrobe/collections/{cid}", headers=u.headers, json={"name": "Workwear"})
    assert r.json()["name"] == "Workwear"
    assert (await client.delete(f"/wardrobe/collections/{cid}/items/{a['id']}",
                                headers=u.headers)).status_code == 204
    # Soft-deleting an item removes it from collections.
    await client.delete(f"/wardrobe/items/{b['id']}", headers=u.headers)
    lst = (await client.get("/wardrobe/collections", headers=u.headers)).json()
    assert lst[0]["items_count"] == 0
    assert (await client.delete(f"/wardrobe/collections/{cid}", headers=u.headers)).status_code == 204
    assert (await client.get("/wardrobe/collections", headers=u.headers)).json() == []


async def test_wardrobe_badge_awarded_at_10_items(client, make_user, db):
    u = await wardrobe_user(make_user, "wa_badge")
    for i in range(10):
        await add_item(client, u, name=f"Item {i}", category="shirts", colors=["white"])
    r = await client.get(f"/users/{u.id}/badges")
    assert r.status_code == 200
    assert "wardrobe_10" in [b["badge"]["code"] for b in r.json()]
    rows = (await db.execute(select(WardrobeItem).where(WardrobeItem.owner_id == u.id))).scalars().all()
    assert len(rows) == 10
