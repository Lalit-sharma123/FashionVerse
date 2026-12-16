"""Campaigns: CRUD/publish validation, plan limits, directory/visibility, applications, invitations,
recommendations and campaign cancellation. Also hosts marketplace test helpers reused by other files."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from app.db.models.subscriptions import Subscription, SubscriptionPlan
from app.db.session import SessionLocal

UNLIMITED = {"active_campaigns": None, "creator_invites_per_month": None}


# ---------------------------------------------------------------- helpers (imported by other test modules)
async def subscribe(user_id: int, limits: dict[str, Any]) -> None:
    async with SessionLocal() as s:
        plan = SubscriptionPlan(code=f"test-{uuid.uuid4().hex[:10]}", name="Test", audience="brand", limits=limits)
        s.add(plan)
        await s.flush()
        s.add(Subscription(user_id=user_id, plan_id=plan.id, status="active", price_paise=0))
        await s.commit()


async def sql(stmt: str, **params: Any) -> Any:
    async with SessionLocal() as s:
        result = await s.execute(text(stmt), params)
        await s.commit()
        return result


async def make_brand(client, make_user, *, limits: dict[str, Any] | None = None, username: str | None = None,
                     name: str | None = None):
    owner = await make_user(username, account_type="brand")
    await subscribe(owner.id, UNLIMITED if limits is None else limits)
    r = await client.post("/brands", headers=owner.headers, json={"name": name or f"Brand {owner.username}"})
    assert r.status_code == 201, r.text
    return owner, r.json()


async def make_creator(client, make_user, *, followers: int = 5000, engagement_bps: int = 400,
                       username: str | None = None, **profile: Any):
    creator = await make_user(username, account_type="creator")
    body = {"category": "streetwear", "niches": ["sneakers"], "city": "Mumbai", "country": "IN", **profile}
    r = await client.put("/creators/me", headers=creator.headers, json=body)
    assert r.status_code == 200, r.text
    await sql("UPDATE user_profiles SET followers_count = :f WHERE user_id = :u", f=followers, u=creator.id)
    await sql("UPDATE creator_profiles SET engagement_rate_bps = :e WHERE user_id = :u", e=engagement_bps, u=creator.id)
    return creator


def campaign_body(brand_id: int, **overrides: Any) -> dict[str, Any]:
    today = date.today()
    body = {
        "brand_id": brand_id, "title": "Winter drop", "description": "Show off the winter collection",
        "objective": "awareness", "category": "streetwear", "budget_paise": 1_000_000,
        "deliverables": [{"type": "reel", "quantity": 1, "description": "30s reel"}],
        "application_deadline": str(today + timedelta(days=5)), "start_date": str(today + timedelta(days=7)),
        "end_date": str(today + timedelta(days=30)), "terms": "Tag the brand.", "visibility": "public",
        "target_audience": {"interests": ["sneakers"], "regions": ["mumbai"]},
    }
    body.update(overrides)
    return body


async def make_campaign(client, owner, brand_id: int, *, publish: bool = True, **overrides: Any) -> dict:
    r = await client.post("/campaigns", headers=owner.headers, json=campaign_body(brand_id, **overrides))
    assert r.status_code == 201, r.text
    campaign = r.json()
    if publish:
        r = await client.post(f"/campaigns/{campaign['id']}/publish", headers=owner.headers)
        assert r.status_code == 200, r.text
        campaign = r.json()
    return campaign


async def start_collab(client, owner, creator, campaign_id: int, fee: int = 500_000) -> dict:
    r = await client.post(f"/campaigns/{campaign_id}/apply", headers=creator.headers,
                          json={"pitch": "Love it", "proposed_fee_paise": fee})
    assert r.status_code == 201, r.text
    r = await client.post(f"/campaign-applications/{r.json()['id']}/accept", headers=owner.headers)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- tests
async def test_campaign_crud_and_publish_validation(client, make_user):
    owner, brand = await make_brand(client, make_user)
    bad = campaign_body(brand["id"], application_deadline=str(date.today() + timedelta(days=10)))
    r = await client.post("/campaigns", headers=owner.headers, json=bad)
    assert r.status_code == 201 and r.json()["status"] == "draft"
    cid = r.json()["id"]
    assert r.json()["service_fee_bps"] == 1000  # snapshot of the platform setting
    r = await client.post(f"/campaigns/{cid}/publish", headers=owner.headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_dates"

    r = await client.patch(f"/campaigns/{cid}", headers=owner.headers,
                           json={"application_deadline": str(date.today() + timedelta(days=2)), "budget_paise": 0})
    assert r.status_code == 200
    r = await client.post(f"/campaigns/{cid}/publish", headers=owner.headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_budget"

    await client.patch(f"/campaigns/{cid}", headers=owner.headers, json={"budget_paise": 200_000, "deliverables": []})
    r = await client.post(f"/campaigns/{cid}/publish", headers=owner.headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "no_deliverables"

    await client.patch(f"/campaigns/{cid}", headers=owner.headers,
                       json={"deliverables": [{"type": "post", "quantity": 2}]})
    r = await client.post(f"/campaigns/{cid}/publish", headers=owner.headers)
    assert r.status_code == 200 and r.json()["status"] == "published"
    assert (await client.post(f"/campaigns/{cid}/publish", headers=owner.headers)).status_code == 409
    assert (await client.delete(f"/campaigns/{cid}", headers=owner.headers)).status_code == 409

    # Validation of follower range
    r = await client.post("/campaigns", headers=owner.headers,
                          json=campaign_body(brand["id"], min_followers=10, max_followers=5))
    assert r.status_code == 422


async def test_campaign_permissions_and_tenancy(client, make_user):
    owner, brand = await make_brand(client, make_user)
    outsider = await make_user(account_type="brand")
    plain = await make_user()
    r = await client.post("/campaigns", headers=outsider.headers, json=campaign_body(brand["id"]))
    assert r.status_code == 403
    r = await client.post("/campaigns", headers=plain.headers, json=campaign_body(brand["id"]))
    assert r.status_code == 403  # lacks campaigns:manage
    campaign = await make_campaign(client, owner, brand["id"], publish=False)
    assert (await client.patch(f"/campaigns/{campaign['id']}", headers=outsider.headers,
                               json={"title": "Hijack"})).status_code == 403
    # Drafts are invisible to the public; the team sees them.
    assert (await client.get(f"/campaigns/{campaign['id']}")).status_code == 404
    assert (await client.get(f"/campaigns/{campaign['id']}", headers=owner.headers)).status_code == 200
    r = await client.get(f"/brands/{brand['id']}/campaigns", headers=owner.headers)
    assert r.status_code == 200 and r.json()["total"] == 1
    assert (await client.get(f"/brands/{brand['id']}/campaigns", headers=outsider.headers)).status_code == 403
    assert (await client.delete(f"/campaigns/{campaign['id']}", headers=owner.headers)).status_code == 204
    assert (await client.get(f"/campaigns/{campaign['id']}", headers=owner.headers)).status_code == 404


async def test_active_campaign_plan_limit(client, make_user):
    owner, brand = await make_brand(client, make_user, limits={"active_campaigns": 1, "creator_invites_per_month": 1})
    first = await make_campaign(client, owner, brand["id"])
    second = await make_campaign(client, owner, brand["id"], publish=False)
    r = await client.post(f"/campaigns/{second['id']}/publish", headers=owner.headers)
    assert r.status_code == 402 and r.json()["error"]["code"] == "plan_limit_reached"
    # Closing the first frees the slot.
    assert (await client.post(f"/campaigns/{first['id']}/close", headers=owner.headers)).status_code == 200
    assert (await client.post(f"/campaigns/{second['id']}/publish", headers=owner.headers)).status_code == 200


async def test_directory_and_invite_only_visibility(client, make_user):
    owner, brand = await make_brand(client, make_user)
    public = await make_campaign(client, owner, brand["id"], min_followers=1000, budget_paise=5_000_000)
    private = await make_campaign(client, owner, brand["id"], visibility="invite_only", title="Secret")
    small = await make_creator(client, make_user, followers=100)
    big = await make_creator(client, make_user, followers=10_000)

    r = await client.get("/campaigns")
    ids = [c["id"] for c in r.json()["items"]]
    assert public["id"] in ids and private["id"] not in ids
    r = await client.get("/campaigns", params={"fits_me": True}, headers=small.headers)
    assert r.json()["total"] == 0
    r = await client.get("/campaigns", params={"fits_me": True, "min_budget_paise": 1_000_000}, headers=big.headers)
    assert [c["id"] for c in r.json()["items"]] == [public["id"]]

    assert (await client.get(f"/campaigns/{private['id']}", headers=big.headers)).status_code == 404
    r = await client.post(f"/campaigns/{private['id']}/invite", headers=owner.headers,
                          json={"creator_id": big.id, "offered_fee_paise": 100_000})
    assert r.status_code == 201
    r = await client.get(f"/campaigns/{private['id']}", headers=big.headers)
    assert r.status_code == 200 and r.json()["my_invitation_status"] == "pending"
    # Invite-only campaigns do not take applications.
    r = await client.post(f"/campaigns/{private['id']}/apply", headers=big.headers, json={"proposed_fee_paise": 1})
    assert r.status_code == 409


async def test_application_requirements_and_lifecycle(client, make_user):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"], min_followers=1000, max_followers=50_000,
                                   min_engagement_bps=300)
    cid = campaign["id"]
    no_profile = await make_user(account_type="creator")
    r = await client.post(f"/campaigns/{cid}/apply", headers=no_profile.headers, json={"proposed_fee_paise": 100})
    assert r.status_code == 409 and r.json()["error"]["code"] == "creator_profile_missing"
    low = await make_creator(client, make_user, followers=10)
    r = await client.post(f"/campaigns/{cid}/apply", headers=low.headers, json={"proposed_fee_paise": 100})
    assert r.status_code == 403 and r.json()["error"]["code"] == "requirements_not_met"
    too_big = await make_creator(client, make_user, followers=100_000)
    assert (await client.post(f"/campaigns/{cid}/apply", headers=too_big.headers,
                              json={"proposed_fee_paise": 100})).status_code == 403
    dull = await make_creator(client, make_user, engagement_bps=100)
    assert (await client.post(f"/campaigns/{cid}/apply", headers=dull.headers,
                              json={"proposed_fee_paise": 100})).status_code == 403
    blocked = await make_creator(client, make_user)
    await sql("INSERT INTO blocked_users (blocker_id, blocked_id) VALUES (:a, :b)", a=owner.id, b=blocked.id)
    r = await client.post(f"/campaigns/{cid}/apply", headers=blocked.headers, json={"proposed_fee_paise": 100})
    assert r.status_code == 403 and r.json()["error"]["code"] == "blocked"
    plain = await make_user()
    assert (await client.post(f"/campaigns/{cid}/apply", headers=plain.headers,
                              json={"proposed_fee_paise": 100})).status_code == 403

    good = await make_creator(client, make_user)
    r = await client.post(f"/campaigns/{cid}/apply", headers=good.headers,
                          json={"pitch": "Pick me", "proposed_fee_paise": 300_000})
    assert r.status_code == 201
    app_id = r.json()["id"]
    r = await client.post(f"/campaigns/{cid}/apply", headers=good.headers, json={"proposed_fee_paise": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_applied"

    r = await client.get(f"/campaigns/{cid}/applications", headers=owner.headers, params={"status": "submitted"})
    assert r.json()["total"] == 1 and r.json()["items"][0]["creator"]["followers_count"] == 5000
    # Creators cannot review applications; other brands cannot either.
    assert (await client.post(f"/campaign-applications/{app_id}/accept", headers=good.headers)).status_code == 403
    r = await client.post(f"/campaign-applications/{app_id}/shortlist", headers=owner.headers)
    assert r.json()["status"] == "shortlisted"
    r = await client.post(f"/campaign-applications/{app_id}/accept", headers=owner.headers)
    assert r.status_code == 200 and r.json()["status"] == "accepted" and r.json()["collaboration_id"]
    assert (await client.post(f"/campaign-applications/{app_id}/withdraw", headers=good.headers)).status_code == 409
    r = await client.get("/creators/me/applications", headers=good.headers)
    assert r.json()["items"][0]["status"] == "accepted"
    notes = await sql("SELECT count(*) FROM notifications WHERE type = 'creator_application' AND user_id = :u",
                      u=good.id)
    assert notes.scalar_one() >= 2

    other = await make_creator(client, make_user)
    r = await client.post(f"/campaigns/{cid}/apply", headers=other.headers, json={"proposed_fee_paise": 1000})
    r = await client.post(f"/campaign-applications/{r.json()['id']}/withdraw", headers=other.headers)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"


async def test_application_after_deadline_rejected(client, make_user):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"])
    await sql("UPDATE campaigns SET application_deadline = current_date - 1 WHERE id = :c", c=campaign["id"])
    creator = await make_creator(client, make_user)
    r = await client.post(f"/campaigns/{campaign['id']}/apply", headers=creator.headers,
                          json={"proposed_fee_paise": 100})
    assert r.status_code == 409 and r.json()["error"]["code"] == "deadline_passed"


async def test_invitations_flow_and_monthly_limit(client, make_user):
    owner, brand = await make_brand(client, make_user, limits={"active_campaigns": None, "creator_invites_per_month": 1})
    campaign = await make_campaign(client, owner, brand["id"])
    a = await make_creator(client, make_user)
    b = await make_creator(client, make_user)
    unavailable = await make_creator(client, make_user, available_for_collaborations=False)
    r = await client.post(f"/campaigns/{campaign['id']}/invite", headers=owner.headers,
                          json={"creator_id": unavailable.id, "offered_fee_paise": 100_000})
    assert r.status_code == 409 and r.json()["error"]["code"] == "creator_unavailable"
    r = await client.post(f"/campaigns/{campaign['id']}/invite", headers=owner.headers,
                          json={"creator_id": a.id, "offered_fee_paise": 100_000, "message": "Join us"})
    assert r.status_code == 201
    inv_id = r.json()["id"]
    r = await client.post(f"/campaigns/{campaign['id']}/invite", headers=owner.headers,
                          json={"creator_id": a.id, "offered_fee_paise": 100_000})
    assert r.status_code == 409
    r = await client.post(f"/campaigns/{campaign['id']}/invite", headers=owner.headers,
                          json={"creator_id": b.id, "offered_fee_paise": 100_000})
    assert r.status_code == 402 and r.json()["error"]["code"] == "plan_limit_reached"

    note = await sql("SELECT count(*) FROM notifications WHERE type='brand_invitation' AND user_id=:u", u=a.id)
    assert note.scalar_one() == 1
    r = await client.get("/creators/me/invitations", headers=a.headers)
    assert r.json()["items"][0]["campaign_title"] == "Winter drop"
    assert (await client.post(f"/campaign-invitations/{inv_id}/accept", headers=b.headers)).status_code == 404
    r = await client.post(f"/campaign-invitations/{inv_id}/accept", headers=a.headers)
    assert r.status_code == 200 and r.json()["status"] == "accepted" and r.json()["collaboration_id"]
    collab = (await client.get(f"/collaborations/{r.json()['collaboration_id']}", headers=a.headers)).json()
    assert collab["status"] == "negotiating" and collab["agreed_fee_paise"] == 100_000
    assert collab["offers"][0]["side"] == "brand" and collab["offers"][0]["status"] == "open"
    assert (await client.post(f"/campaign-invitations/{inv_id}/decline", headers=a.headers)).status_code == 409


async def test_invitation_decline_and_expiry(client, make_user):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"])
    a = await make_creator(client, make_user)
    r = await client.post(f"/campaigns/{campaign['id']}/invite", headers=owner.headers,
                          json={"creator_id": a.id, "offered_fee_paise": 100_000})
    r = await client.post(f"/campaign-invitations/{r.json()['id']}/decline", headers=a.headers)
    assert r.json()["status"] == "declined"
    r = await client.post(f"/campaigns/{campaign['id']}/invite", headers=owner.headers,
                          json={"creator_id": a.id, "offered_fee_paise": 120_000})
    inv_id = r.json()["id"]
    await sql("UPDATE campaign_invitations SET expires_at = now() - interval '1 day' WHERE id = :i", i=inv_id)
    r = await client.post(f"/campaign-invitations/{inv_id}/accept", headers=a.headers)
    assert r.status_code == 409
    r = await client.get(f"/campaigns/{campaign['id']}/invitations", headers=owner.headers)
    assert r.json()[0]["status"] == "expired"


async def test_recommended_creators(client, make_user):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"], min_followers=1000)
    match = await make_creator(client, make_user, niches=["sneakers"], category="streetwear")
    other = await make_creator(client, make_user, niches=["sarees"], category="ethnic", city="Delhi")
    await make_creator(client, make_user, followers=10)  # below requirements
    r = await client.get(f"/campaigns/{campaign['id']}/recommended-creators", headers=owner.headers)
    assert r.status_code == 200
    ids = [c["user_id"] for c in r.json()]
    assert ids == [match.id, other.id]
    assert r.json()[0]["match_score"] > r.json()[1]["match_score"]
    assert any("Niche overlap" in reason for reason in r.json()[0]["reasons"])
    outsider = await make_user(account_type="brand")
    assert (await client.get(f"/campaigns/{campaign['id']}/recommended-creators",
                             headers=outsider.headers)).status_code == 403


async def test_close_and_cancel_campaign(client, make_user):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"])
    cid = campaign["id"]
    a = await make_creator(client, make_user)
    b = await make_creator(client, make_user)
    c = await make_creator(client, make_user)
    r = await client.post(f"/campaigns/{cid}/apply", headers=a.headers, json={"proposed_fee_paise": 1000})
    app_id = r.json()["id"]
    await client.post(f"/campaigns/{cid}/invite", headers=owner.headers,
                      json={"creator_id": b.id, "offered_fee_paise": 1000})
    collab = await start_collab(client, owner, c, cid)
    r = await client.post(f"/campaigns/{cid}/cancel", headers=owner.headers, json={"reason": "Budget cut"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    r = await client.get(f"/campaigns/{cid}/applications", headers=owner.headers)
    statuses = {i["id"]: i["status"] for i in r.json()["items"]}
    assert statuses[app_id] == "rejected"
    r = await client.get(f"/campaigns/{cid}/invitations", headers=owner.headers)
    assert r.json()[0]["status"] == "cancelled"
    r = await client.get(f"/collaborations/{collab['collaboration_id']}", headers=c.headers)
    assert r.json()["status"] == "cancelled"
    assert (await client.post(f"/campaigns/{cid}/close", headers=owner.headers)).status_code == 409
    audit_rows = await sql("SELECT count(*) FROM audit_logs WHERE action = 'campaign.cancel'")
    assert audit_rows.scalar_one() == 1
