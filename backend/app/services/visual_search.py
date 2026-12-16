"""Visual search and "similar" recommendations over post and product images.

Indexing: posts are indexed by their first image (`entity_type='post_media'`, `entity_id=post_id`);
products by their first image (`entity_type='product'`). Results are always re-hydrated from the
source tables so visibility rules are applied at read time: only published, public, non-hidden posts
from active, non-private (or followed) authors not in a block relationship with the viewer; only
active, non-deleted products.
"""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import load_image, table_exists
from app.ai.embeddings import embed_image
from app.ai.vector_store import Hit, SearchFilters, delete_entity, get_embedding, search, upsert
from app.ai.vision import analyze_garment
from app.core.logging import get_logger
from app.services.ai_usage import Outcome, metered

log = get_logger(__name__)

ENTITY_MAP = {"posts": "post_media", "products": "product"}


# ---------------------------------------------------------------- indexing
async def index_post(session: AsyncSession, post_id: int) -> dict[str, Any]:
    if not (await table_exists(session, "posts") and await table_exists(session, "post_media")):
        return {"post_id": post_id, "indexed": False, "reason": "posts module not installed"}
    row = (await session.execute(text(
        "SELECT p.author_id, p.status, p.deleted_at, pm.url FROM posts p "
        "JOIN post_media pm ON pm.post_id = p.id AND pm.media_type = 'image' "
        "WHERE p.id = :id ORDER BY pm.position LIMIT 1"), {"id": post_id})).first()
    if row is None or row.deleted_at is not None:
        await delete_entity(session, "post_media", post_id)
        return {"post_id": post_id, "indexed": False, "reason": "no image or deleted"}
    image = await load_image(url=row.url)
    if image is None:
        return {"post_id": post_id, "indexed": False, "reason": "image unavailable"}
    try:
        emb = await embed_image(image)
        garment = await analyze_garment(image, allow_remote=emb.provider == "ai_service")
    except Exception:
        log.warning("index_post_failed", post_id=post_id)
        return {"post_id": post_id, "indexed": False, "reason": "image could not be decoded"}
    await upsert(session, entity_type="post_media", entity_id=post_id, embedding=emb, image_url=row.url,
                 owner_id=row.author_id, category=garment.category, colors=garment.color_names[:6])
    return {"post_id": post_id, "indexed": True, "model": emb.model}


async def index_product(session: AsyncSession, product_id: int) -> dict[str, Any]:
    if not await table_exists(session, "products"):
        return {"product_id": product_id, "indexed": False, "reason": "products module not installed"}
    row = (await session.execute(text(
        "SELECT id, brand_id, category, colors, price_paise, image_urls, is_active, deleted_at FROM products "
        "WHERE id = :id"), {"id": product_id})).first()
    if row is None or row.deleted_at is not None or not row.image_urls:
        await delete_entity(session, "product", product_id)
        return {"product_id": product_id, "indexed": False, "reason": "missing, deleted or no image"}
    image = await load_image(url=row.image_urls[0])
    if image is None:
        return {"product_id": product_id, "indexed": False, "reason": "image unavailable"}
    try:
        emb = await embed_image(image)
    except Exception:
        return {"product_id": product_id, "indexed": False, "reason": "image could not be decoded"}
    await upsert(session, entity_type="product", entity_id=product_id, embedding=emb, image_url=row.image_urls[0],
                 category=row.category, colors=[c.lower() for c in (row.colors or [])][:8],
                 price_paise=row.price_paise, brand_id=row.brand_id)
    return {"product_id": product_id, "indexed": True, "model": emb.model}


# ---------------------------------------------------------------- hydration
async def _hydrate_products(session: AsyncSession, hits: list[Hit]) -> dict[int, dict[str, Any]]:
    ids = [h.entity_id for h in hits if h.entity_type == "product"]
    if not ids or not await table_exists(session, "products"):
        return {}
    rows = await session.execute(text(
        "SELECT id, name, price_paise, image_urls, product_url, brand_id, category FROM products "
        "WHERE id = ANY(:ids) AND is_active AND deleted_at IS NULL"), {"ids": ids})
    return {r.id: {"entity_type": "product", "id": r.id, "name": r.name, "price_paise": r.price_paise,
                   "image_url": (r.image_urls or [None])[0], "product_url": r.product_url, "brand_id": r.brand_id,
                   "category": r.category} for r in rows}


async def _hydrate_posts(session: AsyncSession, hits: list[Hit], viewer_id: int | None) -> dict[int, dict[str, Any]]:
    ids = [h.entity_id for h in hits if h.entity_type == "post_media"]
    if not ids or not (await table_exists(session, "posts") and await table_exists(session, "post_media")):
        return {}
    rows = await session.execute(text("""
        SELECT p.id, p.author_id, u.username,
               (SELECT pm.url FROM post_media pm WHERE pm.post_id = p.id AND pm.media_type = 'image'
                ORDER BY pm.position LIMIT 1) AS url
        FROM posts p
        JOIN users u ON u.id = p.author_id AND u.status = 'active' AND u.deleted_at IS NULL
        LEFT JOIN user_privacy_settings ps ON ps.user_id = p.author_id
        WHERE p.id = ANY(:ids) AND p.status = 'published' AND p.visibility = 'public'
          AND p.deleted_at IS NULL AND p.hidden_reason IS NULL
          AND (CAST(:viewer AS BIGINT) IS NULL OR NOT EXISTS (
                SELECT 1 FROM blocked_users b WHERE (b.blocker_id = CAST(:viewer AS BIGINT) AND b.blocked_id = p.author_id)
                                                 OR (b.blocker_id = p.author_id AND b.blocked_id = CAST(:viewer AS BIGINT))))
          AND (COALESCE(ps.is_private, false) = false OR p.author_id = CAST(:viewer AS BIGINT) OR EXISTS (
                SELECT 1 FROM follows f WHERE f.follower_id = CAST(:viewer AS BIGINT) AND f.followee_id = p.author_id
                                         AND f.status = 'accepted'))
    """), {"ids": ids, "viewer": viewer_id})
    return {r.id: {"entity_type": "post", "id": r.id, "author_id": r.author_id, "author_username": r.username,
                   "image_url": r.url} for r in rows}


async def hydrate(session: AsyncSession, hits: list[Hit], viewer_id: int | None, limit: int) -> list[dict[str, Any]]:
    products = await _hydrate_products(session, hits)
    posts = await _hydrate_posts(session, hits, viewer_id)
    out: list[dict[str, Any]] = []
    for h in hits:
        src = products.get(h.entity_id) if h.entity_type == "product" else posts.get(h.entity_id)
        if src is None:
            continue
        out.append({**src, "score": round(h.score, 4)})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- search
async def search_by_image(session: AsyncSession, *, user_id: int, image: bytes, filters: SearchFilters,
                          limit: int = 20) -> dict[str, Any]:
    payload = {"image": hashlib.sha256(image).hexdigest(), "filters": filters.__dict__, "limit": limit}

    async def _compute() -> Outcome:
        emb = await embed_image(image)
        hits = await search(session, vector=emb.vector, model=emb.model, dims=emb.dims, filters=filters,
                            limit=limit * 3)
        results = await hydrate(session, hits, user_id, limit)
        return Outcome({"results": results, "model": emb.model}, emb.provider, emb.model, emb.fallback_used)

    # Results depend on the live catalogue/visibility, so the cache TTL keeps them reasonably fresh.
    return await metered(session, user_id=user_id, operation="visual_search", payload=payload, compute=_compute)


async def similar(session: AsyncSession, *, entity_type: str, entity_id: int, viewer_id: int | None,
                  limit: int = 12) -> list[dict[str, Any]]:
    """Embedding neighbours of an indexed post/product; empty when not indexed."""
    src = await get_embedding(session, entity_type, entity_id)
    if src is None:
        return []
    hits = await search(session, vector=list(src.vector), model=src.model, dims=src.dims, limit=limit * 3,
                        filters=SearchFilters(entity_types=[entity_type], exclude=(entity_type, entity_id)))
    return await hydrate(session, hits, viewer_id, limit)
