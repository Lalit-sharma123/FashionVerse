"""Outfit studio: outfits built from own wardrobe items, catalogue products or external images; canvas
layouts; server-side auto-collage; colour analysis; comparison; rule-based suggestions; templated
descriptions; publishing/scheduling; collections and ratings.

Visibility: drafts/scheduled and private outfits are owner-only. Published outfits are visible per
`visibility` (public / followers), public ones from private accounts behave like followers-only, and
blocks hide outfits in both directions.
"""

from __future__ import annotations

import asyncio
import io
import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlparse

from fastapi import UploadFile
from PIL import Image
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.follows import Follow
from app.db.models.identity import BlockedUser, UserPrivacySettings
from app.db.models.outfits import Outfit, OutfitCollection, OutfitCollectionItem, OutfitItem, OutfitRating
from app.db.models.wardrobe import WardrobeItem
from app.integrations import storage
from app.schemas.common import Page, PaginationParams
from app.schemas.outfits import (
    AutoCollageRequest,
    Canvas,
    CollectionCreate,
    CollectionUpdate,
    ColorAnalysis,
    CompareOut,
    CompareRequest,
    DescribeOut,
    ItemColor,
    OutfitCollectionDetail,
    OutfitCollectionOut,
    OutfitCreate,
    OutfitEvaluation,
    OutfitItemIn,
    OutfitItemOut,
    OutfitOut,
    OutfitSummary,
    OutfitUpdate,
    PublishRequest,
    RatingIn,
    RatingSummary,
    SuggestionOut,
)
from app.services import color, references
from app.services import wardrobe as wardrobe_svc

log = get_logger(__name__)

COLLAGE_CELL = 400
COLLAGE_PADDING = 24
SLOT_ORDER = ("outerwear", "top", "one_piece", "bottom", "footwear", "bag", "accessory", "other")
_SEASONS_COLD = {"winter", "autumn"}


# ------------------------------------------------------------------ shared helpers
def require_external_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise BadRequest("Image URLs must be absolute http(s) URLs", code="invalid_url")
    return url


def require_own_media_url(url: str, owner_id: int) -> str:
    """Accept only media this platform stored for `owner_id` (keys are `<folder>/<owner_id>/<uuid>.<ext>`)."""
    prefix = storage.public_url("")
    if not url.startswith(prefix):
        raise BadRequest("Images must be uploaded to FashionVerse first", code="invalid_media_url")
    parts = url[len(prefix):].split("/")
    if len(parts) < 3 or parts[1] != str(owner_id) or ".." in parts:
        raise Forbidden("You can only use images you uploaded", code="media_not_owned")
    return url


async def is_blocked_between(session: AsyncSession, a: int, b: int) -> bool:
    row = (await session.execute(select(BlockedUser.blocker_id).where(or_(
        (BlockedUser.blocker_id == a) & (BlockedUser.blocked_id == b),
        (BlockedUser.blocker_id == b) & (BlockedUser.blocked_id == a),
    )).limit(1))).first()
    return row is not None


async def _follows(session: AsyncSession, follower_id: int, followee_id: int) -> bool:
    return (await session.execute(select(Follow.follower_id).where(
        Follow.follower_id == follower_id, Follow.followee_id == followee_id, Follow.status == "accepted"
    ))).first() is not None


async def can_view(session: AsyncSession, outfit: Outfit, viewer_id: int | None) -> bool:
    if outfit.deleted_at is not None:
        return False
    if viewer_id == outfit.owner_id:
        return True
    if outfit.status != "published" or outfit.visibility == "private":
        return False
    if viewer_id is not None and await is_blocked_between(session, viewer_id, outfit.owner_id):
        return False
    private_account = (await session.execute(select(UserPrivacySettings.is_private).where(
        UserPrivacySettings.user_id == outfit.owner_id))).scalar_one_or_none()
    if outfit.visibility == "public" and not private_account:
        return True
    return viewer_id is not None and await _follows(session, viewer_id, outfit.owner_id)


async def get_own_outfit(session: AsyncSession, owner_id: int, outfit_id: int, *, lock: bool = False) -> Outfit:
    stmt = select(Outfit).where(Outfit.id == outfit_id, Outfit.owner_id == owner_id, Outfit.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    outfit = (await session.execute(stmt)).scalar_one_or_none()
    if outfit is None:
        raise NotFound("Outfit not found")
    return outfit


async def get_visible_outfit(session: AsyncSession, outfit_id: int, viewer_id: int | None) -> Outfit:
    outfit = await session.get(Outfit, outfit_id)
    if outfit is None or not await can_view(session, outfit, viewer_id):
        raise NotFound("Outfit not found")
    return outfit


async def outfit_wardrobe_items(session: AsyncSession, outfit_ids: Iterable[int]) -> dict[int, list[WardrobeItem]]:
    """outfit_id -> live wardrobe items used in it (ordered by position)."""
    ids = list(outfit_ids)
    out: dict[int, list[WardrobeItem]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = (await session.execute(
        select(OutfitItem.outfit_id, WardrobeItem).join(WardrobeItem, WardrobeItem.id == OutfitItem.wardrobe_item_id)
        .where(OutfitItem.outfit_id.in_(ids), WardrobeItem.deleted_at.is_(None))
        .order_by(OutfitItem.outfit_id, OutfitItem.position, OutfitItem.id)
    )).all()
    for oid, item in rows:
        out[oid].append(item)
    return out


# ------------------------------------------------------------------ serialisation
async def outfits_out(session: AsyncSession, outfits: list[Outfit], viewer_id: int | None) -> list[OutfitOut]:
    if not outfits:
        return []
    ids = [o.id for o in outfits]
    rows = (await session.execute(
        select(OutfitItem, WardrobeItem).outerjoin(WardrobeItem, WardrobeItem.id == OutfitItem.wardrobe_item_id)
        .where(OutfitItem.outfit_id.in_(ids)).order_by(OutfitItem.outfit_id, OutfitItem.position, OutfitItem.id)
    )).all()
    by_outfit: dict[int, list[OutfitItemOut]] = {i: [] for i in ids}
    owners = {o.id: o.owner_id for o in outfits}
    for oi, wi in rows:
        live = wi if wi is not None and wi.deleted_at is None else None
        by_outfit[oi.outfit_id].append(OutfitItemOut(
            id=oi.id, wardrobe_item_id=oi.wardrobe_item_id, product_id=oi.product_id, image_url=oi.image_url,
            slot=oi.slot, position=oi.position, category=live.category if live else None,
            preview_url=(live.cutout_url or live.image_url) if live else oi.image_url,
            wardrobe_item=wardrobe_svc.item_out(live) if live and viewer_id == owners[oi.outfit_id] else None,
        ))
    result = []
    for o in outfits:
        data = {c.key: getattr(o, c.key) for c in Outfit.__mapper__.column_attrs if c.key != "cover_key"}
        result.append(OutfitOut.model_validate({**data, "items": by_outfit[o.id]}))
    return result


async def outfit_out(session: AsyncSession, outfit: Outfit, viewer_id: int | None) -> OutfitOut:
    return (await outfits_out(session, [outfit], viewer_id))[0]


# ------------------------------------------------------------------ create / update
async def _validate_items(session: AsyncSession, owner_id: int, items: list[OutfitItemIn]) -> list[OutfitItem]:
    wardrobe_ids = [i.wardrobe_item_id for i in items if i.wardrobe_item_id is not None]
    if len(wardrobe_ids) != len(set(wardrobe_ids)):
        raise BadRequest("The same wardrobe item is listed twice")
    owned = await wardrobe_svc.get_own_items(session, owner_id, wardrobe_ids)
    await references.require_live_products(session, [i.product_id for i in items if i.product_id is not None])
    rows: list[OutfitItem] = []
    for idx, it in enumerate(items):
        slot = it.slot
        if it.wardrobe_item_id is not None and slot is None:
            slot = wardrobe_svc.slot_for(owned[it.wardrobe_item_id].category)
        if it.image_url is not None:
            require_external_url(it.image_url)
        rows.append(OutfitItem(wardrobe_item_id=it.wardrobe_item_id, product_id=it.product_id, image_url=it.image_url,
                               slot=slot, position=it.position if it.position is not None else idx))
    return rows


async def _validate_canvas(session: AsyncSession, owner_id: int, canvas: Canvas) -> dict:
    refs = [e.ref_id for e in canvas.elements if e.kind == "wardrobe_item" and e.ref_id is not None]
    await wardrobe_svc.get_own_items(session, owner_id, refs)
    for e in canvas.elements:
        if e.image_url:
            require_external_url(e.image_url)
    if not canvas.background.startswith("#"):
        require_external_url(canvas.background)
    return canvas.model_dump(mode="json", exclude_none=True)


async def _replace_items(session: AsyncSession, outfit: Outfit, rows: list[OutfitItem]) -> None:
    await session.execute(delete(OutfitItem).where(OutfitItem.outfit_id == outfit.id))
    for r in rows:
        r.outfit_id = outfit.id
        session.add(r)


async def create_outfit(session: AsyncSession, owner_id: int, body: OutfitCreate, *, source: str = "manual") -> Outfit:
    rows = await _validate_items(session, owner_id, body.items or [])
    canvas = await _validate_canvas(session, owner_id, body.canvas) if body.canvas else {}
    outfit = Outfit(owner_id=owner_id, title=body.title, description=body.description, occasion=body.occasion,
                    season=body.season, style_tags=list(body.style_tags or []), canvas=canvas, status="draft",
                    visibility="private", source=source)
    session.add(outfit)
    await session.flush()
    await _replace_items(session, outfit, rows)
    await session.flush()
    return outfit


async def update_outfit(session: AsyncSession, owner_id: int, outfit_id: int, body: OutfitUpdate) -> Outfit:
    outfit = await get_own_outfit(session, owner_id, outfit_id, lock=True)
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and not changes["title"]:
        raise BadRequest("'title' cannot be empty")
    if "items" in changes:
        await _replace_items(session, outfit, await _validate_items(session, owner_id, body.items or []))
    if "canvas" in changes:
        outfit.canvas = await _validate_canvas(session, owner_id, body.canvas) if body.canvas else {}
    for key in ("title", "description", "occasion", "season"):
        if key in changes:
            setattr(outfit, key, changes[key])
    if "style_tags" in changes:
        outfit.style_tags = list(body.style_tags or [])
    await session.flush()
    return outfit


async def delete_outfit(session: AsyncSession, owner_id: int, outfit_id: int) -> None:
    outfit = await get_own_outfit(session, owner_id, outfit_id, lock=True)
    outfit.deleted_at = utcnow()
    await session.execute(delete(OutfitCollectionItem).where(OutfitCollectionItem.outfit_id == outfit.id))
    await session.flush()


async def list_outfits(session: AsyncSession, owner_id: int, page: PaginationParams, *, status: str | None = None,
                       occasion: str | None = None, season: str | None = None) -> Page[OutfitOut]:
    stmt = select(Outfit).where(Outfit.owner_id == owner_id, Outfit.deleted_at.is_(None))
    if status:
        stmt = stmt.where(Outfit.status == status)
    if occasion:
        stmt = stmt.where(Outfit.occasion == occasion.lower())
    if season:
        stmt = stmt.where(Outfit.season == season)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = list((await session.execute(stmt.order_by(Outfit.created_at.desc(), Outfit.id.desc())
                                       .limit(page.limit).offset(page.offset))).scalars())
    return Page[OutfitOut](items=await outfits_out(session, rows, owner_id), total=total, limit=page.limit,
                           offset=page.offset)


async def upload_cover(session: AsyncSession, owner_id: int, outfit_id: int, upload: UploadFile) -> Outfit:
    outfit = await get_own_outfit(session, owner_id, outfit_id, lock=True)
    stored = await storage.save_image(upload, folder="outfits", owner_id=owner_id)
    old_key = outfit.cover_key
    outfit.cover_url, outfit.cover_key = stored.url, stored.key
    await session.flush()
    if old_key:
        try:
            await storage.delete(old_key)
        except Exception:
            log.warning("outfit_cover_delete_failed", key=old_key)
    return outfit


# ------------------------------------------------------------------ auto collage
def render_collage(images: list[bytes | None]) -> tuple[bytes, list[tuple[int, int, int, int]], int, int]:
    """Grid collage on white. Returns (jpeg bytes, per-image boxes (x, y, w, h), width, height)."""
    n = len(images)
    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    width, height = cols * COLLAGE_CELL, rows * COLLAGE_CELL
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    boxes: list[tuple[int, int, int, int]] = []
    inner = COLLAGE_CELL - 2 * COLLAGE_PADDING
    for idx, data in enumerate(images):
        cx, cy = (idx % cols) * COLLAGE_CELL, (idx // cols) * COLLAGE_CELL
        if data is None:
            boxes.append((cx + COLLAGE_PADDING, cy + COLLAGE_PADDING, inner, inner))
            continue
        with Image.open(io.BytesIO(data)) as src:
            img = src.convert("RGBA")
        img.thumbnail((inner, inner))
        x = cx + (COLLAGE_CELL - img.width) // 2
        y = cy + (COLLAGE_CELL - img.height) // 2
        canvas.paste(img, (x, y), img)
        boxes.append((x, y, img.width, img.height))
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue(), boxes, width, height


async def auto_collage(session: AsyncSession, owner_id: int, body: AutoCollageRequest) -> Outfit:
    if len(set(body.item_ids)) != len(body.item_ids):
        raise BadRequest("The same wardrobe item is listed twice")
    items_by_id = await wardrobe_svc.get_own_items(session, owner_id, body.item_ids)
    items = sorted((items_by_id[i] for i in body.item_ids),
                   key=lambda it: SLOT_ORDER.index(wardrobe_svc.slot_for(it.category)))
    blobs: list[bytes | None] = []
    for it in items:
        key = it.cutout_key or it.image_key
        if not key:
            raise BadRequest(f"Item {it.id} has no image", code="item_without_image")
        try:
            blobs.append(await storage.read_bytes(key))
        except Exception as exc:
            raise BadRequest(f"Image for item {it.id} is unavailable", code="item_image_missing") from exc
    try:
        jpeg, boxes, width, height = await asyncio.to_thread(render_collage, blobs)
    except (OSError, Image.DecompressionBombError) as exc:
        raise BadRequest("Could not render the collage from these images", code="collage_failed") from exc
    stored = await storage.save_bytes_image(jpeg, folder="outfits", owner_id=owner_id)
    canvas = {"width": width, "height": height, "background": "#ffffff", "elements": [
        {"element_id": f"item-{it.id}", "kind": "wardrobe_item", "ref_id": it.id, "x": x, "y": y, "w": w, "h": h,
         "rotation": 0, "z": idx}
        for idx, (it, (x, y, w, h)) in enumerate(zip(items, boxes, strict=True))
    ]}
    title = body.title or f"{(body.occasion or 'Everyday').title()} look"
    outfit = Outfit(owner_id=owner_id, title=title, occasion=body.occasion.lower() if body.occasion else None,
                    season=body.season, style_tags=[], canvas=canvas, cover_url=stored.url, cover_key=stored.key,
                    status="draft", visibility="private", source="auto_collage")
    session.add(outfit)
    await session.flush()
    for idx, it in enumerate(items):
        session.add(OutfitItem(outfit_id=outfit.id, wardrobe_item_id=it.id, slot=wardrobe_svc.slot_for(it.category),
                               position=idx))
    await session.flush()
    return outfit


# ------------------------------------------------------------------ analysis
def _palette(items: list[WardrobeItem]) -> list[str]:
    return [i.color_primary for i in items if i.color_primary]


def slot_coverage(slots: set[str]) -> tuple[int, list[str]]:
    missing: list[str] = []
    score = 0
    if "one_piece" in slots or {"top", "bottom"} <= slots:
        score += 60
    elif "top" in slots or "bottom" in slots:
        score += 30
        missing.append("bottom" if "top" in slots else "top")
    else:
        missing.extend(["top", "bottom"])
    if "footwear" in slots:
        score += 30
    else:
        missing.append("footwear")
    if slots & {"outerwear", "bag", "accessory"}:
        score += 10
    return score, missing


def _fit(items: list[WardrobeItem], attr: str, wanted: str | None) -> int | None:
    if not wanted or not items:
        return None
    total = 0.0
    for it in items:
        values = set(getattr(it, attr))
        if wanted in values or "all" in values:
            total += 1
        elif not values:
            total += 0.5
    return round(100 * total / len(items))


async def color_analysis(session: AsyncSession, outfit_id: int, viewer_id: int) -> ColorAnalysis:
    outfit = await get_visible_outfit(session, outfit_id, viewer_id)
    items = (await outfit_wardrobe_items(session, [outfit.id]))[outfit.id]
    palette = _palette(items)
    h = color.harmony(palette)
    accents: list[str] = []
    if palette:
        dominant = Counter(palette).most_common(1)[0][0]
        accents = [c for c in color.suggest_matches(dominant) if c not in palette][:5]
    return ColorAnalysis(
        outfit_id=outfit.id, palette=list(dict.fromkeys(palette)), score=h["score"], scheme=h["scheme"], tip=h["tip"],
        items=[ItemColor(item_id=i.id, name=i.name, slot=wardrobe_svc.slot_for(i.category),
                         color_primary=i.color_primary, colors=i.colors) for i in items],
        suggested_accents=accents,
    )


def evaluate(outfit: Outfit, items: list[WardrobeItem], extra_slots: set[str], occasion: str | None,
             season: str | None) -> OutfitEvaluation:
    h = color.harmony(_palette(items))
    slots = {wardrobe_svc.slot_for(i.category) for i in items} | extra_slots
    coverage, missing = slot_coverage(slots)
    occ = _fit(items, "occasions", occasion or outfit.occasion)
    sea = _fit(items, "seasons", season or outfit.season)
    fits = [f for f in (occ, sea) if f is not None]
    if fits:
        total = 0.5 * h["score"] + 0.3 * coverage + 0.2 * (sum(fits) / len(fits))
    else:
        total = 0.6 * h["score"] + 0.4 * coverage
    return OutfitEvaluation(outfit_id=outfit.id, title=outfit.title, harmony_score=h["score"],
                            harmony_scheme=h["scheme"], slots_covered=[s for s in SLOT_ORDER if s in slots],
                            missing_slots=missing, coverage_score=coverage, occasion_fit=occ, season_fit=sea,
                            total_score=round(total))


async def compare(session: AsyncSession, viewer_id: int, body: CompareRequest) -> CompareOut:
    if body.outfit_a == body.outfit_b:
        raise BadRequest("Pick two different outfits")
    a = await get_visible_outfit(session, body.outfit_a, viewer_id)
    b = await get_visible_outfit(session, body.outfit_b, viewer_id)
    items = await outfit_wardrobe_items(session, [a.id, b.id])
    extra = dict((await session.execute(
        select(OutfitItem.outfit_id, func.array_agg(OutfitItem.slot))
        .where(OutfitItem.outfit_id.in_([a.id, b.id]), OutfitItem.wardrobe_item_id.is_(None),
               OutfitItem.slot.is_not(None))
        .group_by(OutfitItem.outfit_id)
    )).all())
    occasion = body.occasion.lower() if body.occasion else None
    ea = evaluate(a, items[a.id], set(extra.get(a.id) or []), occasion, body.season)
    eb = evaluate(b, items[b.id], set(extra.get(b.id) or []), occasion, body.season)
    shared = sorted({i.id for i in items[a.id]} & {i.id for i in items[b.id]})
    if abs(ea.total_score - eb.total_score) < 3:
        winner = None
        rec = "Both outfits score about the same; pick based on comfort and mood."
    else:
        best, other = (ea, eb) if ea.total_score > eb.total_score else (eb, ea)
        winner = best.outfit_id
        why = []
        if best.harmony_score > other.harmony_score:
            why.append(f"better colour harmony ({best.harmony_scheme})")
        if best.coverage_score > other.coverage_score:
            why.append("a more complete look")
        if (best.occasion_fit or 0) > (other.occasion_fit or 0):
            why.append(f"a closer fit for {occasion or 'the occasion'}")
        if (best.season_fit or 0) > (other.season_fit or 0):
            why.append("better suited to the season")
        rec = f"Go with '{best.title}'" + (": " + ", ".join(why) + "." if why else ".")
        if other.missing_slots:
            rec += f" '{other.title}' is missing {', '.join(other.missing_slots)}."
    return CompareOut(outfit_a=ea, outfit_b=eb, shared_item_ids=shared, winner_outfit_id=winner, recommendation=rec)


# ------------------------------------------------------------------ rule-based suggestions
@dataclass
class Combination:
    items: list[WardrobeItem]
    score: int
    scheme: str
    reasons: list[str] = field(default_factory=list)


def _matches_occasion(item: WardrobeItem, occasion: str | None) -> bool:
    return not occasion or not item.occasions or occasion in item.occasions


def _matches_season(item: WardrobeItem, season: str | None) -> bool:
    return not season or not item.seasons or season in item.seasons or "all" in item.seasons


def _relevance(item: WardrobeItem, occasion: str | None) -> tuple:
    return (occasion in item.occasions if occasion else False, item.is_favorite, item.wear_count, -item.id)


def _best_addition(base: list[WardrobeItem], options: list[WardrobeItem]) -> tuple[WardrobeItem | None, int]:
    best, best_score = None, -1
    palette = _palette(base)
    for opt in options:
        s = color.harmony(palette + _palette([opt]))["score"]
        if s > best_score:
            best, best_score = opt, s
    return best, best_score


def build_combinations(
    items: list[WardrobeItem], *, occasion: str | None = None, season: str | None = None,
    require_outerwear: bool = False, exclude_outerwear: bool = False, avoid_materials: Iterable[str] = (),
    limit: int = 5, max_uses_per_item: int = 2,
) -> list[Combination]:
    """Assemble outfits (top+bottom or one-piece, footwear, optional layers) ranked by harmony and fit."""
    avoid = [m.lower() for m in avoid_materials]
    pool = [i for i in items if i.is_available and i.deleted_at is None and _matches_occasion(i, occasion)
            and _matches_season(i, season)
            and not (i.material and any(a in i.material.lower() for a in avoid))]
    slots: dict[str, list[WardrobeItem]] = {}
    for it in sorted(pool, key=lambda i: _relevance(i, occasion), reverse=True):
        slots.setdefault(wardrobe_svc.slot_for(it.category), []).append(it)
    bases: list[list[WardrobeItem]] = [[t, b] for t in slots.get("top", [])[:8] for b in slots.get("bottom", [])[:8]]
    bases += [[op] for op in slots.get("one_piece", [])[:8]]
    combos: list[Combination] = []
    for base in bases:
        look = list(base)
        reasons: list[str] = []
        shoe, _ = _best_addition(look, slots.get("footwear", []))
        if shoe is not None:
            look.append(shoe)
        outer_opts = [] if exclude_outerwear else slots.get("outerwear", [])
        if require_outerwear:
            outer, _ = _best_addition(look, outer_opts)
            if outer is None:
                continue
            look.append(outer)
            reasons.append("layered for the cold")
        elif outer_opts and season in _SEASONS_COLD:
            outer, s = _best_addition(look, outer_opts)
            if outer is not None and s >= 75:
                look.append(outer)
        for slot in ("bag", "accessory"):
            extra, s = _best_addition(look, slots.get(slot, []))
            if extra is not None and s >= 75:
                look.append(extra)
        h = color.harmony(_palette(look))
        score = h["score"] * 0.7
        if occasion:
            exact = sum(1 for i in look if occasion in i.occasions)
            score += 20 * exact / len(look)
            if exact:
                reasons.append(f"{exact} piece(s) tagged for {occasion}")
        else:
            score += 10
        score += 10 if shoe is not None else 0
        favs = sum(1 for i in look if i.is_favorite)
        if favs:
            score += min(5, 2 * favs)
            reasons.append("includes your favourites")
        reasons.insert(0, f"{h['scheme'].replace('-', ' ')} palette: {h['tip']}")
        if shoe is None:
            reasons.append("add footwear to finish the look")
        combos.append(Combination(items=look, score=min(100, round(score)), scheme=h["scheme"], reasons=reasons))
    combos.sort(key=lambda c: (-c.score, [i.id for i in c.items]))
    chosen: list[Combination] = []
    uses: Counter[int] = Counter()
    for c in combos:
        core = [i for i in c.items if wardrobe_svc.slot_for(i.category) in ("top", "bottom", "one_piece")]
        if any(uses[i.id] >= max_uses_per_item for i in core):
            continue
        chosen.append(c)
        uses.update(i.id for i in core)
        if len(chosen) >= limit:
            break
    return chosen


def combination_out(c: Combination) -> SuggestionOut:
    return SuggestionOut(items=[wardrobe_svc.item_out(i) for i in c.items],
                         slots={wardrobe_svc.slot_for(i.category): i.id for i in c.items}, score=c.score,
                         harmony_scheme=c.scheme, reasons=c.reasons)


async def available_items(session: AsyncSession, owner_id: int) -> list[WardrobeItem]:
    return list((await session.execute(select(WardrobeItem).where(
        WardrobeItem.owner_id == owner_id, WardrobeItem.deleted_at.is_(None), WardrobeItem.is_available.is_(True)
    ))).scalars())


async def suggestions(session: AsyncSession, owner_id: int, *, occasion: str | None, season: str | None,
                      limit: int = 5) -> list[SuggestionOut]:
    items = await available_items(session, owner_id)
    combos = build_combinations(items, occasion=occasion.lower() if occasion else None, season=season, limit=limit)
    return [combination_out(c) for c in combos]


# ------------------------------------------------------------------ description
def compose_description(outfit: Outfit, items: list[WardrobeItem]) -> str:
    if not items:
        return f"{outfit.title}: a look in the making. Add pieces from your wardrobe to complete it."
    pieces = []
    for it in sorted(items, key=lambda i: SLOT_ORDER.index(wardrobe_svc.slot_for(i.category))):
        noun = (it.subcategory or wardrobe_svc.label_for(it.category)).lower()
        detail = " ".join(x for x in (it.color_primary, (it.pattern or "") if it.pattern != "solid" else "",
                                      noun) if x)
        if it.brand_name:
            detail += f" from {it.brand_name}"
        pieces.append(detail)
    listing = pieces[0] if len(pieces) == 1 else ", ".join(pieces[:-1]) + f" and {pieces[-1]}"
    h = color.harmony(_palette(items))
    setting = " ".join(x for x in (outfit.season, outfit.occasion) if x)
    opener = f"A {setting} look" if setting else "An easy look"
    text = f"{opener} pairing {listing}. {h['tip']}"
    if outfit.style_tags:
        text += " Style: " + ", ".join(f"#{t.replace(' ', '')}" for t in outfit.style_tags[:5]) + "."
    return text


async def describe(session: AsyncSession, owner_id: int, outfit_id: int, *, save: bool) -> DescribeOut:
    outfit = await get_own_outfit(session, owner_id, outfit_id, lock=save)
    items = (await outfit_wardrobe_items(session, [outfit.id]))[outfit.id]
    text = compose_description(outfit, items)
    if save:
        outfit.description = text
        await session.flush()
    return DescribeOut(outfit_id=outfit.id, description=text, saved=save)


# ------------------------------------------------------------------ publishing
async def publish(session: AsyncSession, owner_id: int, outfit_id: int, body: PublishRequest) -> Outfit:
    outfit = await get_own_outfit(session, owner_id, outfit_id, lock=True)
    has_items = (await session.execute(select(OutfitItem.id).where(OutfitItem.outfit_id == outfit.id).limit(1))).first()
    if not has_items and not outfit.cover_url:
        raise BadRequest("Add items or a cover image before publishing", code="outfit_empty")
    outfit.visibility = body.visibility
    now = utcnow()
    if body.scheduled_at is not None and body.scheduled_at > now:
        outfit.status, outfit.scheduled_at, outfit.published_at = "scheduled", body.scheduled_at, None
    else:
        outfit.status, outfit.scheduled_at = "published", None
        outfit.published_at = outfit.published_at or now
    await session.flush()
    return outfit


async def unpublish(session: AsyncSession, owner_id: int, outfit_id: int) -> Outfit:
    outfit = await get_own_outfit(session, owner_id, outfit_id, lock=True)
    outfit.status, outfit.visibility, outfit.scheduled_at = "draft", "private", None
    await session.flush()
    return outfit


async def publish_due_outfits(session: AsyncSession, now: datetime | None = None) -> int:
    """Scheduler: flip scheduled outfits whose time has come to published. Returns the count."""
    now = now or utcnow()
    rows = (await session.execute(
        select(Outfit).where(Outfit.status == "scheduled", Outfit.scheduled_at <= now, Outfit.deleted_at.is_(None))
        .with_for_update(skip_locked=True)
    )).scalars().all()
    for o in rows:
        o.status, o.published_at = "published", o.scheduled_at
    await session.flush()
    return len(rows)


# ------------------------------------------------------------------ ratings
async def rate(session: AsyncSession, user_id: int, outfit_id: int, body: RatingIn) -> RatingSummary:
    outfit = await get_visible_outfit(session, outfit_id, user_id)
    if outfit.owner_id == user_id:
        raise Forbidden("You cannot rate your own outfit", code="own_outfit")
    if outfit.status != "published" or outfit.visibility != "public":
        raise Forbidden("Only public outfits can be rated", code="not_public")
    stmt = pg_insert(OutfitRating).values(outfit_id=outfit.id, user_id=user_id, rating=body.rating,
                                          feedback=body.feedback)
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["outfit_id", "user_id"],
        set_={"rating": stmt.excluded.rating, "feedback": stmt.excluded.feedback, "updated_at": func.now()}))
    await session.flush()
    return await rating_summary(session, outfit.id, user_id, check=False)


async def rating_summary(session: AsyncSession, outfit_id: int, viewer_id: int | None, *,
                         check: bool = True) -> RatingSummary:
    if check:
        await get_visible_outfit(session, outfit_id, viewer_id)
    rows = (await session.execute(select(OutfitRating.rating, func.count()).where(OutfitRating.outfit_id == outfit_id)
                                  .group_by(OutfitRating.rating))).all()
    dist = {str(r): 0 for r in range(1, 6)}
    total = 0
    weighted = 0
    for rating, n in rows:
        dist[str(rating)] = n
        total += n
        weighted += rating * n
    mine = None
    if viewer_id is not None:
        mine = (await session.execute(select(OutfitRating.rating).where(
            OutfitRating.outfit_id == outfit_id, OutfitRating.user_id == viewer_id))).scalar_one_or_none()
    return RatingSummary(outfit_id=outfit_id, average=round(weighted / total, 2) if total else None, count=total,
                         distribution=dist, my_rating=mine)


# ------------------------------------------------------------------ collections
async def _get_collection(session: AsyncSession, owner_id: int, collection_id: int) -> OutfitCollection:
    col = await session.get(OutfitCollection, collection_id)
    if col is None or col.owner_id != owner_id:
        raise NotFound("Collection not found")
    return col


async def _collection_out(session: AsyncSession, col: OutfitCollection, *, detail: bool = False
                          ) -> OutfitCollectionOut | OutfitCollectionDetail:
    outfits = (await session.execute(
        select(Outfit).join(OutfitCollectionItem, OutfitCollectionItem.outfit_id == Outfit.id)
        .where(OutfitCollectionItem.collection_id == col.id, Outfit.deleted_at.is_(None))
        .order_by(OutfitCollectionItem.added_at.desc(), Outfit.id.desc())
    )).scalars().all()
    base = dict(id=col.id, name=col.name, description=col.description, outfits_count=len(outfits),
                created_at=col.created_at)
    if detail:
        return OutfitCollectionDetail(**base, outfits=[OutfitSummary.model_validate(o) for o in outfits])
    return OutfitCollectionOut(**base)


async def _collection_name_taken(session: AsyncSession, owner_id: int, name: str, exclude: int | None = None) -> bool:
    stmt = select(OutfitCollection.id).where(OutfitCollection.owner_id == owner_id, OutfitCollection.name == name)
    if exclude is not None:
        stmt = stmt.where(OutfitCollection.id != exclude)
    return (await session.execute(stmt)).first() is not None


async def create_collection(session: AsyncSession, owner_id: int, body: CollectionCreate) -> OutfitCollectionOut:
    if await _collection_name_taken(session, owner_id, body.name):
        raise Conflict("You already have a collection with this name", code="collection_exists")
    col = OutfitCollection(owner_id=owner_id, name=body.name, description=body.description)
    session.add(col)
    await session.flush()
    await session.refresh(col)
    return await _collection_out(session, col)


async def list_collections(session: AsyncSession, owner_id: int) -> list[OutfitCollectionOut]:
    cols = (await session.execute(select(OutfitCollection).where(OutfitCollection.owner_id == owner_id)
                                  .order_by(OutfitCollection.created_at.desc()))).scalars().all()
    return [await _collection_out(session, c) for c in cols]


async def get_collection(session: AsyncSession, owner_id: int, collection_id: int) -> OutfitCollectionDetail:
    return await _collection_out(session, await _get_collection(session, owner_id, collection_id), detail=True)


async def update_collection(session: AsyncSession, owner_id: int, collection_id: int,
                            body: CollectionUpdate) -> OutfitCollectionDetail:
    col = await _get_collection(session, owner_id, collection_id)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        if not changes["name"]:
            raise BadRequest("'name' cannot be empty")
        if await _collection_name_taken(session, owner_id, changes["name"], exclude=col.id):
            raise Conflict("You already have a collection with this name", code="collection_exists")
    for k, v in changes.items():
        setattr(col, k, v)
    await session.flush()
    await session.refresh(col)
    return await _collection_out(session, col, detail=True)


async def delete_collection(session: AsyncSession, owner_id: int, collection_id: int) -> None:
    await session.delete(await _get_collection(session, owner_id, collection_id))
    await session.flush()


async def add_to_collection(session: AsyncSession, owner_id: int, collection_id: int,
                            outfit_ids: list[int]) -> OutfitCollectionDetail:
    col = await _get_collection(session, owner_id, collection_id)
    ids = list(dict.fromkeys(outfit_ids))
    owned = set((await session.execute(select(Outfit.id).where(
        Outfit.id.in_(ids), Outfit.owner_id == owner_id, Outfit.deleted_at.is_(None)))).scalars())
    missing = [i for i in ids if i not in owned]
    if missing:
        raise NotFound("Some outfits were not found", details={"outfit_ids": missing})
    await session.execute(pg_insert(OutfitCollectionItem)
                          .values([{"collection_id": col.id, "outfit_id": i} for i in ids]).on_conflict_do_nothing())
    await session.flush()
    return await _collection_out(session, col, detail=True)


async def remove_from_collection(session: AsyncSession, owner_id: int, collection_id: int, outfit_id: int) -> None:
    col = await _get_collection(session, owner_id, collection_id)
    res = await session.execute(delete(OutfitCollectionItem).where(
        OutfitCollectionItem.collection_id == col.id, OutfitCollectionItem.outfit_id == outfit_id))
    if res.rowcount == 0:
        raise NotFound("Outfit is not in this collection")
    await session.flush()
