"""Brands, brand teams/tenancy, follows, and agencies acting for client brands (incl. budget caps)."""

from __future__ import annotations

from app.db.session import SessionLocal
from app.services.rbac import get_user_roles
from tests.test_campaigns import campaign_body, make_brand, make_campaign, sql


async def test_create_brand_slug_and_permissions(client, make_user):
    plain = await make_user()
    r = await client.post("/brands", headers=plain.headers, json={"name": "Nope"})
    assert r.status_code == 403
    owner = await make_user(account_type="brand")
    r = await client.post("/brands", headers=owner.headers, json={"name": "Urban Thread", "categories": ["Streetwear"]})
    assert r.status_code == 201
    brand = r.json()
    assert brand["slug"] == "urban-thread" and brand["categories"] == ["streetwear"]
    r = await client.post("/brands", headers=owner.headers, json={"name": "Urban Thread"})
    assert r.json()["slug"] == "urban-thread-2"
    r = await client.post("/brands", headers=owner.headers, json={"name": "Other", "slug": "urban-thread"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "slug_taken"
    assert (await client.post("/brands", headers=owner.headers, json={"name": "X1", "slug": "123"})).status_code == 422

    r = await client.get("/brands/urban-thread")
    assert r.status_code == 200 and r.json()["id"] == brand["id"] and r.json()["my_role"] is None
    r = await client.get(f"/brands/{brand['id']}", headers=owner.headers)
    assert r.json()["my_role"] == "owner"
    r = await client.get("/brands", params={"q": "urban", "category": "streetwear"})
    assert r.json()["total"] == 1
    assert (await client.get("/brands", params={"verified": True})).json()["total"] == 0
    r = await client.get("/users/me/brands", headers=owner.headers)
    assert {b["slug"] for b in r.json()} == {"urban-thread", "urban-thread-2"} and r.json()[0]["role"] == "owner"


async def test_team_management_and_tenancy(client, make_user):
    owner, brand = await make_brand(client, make_user)
    bid = brand["id"]
    admin = await make_user(account_type="brand")
    analyst = await make_user(account_type="brand")
    outsider = await make_user(account_type="brand")

    assert (await client.patch(f"/brands/{bid}", headers=outsider.headers, json={"name": "Hacked"})).status_code == 403
    r = await client.post(f"/brands/{bid}/members", headers=owner.headers, json={"username": admin.username,
                                                                              "role": "admin"})
    assert r.status_code == 201 and r.json()["role"] == "admin"
    await client.post(f"/brands/{bid}/members", headers=owner.headers, json={"username": analyst.username,
                                                                          "role": "analyst"})
    assert (await client.post(f"/brands/{bid}/members", headers=owner.headers,
                              json={"username": analyst.username})).status_code == 409
    assert (await client.post(f"/brands/{bid}/members", headers=owner.headers,
                              json={"username": "ghost"})).status_code == 404

    # Analysts can see the team and campaigns but not edit anything.
    r = await client.get(f"/brands/{bid}/members", headers=analyst.headers)
    assert r.status_code == 200 and len(r.json()) == 3
    assert (await client.patch(f"/brands/{bid}", headers=analyst.headers, json={"name": "No"})).status_code == 403
    assert (await client.post("/campaigns", headers=analyst.headers, json=campaign_body(bid))).status_code == 403
    assert (await client.post(f"/brands/{bid}/members", headers=analyst.headers,
                              json={"username": outsider.username})).status_code == 403
    assert (await client.get(f"/brands/{bid}/members", headers=outsider.headers)).status_code == 403

    r = await client.patch(f"/brands/{bid}", headers=admin.headers, json={"description": "Made in Mumbai"})
    assert r.status_code == 200 and r.json()["description"] == "Made in Mumbai"
    # Admins cannot touch owners or mint new owners.
    assert (await client.post(f"/brands/{bid}/members", headers=admin.headers,
                              json={"username": outsider.username, "role": "owner"})).status_code == 403
    assert (await client.delete(f"/brands/{bid}/members/{owner.id}", headers=admin.headers)).status_code == 403
    # The last owner can neither leave nor be demoted.
    r = await client.delete(f"/brands/{bid}/members/{owner.id}", headers=owner.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_owner"
    r = await client.patch(f"/brands/{bid}/members/{owner.id}", headers=owner.headers, json={"role": "admin"})
    assert r.status_code == 409
    # Promote admin to owner, then the original owner may step down.
    assert (await client.patch(f"/brands/{bid}/members/{admin.id}", headers=owner.headers,
                               json={"role": "owner"})).status_code == 200
    assert (await client.delete(f"/brands/{bid}/members/{owner.id}", headers=owner.headers)).status_code == 204
    r = await client.get(f"/brands/{bid}", headers=admin.headers)
    assert r.json()["my_role"] == "owner"
    owner_row = (await sql("SELECT owner_user_id FROM brand_profiles WHERE id = :b", b=bid)).scalar_one()
    assert owner_row == admin.id
    roles = (await sql("SELECT count(*) FROM audit_logs WHERE action LIKE 'brand.member_%'")).scalar_one()
    assert roles == 4


async def test_follow_brand(client, make_user):
    _, brand = await make_brand(client, make_user)
    fan = await make_user()
    r = await client.post(f"/brands/{brand['id']}/follow", headers=fan.headers)
    assert r.status_code == 200 and r.json()["followers_count"] == 1
    r = await client.post(f"/brands/{brand['id']}/follow", headers=fan.headers)
    assert r.json()["followers_count"] == 1  # idempotent
    assert (await client.get(f"/brands/{brand['id']}", headers=fan.headers)).json()["is_following"] is True
    r = await client.delete(f"/brands/{brand['id']}/follow", headers=fan.headers)
    assert r.json()["followers_count"] == 0
    r = await client.delete(f"/brands/{brand['id']}/follow", headers=fan.headers)
    assert r.json()["followers_count"] == 0
    assert (await client.post("/brands/999999/follow", headers=fan.headers)).status_code == 404


async def test_brand_logo_upload(client, make_user):
    import io

    from PIL import Image

    owner, brand = await make_brand(client, make_user)
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, "PNG")
    r = await client.post(f"/brands/{brand['id']}/logo", headers=owner.headers,
                          files={"file": ("logo.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200 and r.json()["logo_url"].endswith(".png")
    r = await client.post(f"/brands/{brand['id']}/cover", headers=owner.headers,
                          files={"file": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 400


async def test_agency_client_approval_and_budget_cap(client, make_user):
    owner, brand = await make_brand(client, make_user)
    bid = brand["id"]
    agent = await make_user(account_type="agency")
    staff = await make_user(account_type="agency")
    assert (await client.post("/agencies", headers=owner.headers, json={"name": "Nope"})).status_code == 403
    r = await client.post("/agencies", headers=agent.headers, json={"name": "Hype Agency"})
    assert r.status_code == 201
    aid = r.json()["id"]
    r = await client.post(f"/agencies/{aid}/members", headers=agent.headers, json={"username": staff.username,
                                                                                "role": "manager"})
    assert r.status_code == 201
    r = await client.get("/users/me/agencies", headers=staff.headers)
    assert r.json()[0]["role"] == "manager"

    r = await client.post(f"/agencies/{aid}/clients", headers=agent.headers, json={"brand_id": bid})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    client_id = r.json()["id"]
    assert (await client.post(f"/agencies/{aid}/clients", headers=agent.headers,
                              json={"brand_id": bid})).status_code == 409
    # Pending: no access yet.
    assert (await client.post("/campaigns", headers=staff.headers, json=campaign_body(bid))).status_code == 403
    # Only direct brand owners/admins approve (not the agency itself).
    assert (await client.post(f"/brands/{bid}/agencies/{client_id}/approve", headers=agent.headers,
                              json={"budget_cap_paise": 10})).status_code == 403
    r = await client.post(f"/brands/{bid}/agencies/{client_id}/approve", headers=owner.headers,
                          json={"budget_cap_paise": 1_500_000})
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["budget_cap_paise"] == 1_500_000

    # The agency now acts on the brand through tenancy, with budget caps enforced.
    r = await client.post("/campaigns", headers=staff.headers, json=campaign_body(bid, budget_paise=1_000_000))
    assert r.status_code == 201 and r.json()["agency_id"] == aid
    first = r.json()
    assert (await client.post(f"/campaigns/{first['id']}/publish", headers=staff.headers)).status_code == 200
    r = await client.post("/campaigns", headers=staff.headers, json=campaign_body(bid, budget_paise=600_000))
    assert r.status_code == 409 and r.json()["error"]["code"] == "agency_budget_cap"
    r = await client.post("/campaigns", headers=staff.headers, json=campaign_body(bid, budget_paise=500_000))
    assert r.status_code == 201
    second = r.json()
    r = await client.patch(f"/campaigns/{second['id']}", headers=staff.headers, json={"budget_paise": 600_000})
    assert r.status_code == 409
    # The brand's own campaigns don't count against the agency's cap.
    await make_campaign(client, owner, bid, budget_paise=9_000_000)
    r = await client.get(f"/agencies/{aid}/clients", headers=staff.headers)
    assert r.json()[0]["committed_paise"] == 1_500_000
    # Agencies never get owner rights: no team management.
    assert (await client.post(f"/brands/{bid}/members", headers=agent.headers,
                              json={"username": staff.username})).status_code == 403
    r = await client.get("/users/me/brands", headers=staff.headers)
    assert r.json()[0]["via_agency"] is True and r.json()[0]["role"] == "manager"

    # Revocation cuts access immediately.
    r = await client.post(f"/brands/{bid}/agencies/{client_id}/revoke", headers=owner.headers)
    assert r.json()["status"] == "revoked"
    assert (await client.patch(f"/campaigns/{second['id']}", headers=staff.headers,
                               json={"title": "Still mine?"})).status_code == 403


async def test_brand_team_member_gets_brand_role_until_removed(client, make_user):
    """Joining a brand team grants the brand RBAC role; leaving the last team revokes it."""
    owner, brand = await make_brand(client, make_user)
    teammate = await make_user()
    assert (await client.post("/campaigns", headers=teammate.headers,
                              json=campaign_body(brand["id"]))).status_code == 403
    r = await client.post(f"/brands/{brand['id']}/members", headers=owner.headers,
                          json={"username": teammate.username, "role": "manager"})
    assert r.status_code == 201, r.text
    assert (await client.post("/campaigns", headers=teammate.headers,
                              json=campaign_body(brand["id"]))).status_code == 201
    assert (await client.delete(f"/brands/{brand['id']}/members/{teammate.id}",
                                headers=owner.headers)).status_code == 204
    assert (await client.post("/campaigns", headers=teammate.headers,
                              json=campaign_body(brand["id"]))).status_code == 403
    # The owner's own brand role (from the account type) is never revoked by team changes.
    async with SessionLocal() as s:

        assert "brand" in await get_user_roles(s, owner.id)