"""Vector storage and nearest-neighbour search.

`image_embeddings` (Postgres) is always written: it is the source of truth for metadata and lets the
platform work without a vector database. When QDRANT_URL is set, vectors are also upserted to Qdrant
(one collection per model+dims, cosine distance) and searches go there first. Without Qdrant — or if it
fails — search is a brute-force cosine scan in pure Python over a bounded candidate set that has been
filtered in SQL (same model/dims, entity type, category, colours, brand, price, owner).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import and_, delete, not_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import CircuitBreaker, build_client
from app.ai.embeddings import Embedding, cosine
from app.core.config import settings
from app.core.logging import get_logger
from app.db.models.ai import ImageEmbedding

log = get_logger(__name__)

MAX_CANDIDATES = 5000
breaker = CircuitBreaker("qdrant")
_known_collections: set[str] = set()


@dataclass
class SearchFilters:
    entity_types: list[str] = field(default_factory=list)
    category: str | None = None
    colors: list[str] = field(default_factory=list)
    brand_id: int | None = None
    min_price_paise: int | None = None
    max_price_paise: int | None = None
    owner_id: int | None = None
    exclude: tuple[str, int] | None = None


@dataclass
class Hit:
    entity_type: str
    entity_id: int
    score: float
    image_url: str | None = None
    category: str | None = None
    colors: list[str] = field(default_factory=list)
    price_paise: int | None = None
    brand_id: int | None = None
    owner_id: int | None = None


def collection_name(model: str, dims: int) -> str:
    return f"fv_{re.sub(r'[^a-zA-Z0-9]+', '_', model).strip('_').lower()}_{dims}"


def point_id(entity_type: str, entity_id: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"fashionverse:{entity_type}:{entity_id}"))


def qdrant_enabled() -> bool:
    return bool(settings.QDRANT_URL)


def _qdrant_headers() -> dict[str, str]:
    return {"api-key": settings.QDRANT_API_KEY} if settings.QDRANT_API_KEY else {}


async def _qdrant(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if not qdrant_enabled() or await breaker.is_open():
        return None
    try:
        async with build_client(settings.QDRANT_URL, 10.0, _qdrant_headers()) as client:
            resp = await client.request(method, path, json=payload)
    except (httpx.HTTPError, OSError) as exc:
        log.warning("qdrant_unreachable", error=type(exc).__name__)
        await breaker.record_failure()
        return None
    if resp.status_code >= 500:
        await breaker.record_failure()
        return None
    await breaker.record_success()
    if resp.status_code >= 300:
        log.info("qdrant_rejected", path=path, status=resp.status_code, body=resp.text[:300])
        return None
    try:
        body = resp.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


async def _ensure_collection(name: str, dims: int) -> bool:
    if name in _known_collections:
        return True
    existing = await _qdrant("GET", f"/collections/{name}")
    if existing is None:
        created = await _qdrant("PUT", f"/collections/{name}", {"vectors": {"size": dims, "distance": "Cosine"}})
        if created is None:
            return False
        for fld, schema in (("entity_type", "keyword"), ("category", "keyword"), ("colors", "keyword"),
                            ("brand_id", "integer"), ("owner_id", "integer"), ("price_paise", "integer")):
            await _qdrant("PUT", f"/collections/{name}/index", {"field_name": fld, "field_schema": schema})
    _known_collections.add(name)
    return True


def _payload(row: ImageEmbedding) -> dict[str, Any]:
    return {"entity_type": row.entity_type, "entity_id": row.entity_id, "owner_id": row.owner_id,
            "image_url": row.image_url, "category": row.category, "colors": list(row.colors or []),
            "price_paise": row.price_paise, "brand_id": row.brand_id}


async def upsert(
    session: AsyncSession, *, entity_type: str, entity_id: int, embedding: Embedding, image_url: str | None,
    owner_id: int | None = None, category: str | None = None, colors: list[str] | None = None,
    price_paise: int | None = None, brand_id: int | None = None,
) -> ImageEmbedding:
    values = {"entity_type": entity_type, "entity_id": entity_id, "owner_id": owner_id,
              "image_url": (image_url or None) and image_url[:1024], "model": embedding.model,
              "dims": embedding.dims, "vector": embedding.vector, "category": category,
              "colors": [c[:30] for c in (colors or [])][:8], "price_paise": price_paise, "brand_id": brand_id}
    stmt = pg_insert(ImageEmbedding).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["entity_type", "entity_id", "model"],
        set_={k: stmt.excluded[k] for k in ("owner_id", "image_url", "dims", "vector", "category", "colors",
                                            "price_paise", "brand_id")},
    ).returning(ImageEmbedding.id)
    row_id = (await session.execute(stmt)).scalar_one()
    row = (await session.execute(
        select(ImageEmbedding).where(ImageEmbedding.id == row_id).execution_options(populate_existing=True)
    )).scalar_one()
    if qdrant_enabled():
        name = collection_name(row.model, row.dims)
        if await _ensure_collection(name, row.dims):
            await _qdrant("PUT", f"/collections/{name}/points?wait=true", {
                "points": [{"id": point_id(entity_type, entity_id), "vector": row.vector, "payload": _payload(row)}]})
    return row


async def delete_entity(session: AsyncSession, entity_type: str, entity_id: int) -> None:
    models = (await session.execute(
        delete(ImageEmbedding).where(ImageEmbedding.entity_type == entity_type, ImageEmbedding.entity_id == entity_id)
        .returning(ImageEmbedding.model, ImageEmbedding.dims)
    )).all()
    if qdrant_enabled():
        for model, dims in models:
            await _qdrant("POST", f"/collections/{collection_name(model, dims)}/points/delete?wait=true",
                          {"points": [point_id(entity_type, entity_id)]})


async def get_embedding(session: AsyncSession, entity_type: str, entity_id: int) -> ImageEmbedding | None:
    """The entity's best stored vector: a model-service embedding if present, else the fallback one."""
    from app.ai.embeddings import FALLBACK_MODEL

    rows = (await session.execute(
        select(ImageEmbedding).where(ImageEmbedding.entity_type == entity_type, ImageEmbedding.entity_id == entity_id)
    )).scalars().all()
    if not rows:
        return None
    return sorted(rows, key=lambda r: (r.model == FALLBACK_MODEL, -r.id))[0]


def _qdrant_filter(f: SearchFilters) -> dict[str, Any]:
    must: list[dict[str, Any]] = []
    must_not: list[dict[str, Any]] = []
    if f.entity_types:
        must.append({"key": "entity_type", "match": {"any": f.entity_types}})
    if f.category:
        must.append({"key": "category", "match": {"value": f.category}})
    if f.colors:
        must.append({"key": "colors", "match": {"any": f.colors}})
    if f.brand_id is not None:
        must.append({"key": "brand_id", "match": {"value": f.brand_id}})
    if f.owner_id is not None:
        must.append({"key": "owner_id", "match": {"value": f.owner_id}})
    if f.min_price_paise is not None or f.max_price_paise is not None:
        rng: dict[str, int] = {}
        if f.min_price_paise is not None:
            rng["gte"] = f.min_price_paise
        if f.max_price_paise is not None:
            rng["lte"] = f.max_price_paise
        # Price filters apply to products only.
        must.append({"should": [{"key": "price_paise", "range": rng},
                                {"must_not": [{"key": "entity_type", "match": {"value": "product"}}]}]})
    if f.exclude is not None:
        must_not.append({"has_id": [point_id(*f.exclude)]})
    out: dict[str, Any] = {}
    if must:
        out["must"] = must
    if must_not:
        out["must_not"] = must_not
    return out


async def _qdrant_search(vector: list[float], model: str, dims: int, f: SearchFilters, limit: int,
                         min_score: float) -> list[Hit] | None:
    name = collection_name(model, dims)
    body = await _qdrant("POST", f"/collections/{name}/points/search", {
        "vector": vector, "limit": limit, "with_payload": True, "filter": _qdrant_filter(f),
        "score_threshold": min_score})
    if body is None or not isinstance(body.get("result"), list):
        return None
    hits: list[Hit] = []
    for r in body["result"]:
        p = r.get("payload") or {}
        if "entity_type" not in p or "entity_id" not in p:
            continue
        hits.append(Hit(entity_type=p["entity_type"], entity_id=int(p["entity_id"]), score=float(r.get("score", 0)),
                        image_url=p.get("image_url"), category=p.get("category"), colors=p.get("colors") or [],
                        price_paise=p.get("price_paise"), brand_id=p.get("brand_id"), owner_id=p.get("owner_id")))
    return hits


async def search(session: AsyncSession, *, vector: list[float], model: str, dims: int, filters: SearchFilters,
                 limit: int = 20, min_score: float = 0.0) -> list[Hit]:
    if qdrant_enabled():
        hits = await _qdrant_search(vector, model, dims, filters, limit, min_score)
        if hits is not None:
            return hits
    e = ImageEmbedding
    conds = [e.model == model, e.dims == dims]
    if filters.entity_types:
        conds.append(e.entity_type.in_(filters.entity_types))
    if filters.category:
        conds.append(e.category == filters.category)
    if filters.colors:
        conds.append(e.colors.overlap(filters.colors))
    if filters.brand_id is not None:
        conds.append(e.brand_id == filters.brand_id)
    if filters.owner_id is not None:
        conds.append(e.owner_id == filters.owner_id)
    if filters.min_price_paise is not None:
        conds.append(or_(e.entity_type != "product", e.price_paise >= filters.min_price_paise))
    if filters.max_price_paise is not None:
        conds.append(or_(e.entity_type != "product", e.price_paise <= filters.max_price_paise))
    if filters.exclude is not None:
        conds.append(not_(and_(e.entity_type == filters.exclude[0], e.entity_id == filters.exclude[1])))
    rows = (await session.execute(
        select(e.entity_type, e.entity_id, e.vector, e.image_url, e.category, e.colors, e.price_paise, e.brand_id,
               e.owner_id).where(*conds).order_by(e.created_at.desc(), e.id.desc()).limit(MAX_CANDIDATES)
    )).all()
    scored: list[Hit] = []
    for r in rows:
        score = cosine(vector, list(r.vector))
        if score >= min_score:
            scored.append(Hit(entity_type=r.entity_type, entity_id=r.entity_id, score=score, image_url=r.image_url,
                              category=r.category, colors=list(r.colors or []), price_paise=r.price_paise,
                              brand_id=r.brand_id, owner_id=r.owner_id))
    scored.sort(key=lambda h: h.score, reverse=True)
    return scored[:limit]
