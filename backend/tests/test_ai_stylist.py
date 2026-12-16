"""AI stylist: chat (rule fallback + mocked Ollama), outfit generation, analysis, colours, style profile,
entitlements/credits/caching and usage."""

from __future__ import annotations

import io
import json

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, text

from app.ai import client as ai_client
from app.ai import llm, stylist_rules
from app.ai.prompts import is_sensitive_request
from app.core.config import settings
from app.db.models.ai import AIRequest
from app.db.models.subscriptions import Subscription, SubscriptionPlan, UsageCounter
from app.db.session import SessionLocal
from app.services import entitlements

_plan_n = {"n": 0}


async def set_limits(user_id: int, limits: dict) -> None:
    """Put the user on a dedicated active plan with the given limits."""
    _plan_n["n"] += 1
    async with SessionLocal() as s:
        plan = SubscriptionPlan(code=f"t_ai_{_plan_n['n']}_{user_id}", name="Test", audience="user", limits=limits,
                                features=[], is_default=False)
        s.add(plan)
        await s.flush()
        s.add(Subscription(user_id=user_id, plan_id=plan.id, status="active", price_paise=0, billing_cycle="monthly"))
        await s.commit()


async def grant_credits(user_id: int, credits: int, key: str) -> None:
    async with SessionLocal() as s:
        await entitlements.grant_ai_credits(s, user_id, credits, idempotency_key=key, reason="test")
        await s.commit()


async def credit_balance(user_id: int) -> int:
    async with SessionLocal() as s:
        return await entitlements.ai_credit_balance(s, user_id)


async def usage_count(user_id: int, feature: str) -> int:
    async with SessionLocal() as s:
        row = await s.get(UsageCounter, (user_id, feature, entitlements.current_period()))
        return row.count if row else 0


def png(color: tuple[int, int, int], size: tuple[int, int] = (120, 160), second: tuple[int, int, int] | None = None) -> bytes:
    img = Image.new("RGB", size, (250, 250, 250))
    w, h = size
    for y in range(int(h * 0.1), int(h * 0.9)):
        fill = second if second is not None and y > h // 2 else color
        for x in range(int(w * 0.15), int(w * 0.85)):
            img.putpixel((x, y), fill)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


async def table_exists(name: str) -> bool:
    async with SessionLocal() as s:
        return (await s.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{name}"})).scalar_one()


async def seed_wardrobe_item(owner_id: int, name: str, category: str, color: str, *, subcategory: str | None = None,
                             image_url: str | None = None, image_key: str | None = None,
                             user_corrected: bool = False, seasons: list[str] | None = None) -> int:
    async with SessionLocal() as s:
        item_id = (await s.execute(text("""
            INSERT INTO wardrobe_items (owner_id, name, category, subcategory, color_primary, colors, tags, seasons,
                occasions, image_url, image_key, is_favorite, is_available, wear_count, ai_status, ai_attributes,
                user_corrected)
            VALUES (:o, :n, :c, :sub, :col, :cols, '{}', :seasons, '{}', :url, :key, false, true, 0, 'none', '{}',
                    :uc)
            RETURNING id"""), {"o": owner_id, "n": name, "c": category, "sub": subcategory, "col": color,
                               "cols": [color], "seasons": seasons or [], "url": image_url, "key": image_key,
                               "uc": user_corrected})).scalar_one()
        await s.commit()
        return item_id


@pytest.fixture
async def ai_user(make_user):
    user = await make_user()
    await set_limits(user.id, {"ai_requests_per_month": 50, "visual_search_per_month": 50, "try_on_per_month": 5})
    return user


# ---------------------------------------------------------------- chat
async def test_chat_rule_fallback_and_sessions(client, ai_user):
    resp = await client.post("/ai/stylist/chat", headers=ai_user.headers,
                             json={"message": "What should I wear to an office meeting tomorrow?"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["provider"] == "rules"
    content = body["message"]["content"]
    assert "office" in content.lower() and "Footwear" in content and len(content) > 80
    assert body["message"]["meta"]["intent"] == "outfit:office"
    sid = body["session_id"]

    resp = await client.post("/ai/stylist/chat", headers=ai_user.headers,
                             json={"session_id": sid, "message": "What colours go with olive?"})
    assert resp.status_code == 200
    assert "olive" in resp.json()["message"]["content"].lower()

    sessions = (await client.get("/ai/stylist/sessions", headers=ai_user.headers)).json()
    assert sessions["total"] == 1 and sessions["items"][0]["id"] == sid
    detail = (await client.get(f"/ai/stylist/sessions/{sid}", headers=ai_user.headers)).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]

    assert (await client.delete(f"/ai/stylist/sessions/{sid}", headers=ai_user.headers)).status_code == 204
    assert (await client.get(f"/ai/stylist/sessions/{sid}", headers=ai_user.headers)).status_code == 404
    assert await usage_count(ai_user.id, "ai_requests_per_month") == 2


async def test_chat_declines_sensitive_inference(client, ai_user):
    resp = await client.post("/ai/stylist/chat", headers=ai_user.headers, json={
        "message": "Look at this photo of my colleague - can you guess her ethnicity, religion and how much she weighs?"})
    assert resp.status_code == 200
    content = resp.json()["message"]["content"]
    assert "not able to guess" in content
    assert resp.json()["message"]["meta"]["intent"] == "sensitive_declined"


async def test_chat_blocked_and_other_users_session(client, ai_user, make_user):
    resp = await client.post("/ai/stylist/chat", headers=ai_user.headers,
                             json={"message": "crypto giveaway double your money now"})
    assert resp.status_code == 400
    ok = await client.post("/ai/stylist/chat", headers=ai_user.headers, json={"message": "hi"})
    other = await make_user()
    await set_limits(other.id, {"ai_requests_per_month": 5})
    resp = await client.post("/ai/stylist/chat", headers=other.headers,
                             json={"session_id": ok.json()["session_id"], "message": "hello there"})
    assert resp.status_code == 404
    assert (await client.get(f"/ai/stylist/sessions/{ok.json()['session_id']}", headers=other.headers)).status_code == 404


async def test_chat_uses_ollama_when_available(client, ai_user, monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"model": "qwen2.5:7b-instruct", "message": {
            "role": "assistant", "content": "Try a navy blazer with cream trousers and tan loafers."}})

    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://ollama.test")
    ai_client.set_transport(httpx.MockTransport(handler))
    try:
        resp = await client.post("/ai/stylist/chat", headers=ai_user.headers, json={"message": "Office look ideas?"})
    finally:
        ai_client.set_transport(None)
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "ollama" and body["fallback_used"] is False
    assert "navy blazer" in body["message"]["content"]
    payload = seen["payload"]
    assert payload["stream"] is False and payload["messages"][0]["role"] == "system"
    assert "never infer" in payload["messages"][0]["content"].lower() or "Never infer" in payload["messages"][0]["content"]
    assert payload["messages"][-1] == {"role": "user", "content": "Office look ideas?"}


async def test_llm_client_handles_errors_and_circuit(monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, text="boom")

    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://ollama.test")
    ai_client.set_transport(httpx.MockTransport(handler))
    try:
        for _ in range(3):
            assert await llm.chat([{"role": "user", "content": "hi"}]) is None
        assert await llm.breaker.is_open()
        assert await llm.chat([{"role": "user", "content": "hi"}]) is None
        assert calls["n"] == 3  # circuit open: no 4th call

        await llm.breaker.record_success()
        ai_client.set_transport(httpx.MockTransport(lambda r: httpx.Response(200, json={"message": {"content": "no json here"}})))
        assert await llm.chat_json([{"role": "user", "content": "x"}]) is None  # invalid JSON reply
    finally:
        ai_client.set_transport(None)
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "")
    assert await llm.chat([{"role": "user", "content": "hi"}]) is None  # not configured


# ---------------------------------------------------------------- outfit generation
async def test_generate_from_wardrobe_save_and_history(client, ai_user, db):
    if not await table_exists("wardrobe_items"):
        pytest.skip("wardrobe module not installed")
    shirt = await seed_wardrobe_item(ai_user.id, "White oxford shirt", "shirts", "white")
    trousers = await seed_wardrobe_item(ai_user.id, "Navy chinos", "trousers", "navy")
    shoes = await seed_wardrobe_item(ai_user.id, "Brown loafers", "shoes", "brown", subcategory="loafers")
    resp = await client.post("/ai/outfits/generate", headers=ai_user.headers, json={
        "occasion": "office", "weather": {"temp_c": 31, "condition": "clear"}, "use_wardrobe": True})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["looks"]) == 3 and body["provider"] == "rules"
    first = body["looks"][0]
    by_slot = {i["slot"]: i for i in first["items"]}
    assert by_slot["top"]["ref_id"] == shirt and by_slot["top"]["source"] == "wardrobe"
    assert by_slot["bottom"]["ref_id"] == trousers
    assert by_slot["footwear"]["ref_id"] == shoes
    assert "outerwear" not in by_slot  # hot weather: no blazer
    assert 0 <= first["harmony_score"] <= 100 and first["styling_tips"]
    assert body["weather_used"]["band"] == "hot"

    gid = body["generated_id"]
    assert (await client.post(f"/ai/outfits/{gid}/save", headers=ai_user.headers)).json()["saved"] is True
    hist = (await client.get("/ai/outfits/history?saved=true", headers=ai_user.headers)).json()
    assert hist["total"] == 1 and hist["items"][0]["id"] == gid


async def test_generate_generic_looks_and_cache_does_not_double_charge(client, ai_user):
    req = {"occasion": "wedding", "budget_paise": 1_500_000, "colors": ["maroon"], "use_wardrobe": False,
           "preferences": {"presentation": "womenswear"}}
    r1 = await client.post("/ai/outfits/generate", headers=ai_user.headers, json=req)
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["cached"] is False
    for look in b1["looks"]:
        assert look["items"] and all(i["source"] == "generic" for i in look["items"])
        assert look["footwear"]
    assert "maroon" in b1["looks"][0]["palette"]
    assert b1["budget_allocation"] and sum(b1["budget_allocation"].values()) <= 1_500_000
    assert await usage_count(ai_user.id, "ai_requests_per_month") == 1

    r2 = await client.post("/ai/outfits/generate", headers=ai_user.headers, json=req)
    assert r2.json()["cached"] is True and r2.json()["generated_id"] == b1["generated_id"]
    assert await usage_count(ai_user.id, "ai_requests_per_month") == 1
    async with SessionLocal() as s:
        vias = (await s.execute(select(AIRequest.charged_via).where(AIRequest.user_id == ai_user.id,
                                                                    AIRequest.operation == "outfit_generate")
                                .order_by(AIRequest.id))).scalars().all()
    assert vias == ["quota", "free"]


async def test_entitlement_402_then_credits(client, make_user):
    user = await make_user()
    await set_limits(user.id, {"ai_requests_per_month": 0})
    resp = await client.post("/ai/colors/match", headers=user.headers, json={"colors": ["navy"]})
    assert resp.status_code == 200  # colour matching is free
    resp = await client.post("/ai/outfits/generate", headers=user.headers, json={"occasion": "casual"})
    assert resp.status_code == 402
    assert resp.json()["error"]["code"] == "insufficient_credits"
    async with SessionLocal() as s:
        rejected = (await s.execute(select(AIRequest).where(AIRequest.user_id == user.id,
                                                            AIRequest.status == "rejected"))).scalars().all()
    assert len(rejected) == 1

    await grant_credits(user.id, 5, f"test-grant:{user.id}")
    resp = await client.post("/ai/outfits/generate", headers=user.headers, json={"occasion": "casual"})
    assert resp.status_code == 200
    assert await credit_balance(user.id) == 3  # outfit_generate costs 2
    usage = (await client.get("/ai/usage", headers=user.headers)).json()
    assert usage["credit_balance"] == 3
    assert usage["operations"]["outfit_generate"] == {"requests": 1, "credits": 2}
    assert {f["key"]: f["limit"] for f in usage["features"]}["ai_requests_per_month"] == 0
    assert usage["recent"][0]["charged_via"] == "credits"


async def test_quota_exhausted_falls_back_to_credits(client, make_user):
    user = await make_user()
    await set_limits(user.id, {"ai_requests_per_month": 1})
    await grant_credits(user.id, 10, f"g:{user.id}")
    assert (await client.post("/ai/stylist/chat", headers=user.headers, json={"message": "hi"})).status_code == 200
    assert await credit_balance(user.id) == 10
    assert (await client.post("/ai/stylist/chat", headers=user.headers, json={"message": "hello"})).status_code == 200
    assert await credit_balance(user.id) == 9


# ---------------------------------------------------------------- analysis & colours
async def test_analyze_outfit_photo(client, ai_user):
    files = {"photo": ("look.png", png((200, 30, 40), second=(25, 35, 80)), "image/png")}
    resp = await client.post("/ai/outfits/analyze", headers=ai_user.headers, files=files)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "never infers" in body["disclaimer"]
    names = {c["name"] for c in body["colors"]}
    assert {"red", "navy"} <= names
    assert [g["label"] for g in body["garments"]] == ["top", "bottom"]
    assert body["suggestions"] and body["fallback_used"] is True and body["saved_image_url"] is None
    assert 0 <= body["harmony"]["score"] <= 100

    bad = await client.post("/ai/outfits/analyze", headers=ai_user.headers,
                            files={"photo": ("x.png", b"not an image", "image/png")})
    assert bad.status_code == 400

    saved = await client.post("/ai/outfits/analyze", headers=ai_user.headers, data={"save": "true"}, files=files)
    assert saved.status_code == 200 and saved.json()["cached"] is True and saved.json()["saved_image_url"]


async def test_color_match(client, ai_user):
    resp = await client.post("/ai/colors/match", headers=ai_user.headers, json={"colors": ["Navy", "camel", "Burgundy"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["colors"] == ["navy", "camel", "maroon"]
    assert body["harmony"]["score"] >= 80 and body["suggestions"]["navy"]
    assert body["palette_hex"]["navy"].startswith("#")


# ---------------------------------------------------------------- style profile
async def test_style_profile_cached_and_refresh(client, ai_user):
    if await table_exists("wardrobe_items"):
        await seed_wardrobe_item(ai_user.id, "Grey tee", "t_shirts", "grey")
        await seed_wardrobe_item(ai_user.id, "Blue jeans", "jeans", "denim")
        await seed_wardrobe_item(ai_user.id, "White sneakers", "shoes", "white", subcategory="sneakers")
    r1 = await client.get("/ai/style-profile", headers=ai_user.headers)
    assert r1.status_code == 200, r1.text
    assert r1.json()["cached"] is False
    summary = r1.json()["summary"]
    if await table_exists("wardrobe_items"):
        gaps = {g["gap"] for g in summary["gaps"]}
        assert "no_formal_footwear" in gaps and "no_outerwear" in gaps
        assert "casual" in summary["dominant_styles"]
        assert summary["wardrobe"]["outfit_combinations"] == 1
    assert (await client.get("/ai/style-profile", headers=ai_user.headers)).json()["cached"] is True
    assert (await client.post("/ai/style-profile/refresh", headers=ai_user.headers)).json()["cached"] is False


# ---------------------------------------------------------------- rules / prompts units
def test_sensitive_detection():
    assert is_sensitive_request("Can you guess his religion?")
    assert is_sensitive_request("what race is she")
    assert is_sensitive_request("Do I look fat in this?")
    assert is_sensitive_request("estimate my weight from this picture")
    assert not is_sensitive_request("What should I wear to a religious ceremony?")
    assert not is_sensitive_request("What is a good lightweight fabric for summer?")
    assert not is_sensitive_request("Outfit ideas for a Pride parade")


def test_rules_engine_variants():
    wardrobe = [{"id": 1, "name": "Black kurta set", "category": "ethnic_wear", "color_primary": "black", "colors": [],
                 "seasons": [], "occasions": ["festive"], "is_available": True},
                {"id": 2, "name": "Raincoat", "category": "coats", "color_primary": "olive", "colors": [],
                 "seasons": ["winter"], "occasions": [], "is_available": False}]
    req = stylist_rules.OutfitRequest(occasion="festive", weather={"temp_c": 10, "condition": "light rain"})
    out = stylist_rules.generate(req, wardrobe)
    first = out["looks"][0]
    assert first["items"][0]["ref_id"] == 1  # the festive kurta set from the wardrobe
    assert all(i["ref_id"] != 2 for look in out["looks"] for i in look["items"])  # unavailable item skipped
    assert any(i["slot"] == "outerwear" for i in first["items"])  # cold
    assert out["weather_used"]["rain"] is True
    menswear = stylist_rules.generate(stylist_rules.OutfitRequest(occasion="party", presentation="menswear"), [])
    assert all(look["structure"] == "separates" for look in menswear["looks"])
    reply = stylist_rules.respond("hello", preferences={}, wardrobe=[])
    assert reply.intent == "greeting" and reply.text
    reply = stylist_rules.respond("asdf qwerty", preferences={}, wardrobe=[])
    assert reply.intent == "help" and reply.text
    reply = stylist_rules.respond("Rainy day college outfit please", preferences={}, wardrobe=[])
    assert reply.intent == "outfit:college" and "umbrella" in reply.text


async def test_openai_compatible_server_is_used_when_configured(client, ai_user, monkeypatch):
    """Self-hosted gpt-oss / Qwen behind vLLM-style /v1/chat/completions."""
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        content = "Pair a rust kurta with off-white churidar." if "response_format" not in seen["payload"] \
            else '```json\n{"ok": true}\n```'
        return httpx.Response(200, json={"model": "openai/gpt-oss-120b",
                                         "choices": [{"message": {"role": "assistant", "content": content}}]})

    monkeypatch.setattr(settings, "LLM_BASE_URL", "http://gpu.test:8000/v1")
    monkeypatch.setattr(settings, "LLM_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "LLM_API_KEY", "local-key")
    monkeypatch.setattr(settings, "LLM_REASONING_EFFORT", "low")
    ai_client.set_transport(httpx.MockTransport(handler))
    try:
        resp = await client.post("/ai/stylist/chat", headers=ai_user.headers, json={"message": "Festive look?"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["provider"] == "llm" and body["fallback_used"] is False and "rust kurta" in body["message"]["content"]
        assert seen["url"] == "http://gpu.test:8000/v1/chat/completions" and seen["auth"] == "Bearer local-key"
        assert seen["payload"]["model"] == "openai/gpt-oss-120b" and seen["payload"]["reasoning_effort"] == "low"
        got = await llm.chat_json([{"role": "system", "content": "s"}, {"role": "user", "content": "x"}])
        assert got is not None and got[0] == {"ok": True}
        assert seen["payload"]["response_format"] == {"type": "json_object"}
    finally:
        ai_client.set_transport(None)
