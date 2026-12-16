"""Creator profile, portfolio, rates, public profile, discovery and media kits."""

from __future__ import annotations

from tests.test_campaigns import make_creator, sql


async def test_profile_upsert_and_permissions(client, make_user):
    plain = await make_user()
    assert (await client.put("/creators/me", headers=plain.headers, json={})).status_code == 403
    creator = await make_user(account_type="creator")
    r = await client.get("/creators/me", headers=creator.headers)
    assert r.status_code == 404
    r = await client.put("/creators/me", headers=creator.headers,
                         json={"category": "Streetwear", "niches": ["Sneakers", "sneakers", "Denim"], "country": "in",
                               "min_budget_paise": 200_000})
    assert r.status_code == 200
    body = r.json()
    assert body["category"] == "streetwear" and body["niches"] == ["sneakers", "denim"] and body["country"] == "IN"
    assert body["is_verified"] is False and body["engagement_rate_bps"] == 0
    r = await client.put("/creators/me", headers=creator.headers, json={"category": "ethnic", "country": "india"})
    assert r.status_code == 422
    r = await client.put("/creators/me", headers=creator.headers, json={"category": "ethnic"})
    assert r.json()["category"] == "ethnic" and r.json()["niches"] == []


async def test_portfolio_and_rates_crud(client, make_user):
    creator = await make_creator(client, make_user)
    other = await make_creator(client, make_user)
    r = await client.post("/creators/me/portfolio", headers=creator.headers, json={"title": "No media"})
    assert r.status_code == 400
    r = await client.post("/creators/me/portfolio", headers=creator.headers,
                          json={"title": "Lookbook", "media_url": "https://cdn.test/a.jpg", "brand_name": "Zara"})
    assert r.status_code == 201
    item = r.json()
    r = await client.post("/creators/me/portfolio", headers=creator.headers,
                          json={"title": "Bad", "media_url": "javascript:alert(1)"})
    assert r.status_code == 422
    r = await client.patch(f"/creators/me/portfolio/{item['id']}", headers=other.headers, json={"title": "Mine"})
    assert r.status_code == 404
    r = await client.patch(f"/creators/me/portfolio/{item['id']}", headers=creator.headers, json={"position": 3})
    assert r.json()["position"] == 3
    post_id = (await sql("INSERT INTO posts (author_id, post_type, visibility, status, categories, colors, is_sponsored, "
                         "like_count, comment_count, share_count, save_count, repost_count, view_count, quality_score) "
                         "VALUES (:a, 'image', 'public', 'published', '{}', '{}', false, 0, 0, 0, 0, 0, 0, 0.5) "
                         "RETURNING id", a=other.id)).scalar_one()
    r = await client.post("/creators/me/portfolio", headers=creator.headers, json={"title": "Stolen", "post_id": post_id})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_post"

    r = await client.post("/creators/me/rates", headers=creator.headers,
                          json={"deliverable_type": "reel", "price_paise": 300_000})
    assert r.status_code == 201
    hidden = (await client.post("/creators/me/rates", headers=creator.headers,
                                json={"deliverable_type": "event", "price_paise": 900_000, "is_public": False})).json()
    assert (await client.post("/creators/me/rates", headers=creator.headers,
                              json={"deliverable_type": "tweet", "price_paise": 1})).status_code == 422
    assert (await client.post("/creators/me/rates", headers=creator.headers,
                              json={"deliverable_type": "post", "price_paise": 0})).status_code == 422
    assert len((await client.get("/creators/me/rates", headers=creator.headers)).json()) == 2

    public = (await client.get(f"/creators/{creator.id}")).json()
    assert [r["deliverable_type"] for r in public["rates"]] == ["reel"]
    assert public["portfolio"][0]["brand_name"] == "Zara"
    assert public["metrics"]["followers"] == {"value": 5000, "source": "platform_measured"}
    assert public["metrics"]["min_budget_paise"]["source"] == "self_reported"
    own = (await client.get(f"/creators/{creator.id}", headers=creator.headers)).json()
    assert len(own["rates"]) == 2

    assert (await client.delete(f"/creators/me/rates/{hidden['id']}", headers=other.headers)).status_code == 404
    assert (await client.delete(f"/creators/me/rates/{hidden['id']}", headers=creator.headers)).status_code == 204
    assert (await client.delete(f"/creators/me/portfolio/{item['id']}", headers=creator.headers)).status_code == 204


async def test_public_profile_privacy_blocks_and_status(client, make_user):
    creator = await make_creator(client, make_user)
    await client.post("/creators/me/portfolio", headers=creator.headers,
                      json={"title": "Look", "media_url": "https://cdn.test/a.jpg"})
    viewer = await make_user()
    await sql("UPDATE user_privacy_settings SET is_private = true WHERE user_id = :u", u=creator.id)
    r = await client.get(f"/creators/{creator.id}", headers=viewer.headers)
    assert r.status_code == 200 and r.json()["portfolio"] == [] and r.json()["portfolio_hidden"] is True
    await sql("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)", a=creator.id, b=viewer.id)
    assert (await client.get(f"/creators/{creator.id}", headers=viewer.headers)).status_code == 404
    await sql("UPDATE users SET status = 'banned' WHERE id = :u", u=creator.id)
    assert (await client.get(f"/creators/{creator.id}")).status_code == 404
    assert (await client.get(f"/creators/{viewer.id}")).status_code == 404  # not a creator


async def test_discover_filters_and_sorting(client, make_user):
    brand = await make_user(account_type="brand")
    small = await make_creator(client, make_user, followers=1_000, engagement_bps=900, city="Pune")
    big = await make_creator(client, make_user, followers=90_000, engagement_bps=200, category="ethnic",
                             niches=["sarees"])
    mid = await make_creator(client, make_user, followers=20_000, engagement_bps=500, min_budget_paise=900_000)
    banned = await make_creator(client, make_user, followers=50_000)
    await sql("UPDATE users SET status = 'suspended' WHERE id = :u", u=banned.id)
    await client.post("/creators/me/rates", headers=small.headers, json={"deliverable_type": "post", "price_paise": 50_000})
    await sql("UPDATE creator_profiles SET avg_campaign_rating = 4.8, completed_collaborations = 6 WHERE user_id = :u",
              u=mid.id)

    creator_viewer = await make_creator(client, make_user)
    assert (await client.get("/creators/discover", headers=creator_viewer.headers)).status_code == 403

    async def ids(**params):
        r = await client.get("/creators/discover", headers=brand.headers, params=params)
        assert r.status_code == 200, r.text
        return [c["user_id"] for c in r.json()["items"]]

    everyone = await ids(sort="followers")
    assert banned.id not in everyone
    assert everyone == [big.id, mid.id, creator_viewer.id, small.id]
    assert await ids(sort="engagement", limit=1) == [small.id]
    assert await ids(min_followers=10_000, max_followers=50_000) == [mid.id]
    assert await ids(min_engagement_bps=400, sort="engagement") == [small.id, mid.id, creator_viewer.id]
    assert await ids(category="ethnic") == [big.id]
    assert await ids(niche="sarees") == [big.id]
    assert await ids(city="pune") == [small.id]
    assert mid.id not in await ids(budget_max_paise=100_000)
    assert small.id in await ids(budget_max_paise=100_000)
    assert await ids(min_rating=4.5) == [mid.id]
    assert await ids(min_completed=5) == [mid.id]
    assert await ids(sort="rating", limit=1) == [mid.id]
    await sql("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)", a=big.id, b=brand.id)
    assert big.id not in await ids()


async def test_media_kit_generate_and_share(client, make_user):
    creator = await make_creator(client, make_user, contact_preference="email", contact_email="me@test.io")
    await client.post("/creators/me/rates", headers=creator.headers, json={"deliverable_type": "reel", "price_paise": 1})
    await sql("INSERT INTO posts (author_id, post_type, visibility, status, published_at, categories, colors, "
              "is_sponsored, like_count, comment_count, share_count, save_count, repost_count, view_count, quality_score) "
              "VALUES (:a, 'image', 'public', 'published', now(), '{}', '{}', false, 42, 3, 1, 2, 0, 0, 0.5)",
              a=creator.id)
    assert (await client.get("/creators/me/media-kit", headers=creator.headers)).status_code == 404
    r = await client.post("/creators/me/media-kit", headers=creator.headers)
    assert r.status_code == 200
    kit = r.json()
    snap = kit["snapshot"]
    assert snap["metrics"]["followers"] == {"value": 5000, "source": "platform_measured"}
    assert snap["rates"][0]["price_paise"]["source"] == "self_reported"
    assert snap["creator"]["contact_email"] == {"value": "me@test.io", "source": "self_reported"}
    assert snap["top_posts"][0]["likes"]["value"] == 42
    shared = await client.get(f"/media-kits/{kit['share_token']}")
    assert shared.status_code == 200 and shared.json()["snapshot"]["creator"]["username"] == creator.username
    r = await client.post("/creators/me/media-kit", headers=creator.headers, json={"rotate_token": True})
    assert r.json()["share_token"] != kit["share_token"]
    assert (await client.get(f"/media-kits/{kit['share_token']}")).status_code == 404
