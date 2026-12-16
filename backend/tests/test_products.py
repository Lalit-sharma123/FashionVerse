from __future__ import annotations

import io
import secrets

from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select, update

from app.db.models.business import BrandMember, BrandProfile
from app.db.models.commerce import Product, ProductReview
from app.db.models.identity import UserPreferences
from app.db.session import SessionLocal
from app.main import app
from app.services.registries import MODERATION_TARGETS

BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


# ---------------------------------------------------------------- helpers (imported by test_affiliates)
async def make_brand(owner_id: int, name: str = "Acme Wear", members: dict[int, str] | None = None) -> int:
    async with SessionLocal() as s:
        brand = BrandProfile(owner_user_id=owner_id, name=name, slug=f"{name.lower().replace(' ', '-')}-{secrets.token_hex(3)}")
        s.add(brand)
        await s.flush()
        s.add(BrandMember(brand_id=brand.id, user_id=owner_id, role="owner"))
        for uid, role in (members or {}).items():
            s.add(BrandMember(brand_id=brand.id, user_id=uid, role=role))
        await s.commit()
        return brand.id


def product_body(**overrides) -> dict:
    body = {
        "name": "Floral Summer Dress", "description": "Light cotton midi dress with a floral print",
        "category": "Dresses", "subcategory": "Midi", "gender": "women", "price_paise": 199_900,
        "compare_at_price_paise": 299_900, "colors": ["Red", "White"], "sizes": ["s", "m", "l"],
        "materials": ["cotton"], "tags": ["summer", "floral"], "product_url": "https://shop.example.com/p/dress-1",
    }
    body.update(overrides)
    return body


def ip_client(ip: str) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app, client=(ip, 40000)), base_url="http://test/api/v1",
                       headers={"user-agent": BROWSER_UA})


async def admin_merchant(client, admin, slug: str = "shopco", **kw) -> dict:
    r = await client.post("/admin/merchants", headers=admin.headers, json={
        "name": kw.pop("name", "Shop Co"), "slug": slug, "website": "https://shop.example.com",
        "affiliate_network": "direct", "default_commission_bps": 1000, "cookie_days": 30, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def merchant_product(client, admin, merchant_id: int, **overrides) -> dict:
    r = await client.post("/admin/products", headers=admin.headers,
                          json={**product_body(**overrides), "merchant_id": merchant_id})
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- catalog management
async def test_brand_catalog_crud_and_tenancy(client, make_user):
    owner = await make_user("brandowner", account_type="brand")
    outsider = await make_user("otherbrand", account_type="brand")
    shopper = await make_user("shopper1")
    brand_id = await make_brand(owner.id)
    await make_brand(outsider.id, "Other Label")

    r = await client.post(f"/brands/{brand_id}/products", headers=owner.headers, json=product_body())
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["category"] == "dresses" and p["colors"] == ["red", "white"] and p["sizes"] == ["S", "M", "L"]
    assert p["discount_bps"] == 3334 and p["brand"]["id"] == brand_id

    # Outsiders (other brand, or no products:manage permission) cannot touch the catalog.
    assert (await client.post(f"/brands/{brand_id}/products", headers=outsider.headers,
                              json=product_body())).status_code == 403
    assert (await client.patch(f"/brands/{brand_id}/products/{p['id']}", headers=outsider.headers,
                               json={"price_paise": 1})).status_code == 403
    assert (await client.post(f"/brands/{brand_id}/products", headers=shopper.headers,
                              json=product_body())).status_code == 403

    # Validation: https only, compare_at >= price, bounded lists.
    assert (await client.post(f"/brands/{brand_id}/products", headers=owner.headers,
                              json=product_body(product_url="http://insecure.example.com"))).status_code == 422
    assert (await client.post(f"/brands/{brand_id}/products", headers=owner.headers,
                              json=product_body(compare_at_price_paise=100))).status_code == 422
    assert (await client.post(f"/brands/{brand_id}/products", headers=owner.headers,
                              json=product_body(colors=[f"c{i}" for i in range(25)]))).status_code == 422
    r = await client.patch(f"/brands/{brand_id}/products/{p['id']}", headers=owner.headers,
                           json={"price_paise": 400_000})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_compare_at_price"
    r = await client.patch(f"/brands/{brand_id}/products/{p['id']}", headers=owner.headers,
                           json={"price_paise": 249_900, "name": "Floral Midi Dress"})
    assert r.status_code == 200 and r.json()["price_paise"] == 249_900 and r.json()["name"] == "Floral Midi Dress"

    # Variants
    r = await client.post(f"/brands/{brand_id}/products/{p['id']}/variants", headers=owner.headers,
                          json={"sku": "FSD-RED-S", "color": "Red", "size": "s", "stock_quantity": 5})
    assert r.status_code == 201 and r.json()["size"] == "S"
    variant_id = r.json()["id"]
    assert (await client.post(f"/brands/{brand_id}/products/{p['id']}/variants", headers=owner.headers,
                              json={"sku": "FSD-RED-S"})).status_code == 409
    r = await client.patch(f"/brands/{brand_id}/products/{p['id']}/variants/{variant_id}", headers=owner.headers,
                           json={"availability": "out_of_stock"})
    assert r.status_code == 200 and r.json()["availability"] == "out_of_stock"

    detail = (await client.get(f"/products/{p['id']}")).json()
    assert detail["variants"][0]["sku"] == "FSD-RED-S" and detail["wishlisted"] is False
    assert detail["rating_summary"]["count"] == 0

    # Bulk availability only touches this brand's products.
    r2 = await client.post(f"/brands/{brand_id}/products", headers=owner.headers, json=product_body(name="Linen Shirt"))
    r = await client.post(f"/brands/{brand_id}/products/bulk-availability", headers=owner.headers,
                          json={"product_ids": [p["id"], r2.json()["id"], 999999], "availability": "preorder"})
    assert r.json() == {"updated": 2}
    assert (await client.get(f"/products/{p['id']}")).json()["availability"] == "preorder"

    listing = (await client.get(f"/brands/{brand_id}/products", headers=owner.headers)).json()
    assert listing["total"] == 2

    assert (await client.delete(f"/brands/{brand_id}/products/{p['id']}", headers=owner.headers)).status_code == 204
    assert (await client.get(f"/products/{p['id']}")).status_code == 404


async def test_product_image_upload(client, make_user):
    owner = await make_user("imgowner", account_type="brand")
    brand_id = await make_brand(owner.id)
    p = (await client.post(f"/brands/{brand_id}/products", headers=owner.headers, json=product_body())).json()
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), (200, 30, 40)).save(buf, "PNG")
    r = await client.post(f"/brands/{brand_id}/products/{p['id']}/images", headers=owner.headers,
                          files={"file": ("x.png", buf.getvalue(), "image/png")})
    assert r.status_code == 201, r.text
    url = r.json()["image_urls"][-1]
    r = await client.request("DELETE", f"/brands/{brand_id}/products/{p['id']}/images", headers=owner.headers,
                             params={"url": url})
    assert r.status_code == 200 and url not in r.json()["image_urls"]
    r = await client.post(f"/brands/{brand_id}/products/{p['id']}/images", headers=owner.headers,
                          files={"file": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 400


async def test_admin_merchants_and_feed_products(client, make_user):
    admin = await make_user("admin1", roles=("admin",))
    user = await make_user("plain1")
    m = await admin_merchant(client, admin)
    assert m["postback_secret"] and m["has_postback_secret"] is True
    assert (await client.post("/admin/merchants", headers=user.headers,
                              json={"name": "X Shop", "slug": "xshop"})).status_code == 403
    assert (await client.post("/admin/merchants", headers=admin.headers,
                              json={"name": "Dup", "slug": "shopco"})).status_code == 409
    got = (await client.get(f"/admin/merchants/{m['id']}", headers=admin.headers)).json()
    assert "postback_secret" not in got or got.get("postback_secret") is None

    product = await merchant_product(client, admin, m["id"])
    assert product["merchant"]["slug"] == "shopco"
    assert (await client.post("/admin/products", headers=user.headers,
                              json={**product_body(), "merchant_id": m["id"]})).status_code == 403
    # Deactivating the merchant hides its products from discovery.
    r = await client.patch(f"/admin/merchants/{m['id']}", headers=admin.headers, json={"is_active": False})
    assert r.status_code == 200
    assert (await client.get(f"/products/{product['id']}")).status_code == 404
    rotated = (await client.post(f"/admin/merchants/{m['id']}/rotate-secret", headers=admin.headers)).json()
    assert rotated["postback_secret"] and rotated["postback_secret"] != m["postback_secret"]


# ---------------------------------------------------------------- discovery
async def _seed_catalog(client, owner, brand_id):
    items = [
        product_body(name="Floral Summer Dress", price_paise=199_900, compare_at_price_paise=299_900),
        product_body(name="Red Maxi Dress", subcategory="Maxi", price_paise=349_900, compare_at_price_paise=None,
                     colors=["red"], tags=["party"], description="Flowing maxi dress for evenings"),
        product_body(name="Blue Denim Jacket", category="Jackets", subcategory="Denim", gender="unisex",
                     price_paise=259_900, compare_at_price_paise=None, colors=["blue"], sizes=["M", "XL"],
                     tags=["denim"], description="Classic denim jacket"),
        product_body(name="White Linen Shirt", category="Shirts", subcategory="Casual", gender="men",
                     price_paise=149_900, compare_at_price_paise=179_900, colors=["white"], sizes=["L"],
                     tags=["linen", "summer"], description="Breathable linen shirt"),
        product_body(name="Floral Wrap Dress", subcategory="Midi", price_paise=229_900, compare_at_price_paise=None,
                     colors=["white", "pink"], tags=["floral"], description="Wrap dress with floral print"),
    ]
    ids = []
    for body in items:
        r = await client.post(f"/brands/{brand_id}/products", headers=owner.headers, json=body)
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    return ids


async def test_search_filters_and_sorting(client, make_user):
    owner = await make_user("searchbrand", account_type="brand")
    brand_id = await make_brand(owner.id, "Bloom")
    floral, maxi, jacket, shirt, wrap = await _seed_catalog(client, owner, brand_id)

    r = (await client.get("/products", params={"q": "floral dress"})).json()
    assert {i["id"] for i in r["items"]} == {floral, wrap}
    r = (await client.get("/products", params={"q": "dresses"})).json()  # stemming
    assert {floral, maxi, wrap} <= {i["id"] for i in r["items"]}
    r = (await client.get("/products", params={"q": "linen"})).json()
    assert [i["id"] for i in r["items"]] == [shirt]

    r = (await client.get("/products", params={"category": "Dresses", "sort": "price_asc"})).json()
    assert [i["id"] for i in r["items"]] == [floral, wrap, maxi] and r["total"] == 3
    r = (await client.get("/products", params={"category": "dresses", "sort": "price_desc"})).json()
    assert [i["id"] for i in r["items"]] == [maxi, wrap, floral]
    r = (await client.get("/products", params={"on_sale": "true"})).json()
    assert {i["id"] for i in r["items"]} == {floral, shirt}
    r = (await client.get("/products", params={"color": "White", "size": "l"})).json()
    assert {i["id"] for i in r["items"]} == {floral, shirt, wrap}
    r = (await client.get("/products", params={"color": "blue", "size": "XL"})).json()
    assert [i["id"] for i in r["items"]] == [jacket]
    r = (await client.get("/products", params={"min_price": 200_000, "max_price": 300_000})).json()
    assert {i["id"] for i in r["items"]} == {wrap, jacket}
    r = (await client.get("/products", params={"gender": "men"})).json()  # unisex included
    assert {i["id"] for i in r["items"]} == {shirt, jacket}
    r = (await client.get("/products", params={"subcategory": "midi", "sort": "newest", "limit": 1})).json()
    assert r["total"] == 2 and r["items"][0]["id"] == wrap
    assert (await client.get("/products", params={"min_price": 5, "max_price": 1})).status_code == 400
    assert (await client.get("/products", params={"sort": "bogus"})).status_code == 422

    ac = (await client.get("/products/autocomplete", params={"q": "flor"})).json()
    assert {p["id"] for p in ac["products"]} == {floral, wrap}
    ac = (await client.get("/products/autocomplete", params={"q": "jack"})).json()
    assert ac["products"][0]["id"] == jacket and "jackets" in ac["categories"]
    ac = (await client.get("/products/autocomplete", params={"q": "bloo"})).json()
    assert ac["brands"][0]["id"] == brand_id


async def test_similar_and_compare(client, make_user):
    owner = await make_user("simbrand", account_type="brand")
    brand_id = await make_brand(owner.id)
    floral, maxi, jacket, shirt, wrap = await _seed_catalog(client, owner, brand_id)

    sims = (await client.get(f"/products/{floral}/similar")).json()
    ids = [s["product"]["id"] for s in sims]
    assert ids[0] == wrap and maxi in ids and jacket not in ids and shirt not in ids
    top = sims[0]
    assert "same_subcategory" in top["reasons"] and "similar_price" in top["reasons"]
    assert any(r.startswith("shared_colors") for r in top["reasons"]) and top["score"] > sims[-1]["score"]

    cmp_ = (await client.get("/products/compare", params={"ids": f"{floral},{jacket},{shirt}"})).json()
    assert [p["id"] for p in cmp_["products"]] == [floral, jacket, shirt]
    assert cmp_["attributes"]["price_paise"] == [199_900, 259_900, 149_900]
    assert cmp_["lowest_price_id"] == shirt
    assert (await client.get("/products/compare", params={"ids": str(floral)})).status_code == 400
    assert (await client.get("/products/compare", params={"ids": f"{floral},999999"})).status_code == 404


async def test_wishlist_trending_and_recommendations(client, make_user):
    owner = await make_user("wishbrand", account_type="brand")
    brand_id = await make_brand(owner.id, "Wish Label")
    floral, maxi, jacket, shirt, wrap = await _seed_catalog(client, owner, brand_id)
    u = await make_user("wisher")

    r = await client.post(f"/wishlist/{floral}", headers=u.headers)
    assert r.json() == {"product_id": floral, "wishlisted": True, "wishlist_count": 1}
    assert (await client.post(f"/wishlist/{floral}", headers=u.headers)).json()["wishlist_count"] == 1  # idempotent
    assert (await client.post("/wishlist/999999", headers=u.headers)).status_code == 404
    page = (await client.get("/wishlist", headers=u.headers)).json()
    assert page["total"] == 1 and page["items"][0]["product"]["id"] == floral
    assert (await client.get(f"/products/{floral}", headers=u.headers)).json()["wishlisted"] is True
    assert (await client.delete(f"/wishlist/{floral}", headers=u.headers)).json()["wishlist_count"] == 0
    assert (await client.delete(f"/wishlist/{floral}", headers=u.headers)).json()["wishlist_count"] == 0
    await client.post(f"/wishlist/{floral}", headers=u.headers)

    # Trending: unique clicks + wishlists in the window.
    async with ip_client("198.51.100.7") as c1, ip_client("198.51.100.8") as c2:
        for c in (c1, c2):
            assert (await c.post(f"/products/{jacket}/click", json={"source": "search"})).json()["counted"] is True
    trend = (await client.get("/products/trending")).json()
    assert [t["product"]["id"] for t in trend[:2]] == [jacket, floral]
    assert trend[0]["score"] == 2 and trend[0]["reasons"] == ["trending"]

    # Recommendations from preferences + wishlist, excluding wishlisted items.
    async with SessionLocal() as s:
        await s.execute(update(UserPreferences).where(UserPreferences.user_id == u.id)
                        .values(categories=["shirts"], preferred_colors=["blue"]))
        await s.commit()
    rec = (await client.get("/products/recommended", headers=u.headers)).json()
    rec_ids = [x["product"]["id"] for x in rec]
    assert floral not in rec_ids and rec_ids[0] == shirt and "preferred_category" in rec[0]["reasons"]
    assert {wrap, maxi, jacket} <= set(rec_ids)
    anon = (await client.get("/products/recommended")).json()
    assert anon[0]["product"]["id"] == jacket and anon[0]["reasons"] == ["trending"]


async def test_reviews_ratings_and_helpful_votes(client, make_user):
    owner = await make_user("revbrand", account_type="brand")
    brand_id = await make_brand(owner.id)
    pid = (await client.post(f"/brands/{brand_id}/products", headers=owner.headers, json=product_body())).json()["id"]
    a, b, c = await make_user("reva"), await make_user("revb"), await make_user("revc")

    r = await client.post(f"/products/{pid}/reviews", headers=a.headers,
                          json={"rating": 5, "title": "Lovely", "body": "Fits great", "fit_feedback": "true"})
    assert r.status_code == 201, r.text
    ra = r.json()
    assert ra["author"]["username"] == "reva" and ra["is_verified_purchase"] is False
    assert (await client.post(f"/products/{pid}/reviews", headers=a.headers, json={"rating": 4})).status_code == 409
    rb = (await client.post(f"/products/{pid}/reviews", headers=b.headers,
                            json={"rating": 2, "fit_feedback": "small"})).json()
    r = await client.post(f"/products/{pid}/reviews", headers=c.headers,
                          json={"rating": 1, "body": "Guaranteed profit, DM for promo!"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "content_rejected"
    assert (await client.post(f"/products/{pid}/reviews", headers=c.headers, json={"rating": 6})).status_code == 422

    d = (await client.get(f"/products/{pid}")).json()
    assert d["rating_avg"] == 3.5 and d["rating_count"] == 2
    assert d["rating_summary"]["distribution"]["5"] == 1 and d["rating_summary"]["fit"] == {"small": 1, "true": 1,
                                                                                             "large": 0}

    # Helpful votes: once per user, not on your own review.
    assert (await client.post(f"/reviews/{rb['id']}/helpful", headers=a.headers)).json()["helpful_count"] == 1
    assert (await client.post(f"/reviews/{rb['id']}/helpful", headers=a.headers)).status_code == 409
    assert (await client.post(f"/reviews/{rb['id']}/helpful", headers=b.headers)).status_code == 400
    assert (await client.post(f"/reviews/{rb['id']}/helpful", headers=c.headers)).json()["helpful_count"] == 2
    lst = (await client.get(f"/products/{pid}/reviews", params={"sort": "helpful"}, headers=a.headers)).json()
    assert [x["id"] for x in lst["items"]] == [rb["id"], ra["id"]] and lst["items"][0]["viewer_found_helpful"] is True
    lst = (await client.get(f"/products/{pid}/reviews", params={"sort": "newest"})).json()
    assert [x["id"] for x in lst["items"]] == [rb["id"], ra["id"]]

    # Edit/delete own only; aggregates follow.
    assert (await client.patch(f"/reviews/{rb['id']}", headers=a.headers, json={"rating": 5})).status_code == 403
    assert (await client.patch(f"/reviews/{rb['id']}", headers=b.headers, json={"rating": 4})).json()["rating"] == 4
    assert (await client.get(f"/products/{pid}")).json()["rating_avg"] == 4.5
    assert (await client.delete(f"/reviews/{ra['id']}", headers=b.headers)).status_code == 403
    assert (await client.delete(f"/reviews/{ra['id']}", headers=a.headers)).status_code == 204
    d = (await client.get(f"/products/{pid}")).json()
    assert d["rating_avg"] == 4.0 and d["rating_count"] == 1
    # After deleting, the user may review again.
    assert (await client.post(f"/products/{pid}/reviews", headers=a.headers, json={"rating": 3})).status_code == 201

    # Moderation target hides the review and recomputes the rating.
    target = MODERATION_TARGETS["product_review"]
    async with SessionLocal() as s:
        assert await target.owner_of(s, rb["id"]) == b.id
        await target.hide(s, rb["id"], "spam")
        await s.commit()
    d = (await client.get(f"/products/{pid}")).json()
    assert d["rating_count"] == 1 and d["rating_avg"] == 3.0
    async with SessionLocal() as s:
        await target.restore(s, rb["id"])
        await s.commit()
        assert (await s.execute(select(Product.rating_count).where(Product.id == pid))).scalar_one() == 2
        assert (await s.get(ProductReview, rb["id"])).hidden_reason is None


async def test_collections(client, make_user):
    owner = await make_user("collbrand", account_type="brand")
    other = await make_user("collother", account_type="brand")
    brand_id = await make_brand(owner.id)
    other_brand = await make_brand(other.id, "Elsewhere")
    pid = (await client.post(f"/brands/{brand_id}/products", headers=owner.headers, json=product_body())).json()["id"]
    foreign = (await client.post(f"/brands/{other_brand}/products", headers=other.headers,
                                 json=product_body())).json()["id"]

    coll = (await client.post(f"/brands/{brand_id}/product-collections", headers=owner.headers,
                              json={"name": "Summer Edit"})).json()
    r = await client.post(f"/brands/{brand_id}/product-collections/{coll['id']}/publish", headers=owner.headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "collection_empty"
    r = await client.post(f"/brands/{brand_id}/product-collections/{coll['id']}/items", headers=owner.headers,
                          json={"product_ids": [foreign]})
    assert r.status_code == 400
    r = await client.post(f"/brands/{brand_id}/product-collections/{coll['id']}/items", headers=owner.headers,
                          json={"product_ids": [pid]})
    assert r.json()["product_count"] == 1
    assert (await client.post(f"/brands/{brand_id}/product-collections/{coll['id']}/publish",
                              headers=other.headers)).status_code == 403
    assert (await client.get(f"/product-collections/{coll['id']}")).status_code == 404  # unpublished
    assert (await client.post(f"/brands/{brand_id}/product-collections/{coll['id']}/publish",
                              headers=owner.headers)).json()["is_published"] is True
    detail = (await client.get(f"/product-collections/{coll['id']}")).json()
    assert [p["id"] for p in detail["products"]] == [pid]
    assert len((await client.get(f"/brands/{brand_id}/product-collections")).json()) == 1
