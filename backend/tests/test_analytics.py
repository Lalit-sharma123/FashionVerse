from __future__ import annotations

import csv
import io
from datetime import timedelta

from sqlalchemy import select

from app.core.security import utcnow
from app.db.models.analytics import PlatformDailyMetric
from app.db.models.business import BrandMember, BrandProfile, CreatorProfile
from app.db.models.payments import Payment
from app.db.models.subscriptions import Subscription, SubscriptionPlan
from app.db.session import SessionLocal
from app.services.analytics import aggregate_daily_metrics, refresh_creator_metrics
from tests.conftest import pay
from tests.test_posts import make_post, sql


# ---------------------------------------------------------------- helpers
async def follow(client, a, b) -> None:
    r = await client.post(f"/users/{b.id}/follow", headers=a.headers)
    assert r.status_code == 200, r.text


async def _creator(make_user, username: str = "creator1"):
    u = await make_user(username, account_type="creator")
    async with SessionLocal() as s:
        s.add(CreatorProfile(user_id=u.id, niches=[]))
        await s.commit()
    return u


async def _subscribe(user_id: int, plan_code: str) -> None:
    async with SessionLocal() as s:
        p = (await s.execute(select(SubscriptionPlan).where(SubscriptionPlan.code == plan_code))).scalar_one()
        now = utcnow()
        s.add(Subscription(user_id=user_id, plan_id=p.id, status="active", billing_cycle="monthly",
                           price_paise=p.price_monthly_paise, current_period_start=now,
                           current_period_end=now + timedelta(days=30)))
        await s.commit()


async def _brand(make_user, name: str, *, plan: str | None = None):
    owner = await make_user(name, account_type="brand")
    async with SessionLocal() as s:
        b = BrandProfile(owner_user_id=owner.id, name=name.title(), slug=name)
        s.add(b)
        await s.flush()
        s.add(BrandMember(brand_id=b.id, user_id=owner.id, role="owner"))
        await s.commit()
        brand_id = b.id
    if plan:
        await _subscribe(owner.id, plan)
    return owner, brand_id


async def _engaged_post(client, make_user):
    """Creator with two followers and one post: 1 like + 1 comment (via API), 4 impressions from 3 viewers."""
    creator = await _creator(make_user)
    fan1, fan2 = await make_user("fan1"), await make_user("fan2")
    await follow(client, fan1, creator)
    await follow(client, fan2, creator)
    post = await make_post(client, creator, caption="Linen summer look #summer")
    pid = post["id"]
    assert (await client.post(f"/posts/{pid}/like", headers=fan1.headers)).status_code == 200
    r = await client.post(f"/posts/{pid}/comments", headers=fan2.headers, json={"body": "Love it"})
    assert r.status_code == 201, r.text
    for headers in (fan1.headers, fan1.headers, fan2.headers, {}):  # fan1 twice; last one is anonymous
        r = await client.post("/posts/impressions", headers=headers, json={"events": [{"post_id": pid}]})
        assert r.status_code == 202 and r.json()["accepted"] == 1, r.text
    # The creator's own impression is never counted.
    await client.post("/posts/impressions", headers=creator.headers, json={"events": [{"post_id": pid}]})
    return creator, fan1, fan2, pid


# ---------------------------------------------------------------- creator dashboard
async def test_creator_dashboard_numbers_and_cache(client, make_user):
    creator, fan1, fan2, pid = await _engaged_post(client, make_user)

    r = await client.get("/analytics/creator", headers=creator.headers, params={"days": 7})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["days"] == 7 and len(d["content"]["series"]) == 7 and len(d["followers"]["growth"]) == 7
    totals = d["content"]["totals"]
    assert (totals["impressions"], totals["reach"], totals["likes"], totals["comments"]) == (4, 3, 1, 1)
    assert totals["engagement"] == 2
    assert totals["engagement_rate_bps"] == 2 * 10_000 // 3
    today = d["content"]["series"][-1]
    assert today["date"] == d["end"] and today["impressions"] == 4 and today["reach"] == 3
    assert d["followers"]["total"] == 2 and d["followers"]["new_in_period"] == 2
    assert d["followers"]["growth"][-1]["new_followers"] == 2
    top = d["top_posts"][0]
    assert top["id"] == pid and (top["likes"], top["comments"], top["impressions"], top["engagement"]) == (1, 1, 4, 2)
    assert d["earnings"]["pending_paise"] == 0 and d["earnings"]["currency"] == "INR"
    assert d["affiliate"] == {"clicks": 0, "conversions": 0, "attributed_sales_paise": 0, "commission_paise": 0}
    assert d["collaborations"]["applications"] == 0
    assert d["profile"]["followers_count"] == 2
    assert d["scores"]["engagement_rate_bps"] == 0  # not refreshed yet

    # Cached per (user, days): a new like is not visible in the cached 7-day view but is in a fresh 30-day one.
    assert (await client.post(f"/posts/{pid}/like", headers=fan2.headers)).status_code == 200
    again = (await client.get("/analytics/creator", headers=creator.headers, params={"days": 7})).json()
    assert again["content"]["totals"]["likes"] == 1
    fresh = (await client.get("/analytics/creator", headers=creator.headers, params={"days": 30})).json()
    assert fresh["content"]["totals"]["likes"] == 2 and len(fresh["content"]["series"]) == 30

    # Permission and validation.
    assert (await client.get("/analytics/creator", headers=fan1.headers)).status_code == 403
    assert (await client.get("/analytics/creator")).status_code == 401
    assert (await client.get("/analytics/creator", headers=creator.headers, params={"days": 15})).status_code == 422


async def test_refresh_creator_metrics_sets_engagement_rate(client, make_user):
    creator, *_ = await _engaged_post(client, make_user)
    idle = await _creator(make_user, "idlecreator")
    await follow(client, creator, idle)

    async with SessionLocal() as s:
        first = await refresh_creator_metrics(s, utcnow())
        await s.commit()
    async with SessionLocal() as s:
        cp = await s.get(CreatorProfile, creator.id)
        # Engagement = like + comment (2) over reach = 3 unique viewers.
        assert cp.engagement_rate_bps == 6666
        assert cp.avg_campaign_rating is None and cp.completed_collaborations == 0
        # 40 (ER >= 10%) + 15 (unrated) + 0 collabs + 0 unverified + 5 * 1/12 posts -> 55
        assert cp.quality_score == 55
        idle_cp = await s.get(CreatorProfile, idle.id)
        assert idle_cp.engagement_rate_bps == 0 and idle_cp.quality_score == 15
    assert first["updated"] == 2
    async with SessionLocal() as s:
        assert (await refresh_creator_metrics(s, utcnow()))["updated"] == 0  # idempotent: nothing changes
        await s.commit()

    # Shown on the dashboard after the refresh.
    d = (await client.get("/analytics/creator", headers=creator.headers, params={"days": 90})).json()
    assert d["scores"] == {"engagement_rate_bps": 6666, "avg_campaign_rating": None, "completed_collaborations": 0,
                           "quality_score": 55}


# ---------------------------------------------------------------- brand dashboard
async def test_brand_dashboard_access_control_and_numbers(client, make_user):
    owner, brand_id = await _brand(make_user, "acmebrand")
    analyst = await make_user("acmeanalyst", account_type="brand")
    outsider = await make_user("outsider", account_type="brand")
    creator = await make_user("sponsoredcreator", account_type="creator")
    viewer = await make_user("viewer")
    await sql("INSERT INTO brand_members (brand_id, user_id, role) VALUES (:b, :u, 'analyst')", b=brand_id, u=analyst.id)
    assert (await client.post(f"/brands/{brand_id}/follow", headers=viewer.headers)).status_code == 200

    post = await make_post(client, creator, caption="Paid partnership with Acme")
    await sql("UPDATE posts SET is_sponsored = true, sponsor_brand_id = :b, disclosure_label = 'Paid partnership' WHERE id = :p", b=brand_id, p=post["id"])
    for headers in (viewer.headers, {}):
        await client.post("/posts/impressions", headers=headers, json={"events": [{"post_id": post["id"]}]})
    assert (await client.post(f"/posts/{post['id']}/like", headers=viewer.headers)).status_code == 200

    assert (await client.get(f"/analytics/brands/{brand_id}", headers=outsider.headers)).status_code == 403
    assert (await client.get(f"/analytics/brands/{brand_id}", headers=creator.headers)).status_code == 403
    assert (await client.get(f"/analytics/brands/{brand_id + 999}", headers=owner.headers)).status_code == 404

    r = await client.get(f"/analytics/brands/{brand_id}", headers=analyst.headers, params={"days": 7})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["brand_id"] == brand_id and len(d["series"]) == 7
    assert d["followers"] == {"total": 1, "new_in_period": 1, "growth": d["followers"]["growth"]}
    assert d["series"][-1]["new_followers"] == 1
    sp = d["sponsored"]
    assert (sp["posts"], sp["impressions"], sp["reach"], sp["engagement"]) == (1, 2, 2, 1)
    assert sp["engagement_rate_bps"] == 5000 and sp["top"][0]["id"] == post["id"]
    assert d["ads"] == {"impressions": 0, "billable_impressions": 0, "clicks": 0, "ctr_bps": 0, "spend_paise": 0}
    assert d["campaigns"]["applications"] == 0 and d["products"]["clicks"] == 0

    # Owners can read too; access is checked before the cache, so a removed analyst is refused at once.
    assert (await client.get(f"/analytics/brands/{brand_id}", headers=owner.headers)).status_code == 200
    await sql("DELETE FROM brand_members WHERE brand_id = :b AND user_id = :u", b=brand_id, u=analyst.id)
    assert (await client.get(f"/analytics/brands/{brand_id}", headers=analyst.headers,
                             params={"days": 7})).status_code == 403


# ---------------------------------------------------------------- export gating
async def test_exports_require_analytics_export_entitlement(client, make_user):
    free_owner, free_brand = await _brand(make_user, "freebrand")
    paid_owner, paid_brand = await _brand(make_user, "paidbrand", plan="brand_starter")
    creator = await _creator(make_user, "exportcreator")

    r = await client.get(f"/analytics/brands/{free_brand}/export.csv", headers=free_owner.headers)
    assert r.status_code == 402 and r.json()["error"]["code"] == "plan_limit_reached"
    assert (await client.get(f"/analytics/brands/{paid_brand}/export.csv", headers=free_owner.headers)).status_code == 403
    r = await client.get(f"/analytics/brands/{paid_brand}/export.csv", headers=paid_owner.headers, params={"days": 7})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:3] == ["date", "new_followers", "product_clicks"] and len(rows) == 8

    assert (await client.get("/analytics/creator/export.csv", headers=creator.headers)).status_code == 402
    await _subscribe(creator.id, "premium")
    r = await client.get("/analytics/creator/export.csv", headers=creator.headers, params={"days": 30})
    assert r.status_code == 200
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][0] == "date" and "impressions" in rows[0] and len(rows) == 31


# ---------------------------------------------------------------- admin
async def test_admin_overview_permissions_and_revenue(client, payments, make_user):
    admin = await make_user("boss", roles=("admin",))
    buyer = await make_user("buyer")
    assert (await client.get("/admin/analytics/overview", headers=buyer.headers)).status_code == 403
    assert (await client.get("/admin/analytics/timeseries", headers=buyer.headers,
                             params={"metric": "signups"})).status_code == 403

    r = await client.post("/subscriptions/checkout", headers=buyer.headers, json={"plan_code": "pro"})
    assert r.status_code in (200, 201), r.text
    await pay(client, payments, buyer, r.json()["checkout"])
    async with SessionLocal() as s:
        p = (await s.execute(select(Payment).where(Payment.user_id == buyer.id))).scalar_one()
        amount, tax = p.amount_paise, p.tax_paise

    r = await client.get("/admin/analytics/overview", headers=admin.headers)
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["revenue_by_source"]["subscriptions"] == {"all_time_paise": amount - tax, "last_30d_paise": amount - tax}
    assert o["revenue_total"]["all_time_paise"] == amount - tax
    assert o["gmv"] == {"all_time_paise": amount, "last_30d_paise": amount}
    assert o["active_subscriptions_by_plan"] == {"pro": 1}
    assert o["users"]["total"] == 2 and o["users"]["new_7d"] == 2 and o["users"]["delta_7d"] == 2
    assert o["payouts"]["pending_count"] == 0
    assert set(o["queues"]) == {"open_reports", "pending_verifications", "open_disputes", "open_tickets"}


async def _metrics_snapshot() -> dict:
    async with SessionLocal() as s:
        rows = (await s.execute(select(PlatformDailyMetric))).scalars().all()
        return {(m.day, m.metric, m.dimension): m.value for m in rows}


async def test_aggregate_daily_metrics_is_idempotent(client, payments, make_user):
    admin = await make_user("boss", roles=("admin",))
    creator = await _creator(make_user, "dailycreator")
    fan = await make_user("dailyfan")
    await follow(client, fan, creator)
    post = await make_post(client, creator, caption="Daily look")
    await client.post(f"/posts/{post['id']}/comments", headers=fan.headers, json={"body": "nice"})
    checkout = (await client.post("/subscriptions/checkout", headers=fan.headers, json={"plan_code": "pro"})).json()
    await pay(client, payments, fan, checkout["checkout"])
    async with SessionLocal() as s:
        p = (await s.execute(select(Payment).where(Payment.user_id == fan.id))).scalar_one()
        net = p.amount_paise - p.tax_paise

    now = utcnow()
    for _ in range(2):
        async with SessionLocal() as s:
            await aggregate_daily_metrics(s, now)
            await s.commit()
    first = await _metrics_snapshot()
    async with SessionLocal() as s:
        await aggregate_daily_metrics(s, now)
        await s.commit()
    assert await _metrics_snapshot() == first

    today = now.date()
    assert first[(today, "signups", "")] == 3
    assert first[(today, "signups", "creator")] == 1 and first[(today, "signups", "user")] == 2
    assert first[(today, "posts_published", "")] == 1
    assert first[(today, "comments", "")] == 1
    assert first[(today, "follows", "user")] == 1
    assert first[(today, "revenue_paise", "subscriptions")] == net and first[(today, "revenue_paise", "")] == net
    assert first[(today, "gmv_paise", "subscription")] == p.amount_paise
    assert first[(today, "subscriptions_started", "pro")] == 1
    assert first[(today, "active_users", "")] >= 3
    assert first[(today - timedelta(days=1), "signups", "")] == 0

    r = await client.get("/admin/analytics/timeseries", headers=admin.headers,
                         params={"metric": "revenue_paise", "dimension": "subscriptions", "days": 7})
    assert r.status_code == 200, r.text
    ts = r.json()
    assert len(ts["points"]) == 7 and ts["points"][-1] == {"date": today.isoformat(), "value": net}
    assert ts["total"] == net
    r = await client.get("/admin/analytics/timeseries", headers=admin.headers, params={"metric": "nope"})
    assert r.status_code == 400
