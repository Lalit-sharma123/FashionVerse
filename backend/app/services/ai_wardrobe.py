"""Wardrobe AI: garment classification, colour extraction, background removal and duplicate detection.

`wardrobe_items` belongs to the wardrobe module; it is read/updated with guarded SQL so this module
works (and degrades) independently. Attributes the owner corrected (`user_corrected`) are never
overwritten — the AI only records its suggestion in `ai_suggested_category` / `ai_attributes`.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import client, columns_of, load_image, table_exists
from app.ai.embeddings import FALLBACK_MODEL, embed_image
from app.ai.vector_store import SearchFilters
from app.ai.vector_store import search as vector_search
from app.ai.vector_store import upsert as vector_upsert
from app.ai.vision import analyze_garment
from app.core.exceptions import Forbidden, NotFound, ServiceUnavailable
from app.core.logging import get_logger
from app.integrations import storage
from app.services.platform_settings import get_setting

log = get_logger(__name__)

_ITEM_COLS = ("id, owner_id, name, category, subcategory, brand_name, color_primary, colors, pattern, material, "
              "seasons, occasions, image_url, image_key, cutout_url, is_available, ai_status, user_corrected, "
              "duplicate_of_id")
# The fallback colour/texture descriptor is coarse: require a near-identical match before flagging.
FALLBACK_DUPLICATE_THRESHOLD = 0.99


async def load_wardrobe(session: AsyncSession, user_id: int, *, limit: int = 500) -> list[dict[str, Any]]:
    """The user's live wardrobe items (empty when the wardrobe module is not installed)."""
    if not await table_exists(session, "wardrobe_items"):
        return []
    rows = await session.execute(text(
        f"SELECT {_ITEM_COLS} FROM wardrobe_items WHERE owner_id = :u AND deleted_at IS NULL "
        "ORDER BY id DESC LIMIT :lim"), {"u": user_id, "lim": limit})
    return [dict(r._mapping) for r in rows]


def wardrobe_summary(items: list[dict[str, Any]], *, max_items: int = 40) -> str | None:
    """Compact text summary for LLM context: counts per category plus named available pieces."""
    if not items:
        return None
    counts: dict[str, int] = {}
    for i in items:
        counts[i["category"] or "other"] = counts.get(i["category"] or "other", 0) + 1
    head = ", ".join(f"{n} {c.replace('_', ' ')}" for c, n in sorted(counts.items(), key=lambda x: -x[1]))
    named = [f"{i['name']} ({(i.get('color_primary') or '').strip() or 'colour n/a'}, {i['category']})"
             for i in items if i.get("is_available", True)][:max_items]
    return f"{len(items)} items — {head}. Available pieces: " + "; ".join(named)


async def _get_item(session: AsyncSession, item_id: int, *, lock: bool = False) -> dict[str, Any] | None:
    if not await table_exists(session, "wardrobe_items"):
        return None
    row = (await session.execute(text(
        f"SELECT {_ITEM_COLS} FROM wardrobe_items WHERE id = :id AND deleted_at IS NULL"
        + (" FOR UPDATE" if lock else "")), {"id": item_id})).first()
    return dict(row._mapping) if row else None


async def get_owned_item(session: AsyncSession, user_id: int, item_id: int) -> dict[str, Any]:
    item = await _get_item(session, item_id)
    if item is None:
        raise NotFound("Wardrobe item not found")
    if item["owner_id"] != user_id:
        raise Forbidden("You can only analyse your own wardrobe items")
    return item


async def _cutout(item: dict[str, Any], image: bytes) -> tuple[str, str] | None:
    png = await client.post_files_for_image("/v1/remove-background", {"file": ("image", image, "application/octet-stream")})
    if png is None:
        return None
    stored = await storage.save_bytes_image(png, folder="wardrobe-cutouts", owner_id=item["owner_id"])
    return stored.url, stored.key


async def _set_cutout(session: AsyncSession, item_id: int, url: str, key: str) -> None:
    cols = await columns_of(session, "wardrobe_items")
    if "cutout_key" in cols:
        await session.execute(text("UPDATE wardrobe_items SET cutout_url = :u, cutout_key = :k WHERE id = :id"),
                              {"u": url, "k": key, "id": item_id})
    else:
        await session.execute(text("UPDATE wardrobe_items SET cutout_url = :u WHERE id = :id"), {"u": url, "id": item_id})


async def classify_item(session: AsyncSession, item_id: int, *, remove_background: bool = True) -> dict[str, Any]:
    """Classify a wardrobe item, index its embedding and flag duplicates. Never raises for AI
    unavailability: heuristics run instead, and an unreadable image marks the item `failed`."""
    item = await _get_item(session, item_id, lock=True)
    if item is None:
        return {"item_id": item_id, "ai_status": "missing", "applied": [], "provider": "heuristic",
                "fallback_used": True}
    await session.execute(text("UPDATE wardrobe_items SET ai_status = 'pending' WHERE id = :id"), {"id": item_id})
    image = await load_image(key=item.get("image_key"), url=item.get("image_url"))
    if image is None:
        await session.execute(text("UPDATE wardrobe_items SET ai_status = 'failed' WHERE id = :id"), {"id": item_id})
        return {"item_id": item_id, "ai_status": "failed", "applied": [], "provider": "heuristic",
                "fallback_used": True, "attributes": {"error": "image unavailable"}}
    try:
        analysis = await analyze_garment(image)
    except Exception:  # undecodable image
        log.warning("wardrobe_classify_failed", item_id=item_id)
        await session.execute(text("UPDATE wardrobe_items SET ai_status = 'failed' WHERE id = :id"), {"id": item_id})
        return {"item_id": item_id, "ai_status": "failed", "applied": [], "provider": "heuristic",
                "fallback_used": True, "attributes": {"error": "image could not be analysed"}}

    attrs = analysis.attributes()
    sets = ["ai_status = 'done'", "ai_attributes = CAST(:attrs AS JSONB)", "ai_confidence = :conf",
            "ai_suggested_category = :cat"]
    params: dict[str, Any] = {"id": item_id, "attrs": json.dumps(attrs), "conf": analysis.confidence,
                              "cat": analysis.category}
    applied: list[str] = []
    if not item["user_corrected"]:
        if analysis.color_names:
            sets += ["colors = :colors", "color_primary = :primary"]
            params.update(colors=analysis.color_names[:6], primary=analysis.color_names[0])
            applied += ["colors", "color_primary"]
        if (item["category"] in (None, "other")) and analysis.confidence >= 0.5 and analysis.category != "other":
            sets.append("category = :category")
            params["category"] = analysis.category
            applied.append("category")
        if not item.get("pattern") and analysis.pattern_confidence >= 0.4:
            sets.append("pattern = :pattern")
            params["pattern"] = analysis.pattern[:40]
            applied.append("pattern")
        if not item.get("seasons") and analysis.seasons:
            sets.append("seasons = :seasons")
            params["seasons"] = analysis.seasons
            applied.append("seasons")

    cutout_url = item.get("cutout_url")
    if remove_background and not cutout_url:
        cut = await _cutout(item, image)
        if cut is not None:
            cutout_url = cut[0]
            await _set_cutout(session, item_id, *cut)

    # Embedding + duplicate detection among the owner's items (same model only).
    emb = await embed_image(image)
    category = params.get("category") or item["category"]
    await vector_upsert(session, entity_type="wardrobe_item", entity_id=item_id, embedding=emb,
                        image_url=item.get("image_url"), owner_id=item["owner_id"], category=category,
                        colors=analysis.color_names[:6])
    threshold = float(await get_setting(session, "ai.duplicate_threshold"))
    if emb.model == FALLBACK_MODEL:
        threshold = max(threshold, FALLBACK_DUPLICATE_THRESHOLD)
    hits = await vector_search(session, vector=emb.vector, model=emb.model, dims=emb.dims, limit=5, min_score=threshold,
                               filters=SearchFilters(entity_types=["wardrobe_item"], owner_id=item["owner_id"],
                                                     category=category, exclude=("wardrobe_item", item_id)))
    duplicate_of = item.get("duplicate_of_id")
    if hits and duplicate_of is None:
        live = (await session.execute(text(
            "SELECT id FROM wardrobe_items WHERE id = ANY(:ids) AND owner_id = :u AND deleted_at IS NULL "
            "AND duplicate_of_id IS NULL ORDER BY id LIMIT 1"),
            {"ids": [h.entity_id for h in hits], "u": item["owner_id"]})).scalar_one_or_none()
        if live is not None and live != item_id:
            duplicate_of = live
            sets.append("duplicate_of_id = :dup")
            params["dup"] = live
    await session.execute(text(f"UPDATE wardrobe_items SET {', '.join(sets)} WHERE id = :id"), params)
    return {"item_id": item_id, "ai_status": "done", "suggested_category": analysis.category,
            "confidence": analysis.confidence, "attributes": attrs, "applied": applied, "cutout_url": cutout_url,
            "duplicate_of_id": duplicate_of, "provider": analysis.provider, "fallback_used": analysis.fallback_used,
            "model": analysis.model}


async def remove_background(session: AsyncSession, user_id: int, item_id: int) -> dict[str, Any]:
    item = await get_owned_item(session, user_id, item_id)
    if not client.is_configured():
        raise ServiceUnavailable("Background removal needs the AI service, which is not available right now. "
                                 "Please try again later.", code="ai_unavailable")
    image = await load_image(key=item.get("image_key"), url=item.get("image_url"))
    if image is None:
        raise NotFound("The item's image could not be loaded")
    cut = await _cutout(item, image)
    if cut is None:
        raise ServiceUnavailable("Background removal is temporarily unavailable. Please try again later.",
                                 code="ai_unavailable")
    await _set_cutout(session, item_id, *cut)
    return {"item_id": item_id, "cutout_url": cut[0]}
