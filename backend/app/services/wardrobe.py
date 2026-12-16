"""Digital wardrobe: items (with plan limits, colour extraction and AI hand-off), wear tracking, stats,
collections and colour/slot-based match suggestions. Wardrobes are private: only the owner can read or
change an item, and other users get 404 (existence is not leaked)."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import UTC, date, datetime, time
from typing import Any

from fastapi import UploadFile
from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, NotFound, PaymentRequired
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.identity import User
from app.db.models.outfits import Outfit
from app.db.models.wardrobe import (
    CATEGORY_DEFINITIONS,
    WardrobeCategory,
    WardrobeCollection,
    WardrobeCollectionItem,
    WardrobeItem,
    WardrobeWearLog,
)
from app.integrations import storage
from app.schemas.common import Page, PaginationParams
from app.schemas.wardrobe import (
    AvailabilityUpdate,
    CategoryCount,
    CollectionCreate,
    CollectionDetail,
    CollectionOut,
    CollectionUpdate,
    ItemSummary,
    MatchesOut,
    MatchOut,
    WardrobeItemCreate,
    WardrobeItemOut,
    WardrobeItemUpdate,
    WardrobeStats,
)
from app.services import badges, color
from app.services.bootstrap import register_bootstrap_hook
from app.services.entitlements import get_limit
from app.tasks.queue import enqueue

log = get_logger(__name__)

WARDROBE_LIMIT_KEY = "wardrobe_items"
# Attributes the AI classifier also fills; editing any of them marks the item as user-corrected.
AI_CORRECTABLE_FIELDS = {"category", "subcategory", "color_primary", "colors", "pattern", "material", "seasons",
                         "occasions"}
# Minimum share of the garment's pixels for an extracted colour to be listed on the item.
_MIN_COLOR_SHARE = 0.08
_MAX_EXTRACTED_COLORS = 4

# Which slots complete an outfit around a given slot.
COMPLEMENT_SLOTS: dict[str, tuple[str, ...]] = {
    "top": ("bottom", "footwear", "outerwear", "bag", "accessory"),
    "bottom": ("top", "footwear", "outerwear", "bag", "accessory"),
    "one_piece": ("footwear", "outerwear", "bag", "accessory"),
    "outerwear": ("top", "bottom", "one_piece", "footwear"),
    "footwear": ("top", "bottom", "one_piece", "outerwear", "bag"),
    "bag": ("top", "bottom", "one_piece", "footwear"),
    "accessory": ("top", "bottom", "one_piece", "footwear"),
    "other": ("top", "bottom", "one_piece", "outerwear", "footwear", "bag", "accessory"),
}

SORTS: dict[str, Any] = {
    "newest": (WardrobeItem.created_at.desc(), WardrobeItem.id.desc()),
    "oldest": (WardrobeItem.created_at.asc(), WardrobeItem.id.asc()),
    "most_worn": (WardrobeItem.wear_count.desc(), WardrobeItem.id.desc()),
    "least_worn": (WardrobeItem.wear_count.asc(), WardrobeItem.id.asc()),
    "recently_worn": (WardrobeItem.last_worn_at.desc().nulls_last(), WardrobeItem.id.desc()),
    "price_high": (WardrobeItem.price_paise.desc().nulls_last(), WardrobeItem.id.desc()),
    "price_low": (WardrobeItem.price_paise.asc().nulls_last(), WardrobeItem.id.asc()),
    "name": (func.lower(WardrobeItem.name).asc(), WardrobeItem.id.asc()),
}


# ------------------------------------------------------------------ reference data
@register_bootstrap_hook
async def seed_wardrobe_categories(session: AsyncSession) -> None:
    rows = [{"code": code, "label": label, "slot": slot, "sort_order": order}
            for code, (label, slot, order) in CATEGORY_DEFINITIONS.items()]
    await session.execute(pg_insert(WardrobeCategory).values(rows).on_conflict_do_nothing(index_elements=["code"]))
    await session.flush()


def slot_for(category: str | None) -> str:
    return CATEGORY_DEFINITIONS.get(category or "other", CATEGORY_DEFINITIONS["other"])[1]


def label_for(category: str) -> str:
    return CATEGORY_DEFINITIONS.get(category, CATEGORY_DEFINITIONS["other"])[0]


async def list_categories(session: AsyncSession) -> list[WardrobeCategory]:
    return list((await session.execute(select(WardrobeCategory).order_by(WardrobeCategory.sort_order))).scalars())


# ------------------------------------------------------------------ serialisation
def cost_per_wear(item: WardrobeItem) -> int | None:
    if item.price_paise is None or item.wear_count <= 0:
        return None
    return (item.price_paise + item.wear_count // 2) // item.wear_count


def item_out(item: WardrobeItem) -> WardrobeItemOut:
    data = {c.key: getattr(item, c.key) for c in WardrobeItem.__mapper__.column_attrs}
    data["slot"] = slot_for(item.category)
    data["cost_per_wear_paise"] = cost_per_wear(item)
    return WardrobeItemOut.model_validate(data)


def _summary(item: WardrobeItem) -> ItemSummary:
    return ItemSummary(id=item.id, name=item.name, category=item.category, color_primary=item.color_primary,
                       image_url=item.cutout_url or item.image_url, wear_count=item.wear_count,
                       price_paise=item.price_paise, cost_per_wear_paise=cost_per_wear(item))


# ------------------------------------------------------------------ lookups
def _live_items(owner_id: int) -> Select:
    return select(WardrobeItem).where(WardrobeItem.owner_id == owner_id, WardrobeItem.deleted_at.is_(None))


async def get_own_item(session: AsyncSession, owner_id: int, item_id: int, *, lock: bool = False) -> WardrobeItem:
    stmt = select(WardrobeItem).where(WardrobeItem.id == item_id, WardrobeItem.owner_id == owner_id,
                                      WardrobeItem.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    item = (await session.execute(stmt)).scalar_one_or_none()
    if item is None:
        raise NotFound("Wardrobe item not found")
    return item


async def get_own_items(session: AsyncSession, owner_id: int, item_ids: list[int]) -> dict[int, WardrobeItem]:
    """All of `item_ids` must be live items of `owner_id`; raises 404 naming the missing ones otherwise."""
    ids = list(dict.fromkeys(item_ids))
    if not ids:
        return {}
    rows = (await session.execute(_live_items(owner_id).where(WardrobeItem.id.in_(ids)))).scalars().all()
    found = {i.id: i for i in rows}
    missing = [i for i in ids if i not in found]
    if missing:
        raise NotFound("Some wardrobe items were not found", details={"item_ids": missing})
    return found


async def count_items(session: AsyncSession, owner_id: int) -> int:
    return (await session.execute(
        select(func.count()).select_from(WardrobeItem)
        .where(WardrobeItem.owner_id == owner_id, WardrobeItem.deleted_at.is_(None))
    )).scalar_one()


# ------------------------------------------------------------------ create / update
def _apply_extracted_colors(item: WardrobeItem, extracted: list[color.DominantColor]) -> None:
    names = [c.name for c in extracted if c.share >= _MIN_COLOR_SHARE][:_MAX_EXTRACTED_COLORS]
    if not names and extracted:
        names = [extracted[0].name]
    if not item.colors:
        item.colors = names
    if not item.color_primary and item.colors:
        item.color_primary = item.colors[0]


async def create_item(session: AsyncSession, owner_id: int, data: WardrobeItemCreate,
                      image: UploadFile) -> WardrobeItem:
    # Serialise concurrent uploads by the same user so the plan limit cannot be overshot.
    await session.execute(select(User.id).where(User.id == owner_id).with_for_update())
    limit = await get_limit(session, owner_id, WARDROBE_LIMIT_KEY)
    if limit is not None and await count_items(session, owner_id) >= limit:
        raise PaymentRequired("Your wardrobe is full for your current plan. Upgrade to add more items.",
                              code="plan_limit_reached", details={"limit": limit, "feature": WARDROBE_LIMIT_KEY})

    stored = await storage.save_image(image, folder="wardrobe", owner_id=owner_id)
    category = data.category or "other"
    item = WardrobeItem(
        owner_id=owner_id,
        name=data.name or f"Untitled {label_for(category).lower()}",
        category=category,
        subcategory=data.subcategory,
        brand_name=data.brand_name,
        color_primary=data.color_primary,
        colors=list(data.colors or []),
        pattern=data.pattern,
        material=data.material,
        size=data.size,
        price_paise=data.price_paise,
        purchase_date=data.purchase_date,
        tags=list(data.tags or []),
        seasons=list(data.seasons or []),
        occasions=list(data.occasions or []),
        notes=data.notes,
        image_url=stored.url,
        image_key=stored.key,
        ai_status="pending",
        ai_attributes={},
    )
    if item.color_primary and not item.colors:
        item.colors = [item.color_primary]
    if not item.colors:
        try:
            raw = await storage.read_bytes(stored.key)
            extracted = await asyncio.to_thread(color.dominant_colors, raw)
        except Exception:  # colour extraction is best-effort; the AI classifier retries it
            log.warning("wardrobe_color_extraction_failed", key=stored.key)
            extracted = []
        _apply_extracted_colors(item, extracted)
    elif not item.color_primary:
        item.color_primary = item.colors[0]
    session.add(item)
    await session.flush()
    enqueue("ai.classify_wardrobe_item", item.id, session=session)
    await badges.check_and_award_badges(session, owner_id)
    return item


async def update_item(session: AsyncSession, owner_id: int, item_id: int, data: WardrobeItemUpdate) -> WardrobeItem:
    item = await get_own_item(session, owner_id, item_id, lock=True)
    changes = data.model_dump(exclude_unset=True)
    for key in ("name", "category", "colors", "tags", "seasons", "occasions", "is_favorite"):
        if key in changes and changes[key] is None:
            raise BadRequest(f"'{key}' cannot be null")
    corrected = False
    for key, value in changes.items():
        if key in AI_CORRECTABLE_FIELDS and getattr(item, key) != value:
            corrected = True
        setattr(item, key, value)
    if "colors" in changes and "color_primary" not in changes:
        item.color_primary = item.colors[0] if item.colors else None
    elif "color_primary" in changes and item.color_primary and item.color_primary not in item.colors:
        item.colors = [item.color_primary, *item.colors][:8]
    if corrected:
        item.user_corrected = True
    await session.flush()
    return item


async def delete_item(session: AsyncSession, owner_id: int, item_id: int) -> None:
    item = await get_own_item(session, owner_id, item_id, lock=True)
    item.deleted_at = utcnow()
    await session.execute(delete(WardrobeCollectionItem).where(WardrobeCollectionItem.item_id == item.id))
    await session.flush()


async def toggle_favorite(session: AsyncSession, owner_id: int, item_id: int) -> WardrobeItem:
    item = await get_own_item(session, owner_id, item_id, lock=True)
    item.is_favorite = not item.is_favorite
    await session.flush()
    return item


async def set_availability(session: AsyncSession, owner_id: int, item_id: int,
                           body: AvailabilityUpdate) -> WardrobeItem:
    item = await get_own_item(session, owner_id, item_id, lock=True)
    if body.is_available:
        item.is_available, item.unavailable_reason = True, None
    else:
        item.is_available, item.unavailable_reason = False, body.reason or "other"
    await session.flush()
    return item


async def log_wear(session: AsyncSession, owner_id: int, item_ids: list[int], *, worn_on: date | None = None,
                   outfit_id: int | None = None) -> list[int]:
    """Record that items were worn on `worn_on`. Each item counts once per day. Returns ids newly logged."""
    worn_on = worn_on or utcnow().date()
    if worn_on > utcnow().date():
        raise BadRequest("Cannot log wear for a future date")
    if outfit_id is not None:
        owns = (await session.execute(select(Outfit.id).where(Outfit.id == outfit_id, Outfit.owner_id == owner_id,
                                                              Outfit.deleted_at.is_(None)))).first()
        if owns is None:
            raise NotFound("Outfit not found")
    items = await get_own_items(session, owner_id, item_ids)
    worn_ts = utcnow() if worn_on == utcnow().date() else datetime.combine(worn_on, time(12), tzinfo=UTC)
    logged: list[int] = []
    for item_id in sorted(items):
        inserted = (await session.execute(
            pg_insert(WardrobeWearLog).values(item_id=item_id, worn_on=worn_on, outfit_id=outfit_id)
            .on_conflict_do_nothing(index_elements=["item_id", "worn_on"]).returning(WardrobeWearLog.id)
        )).first()
        if inserted is None:
            continue
        item = (await session.execute(select(WardrobeItem).where(WardrobeItem.id == item_id)
                                      .with_for_update())).scalar_one()
        item.wear_count += 1
        if item.last_worn_at is None or worn_ts > item.last_worn_at:
            item.last_worn_at = worn_ts
        logged.append(item_id)
    await session.flush()
    return logged


# ------------------------------------------------------------------ listing
async def list_items(
    session: AsyncSession, owner_id: int, page: PaginationParams, *, category: str | None = None,
    color_name: str | None = None, brand: str | None = None, season: str | None = None,
    occasion: str | None = None, tag: str | None = None, favorite: bool | None = None,
    available: bool | None = None, q: str | None = None, sort: str = "newest",
) -> Page[WardrobeItemOut]:
    stmt = _live_items(owner_id)
    if category:
        stmt = stmt.where(WardrobeItem.category == category)
    if color_name:
        c = color_name.strip().lower()
        stmt = stmt.where(or_(WardrobeItem.color_primary == c, WardrobeItem.colors.any(c)))
    if brand:
        stmt = stmt.where(WardrobeItem.brand_name.ilike(f"%{_escape_like(brand.strip())}%", escape="\\"))
    if season:
        stmt = stmt.where(or_(WardrobeItem.seasons.any(season.lower()), WardrobeItem.seasons.any("all")))
    if occasion:
        stmt = stmt.where(WardrobeItem.occasions.any(occasion.strip().lower()))
    if tag:
        stmt = stmt.where(WardrobeItem.tags.any(tag.strip().lower()))
    if favorite is not None:
        stmt = stmt.where(WardrobeItem.is_favorite.is_(favorite))
    if available is not None:
        stmt = stmt.where(WardrobeItem.is_available.is_(available))
    if q:
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(or_(
            WardrobeItem.name.ilike(pattern, escape="\\"),
            WardrobeItem.brand_name.ilike(pattern, escape="\\"),
            func.array_to_string(WardrobeItem.tags, " ").ilike(pattern, escape="\\"),
            WardrobeItem.subcategory.ilike(pattern, escape="\\"),
        ))
    if sort not in SORTS:
        raise BadRequest(f"Unknown sort '{sort}'", details={"allowed": sorted(SORTS)})
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(*SORTS[sort]).limit(page.limit).offset(page.offset))).scalars()
    return Page[WardrobeItemOut](items=[item_out(i) for i in rows], total=total, limit=page.limit,
                                 offset=page.offset)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ------------------------------------------------------------------ stats
async def stats(session: AsyncSession, owner_id: int) -> WardrobeStats:
    items = list((await session.execute(_live_items(owner_id))).scalars())
    by_cat: dict[str, list[WardrobeItem]] = {}
    for it in items:
        by_cat.setdefault(it.category, []).append(it)
    by_category = sorted(
        (CategoryCount(category=c, label=label_for(c), count=len(v), value_paise=sum(i.price_paise or 0 for i in v))
         for c, v in by_cat.items()),
        key=lambda cc: (-cc.count, cc.category),
    )
    colors = Counter(i.color_primary for i in items if i.color_primary)
    worn = [i for i in items if i.wear_count > 0]
    never = sorted((i for i in items if i.wear_count == 0), key=lambda i: i.created_at)
    priced_worn = [i for i in worn if i.price_paise is not None]
    wears_of_priced = sum(i.wear_count for i in priced_worn)
    avg_cpw = None
    if wears_of_priced:
        avg_cpw = (sum(i.price_paise or 0 for i in priced_worn) + wears_of_priced // 2) // wears_of_priced
    return WardrobeStats(
        total_items=len(items),
        available_items=sum(1 for i in items if i.is_available),
        unavailable_items=sum(1 for i in items if not i.is_available),
        favorites=sum(1 for i in items if i.is_favorite),
        total_value_paise=sum(i.price_paise or 0 for i in items),
        total_wears=sum(i.wear_count for i in items),
        average_cost_per_wear_paise=avg_cpw,
        by_category=by_category,
        by_color=dict(colors.most_common()),
        most_worn=[_summary(i) for i in sorted(worn, key=lambda i: (-i.wear_count, i.id))[:5]],
        least_worn=[_summary(i) for i in sorted(worn, key=lambda i: (i.wear_count, i.id))[:5]],
        never_worn_count=len(never),
        never_worn=[_summary(i) for i in never[:10]],
        best_value=[_summary(i) for i in sorted(priced_worn, key=lambda i: (cost_per_wear(i) or 0, i.id))[:5]],
    )


# ------------------------------------------------------------------ matching
def pair_score(base: WardrobeItem, other: WardrobeItem) -> tuple[int, str, list[str]]:
    """Score 0..100 how well `other` goes with `base`: colour harmony, occasion and season overlap."""
    reasons: list[str] = []
    base_colors = [c for c in [base.color_primary] if c]
    other_colors = [c for c in [other.color_primary] if c]
    h = color.harmony(base_colors + other_colors)
    score = h["score"] * 0.6
    reasons.append(f"{h['scheme'].replace('-', ' ')} colours ({h['score']}/100)")
    if base.color_primary and other.color_primary and \
            other.color_primary in color.suggest_matches(base.color_primary):
        score += 10
        reasons.append(f"{other.color_primary} is a recommended pairing for {base.color_primary}")
    shared_occasions = set(base.occasions) & set(other.occasions)
    if shared_occasions:
        score += 15
        reasons.append("both suit " + ", ".join(sorted(shared_occasions)))
    elif not base.occasions or not other.occasions:
        score += 5
    base_seasons, other_seasons = set(base.seasons), set(other.seasons)
    if "all" in base_seasons or "all" in other_seasons or (base_seasons & other_seasons):
        score += 10
        common = (base_seasons & other_seasons) - {"all"}
        if common:
            reasons.append("same season: " + ", ".join(sorted(common)))
    elif not base_seasons or not other_seasons:
        score += 5
    if other.is_favorite:
        score += 3
        reasons.append("one of your favourites")
    return min(100, round(score)), h["scheme"], reasons


async def matches(session: AsyncSession, owner_id: int, item_id: int, *, limit: int = 20,
                  include_unavailable: bool = False) -> MatchesOut:
    base = await get_own_item(session, owner_id, item_id)
    slot = slot_for(base.category)
    wanted = COMPLEMENT_SLOTS[slot]
    cats = [c for c, (_, s, _) in CATEGORY_DEFINITIONS.items() if s in wanted]
    stmt = _live_items(owner_id).where(WardrobeItem.id != base.id, WardrobeItem.category.in_(cats))
    if not include_unavailable:
        stmt = stmt.where(WardrobeItem.is_available.is_(True))
    candidates = (await session.execute(stmt)).scalars().all()
    scored: list[MatchOut] = []
    for cand in candidates:
        score, scheme, reasons = pair_score(base, cand)
        scored.append(MatchOut(item=item_out(cand), slot=slot_for(cand.category), score=score,
                               harmony_scheme=scheme, reasons=reasons))
    scored.sort(key=lambda m: (-m.score, m.item.id))
    return MatchesOut(item_id=base.id, slot=slot,
                      suggested_colors=color.suggest_matches(base.color_primary) if base.color_primary else [],
                      matches=scored[:limit])


# ------------------------------------------------------------------ collections
async def _get_collection(session: AsyncSession, owner_id: int, collection_id: int) -> WardrobeCollection:
    col = await session.get(WardrobeCollection, collection_id)
    if col is None or col.owner_id != owner_id:
        raise NotFound("Collection not found")
    return col


async def _collection_out(session: AsyncSession, col: WardrobeCollection, *, detail: bool = False
                          ) -> CollectionOut | CollectionDetail:
    items = (await session.execute(
        select(WardrobeItem).join(WardrobeCollectionItem, WardrobeCollectionItem.item_id == WardrobeItem.id)
        .where(WardrobeCollectionItem.collection_id == col.id, WardrobeItem.deleted_at.is_(None))
        .order_by(WardrobeCollectionItem.added_at.desc(), WardrobeItem.id.desc())
    )).scalars().all()
    base = dict(id=col.id, name=col.name, description=col.description, items_count=len(items),
                cover_image_url=(items[0].cutout_url or items[0].image_url) if items else None,
                created_at=col.created_at)
    if detail:
        return CollectionDetail(**base, items=[item_out(i) for i in items])
    return CollectionOut(**base)


async def _name_taken(session: AsyncSession, owner_id: int, name: str, exclude_id: int | None = None) -> bool:
    stmt = select(WardrobeCollection.id).where(WardrobeCollection.owner_id == owner_id,
                                               WardrobeCollection.name == name)
    if exclude_id is not None:
        stmt = stmt.where(WardrobeCollection.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def create_collection(session: AsyncSession, owner_id: int, body: CollectionCreate) -> CollectionOut:
    if await _name_taken(session, owner_id, body.name):
        raise Conflict("You already have a collection with this name", code="collection_exists")
    col = WardrobeCollection(owner_id=owner_id, name=body.name, description=body.description)
    session.add(col)
    await session.flush()
    await session.refresh(col)
    return await _collection_out(session, col)


async def list_collections(session: AsyncSession, owner_id: int) -> list[CollectionOut]:
    cols = (await session.execute(select(WardrobeCollection).where(WardrobeCollection.owner_id == owner_id)
                                  .order_by(WardrobeCollection.created_at.desc()))).scalars().all()
    return [await _collection_out(session, c) for c in cols]


async def get_collection(session: AsyncSession, owner_id: int, collection_id: int) -> CollectionDetail:
    return await _collection_out(session, await _get_collection(session, owner_id, collection_id), detail=True)


async def update_collection(session: AsyncSession, owner_id: int, collection_id: int,
                            body: CollectionUpdate) -> CollectionDetail:
    col = await _get_collection(session, owner_id, collection_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name") and await _name_taken(session, owner_id, changes["name"], exclude_id=col.id):
        raise Conflict("You already have a collection with this name", code="collection_exists")
    if "name" in changes and changes["name"] is None:
        raise BadRequest("'name' cannot be null")
    for k, v in changes.items():
        setattr(col, k, v)
    await session.flush()
    await session.refresh(col)
    return await _collection_out(session, col, detail=True)


async def delete_collection(session: AsyncSession, owner_id: int, collection_id: int) -> None:
    await session.delete(await _get_collection(session, owner_id, collection_id))
    await session.flush()


async def add_collection_items(session: AsyncSession, owner_id: int, collection_id: int,
                               item_ids: list[int]) -> CollectionDetail:
    col = await _get_collection(session, owner_id, collection_id)
    items = await get_own_items(session, owner_id, item_ids)
    await session.execute(pg_insert(WardrobeCollectionItem)
                          .values([{"collection_id": col.id, "item_id": i} for i in items])
                          .on_conflict_do_nothing())
    await session.flush()
    return await _collection_out(session, col, detail=True)


async def remove_collection_item(session: AsyncSession, owner_id: int, collection_id: int, item_id: int) -> None:
    col = await _get_collection(session, owner_id, collection_id)
    res = await session.execute(delete(WardrobeCollectionItem).where(
        WardrobeCollectionItem.collection_id == col.id, WardrobeCollectionItem.item_id == item_id))
    if res.rowcount == 0:
        raise NotFound("Item is not in this collection")
    await session.flush()
