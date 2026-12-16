"""Product discovery, detail, reviews, outbound clicks, and brand/admin catalog management."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, require_permissions
from app.core.exceptions import BadRequest
from app.core.rate_limit import client_ip
from app.db.models.commerce import ProductCollection
from app.schemas.commerce import (
    AdminProductCreate,
    AutocompleteOut,
    Availability,
    BulkAvailabilityRequest,
    BulkUpdateResult,
    ClickOut,
    ClickRequest,
    CollectionCreate,
    CollectionDetail,
    CollectionItemsRequest,
    CollectionOut,
    CollectionUpdate,
    CompareOut,
    Gender,
    HelpfulOut,
    ProductCard,
    ProductCreate,
    ProductDetail,
    ProductOut,
    ProductSort,
    ProductUpdate,
    ReviewCreate,
    ReviewOut,
    ReviewUpdate,
    ScoredProduct,
    SimilarProduct,
    VariantCreate,
    VariantOut,
    VariantUpdate,
)
from app.schemas.common import Page
from app.services import affiliates as aff
from app.services import catalog_search as search
from app.services import products as svc
from app.services import tenancy

router = APIRouter(tags=["products"])

Browser = Annotated[CurrentUser, Depends(require_permissions("products:browse"))]
CatalogManager = Annotated[CurrentUser, Depends(require_permissions("products:manage"))]
CatalogAdmin = Annotated[CurrentUser, Depends(require_permissions("admin:settings"))]


def _page(items: list, total: int, page) -> dict:
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


# ---------------------------------------------------------------- discovery (static paths first)
@router.get("/products", response_model=Page[ProductCard])
async def search_products(
    db: DbSession, page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    category: Annotated[str | None, Query(max_length=50)] = None,
    subcategory: Annotated[str | None, Query(max_length=50)] = None,
    gender: Gender | None = None,
    brand_id: int | None = None,
    merchant_id: int | None = None,
    color: Annotated[str | None, Query(max_length=30)] = None,
    size: Annotated[str | None, Query(max_length=20)] = None,
    min_price: Annotated[int | None, Query(ge=0)] = None,
    max_price: Annotated[int | None, Query(ge=0)] = None,
    availability: Availability | None = None,
    on_sale: bool | None = None,
    sort: ProductSort = "relevance",
) -> dict:
    if min_price is not None and max_price is not None and min_price > max_price:
        raise BadRequest("min_price cannot exceed max_price")
    filters = search.SearchFilters(q=q, category=category, subcategory=subcategory, gender=gender, brand_id=brand_id,
                                   merchant_id=merchant_id, color=color, size=size, min_price=min_price,
                                   max_price=max_price, availability=availability, on_sale=on_sale, sort=sort)
    items, total = await search.search_products(db, filters, page)
    return _page(await svc.product_cards(db, items), total, page)


@router.get("/products/autocomplete", response_model=AutocompleteOut)
async def autocomplete(db: DbSession, q: Annotated[str, Query(min_length=1, max_length=100)]) -> dict:
    return await search.autocomplete(db, q)


@router.get("/products/trending", response_model=list[ScoredProduct])
async def trending(db: DbSession, limit: Annotated[int, Query(ge=1, le=50)] = 20,
                   category: Annotated[str | None, Query(max_length=50)] = None) -> list[dict]:
    ranked = await search.trending(db, limit, category)
    cards = await svc.product_cards(db, [p for p, _ in ranked])
    return [{"product": c, "score": s, "reasons": ["trending"] if s else ["popular"]}
            for c, (_, s) in zip(cards, ranked, strict=True)]


@router.get("/products/recommended", response_model=list[ScoredProduct])
async def recommended(db: DbSession, principal: OptionalPrincipal,
                      limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[dict]:
    ranked = await search.recommended(db, principal.id if principal else None, limit)
    cards = await svc.product_cards(db, [p for p, _, _ in ranked])
    return [{"product": c, "score": s, "reasons": r} for c, (_, s, r) in zip(cards, ranked, strict=True)]


@router.get("/products/compare", response_model=CompareOut)
async def compare(db: DbSession, principal: OptionalPrincipal,
                  ids: Annotated[str, Query(description="Comma-separated product ids (2-4)")]) -> dict:
    try:
        parsed = [int(x) for x in ids.split(",") if x.strip()]
    except ValueError as exc:
        raise BadRequest("ids must be comma-separated integers") from exc
    return await svc.compare_products(db, parsed, principal.id if principal else None)


@router.get("/products/{product_id}", response_model=ProductDetail)
async def product_detail(product_id: int, db: DbSession, principal: OptionalPrincipal) -> dict:
    product = await svc.get_visible_product(db, product_id)
    return await svc.product_detail(db, product, principal.id if principal else None)


@router.get("/products/{product_id}/similar", response_model=list[SimilarProduct])
async def similar(product_id: int, db: DbSession, limit: Annotated[int, Query(ge=1, le=50)] = 12) -> list[dict]:
    scored = await search.similar_products(db, product_id, limit)
    cards = await svc.product_cards(db, [p for p, _, _ in scored])
    return [{"product": c, "score": s, "reasons": r} for c, (_, s, r) in zip(cards, scored, strict=True)]


@router.post("/products/{product_id}/click", response_model=ClickOut)
async def click(product_id: int, body: ClickRequest, request: Request, db: DbSession,
                principal: OptionalPrincipal) -> dict:
    record, verdict, url = await aff.click_product(
        db, product_id, user_id=principal.id if principal else None, ip=client_ip(request),
        user_agent=request.headers.get("user-agent"), source=body.source, source_id=body.source_id, ref=body.ref)
    return {"click_id": record.id, "redirect_url": url, "counted": verdict.counted}


# ---------------------------------------------------------------- reviews
@router.get("/products/{product_id}/reviews", response_model=Page[ReviewOut])
async def list_reviews(product_id: int, db: DbSession, page: Pagination, principal: OptionalPrincipal,
                       sort: Literal["helpful", "newest"] = "helpful") -> dict:
    items, total = await svc.list_reviews(db, product_id, principal.id if principal else None, page, sort)
    return _page(items, total, page)


@router.post("/products/{product_id}/reviews", response_model=ReviewOut, status_code=status.HTTP_201_CREATED)
async def create_review(product_id: int, body: ReviewCreate, principal: Browser, db: DbSession) -> dict:
    review = await svc.create_review(db, principal.id, product_id, body)
    return await svc.review_out(db, review)


@router.patch("/reviews/{review_id}", response_model=ReviewOut)
async def update_review(review_id: int, body: ReviewUpdate, principal: Browser, db: DbSession) -> dict:
    return await svc.review_out(db, await svc.update_review(db, principal.id, review_id, body))


@router.delete("/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_review(review_id: int, principal: Browser, db: DbSession) -> None:
    await svc.delete_review(db, principal.id, review_id)


@router.post("/reviews/{review_id}/helpful", response_model=HelpfulOut)
async def helpful(review_id: int, principal: Browser, db: DbSession) -> dict:
    return {"review_id": review_id, "helpful_count": await svc.vote_helpful(db, principal.id, review_id), "voted": True}


@router.delete("/reviews/{review_id}/helpful", response_model=HelpfulOut)
async def unhelpful(review_id: int, principal: Browser, db: DbSession) -> dict:
    return {"review_id": review_id, "helpful_count": await svc.unvote_helpful(db, principal.id, review_id),
            "voted": False}


# ---------------------------------------------------------------- public collections
async def _collections_out(db, colls: list[ProductCollection]) -> list[dict]:
    counts = await svc.collection_product_counts(db, [c.id for c in colls])
    return [{**{k: getattr(c, k) for k in CollectionOut.model_fields if k != "product_count"},
             "product_count": counts.get(c.id, 0)} for c in colls]


@router.get("/brands/{brand_id}/product-collections", response_model=list[CollectionOut])
async def brand_collections(brand_id: int, db: DbSession, principal: OptionalPrincipal) -> list[dict]:
    published_only = True
    if principal is not None and await tenancy.brand_role(db, principal.id, brand_id):
        published_only = False
    return await _collections_out(db, await svc.list_collections(db, brand_id, published_only=published_only))


@router.get("/product-collections/{collection_id}", response_model=CollectionDetail)
async def collection_detail(collection_id: int, db: DbSession, principal: OptionalPrincipal) -> dict:
    coll, products = await svc.collection_detail(db, collection_id, viewer_id=principal.id if principal else None)
    out = (await _collections_out(db, [coll]))[0]
    out["products"] = await svc.product_cards(db, products)
    return out


# ---------------------------------------------------------------- brand catalog management
@router.get("/brands/{brand_id}/products", response_model=Page[ProductOut])
async def brand_products(brand_id: int, principal: CatalogManager, db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_brand_products(db, principal.id, brand_id, page)
    return _page(await svc.product_cards(db, items), total, page)


@router.post("/brands/{brand_id}/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_brand_product(brand_id: int, body: ProductCreate, principal: CatalogManager, db: DbSession) -> dict:
    product = await svc.create_brand_product(db, principal.id, brand_id, body)
    return (await svc.product_cards(db, [product]))[0]


@router.post("/brands/{brand_id}/products/bulk-availability", response_model=BulkUpdateResult)
async def bulk_availability(brand_id: int, body: BulkAvailabilityRequest, principal: CatalogManager,
                            db: DbSession) -> dict:
    return {"updated": await svc.bulk_set_availability(db, principal.id, brand_id, body.product_ids,
                                                       body.availability)}


@router.get("/brands/{brand_id}/products/{product_id}", response_model=ProductDetail)
async def get_brand_product(brand_id: int, product_id: int, principal: CatalogManager, db: DbSession) -> dict:
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id)
    return await svc.product_detail(db, product, principal.id)


@router.patch("/brands/{brand_id}/products/{product_id}", response_model=ProductOut)
async def update_brand_product(brand_id: int, product_id: int, body: ProductUpdate, principal: CatalogManager,
                               db: DbSession) -> dict:
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id, lock=True)
    return (await svc.product_cards(db, [await svc.update_product(db, product, body)]))[0]


@router.delete("/brands/{brand_id}/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_brand_product(brand_id: int, product_id: int, principal: CatalogManager, db: DbSession) -> None:
    await svc.delete_product(db, await svc.get_managed_product(db, principal.id, brand_id, product_id, lock=True))


@router.post("/brands/{brand_id}/products/{product_id}/images", response_model=ProductOut,
             status_code=status.HTTP_201_CREATED)
async def upload_image(brand_id: int, product_id: int, principal: CatalogManager, db: DbSession,
                       file: UploadFile = File(...)) -> dict:
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id, lock=True)
    return (await svc.product_cards(db, [await svc.add_product_image(db, product, file, brand_id)]))[0]


@router.delete("/brands/{brand_id}/products/{product_id}/images", response_model=ProductOut)
async def delete_image(brand_id: int, product_id: int, principal: CatalogManager, db: DbSession,
                       url: Annotated[str, Query(max_length=1024)]) -> dict:
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id, lock=True)
    return (await svc.product_cards(db, [await svc.remove_product_image(db, product, url)]))[0]


@router.get("/brands/{brand_id}/products/{product_id}/variants", response_model=list[VariantOut])
async def list_variants(brand_id: int, product_id: int, principal: CatalogManager, db: DbSession) -> list:
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id)
    return await svc.list_variants(db, product.id)


@router.post("/brands/{brand_id}/products/{product_id}/variants", response_model=VariantOut,
             status_code=status.HTTP_201_CREATED)
async def create_variant(brand_id: int, product_id: int, body: VariantCreate, principal: CatalogManager,
                         db: DbSession):
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id)
    return await svc.create_variant(db, product, body)


@router.patch("/brands/{brand_id}/products/{product_id}/variants/{variant_id}", response_model=VariantOut)
async def update_variant(brand_id: int, product_id: int, variant_id: int, body: VariantUpdate,
                         principal: CatalogManager, db: DbSession):
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id)
    return await svc.update_variant(db, product, variant_id, body)


@router.delete("/brands/{brand_id}/products/{product_id}/variants/{variant_id}",
               status_code=status.HTTP_204_NO_CONTENT)
async def delete_variant(brand_id: int, product_id: int, variant_id: int, principal: CatalogManager,
                         db: DbSession) -> None:
    product = await svc.get_managed_product(db, principal.id, brand_id, product_id)
    await svc.delete_variant(db, product, variant_id)


@router.post("/brands/{brand_id}/product-collections", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
async def create_collection(brand_id: int, body: CollectionCreate, principal: CatalogManager, db: DbSession) -> dict:
    return (await _collections_out(db, [await svc.create_collection(db, principal.id, brand_id, body)]))[0]


@router.patch("/brands/{brand_id}/product-collections/{collection_id}", response_model=CollectionOut)
async def update_collection(brand_id: int, collection_id: int, body: CollectionUpdate, principal: CatalogManager,
                            db: DbSession) -> dict:
    coll = await svc.update_collection(db, principal.id, brand_id, collection_id, body)
    return (await _collections_out(db, [coll]))[0]


@router.post("/brands/{brand_id}/product-collections/{collection_id}/publish", response_model=CollectionOut)
async def publish_collection(brand_id: int, collection_id: int, principal: CatalogManager, db: DbSession) -> dict:
    coll = await svc.set_collection_published(db, principal.id, brand_id, collection_id, True)
    return (await _collections_out(db, [coll]))[0]


@router.post("/brands/{brand_id}/product-collections/{collection_id}/unpublish", response_model=CollectionOut)
async def unpublish_collection(brand_id: int, collection_id: int, principal: CatalogManager, db: DbSession) -> dict:
    coll = await svc.set_collection_published(db, principal.id, brand_id, collection_id, False)
    return (await _collections_out(db, [coll]))[0]


@router.post("/brands/{brand_id}/product-collections/{collection_id}/items", response_model=CollectionOut)
async def add_collection_items(brand_id: int, collection_id: int, body: CollectionItemsRequest,
                               principal: CatalogManager, db: DbSession) -> dict:
    coll = await svc.add_collection_items(db, principal.id, brand_id, collection_id, body.product_ids)
    return (await _collections_out(db, [coll]))[0]


@router.delete("/brands/{brand_id}/product-collections/{collection_id}/items/{product_id}",
               status_code=status.HTTP_204_NO_CONTENT)
async def remove_collection_item(brand_id: int, collection_id: int, product_id: int, principal: CatalogManager,
                                 db: DbSession) -> None:
    await svc.remove_collection_item(db, principal.id, brand_id, collection_id, product_id)


@router.delete("/brands/{brand_id}/product-collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(brand_id: int, collection_id: int, principal: CatalogManager, db: DbSession) -> None:
    await svc.delete_collection(db, principal.id, brand_id, collection_id)


# ---------------------------------------------------------------- admin: merchant-feed products
@router.post("/admin/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def admin_create_product(body: AdminProductCreate, principal: CatalogAdmin, db: DbSession) -> dict:
    product = await svc.create_merchant_product(db, principal.id, body)
    return (await svc.product_cards(db, [product]))[0]


@router.patch("/admin/products/{product_id}", response_model=ProductOut)
async def admin_update_product(product_id: int, body: ProductUpdate, principal: CatalogAdmin, db: DbSession) -> dict:
    product = await svc.get_admin_product(db, product_id)
    return (await svc.product_cards(db, [await svc.update_product(db, product, body)]))[0]


@router.delete("/admin/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_product(product_id: int, principal: CatalogAdmin, db: DbSession) -> None:
    await svc.delete_product(db, await svc.get_admin_product(db, product_id))

