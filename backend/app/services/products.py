"""Product catalog: brand/admin catalog management, product detail & comparison, wishlists and reviews.

Visibility: a product is publicly visible when it is active, not deleted, its brand (if any) is not
deleted and its merchant (if any) is active. Brand catalog edits are gated by
`tenancy.require_brand_access(min_role="manager")`; merchant-feed products are admin-managed.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Any

from fastapi import UploadFile
from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.security import utcnow
from app.db.models.affiliates import AffiliateConversion
from app.db.models.business import BrandProfile
from app.db.models.commerce import (
    Merchant,
    Product,
    ProductClick,
    ProductCollection,
    ProductCollectionItem,
    ProductReview,
    ProductReviewVote,
    ProductVariant,
    Wishlist,
)
from app.db.models.identity import BlockedUser, User, UserProfile
from app.integrations import storage
from app.schemas.commerce import (
    MAX_IMAGES,
    AdminProductCreate,
    CollectionCreate,
    CollectionUpdate,
    ProductCreate,
    ProductUpdate,
    ReviewCreate,
    ReviewUpdate,
    VariantCreate,
    VariantUpdate,
)
from app.schemas.common import PaginationParams
from app.services import tenancy
from app.services.registries import ModerationTarget, register_moderation_target
from app.services.text_moderation import moderate_text
from app.tasks.queue import enqueue

CATALOG_MIN_ROLE = "manager"


# ---------------------------------------------------------------- helpers
def slugify(value: str, max_len: int = 100) -> str:
    norm = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-")
    return slug[:max_len].strip("-") or "item"


def _unique_slug(name: str) -> str:
    return f"{slugify(name)}-{secrets.token_hex(3)}"


def visible_conditions() -> list[ColumnElement[bool]]:
    """SQL conditions for publicly visible products."""
    return [
        Product.is_active.is_(True),
        Product.deleted_at.is_(None),
        or_(Product.brand_id.is_(None),
            exists().where(BrandProfile.id == Product.brand_id, BrandProfile.deleted_at.is_(None))),
        or_(Product.merchant_id.is_(None),
            exists().where(Merchant.id == Product.merchant_id, Merchant.is_active.is_(True))),
    ]


async def get_visible_product(session: AsyncSession, product_id: int) -> Product:
    product = (
        await session.execute(select(Product).where(Product.id == product_id, *visible_conditions()))
    ).scalar_one_or_none()
    if product is None:
        raise NotFound("Product not found")
    return product


async def product_cards(session: AsyncSession, products: Sequence[Product]) -> list[dict[str, Any]]:
    """Serialise products with their brand/merchant summaries (two bulk lookups, no N+1)."""
    brand_ids = {p.brand_id for p in products if p.brand_id}
    merchant_ids = {p.merchant_id for p in products if p.merchant_id}
    brands = {
        b.id: b for b in (await session.execute(select(BrandProfile).where(BrandProfile.id.in_(brand_ids))))
        .scalars().all()
    } if brand_ids else {}
    merchants = {
        m.id: m for m in (await session.execute(select(Merchant).where(Merchant.id.in_(merchant_ids))))
        .scalars().all()
    } if merchant_ids else {}
    return [product_dict(p, brands.get(p.brand_id), merchants.get(p.merchant_id)) for p in products]


def product_dict(p: Product, brand: BrandProfile | None = None, merchant: Merchant | None = None) -> dict[str, Any]:
    return {
        "id": p.id, "name": p.name, "slug": p.slug, "brand_id": p.brand_id, "merchant_id": p.merchant_id,
        "category": p.category, "subcategory": p.subcategory, "gender": p.gender, "price_paise": p.price_paise,
        "compare_at_price_paise": p.compare_at_price_paise, "currency": p.currency, "colors": p.colors,
        "sizes": p.sizes, "image_urls": p.image_urls, "availability": p.availability,
        "rating_avg": float(p.rating_avg) if p.rating_avg is not None else None, "rating_count": p.rating_count,
        "wishlist_count": p.wishlist_count, "click_count": p.click_count, "created_at": p.created_at,
        "description": p.description, "materials": p.materials, "tags": p.tags, "video_urls": p.video_urls,
        "product_url": p.product_url, "is_active": p.is_active, "updated_at": p.updated_at,
        "brand": {"id": brand.id, "name": brand.name, "slug": brand.slug, "logo_url": brand.logo_url,
                  "is_verified": brand.is_verified} if brand and brand.deleted_at is None else None,
        "merchant": {"id": merchant.id, "name": merchant.name, "slug": merchant.slug,
                     "logo_url": merchant.logo_url} if merchant else None,
    }


async def _flush_unique(session: AsyncSession, message: str) -> None:
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise Conflict(message) from exc


# ---------------------------------------------------------------- brand catalog
async def _brand_product(session: AsyncSession, brand_id: int, product_id: int, *, lock: bool = False) -> Product:
    stmt = select(Product).where(Product.id == product_id, Product.brand_id == brand_id, Product.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    product = (await session.execute(stmt)).scalar_one_or_none()
    if product is None:
        raise NotFound("Product not found")
    return product


async def get_managed_product(session: AsyncSession, actor_id: int, brand_id: int, product_id: int,
                              *, lock: bool = False) -> Product:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    return await _brand_product(session, brand_id, product_id, lock=lock)


async def create_brand_product(session: AsyncSession, actor_id: int, brand_id: int, data: ProductCreate) -> Product:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    product = Product(brand_id=brand_id, slug=_unique_slug(data.name), created_by_id=actor_id,
                      **data.model_dump())
    session.add(product)
    await session.flush()
    await session.refresh(product)
    _reindex(session, product.id)
    return product


async def create_merchant_product(session: AsyncSession, actor_id: int, data: AdminProductCreate) -> Product:
    if await session.get(Merchant, data.merchant_id) is None:
        raise NotFound("Merchant not found")
    if data.brand_id is not None:
        await tenancy.get_brand_or_404(session, data.brand_id)
    product = Product(slug=_unique_slug(data.name), created_by_id=actor_id, **data.model_dump())
    session.add(product)
    await session.flush()
    await session.refresh(product)
    _reindex(session, product.id)
    return product


_INDEXED_FIELDS = {"category", "price_paise", "colors", "image_urls", "is_active", "brand_id"}


def _reindex(session: AsyncSession, product_id: int) -> None:
    """Keep the visual-search index in step with the catalog (runs after commit)."""
    enqueue("ai.index_product", product_id, session=session)


async def get_admin_product(session: AsyncSession, product_id: int) -> Product:
    product = (
        await session.execute(
            select(Product).where(Product.id == product_id, Product.deleted_at.is_(None)).with_for_update()
        )
    ).scalar_one_or_none()
    if product is None:
        raise NotFound("Product not found")
    return product


async def update_product(session: AsyncSession, product: Product, data: ProductUpdate) -> Product:
    changes = data.model_dump(exclude_unset=True)
    for key in ("name", "category", "price_paise", "product_url", "availability", "is_active", "colors", "sizes",
                "materials", "tags", "image_urls", "video_urls"):
        if key in changes and changes[key] is None:
            raise BadRequest(f"'{key}' cannot be null")
    price = changes.get("price_paise", product.price_paise)
    compare_at = changes.get("compare_at_price_paise", product.compare_at_price_paise)
    if compare_at is not None and compare_at < price:
        raise BadRequest("compare_at_price_paise must be greater than or equal to price_paise",
                         code="invalid_compare_at_price")
    for key, value in changes.items():
        setattr(product, key, value)
    await session.flush()
    await session.refresh(product)
    if _INDEXED_FIELDS & changes.keys():
        _reindex(session, product.id)
    return product


async def delete_product(session: AsyncSession, product: Product) -> None:
    product.deleted_at = utcnow()
    product.is_active = False
    await session.flush()
    _reindex(session, product.id)


async def list_brand_products(session: AsyncSession, actor_id: int, brand_id: int, page: PaginationParams,
                              *, include_inactive: bool = True) -> tuple[list[Product], int]:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role="analyst")
    where = [Product.brand_id == brand_id, Product.deleted_at.is_(None)]
    if not include_inactive:
        where.append(Product.is_active.is_(True))
    total = (await session.execute(select(func.count()).select_from(Product).where(*where))).scalar_one()
    items = (
        await session.execute(select(Product).where(*where).order_by(Product.created_at.desc(), Product.id.desc())
                              .limit(page.limit).offset(page.offset))
    ).scalars().all()
    return list(items), total


async def bulk_set_availability(session: AsyncSession, actor_id: int, brand_id: int, product_ids: list[int],
                                availability: str) -> int:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    result = await session.execute(
        update(Product)
        .where(Product.id.in_(set(product_ids)), Product.brand_id == brand_id, Product.deleted_at.is_(None))
        .values(availability=availability, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


async def add_product_image(session: AsyncSession, product: Product, upload: UploadFile, owner_id: int) -> Product:
    if len(product.image_urls) >= MAX_IMAGES:
        raise BadRequest(f"A product can have at most {MAX_IMAGES} images", code="too_many_images")
    stored = await storage.save_image(upload, folder="products", owner_id=owner_id)
    product.image_urls = [*product.image_urls, stored.url]
    await session.flush()
    await session.refresh(product)
    _reindex(session, product.id)
    return product


async def remove_product_image(session: AsyncSession, product: Product, url: str) -> Product:
    if url not in product.image_urls:
        raise NotFound("Image not found on this product")
    product.image_urls = [u for u in product.image_urls if u != url]
    await session.flush()
    await session.refresh(product)
    _reindex(session, product.id)
    return product


# ---------------------------------------------------------------- variants
async def list_variants(session: AsyncSession, product_id: int) -> list[ProductVariant]:
    return list((await session.execute(
        select(ProductVariant).where(ProductVariant.product_id == product_id).order_by(ProductVariant.id)
    )).scalars().all())


async def create_variant(session: AsyncSession, product: Product, data: VariantCreate) -> ProductVariant:
    variant = ProductVariant(product_id=product.id, **data.model_dump())
    session.add(variant)
    await _flush_unique(session, "A variant with this SKU already exists")
    return variant


async def _variant(session: AsyncSession, product: Product, variant_id: int) -> ProductVariant:
    variant = await session.get(ProductVariant, variant_id)
    if variant is None or variant.product_id != product.id:
        raise NotFound("Variant not found")
    return variant


async def update_variant(session: AsyncSession, product: Product, variant_id: int,
                         data: VariantUpdate) -> ProductVariant:
    variant = await _variant(session, product, variant_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("sku", "x") is None or ("availability" in changes and changes["availability"] is None):
        raise BadRequest("sku and availability cannot be null")
    for key, value in changes.items():
        setattr(variant, key, value)
    await _flush_unique(session, "A variant with this SKU already exists")
    return variant


async def delete_variant(session: AsyncSession, product: Product, variant_id: int) -> None:
    variant = await _variant(session, product, variant_id)
    await session.delete(variant)
    await session.flush()


# ---------------------------------------------------------------- collections
async def _collection(session: AsyncSession, brand_id: int, collection_id: int) -> ProductCollection:
    coll = await session.get(ProductCollection, collection_id)
    if coll is None or coll.brand_id != brand_id:
        raise NotFound("Collection not found")
    return coll


async def _assert_brand_products(session: AsyncSession, brand_id: int, product_ids: Iterable[int]) -> list[int]:
    ids = list(dict.fromkeys(product_ids))
    if not ids:
        return []
    found = set((await session.execute(
        select(Product.id).where(Product.id.in_(ids), Product.brand_id == brand_id, Product.deleted_at.is_(None))
    )).scalars().all())
    missing = [i for i in ids if i not in found]
    if missing:
        raise BadRequest("Collections may only contain this brand's products", details={"product_ids": missing})
    return ids


async def _add_items(session: AsyncSession, coll: ProductCollection, ids: list[int]) -> None:
    if not ids:
        return
    start = (await session.execute(
        select(func.coalesce(func.max(ProductCollectionItem.position), -1))
        .where(ProductCollectionItem.collection_id == coll.id)
    )).scalar_one() + 1
    await session.execute(
        pg_insert(ProductCollectionItem)
        .values([{"collection_id": coll.id, "product_id": pid, "position": start + i} for i, pid in enumerate(ids)])
        .on_conflict_do_nothing()
    )


async def create_collection(session: AsyncSession, actor_id: int, brand_id: int,
                            data: CollectionCreate) -> ProductCollection:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    ids = await _assert_brand_products(session, brand_id, data.product_ids)
    coll = ProductCollection(brand_id=brand_id, name=data.name, slug=_unique_slug(data.name),
                             description=data.description, cover_url=data.cover_url)
    session.add(coll)
    await session.flush()
    await _add_items(session, coll, ids)
    await session.refresh(coll)
    return coll


async def update_collection(session: AsyncSession, actor_id: int, brand_id: int, collection_id: int,
                            data: CollectionUpdate) -> ProductCollection:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    coll = await _collection(session, brand_id, collection_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise BadRequest("name cannot be null")
    for key, value in changes.items():
        setattr(coll, key, value)
    await session.flush()
    await session.refresh(coll)
    return coll


async def set_collection_published(session: AsyncSession, actor_id: int, brand_id: int, collection_id: int,
                                   published: bool) -> ProductCollection:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    coll = await _collection(session, brand_id, collection_id)
    if published:
        count = (await session.execute(
            select(func.count()).select_from(ProductCollectionItem)
            .join(Product, Product.id == ProductCollectionItem.product_id)
            .where(ProductCollectionItem.collection_id == coll.id, *visible_conditions())
        )).scalar_one()
        if count == 0:
            raise BadRequest("Add at least one active product before publishing", code="collection_empty")
        coll.published_at = coll.published_at or utcnow()
    coll.is_published = published
    await session.flush()
    await session.refresh(coll)
    return coll


async def delete_collection(session: AsyncSession, actor_id: int, brand_id: int, collection_id: int) -> None:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    coll = await _collection(session, brand_id, collection_id)
    await session.delete(coll)
    await session.flush()


async def add_collection_items(session: AsyncSession, actor_id: int, brand_id: int, collection_id: int,
                               product_ids: list[int]) -> ProductCollection:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    coll = await _collection(session, brand_id, collection_id)
    await _add_items(session, coll, await _assert_brand_products(session, brand_id, product_ids))
    return coll


async def remove_collection_item(session: AsyncSession, actor_id: int, brand_id: int, collection_id: int,
                                 product_id: int) -> None:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role=CATALOG_MIN_ROLE)
    coll = await _collection(session, brand_id, collection_id)
    await session.execute(delete(ProductCollectionItem).where(
        ProductCollectionItem.collection_id == coll.id, ProductCollectionItem.product_id == product_id))


async def collection_product_counts(session: AsyncSession, collection_ids: list[int]) -> dict[int, int]:
    if not collection_ids:
        return {}
    rows = (await session.execute(
        select(ProductCollectionItem.collection_id, func.count())
        .where(ProductCollectionItem.collection_id.in_(collection_ids))
        .group_by(ProductCollectionItem.collection_id)
    )).all()
    return {cid: n for cid, n in rows}


async def list_collections(session: AsyncSession, brand_id: int, *, published_only: bool) -> list[ProductCollection]:
    await tenancy.get_brand_or_404(session, brand_id)
    stmt = select(ProductCollection).where(ProductCollection.brand_id == brand_id)
    if published_only:
        stmt = stmt.where(ProductCollection.is_published.is_(True))
    return list((await session.execute(stmt.order_by(ProductCollection.created_at.desc()))).scalars().all())


async def collection_detail(session: AsyncSession, collection_id: int, *, viewer_id: int | None,
                            brand_id: int | None = None) -> tuple[ProductCollection, list[Product]]:
    coll = await session.get(ProductCollection, collection_id)
    if coll is None or (brand_id is not None and coll.brand_id != brand_id):
        raise NotFound("Collection not found")
    if not coll.is_published:
        role = await tenancy.brand_role(session, viewer_id, coll.brand_id) if viewer_id else None
        if role is None:
            raise NotFound("Collection not found")
    await tenancy.get_brand_or_404(session, coll.brand_id)
    products = (await session.execute(
        select(Product).join(ProductCollectionItem, ProductCollectionItem.product_id == Product.id)
        .where(ProductCollectionItem.collection_id == coll.id, *visible_conditions())
        .order_by(ProductCollectionItem.position, Product.id)
    )).scalars().all()
    return coll, list(products)


# ---------------------------------------------------------------- detail & compare
async def rating_summary(session: AsyncSession, product: Product) -> dict[str, Any]:
    visible = and_(ProductReview.product_id == product.id, ProductReview.deleted_at.is_(None),
                   ProductReview.hidden_reason.is_(None))
    dist = {str(i): 0 for i in range(1, 6)}
    for rating, n in (await session.execute(
        select(ProductReview.rating, func.count()).where(visible).group_by(ProductReview.rating)
    )).all():
        dist[str(rating)] = n
    fit = {"small": 0, "true": 0, "large": 0}
    for value, n in (await session.execute(
        select(ProductReview.fit_feedback, func.count())
        .where(visible, ProductReview.fit_feedback.is_not(None)).group_by(ProductReview.fit_feedback)
    )).all():
        fit[value] = n
    avg = float(product.rating_avg) if product.rating_avg is not None else None
    return {"average": avg, "count": product.rating_count, "distribution": dist, "fit": fit}


async def is_wishlisted(session: AsyncSession, user_id: int | None, product_ids: Iterable[int]) -> set[int]:
    ids = list(product_ids)
    if user_id is None or not ids:
        return set()
    return set((await session.execute(
        select(Wishlist.product_id).where(Wishlist.user_id == user_id, Wishlist.product_id.in_(ids))
    )).scalars().all())


async def product_detail(session: AsyncSession, product: Product, viewer_id: int | None) -> dict[str, Any]:
    card = (await product_cards(session, [product]))[0]
    card["variants"] = await list_variants(session, product.id)
    card["rating_summary"] = await rating_summary(session, product)
    card["wishlisted"] = product.id in await is_wishlisted(session, viewer_id, [product.id])
    return card


async def compare_products(session: AsyncSession, ids: list[int], viewer_id: int | None) -> dict[str, Any]:
    ids = list(dict.fromkeys(ids))
    if not 2 <= len(ids) <= 4:
        raise BadRequest("Compare between 2 and 4 products")
    products = {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_(ids), *visible_conditions())
    )).scalars().all()}
    missing = [i for i in ids if i not in products]
    if missing:
        raise NotFound("Some products were not found", details={"product_ids": missing})
    ordered = [products[i] for i in ids]
    details = [await product_detail(session, p, viewer_id) for p in ordered]
    fields = ("price_paise", "compare_at_price_paise", "category", "subcategory", "gender", "colors", "sizes",
              "materials", "availability", "rating_avg", "rating_count")
    attributes = {f: [d[f] for d in details] for f in fields}
    attributes["discount_bps"] = [
        0 if not p.compare_at_price_paise or p.compare_at_price_paise <= p.price_paise
        else (p.compare_at_price_paise - p.price_paise) * 10_000 // p.compare_at_price_paise for p in ordered
    ]
    common_colors = sorted(set.intersection(*(set(p.colors) for p in ordered)))
    common_sizes = sorted(set.intersection(*(set(p.sizes) for p in ordered)))
    rated = [p for p in ordered if p.rating_avg is not None]
    return {
        "products": details, "attributes": attributes, "common_colors": common_colors, "common_sizes": common_sizes,
        "lowest_price_id": min(ordered, key=lambda p: (p.price_paise, p.id)).id,
        "highest_rated_id": max(rated, key=lambda p: (p.rating_avg, p.rating_count)).id if rated else None,
    }


# ---------------------------------------------------------------- wishlist
async def add_to_wishlist(session: AsyncSession, user_id: int, product_id: int) -> tuple[bool, int]:
    await get_visible_product(session, product_id)
    inserted = (await session.execute(
        pg_insert(Wishlist).values(user_id=user_id, product_id=product_id).on_conflict_do_nothing()
        .returning(Wishlist.product_id)
    )).scalar_one_or_none()
    if inserted is not None:
        await session.execute(update(Product).where(Product.id == product_id)
                              .values(wishlist_count=Product.wishlist_count + 1)
                              .execution_options(synchronize_session=False))
    count = (await session.execute(select(Product.wishlist_count).where(Product.id == product_id))).scalar_one()
    return True, count


async def remove_from_wishlist(session: AsyncSession, user_id: int, product_id: int) -> tuple[bool, int]:
    removed = (await session.execute(
        delete(Wishlist).where(Wishlist.user_id == user_id, Wishlist.product_id == product_id)
        .returning(Wishlist.product_id)
    )).scalar_one_or_none()
    if removed is not None:
        await session.execute(update(Product).where(Product.id == product_id)
                              .values(wishlist_count=func.greatest(Product.wishlist_count - 1, 0))
                              .execution_options(synchronize_session=False))
    count = (await session.execute(select(Product.wishlist_count).where(Product.id == product_id))).scalar_one_or_none()
    if count is None:
        raise NotFound("Product not found")
    return False, count


async def list_wishlist(session: AsyncSession, user_id: int, page: PaginationParams) -> tuple[list[dict], int]:
    where = [Wishlist.user_id == user_id, Product.deleted_at.is_(None)]
    total = (await session.execute(
        select(func.count()).select_from(Wishlist).join(Product, Product.id == Wishlist.product_id).where(*where)
    )).scalar_one()
    rows = (await session.execute(
        select(Product, Wishlist.created_at).join(Wishlist, Wishlist.product_id == Product.id).where(*where)
        .order_by(Wishlist.created_at.desc(), Product.id.desc()).limit(page.limit).offset(page.offset)
    )).all()
    cards = await product_cards(session, [p for p, _ in rows])
    return [{"product": c, "added_at": added} for c, (_, added) in zip(cards, rows, strict=True)], total


# ---------------------------------------------------------------- reviews
def _moderate(*texts: str | None) -> list[str]:
    verdict = moderate_text("\n".join(t for t in texts if t))
    if not verdict.allowed:
        raise BadRequest("Your review was rejected by our content filters", code="content_rejected",
                         details={"reasons": verdict.reasons})
    return verdict.reasons


async def refresh_rating(session: AsyncSession, product_id: int) -> None:
    """Recompute rating aggregates from visible reviews. Callers hold the product row lock."""
    visible = and_(ProductReview.product_id == product_id, ProductReview.deleted_at.is_(None),
                   ProductReview.hidden_reason.is_(None))
    await session.execute(
        update(Product).where(Product.id == product_id).values(
            rating_avg=select(func.round(func.avg(ProductReview.rating), 2)).where(visible).scalar_subquery(),
            rating_count=select(func.count()).select_from(ProductReview).where(visible).scalar_subquery(),
        ).execution_options(synchronize_session=False)
    )


async def _lock_product(session: AsyncSession, product_id: int) -> None:
    await session.execute(select(Product.id).where(Product.id == product_id).with_for_update())


async def has_verified_purchase(session: AsyncSession, user_id: int, product_id: int) -> bool:
    """True when the user clicked through to this product and that click produced an approved conversion."""
    return bool((await session.execute(select(exists().where(
        AffiliateConversion.product_id == product_id, AffiliateConversion.status == "approved",
        AffiliateConversion.click_id == ProductClick.id, ProductClick.user_id == user_id,
    )))).scalar())


async def create_review(session: AsyncSession, user_id: int, product_id: int, data: ReviewCreate) -> ProductReview:
    product = await get_visible_product(session, product_id)
    flags = _moderate(data.title, data.body)
    await _lock_product(session, product.id)
    existing = (await session.execute(select(ProductReview.id).where(
        ProductReview.product_id == product.id, ProductReview.user_id == user_id, ProductReview.deleted_at.is_(None)
    ))).first()
    if existing:
        raise Conflict("You have already reviewed this product", code="already_reviewed")
    review = ProductReview(product_id=product.id, user_id=user_id, rating=data.rating, title=data.title,
                           body=data.body, fit_feedback=data.fit_feedback, moderation_flags=flags,
                           is_verified_purchase=await has_verified_purchase(session, user_id, product.id))
    session.add(review)
    await _flush_unique(session, "You have already reviewed this product")
    await refresh_rating(session, product.id)
    await session.refresh(review)
    return review


async def _own_review(session: AsyncSession, user_id: int, review_id: int) -> ProductReview:
    review = await session.get(ProductReview, review_id)
    if review is None or review.deleted_at is not None:
        raise NotFound("Review not found")
    if review.user_id != user_id:
        raise Forbidden("You can only change your own reviews")
    return review


async def update_review(session: AsyncSession, user_id: int, review_id: int, data: ReviewUpdate) -> ProductReview:
    review = await _own_review(session, user_id, review_id)
    changes = data.model_dump(exclude_unset=True)
    if "rating" in changes and changes["rating"] is None:
        raise BadRequest("rating cannot be null")
    review.moderation_flags = _moderate(changes.get("title", review.title), changes.get("body", review.body))
    await _lock_product(session, review.product_id)
    for key, value in changes.items():
        setattr(review, key, value)
    review.is_verified_purchase = await has_verified_purchase(session, user_id, review.product_id)
    await session.flush()
    await refresh_rating(session, review.product_id)
    await session.refresh(review)
    return review


async def delete_review(session: AsyncSession, user_id: int, review_id: int) -> None:
    review = await _own_review(session, user_id, review_id)
    await _lock_product(session, review.product_id)
    review.deleted_at = utcnow()
    await session.flush()
    await refresh_rating(session, review.product_id)


async def list_reviews(session: AsyncSession, product_id: int, viewer_id: int | None, page: PaginationParams,
                       sort: str) -> tuple[list[dict[str, Any]], int]:
    await get_visible_product(session, product_id)
    where: list[ColumnElement[bool]] = [
        ProductReview.product_id == product_id, ProductReview.deleted_at.is_(None),
        ProductReview.hidden_reason.is_(None), User.deleted_at.is_(None), User.status == "active",
    ]
    if viewer_id is not None:
        where.append(~exists().where(or_(
            and_(BlockedUser.blocker_id == viewer_id, BlockedUser.blocked_id == ProductReview.user_id),
            and_(BlockedUser.blocker_id == ProductReview.user_id, BlockedUser.blocked_id == viewer_id),
        )))
    base = select(ProductReview, User.username, UserProfile.display_name, UserProfile.avatar_url) \
        .join(User, User.id == ProductReview.user_id) \
        .outerjoin(UserProfile, UserProfile.user_id == ProductReview.user_id).where(*where)
    order = (ProductReview.helpful_count.desc(), ProductReview.created_at.desc(), ProductReview.id.desc()) \
        if sort == "helpful" else (ProductReview.created_at.desc(), ProductReview.id.desc())
    total = (await session.execute(
        select(func.count()).select_from(ProductReview).join(User, User.id == ProductReview.user_id).where(*where)
    )).scalar_one()
    rows = (await session.execute(base.order_by(*order).limit(page.limit).offset(page.offset))).all()
    voted: set[int] = set()
    if viewer_id is not None and rows:
        voted = set((await session.execute(select(ProductReviewVote.review_id).where(
            ProductReviewVote.user_id == viewer_id,
            ProductReviewVote.review_id.in_([r.id for r, *_ in rows]),
        ))).scalars().all())
    return [review_dict(r, username, display_name, avatar, r.id in voted)
            for r, username, display_name, avatar in rows], total


def review_dict(r: ProductReview, username: str, display_name: str | None, avatar_url: str | None,
                voted: bool = False) -> dict[str, Any]:
    return {
        "id": r.id, "product_id": r.product_id,
        "author": {"id": r.user_id, "username": username, "display_name": display_name, "avatar_url": avatar_url},
        "rating": r.rating, "title": r.title, "body": r.body, "fit_feedback": r.fit_feedback,
        "is_verified_purchase": r.is_verified_purchase, "helpful_count": r.helpful_count,
        "viewer_found_helpful": voted, "created_at": r.created_at, "updated_at": r.updated_at,
    }


async def review_out(session: AsyncSession, review: ProductReview) -> dict[str, Any]:
    username, display_name, avatar = (await session.execute(
        select(User.username, UserProfile.display_name, UserProfile.avatar_url)
        .outerjoin(UserProfile, UserProfile.user_id == User.id).where(User.id == review.user_id)
    )).one()
    return review_dict(review, username, display_name, avatar)


async def _visible_review(session: AsyncSession, review_id: int) -> ProductReview:
    review = await session.get(ProductReview, review_id)
    if review is None or review.deleted_at is not None or review.hidden_reason is not None:
        raise NotFound("Review not found")
    return review


async def vote_helpful(session: AsyncSession, user_id: int, review_id: int) -> int:
    review = await _visible_review(session, review_id)
    if review.user_id == user_id:
        raise BadRequest("You cannot vote on your own review")
    inserted = (await session.execute(
        pg_insert(ProductReviewVote).values(review_id=review_id, user_id=user_id).on_conflict_do_nothing()
        .returning(ProductReviewVote.review_id)
    )).scalar_one_or_none()
    if inserted is None:
        raise Conflict("You already marked this review as helpful", code="already_voted")
    return (await session.execute(
        update(ProductReview).where(ProductReview.id == review_id)
        .values(helpful_count=ProductReview.helpful_count + 1).returning(ProductReview.helpful_count)
        .execution_options(synchronize_session=False)
    )).scalar_one()


async def unvote_helpful(session: AsyncSession, user_id: int, review_id: int) -> int:
    await _visible_review(session, review_id)
    removed = (await session.execute(
        delete(ProductReviewVote).where(ProductReviewVote.review_id == review_id, ProductReviewVote.user_id == user_id)
        .returning(ProductReviewVote.review_id)
    )).scalar_one_or_none()
    stmt = update(ProductReview).where(ProductReview.id == review_id)
    if removed is not None:
        stmt = stmt.values(helpful_count=func.greatest(ProductReview.helpful_count - 1, 0))
    else:
        stmt = stmt.values(helpful_count=ProductReview.helpful_count)
    return (await session.execute(
        stmt.returning(ProductReview.helpful_count).execution_options(synchronize_session=False)
    )).scalar_one()


# ---------------------------------------------------------------- moderation target
async def _review_owner(session: AsyncSession, review_id: int) -> int | None:
    review = await session.get(ProductReview, review_id)
    return None if review is None or review.deleted_at is not None else review.user_id


async def _hide_review(session: AsyncSession, review_id: int, reason: str) -> None:
    review = await session.get(ProductReview, review_id)
    if review is None:
        return
    await _lock_product(session, review.product_id)
    review.hidden_reason = (reason or "removed by moderator")[:255]
    await session.flush()
    await refresh_rating(session, review.product_id)


async def _restore_review(session: AsyncSession, review_id: int) -> None:
    review = await session.get(ProductReview, review_id)
    if review is None:
        return
    await _lock_product(session, review.product_id)
    review.hidden_reason = None
    await session.flush()
    await refresh_rating(session, review.product_id)


register_moderation_target(
    "product_review", ModerationTarget(owner_of=_review_owner, hide=_hide_review, restore=_restore_review)
)
