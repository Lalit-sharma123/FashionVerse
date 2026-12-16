"""Embeddings, vector search (Postgres fallback), visual search endpoint, similar items, wardrobe AI and the
AI-service HTTP client."""

from __future__ import annotations

import io
import json

import httpx
import pytest
from PIL import Image
from sqlalchemy import text

from app.ai import client as ai_client
from app.ai.embeddings import FALLBACK_DIMS, FALLBACK_MODEL, cosine, embed_image, fallback_vector
from app.ai.vector_store import SearchFilters, search, upsert
from app.core.config import settings
from app.db.session import SessionLocal
from app.integrations import storage
from app.tasks import ai_jobs
from tests.test_ai_stylist import png, seed_wardrobe_item, set_limits, table_exists


def striped(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (120, 160), c1)
    for y in range(160):
        if (y // 8) % 2:
            for x in range(120):
                img.putpixel((x, y), c2)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
async def ai_user(make_user):
    user = await make_user()
    await set_limits(user.id, {"ai_requests_per_month": 50, "visual_search_per_month": 50, "try_on_per_month": 5})
    return user


RED, RED2, BLUE, GREEN = (200, 30, 40), (180, 25, 35), (40, 90, 200), (40, 140, 60)


def test_fallback_embedding_properties():
    red = fallback_vector(png(RED))
    assert len(red) == FALLBACK_DIMS
    assert abs(sum(x * x for x in red) - 1) < 1e-6
    assert fallback_vector(png(RED)) == red  # deterministic
    red2 = fallback_vector(png(RED2, size=(100, 150)))
    blue = fallback_vector(png(BLUE))
    stripes = fallback_vector(striped(RED, (245, 245, 245)))
    assert cosine(red, red2) > 0.95
    assert cosine(red, red2) > cosine(red, blue) + 0.3
    assert cosine(red, stripes) < cosine(red, red2)


async def test_postgres_vector_search_ranks_by_similarity(db):
    for i, colour in enumerate((BLUE, RED2, GREEN), start=1):
        emb = await embed_image(png(colour))
        assert emb.model == FALLBACK_MODEL and emb.fallback_used
        await upsert(db, entity_type="product", entity_id=1000 + i, embedding=emb, image_url=None, category="shirts",
                     colors=["x"], price_paise=1000 * i, brand_id=7)
    await db.flush()
    query = await embed_image(png(RED))
    hits = await search(db, vector=query.vector, model=query.model, dims=query.dims,
                        filters=SearchFilters(entity_types=["product"]))
    assert [h.entity_id for h in hits][0] == 1002
    assert hits[0].score > hits[1].score
    # filters are applied in SQL
    hits = await search(db, vector=query.vector, model=query.model, dims=query.dims,
                        filters=SearchFilters(entity_types=["product"], max_price_paise=1500))
    assert [h.entity_id for h in hits] == [1001]
    # a vector from another model never matches
    assert await search(db, vector=query.vector[:32], model="other-model", dims=32, filters=SearchFilters()) == []


async def _post_with_image(author_id: int, image: bytes, *, visibility: str = "public") -> int:
    stored = await storage.save_bytes_image(image, folder="posts", owner_id=author_id)
    async with SessionLocal() as s:
        post_id = (await s.execute(text("""
            INSERT INTO posts (author_id, post_type, visibility, status, published_at, categories, colors,
                is_sponsored, like_count, comment_count, share_count, save_count, repost_count, view_count,
                quality_score)
            VALUES (:a, 'image', :v, 'published', now(), '{}', '{}', false, 0, 0, 0, 0, 0, 0, 0.5) RETURNING id"""),
            {"a": author_id, "v": visibility})).scalar_one()
        await s.execute(text("INSERT INTO post_media (post_id, url, media_type, position) VALUES (:p, :u, 'image', 0)"),
                        {"p": post_id, "u": stored.url})
        await s.commit()
    return post_id


async def _index(post_id: int) -> dict:
    async with SessionLocal() as s:
        res = await ai_jobs.index_post_media(s, post_id)
        await s.commit()
    return res


async def test_visual_search_and_similar_posts(client, ai_user, make_user):
    if not (await table_exists("posts") and await table_exists("post_media")):
        pytest.skip("posts module not installed")
    author = await make_user()
    red_post = await _post_with_image(author.id, png(RED2))
    blue_post = await _post_with_image(author.id, png(BLUE))
    green_post = await _post_with_image(author.id, png(GREEN))
    private_red = await _post_with_image(author.id, png(RED), visibility="followers")
    for pid in (red_post, blue_post, green_post, private_red):
        assert (await _index(pid))["indexed"] is True

    resp = await client.post("/ai/visual-search", headers=ai_user.headers, data={"entity_types": "posts"},
                             files={"image": ("q.png", png(RED), "image/png")})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    ids = [r["id"] for r in body["results"]]
    assert ids[0] == red_post
    assert private_red not in ids  # non-public posts are never returned
    assert body["results"][0]["author_username"] == author.username
    assert body["model"] == FALLBACK_MODEL and body["fallback_used"] is True

    similar = await client.get(f"/ai/similar/posts/{red_post}")
    assert similar.status_code == 200
    assert similar.json()[0]["id"] != red_post and len(similar.json()) == 2
    assert (await client.get("/ai/similar/posts/999999")).json() == []
    assert (await client.get("/ai/similar/products/999999")).json() == []

    # hidden posts disappear from results without re-indexing
    async with SessionLocal() as s:
        await s.execute(text("UPDATE posts SET hidden_reason = 'moderation' WHERE id = :id"), {"id": red_post})
        await s.commit()
    resp = await client.post("/ai/visual-search", headers=ai_user.headers, data={"entity_types": "posts", "limit": "5"},
                             files={"image": ("q.png", png(RED, size=(121, 160)), "image/png")})
    assert red_post not in [r["id"] for r in resp.json()["results"]]


async def test_visual_search_quota(client, make_user):
    user = await make_user()
    await set_limits(user.id, {"ai_requests_per_month": 10, "visual_search_per_month": 0})
    resp = await client.post("/ai/visual-search", headers=user.headers, files={"image": ("q.png", png(RED), "image/png")})
    assert resp.status_code == 402


async def test_wardrobe_classify_duplicates_and_correction(client, ai_user, make_user):
    if not await table_exists("wardrobe_items"):
        pytest.skip("wardrobe module not installed")
    image = png(RED, size=(100, 100))
    s1 = await storage.save_bytes_image(image, folder="wardrobe", owner_id=ai_user.id)
    s2 = await storage.save_bytes_image(image, folder="wardrobe", owner_id=ai_user.id)
    s3 = await storage.save_bytes_image(png(BLUE), folder="wardrobe", owner_id=ai_user.id)
    first = await seed_wardrobe_item(ai_user.id, "Red tee", "t_shirts", "unknown", image_url=s1.url, image_key=s1.key)
    second = await seed_wardrobe_item(ai_user.id, "Red tee again", "t_shirts", "unknown", image_url=s2.url,
                                      image_key=s2.key)
    corrected = await seed_wardrobe_item(ai_user.id, "My blue shirt", "shirts", "navy", image_url=s3.url,
                                         image_key=s3.key, user_corrected=True)

    async with SessionLocal() as s:
        res = await ai_jobs.classify_wardrobe_item(s, first)
        await s.commit()
    assert res["ai_status"] == "done" and res["provider"] == "heuristic"

    resp = await client.post(f"/ai/wardrobe/{second}/analyze", headers=ai_user.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["duplicate_of_id"] == first
    assert "colors" in body["applied"] and body["attributes"]["colors"][0] == "red"
    assert body["fallback_used"] is True

    resp = await client.post(f"/ai/wardrobe/{corrected}/analyze", headers=ai_user.headers)
    assert resp.json()["applied"] == []
    async with SessionLocal() as s:
        row = (await s.execute(text("SELECT color_primary, colors, ai_status, ai_suggested_category, ai_attributes "
                                    "FROM wardrobe_items WHERE id = :id"), {"id": corrected})).one()
    assert row.color_primary == "navy" and row.colors == ["navy"]  # user correction preserved
    assert row.ai_status == "done" and row.ai_suggested_category and row.ai_attributes["colors"]

    other = await make_user()
    await set_limits(other.id, {"ai_requests_per_month": 5})
    assert (await client.post(f"/ai/wardrobe/{first}/analyze", headers=other.headers)).status_code == 403
    resp = await client.post(f"/ai/wardrobe/{first}/remove-background", headers=ai_user.headers)
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "ai_unavailable"


async def test_ai_service_client_embed_classify_and_breaker(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/embed":
            return httpx.Response(200, json={"model": "patrickjohncyh/fashion-clip", "dims": 4,
                                             "vector": [3.0, 0.0, 4.0, 0.0]})
        if request.url.path == "/v1/classify":
            return httpx.Response(200, json={"model": "fashion-clip", "category": [
                {"label": "jeans", "score": 0.81}, {"label": "trousers", "score": 0.1}],
                "pattern": [{"label": "denim", "score": 0.7}], "style": [{"label": "streetwear", "score": 0.5}]})
        return httpx.Response(404)

    monkeypatch.setattr(settings, "AI_SERVICE_URL", "http://ai.test")
    monkeypatch.setattr(settings, "AI_SERVICE_TOKEN", "s3cret")
    ai_client.set_transport(httpx.MockTransport(handler))
    try:
        emb = await embed_image(png(RED))
        assert emb.model == "patrickjohncyh/fashion-clip" and emb.dims == 4 and not emb.fallback_used
        assert emb.vector == [0.6, 0.0, 0.8, 0.0]
        assert seen[0].headers["X-AI-Token"] == "s3cret"
        assert b"multipart/form-data" in seen[0].headers["content-type"].encode()

        from app.ai.vision import analyze_garment

        g = await analyze_garment(png(BLUE))
        assert g.category == "jeans" and g.confidence == 0.81 and g.provider == "ai_service"
        assert g.pattern == "denim" and g.style == "streetwear"
        assert await ai_client.post_json("/v1/unknown", {}) is None  # 404 -> None, circuit unaffected
        assert not await ai_client.breaker.is_open()

        def down(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        ai_client.set_transport(httpx.MockTransport(down))
        for _ in range(3):
            assert await ai_client.post_image("/v1/embed", b"x") is None
        assert await ai_client.breaker.is_open()
        emb = await embed_image(png(RED))  # falls back while the circuit is open
        assert emb.model == FALLBACK_MODEL
    finally:
        ai_client.set_transport(None)
        await ai_client.breaker.record_success()
    assert json.dumps(emb.vector)
