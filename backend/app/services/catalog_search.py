"""Product discovery: full-text search with filters, autocomplete, trending, attribute similarity and
personalised recommendations.

Full-text search uses the generated `products.search_vector` (GIN-indexed) with `websearch_to_tsquery`,
so shoppers can type natural queries ("red floral dress -maxi", "\"linen shirt\""). A case-insensitive
name match is OR-ed in so partial words still find products.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import Select, case, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow
from app.db.models.business import BrandProfile
from app.db.models.commerce import Product, ProductClick, Wishlist
from app.db.models.identity import UserPreferences
from app.schemas.common import PaginationParams
from app.services.platform_settings import get_setting
from app.services.products import get_visible_product, visible_conditions

_ENGLISH = literal_column("'english'::regconfig")
_WORD_RE = re.compile(r"\w+", re.UNICODE)

# Similarity / recommendation scoring weights (algorithm constants, not business settings).
PRICE_BAND_BPS = 4000  # ±40% of the reference price
SIMILAR_CANDIDATES = 300
TRENDING_WISHLIST_WEIGHT = 2


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _popularity():
    return Product.click_count + 3 * Product.wishlist_count


@dataclass
class SearchFilters:
    q: str | None = None
    category: str | None = None
    subcategory: str | None = None
    gender: str | None = None
    brand_id: int | None = None
    merchant_id: int | None = None
    color: str | None = None
    size: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    availability: str | None = None
    on_sale: bool | None = None
    sort: str = "relevance"


async def search_products(session: AsyncSession, f: SearchFilters, page: PaginationParams
                          ) -> tuple[list[Product], int]:
    where = visible_conditions()
    rank = None
    q = (f.q or "").strip()
    if q:
        tsq = func.websearch_to_tsquery(_ENGLISH, q)
        name_match = Product.name.ilike(f"%{_like_escape(q)}%", escape="\\")
        where.append(or_(Product.search_vector.op("@@")(tsq), name_match))
        rank = func.ts_rank_cd(Product.search_vector, tsq) + case((name_match, 0.5), else_=0.0)
    if f.category:
        where.append(Product.category == f.category.strip().lower())
    if f.subcategory:
        where.append(Product.subcategory == f.subcategory.strip().lower())
    if f.gender:
        where.append(or_(Product.gender == f.gender, Product.gender == "unisex") if f.gender in ("women", "men")
                     else Product.gender == f.gender)
    if f.brand_id is not None:
        where.append(Product.brand_id == f.brand_id)
    if f.merchant_id is not None:
        where.append(Product.merchant_id == f.merchant_id)
    if f.color:
        where.append(Product.colors.contains([f.color.strip().lower()]))
    if f.size:
        where.append(Product.sizes.contains([f.size.strip().upper()]))
    if f.min_price is not None:
        where.append(Product.price_paise >= f.min_price)
    if f.max_price is not None:
        where.append(Product.price_paise <= f.max_price)
    if f.availability:
        where.append(Product.availability == f.availability)
    if f.on_sale is True:
        where.append(Product.compare_at_price_paise > Product.price_paise)
    elif f.on_sale is False:
        where.append(or_(Product.compare_at_price_paise.is_(None),
                         Product.compare_at_price_paise <= Product.price_paise))

    sort = f.sort if (f.sort != "relevance" or rank is not None) else "popular"
    order_by: list[Any]
    if sort == "relevance":
        order_by = [rank.desc(), _popularity().desc()]  # type: ignore[union-attr]
    elif sort == "price_asc":
        order_by = [Product.price_paise.asc()]
    elif sort == "price_desc":
        order_by = [Product.price_paise.desc()]
    elif sort == "newest":
        order_by = [Product.created_at.desc()]
    elif sort == "rating":
        order_by = [Product.rating_avg.desc().nulls_last(), Product.rating_count.desc()]
    else:
        order_by = [_popularity().desc(), Product.created_at.desc()]
    order_by.append(Product.id.desc())

    total = (await session.execute(select(func.count()).select_from(Product).where(*where))).scalar_one()
    items = (await session.execute(
        select(Product).where(*where).order_by(*order_by).limit(page.limit).offset(page.offset)
    )).scalars().all()
    return list(items), total


async def autocomplete(session: AsyncSession, q: str, limit: int = 8) -> dict[str, Any]:
    tokens = _WORD_RE.findall(q.lower())[:6]
    if not tokens:
        return {"products": [], "categories": [], "brands": []}
    prefix = " & ".join(f"{t}:*" for t in tokens)
    tsq = func.to_tsquery(_ENGLISH, prefix)
    text_q = " ".join(tokens)
    like = f"{_like_escape(text_q)}%"
    name_prefix = Product.name.ilike(like, escape="\\")
    rows = (await session.execute(
        select(Product.id, Product.name, Product.slug, Product.image_urls, Product.price_paise)
        .where(*visible_conditions(), or_(Product.search_vector.op("@@")(tsq), name_prefix))
        .order_by(name_prefix.desc(), func.ts_rank_cd(Product.search_vector, tsq).desc(), _popularity().desc(),
                  Product.id.desc())
        .limit(limit)
    )).all()
    categories = (await session.execute(
        select(Product.category).where(*visible_conditions(), Product.category.ilike(like, escape="\\"))
        .group_by(Product.category).order_by(func.count().desc()).limit(5)
    )).scalars().all()
    brands = (await session.execute(
        select(BrandProfile).where(BrandProfile.deleted_at.is_(None),
                                   BrandProfile.name.ilike(f"%{_like_escape(text_q)}%", escape="\\"))
        .order_by(BrandProfile.is_verified.desc(), BrandProfile.followers_count.desc()).limit(5)
    )).scalars().all()
    return {
        "products": [{"id": r.id, "name": r.name, "slug": r.slug, "image_url": r.image_urls[0] if r.image_urls
                      else None, "price_paise": r.price_paise} for r in rows],
        "categories": list(categories),
        "brands": brands,
    }


# ---------------------------------------------------------------- trending
async def trending(session: AsyncSession, limit: int = 20, category: str | None = None
                   ) -> list[tuple[Product, float]]:
    days = int(await get_setting(session, "products.trending_window_days"))
    since = utcnow() - timedelta(days=days)
    clicks = (
        select(ProductClick.product_id.label("pid"), func.count().label("n"))
        .where(ProductClick.created_at >= since, ProductClick.is_unique.is_(True),
               ProductClick.is_suspected_fraud.is_(False))
        .group_by(ProductClick.product_id).subquery()
    )
    wishes = (
        select(Wishlist.product_id.label("pid"), func.count().label("n"))
        .where(Wishlist.created_at >= since).group_by(Wishlist.product_id).subquery()
    )
    score = func.coalesce(clicks.c.n, 0) + TRENDING_WISHLIST_WEIGHT * func.coalesce(wishes.c.n, 0)
    where = visible_conditions()
    if category:
        where.append(Product.category == category.strip().lower())
    stmt: Select = (
        select(Product, score.label("score"))
        .outerjoin(clicks, clicks.c.pid == Product.id).outerjoin(wishes, wishes.c.pid == Product.id)
        .where(*where, score > 0).order_by(score.desc(), Product.created_at.desc(), Product.id.desc()).limit(limit)
    )
    ranked = [(p, float(s)) for p, s in (await session.execute(stmt)).all()]
    if len(ranked) < limit:
        # Top up with all-time popular products so the shelf is never empty.
        seen = [p.id for p, _ in ranked]
        filler = (await session.execute(
            select(Product).where(*where, Product.id.not_in(seen) if seen else True)
            .order_by(_popularity().desc(), Product.created_at.desc(), Product.id.desc()).limit(limit - len(ranked))
        )).scalars().all()
        ranked.extend((p, 0.0) for p in filler)
    return ranked


# ---------------------------------------------------------------- similar
def _price_band(price: int) -> tuple[int, int]:
    return price * (10_000 - PRICE_BAND_BPS) // 10_000, price * (10_000 + PRICE_BAND_BPS) // 10_000


def similarity(target: Product, other: Product) -> tuple[float, list[str]]:
    score, reasons = 2.0, ["same_category"]
    if target.subcategory and other.subcategory == target.subcategory:
        score += 3
        reasons.append("same_subcategory")
    shared = sorted(set(target.colors) & set(other.colors))
    if shared:
        score += min(len(shared), 2)
        reasons.append("shared_colors:" + ",".join(shared))
    lo, hi = _price_band(target.price_paise)
    if lo <= other.price_paise <= hi:
        score += 2
        reasons.append("similar_price")
    if target.gender and other.gender == target.gender:
        score += 1
        reasons.append("same_gender")
    if target.brand_id and other.brand_id == target.brand_id:
        score += 0.5
        reasons.append("same_brand")
    shared_tags = set(target.tags) & set(other.tags)
    if shared_tags:
        score += min(len(shared_tags), 3) * 0.5
        reasons.append("shared_tags")
    return score, reasons


async def similar_products(session: AsyncSession, product_id: int, limit: int = 12
                           ) -> list[tuple[Product, float, list[str]]]:
    target = await get_visible_product(session, product_id)
    gender_ok = True if not target.gender or target.gender == "unisex" else \
        or_(Product.gender.is_(None), Product.gender.in_([target.gender, "unisex"]))
    candidates = (await session.execute(
        select(Product).where(*visible_conditions(), Product.id != target.id, Product.category == target.category,
                              gender_ok)
        .order_by((Product.subcategory == target.subcategory).desc().nulls_last(), _popularity().desc(),
                  Product.id.desc())
        .limit(SIMILAR_CANDIDATES)
    )).scalars().all()
    scored = [(p, *similarity(target, p)) for p in candidates]
    scored.sort(key=lambda t: (-t[1], -(t[0].click_count + 3 * t[0].wishlist_count), -t[0].id))
    return scored[:limit]


# ---------------------------------------------------------------- recommendations
async def recommended(session: AsyncSession, user_id: int | None, limit: int = 20
                      ) -> list[tuple[Product, float, list[str]]]:
    if user_id is None:
        return [(p, s, ["trending"]) for p, s in await trending(session, limit)]

    prefs = await session.get(UserPreferences, user_id)
    pref_categories = {c.strip().lower() for c in (prefs.categories if prefs else [])}
    pref_colors = {c.strip().lower() for c in (prefs.preferred_colors if prefs else [])}
    pref_brand_names = {b.strip().lower() for b in (prefs.favorite_brands if prefs else [])}
    pref_brand_ids: set[int] = set()
    if pref_brand_names:
        pref_brand_ids = set((await session.execute(
            select(BrandProfile.id).where(BrandProfile.deleted_at.is_(None), or_(
                func.lower(BrandProfile.name).in_(pref_brand_names), BrandProfile.slug.in_(pref_brand_names)))
        )).scalars().all())

    wished = (await session.execute(
        select(Product.id, Product.category, Product.brand_id, Product.colors)
        .join(Wishlist, Wishlist.product_id == Product.id).where(Wishlist.user_id == user_id)
        .order_by(Wishlist.created_at.desc()).limit(100)
    )).all()
    wished_ids = {w.id for w in wished}
    wish_categories = {w.category for w in wished}
    wish_brands = {w.brand_id for w in wished if w.brand_id}
    wish_colors = {c for w in wished for c in w.colors}

    categories = pref_categories | wish_categories
    brands = pref_brand_ids | wish_brands
    colors = pref_colors | wish_colors
    if not (categories or brands or colors):
        return [(p, s, ["trending"]) for p, s in await trending(session, limit)]

    signals = []
    if categories:
        signals.append(Product.category.in_(categories))
    if brands:
        signals.append(Product.brand_id.in_(brands))
    if colors:
        signals.append(Product.colors.overlap(list(colors)))
    where = [*visible_conditions(), or_(*signals)]
    if wished_ids:
        where.append(Product.id.not_in(wished_ids))
    candidates = (await session.execute(
        select(Product).where(*where).order_by(_popularity().desc(), Product.id.desc()).limit(SIMILAR_CANDIDATES)
    )).scalars().all()

    scored: list[tuple[Product, float, list[str]]] = []
    for p in candidates:
        score, reasons = 0.0, []
        if p.category in pref_categories:
            score += 2
            reasons.append("preferred_category")
        elif p.category in wish_categories:
            score += 1.5
            reasons.append("wishlist_category")
        if p.brand_id in pref_brand_ids:
            score += 2
            reasons.append("favorite_brand")
        elif p.brand_id in wish_brands:
            score += 1.5
            reasons.append("wishlist_brand")
        shared = set(p.colors) & colors
        if shared:
            score += min(len(shared), 3) * 0.5
            reasons.append("preferred_colors")
        score += math.log10(1 + p.click_count + 3 * p.wishlist_count) * 0.25
        scored.append((p, round(score, 4), reasons))
    scored.sort(key=lambda t: (-t[1], -t[0].id))
    result = scored[:limit]
    if len(result) < limit:
        seen = {p.id for p, _, _ in result} | wished_ids
        for p, s in await trending(session, limit):
            if p.id not in seen and len(result) < limit:
                result.append((p, s, ["trending"]))
                seen.add(p.id)
    return result


__all__ = ["SearchFilters", "autocomplete", "recommended", "search_products", "similar_products",
           "similarity", "trending"]
