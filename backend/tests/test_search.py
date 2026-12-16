from __future__ import annotations

from app.core.security import utcnow
from app.db.models.business import BrandProfile, CreatorProfile
from app.db.models.communities import Community
from app.db.session import SessionLocal
from tests.test_posts import block, make_post, set_private


async def _world(client, make_user):
    """alice (viewer) blocks bob; carol is private; 'stylexdave' only matches 'style_' if '_' were a wildcard."""
    alice = await make_user("alice")
    bob = await make_user("style_bob")
    carol = await make_user("style_carol")
    dave = await make_user("stylexdave", account_type="creator")
    await block(alice, bob)
    await set_private(carol)
    posts = {
        "bob": await make_post(client, bob, caption="sunset linen #sunset"),
        "carol": await make_post(client, carol, caption="sunset linen #sunset"),
        "dave": await make_post(client, dave, caption="sunset linen #sunset"),
    }
    async with SessionLocal() as s:
        s.add_all([
            BrandProfile(owner_user_id=dave.id, name="Sunset Apparel", slug="sunset-apparel"),
            BrandProfile(owner_user_id=dave.id, name="Sunset Gone", slug="sunset-gone", deleted_at=utcnow()),
            CreatorProfile(user_id=dave.id, niches=["street"]),
            Community(slug="sunset-walkers", name="Sunset Walkers", visibility="public", owner_id=dave.id),
            Community(slug="sunset-club", name="Sunset Club", visibility="private", owner_id=dave.id),
            Community(slug="bob-sunsets", name="Sunset Bobs", visibility="public", owner_id=bob.id),
        ])
        await s.commit()
    return alice, bob, carol, dave, posts


def _names(items, key="username"):
    return sorted(i[key] for i in items)


async def test_search_visibility_blocks_privacy_and_anonymous(client, make_user):
    alice, bob, carol, dave, posts = await _world(client, make_user)

    # Signed in: blocked users and their content are hidden both ways; private accounts are findable,
    # but their posts are not (alice does not follow carol).
    r = await client.get("/search", headers=alice.headers, params={"q": "style", "type": "users"})
    assert r.status_code == 200, r.text
    assert _names(r.json()["users"]) == ["style_carol", "stylexdave"]
    r = await client.get("/search", headers=bob.headers, params={"q": "ali", "type": "users"})
    assert r.json()["users"] == []
    r = await client.get("/search", headers=alice.headers, params={"q": "sunset", "type": "posts"})
    assert [p["id"] for p in r.json()["posts"]] == [posts["dave"]["id"]]
    r = await client.get("/search", headers=carol.headers, params={"q": "sunset", "type": "posts"})
    assert {p["id"] for p in r.json()["posts"]} == {p["id"] for p in posts.values()}  # own + public posts
    r = await client.get("/search", headers=alice.headers, params={"q": "sunset", "type": "communities"})
    assert _names(r.json()["communities"], "slug") == ["sunset-club", "sunset-walkers"]  # bob's is hidden

    # Anonymous: public results only (no private accounts, no private communities).
    r = await client.get("/search", params={"q": "style", "type": "users"})
    assert r.status_code == 200
    assert _names(r.json()["users"]) == ["style_bob", "stylexdave"]
    r = await client.get("/search", params={"q": "sunset", "type": "posts"})
    assert {p["id"] for p in r.json()["posts"]} == {posts["bob"]["id"], posts["dave"]["id"]}
    r = await client.get("/search", params={"q": "sunset", "type": "communities"})
    assert _names(r.json()["communities"], "slug") == ["bob-sunsets", "sunset-walkers"]

    # type=all returns a few of each kind.
    r = await client.get("/search", params={"q": "sunset"})
    body = r.json()
    assert body["type"] == "all" and body["next_cursor"] is None
    assert {p["id"] for p in body["posts"]} == {posts["bob"]["id"], posts["dave"]["id"]}
    assert [b["slug"] for b in body["brands"]] == ["sunset-apparel"]
    assert [h["name"] for h in body["hashtags"]] == ["sunset"]
    assert body["users"] == [] and body["products"] == []
    r = await client.get("/search", headers=alice.headers, params={"q": "style", "type": "creators"})
    assert [c["username"] for c in r.json()["creators"]] == ["stylexdave"]
    r = await client.get("/search", params={"q": "style", "type": "all", "limit": 1})
    assert len(r.json()["users"]) == 1


async def test_search_like_escape_pagination_and_validation(client, make_user):
    alice, *_ = await _world(client, make_user)

    # '_' is literal: 'style_' must not match 'stylexdave'.
    r = await client.get("/search", headers=alice.headers, params={"q": "style_", "type": "users"})
    assert _names(r.json()["users"]) == ["style_carol"]
    r = await client.get("/search", params={"q": "style_", "type": "users"})
    assert _names(r.json()["users"]) == ["style_bob"]
    for q in ("%", "_", "\\"):
        r = await client.get("/search", params={"q": q, "type": "brands"})
        assert r.status_code == 200 and r.json()["brands"] == [], q
        assert (await client.get("/search", params={"q": q, "type": "users"})).json()["users"] == []
        assert (await client.get("/search", params={"q": q, "type": "communities"})).json()["communities"] == []

    # Offset cursor pagination for a single type.
    r = await client.get("/search", params={"q": "s", "type": "users", "limit": 1})
    first = r.json()
    assert len(first["users"]) == 1 and first["next_cursor"]
    second = (await client.get("/search", params={"q": "s", "type": "users", "limit": 1,
                                                    "cursor": first["next_cursor"]})).json()
    assert len(second["users"]) == 1 and second["users"][0]["id"] != first["users"][0]["id"]
    assert second["next_cursor"] is None

    assert (await client.get("/search", params={"q": "", "type": "users"})).status_code == 422
    assert (await client.get("/search", params={"q": "x", "type": "nope"})).status_code == 422
    assert (await client.get("/search", params={"q": "   ", "type": "users"})).status_code == 400
    assert (await client.get("/search", params={"q": "x", "type": "users", "cursor": "!!"})).status_code == 400


async def test_search_rate_limited(client, make_user):
    from app.services.platform_settings import set_setting

    async with SessionLocal() as s:
        await set_setting(s, "search.requests_per_minute", 2, updated_by_id=None)
        await s.commit()
    assert (await client.get("/search", params={"q": "a"})).status_code == 200
    assert (await client.get("/search", params={"q": "a"})).status_code == 200
    assert (await client.get("/search", params={"q": "a"})).status_code == 429
