from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.ads import AdCampaign
from app.db.models.billing import Invoice
from app.db.models.business import BrandMember, BrandProfile
from app.db.models.payments import Payment
from app.db.models.subscriptions import Subscription, SubscriptionPlan
from app.db.session import SessionLocal
from app.services import ads as ads_svc
from app.services import ledger
from app.services.invoices import split_inclusive
from app.services.registries import FEED_INJECTORS, FeedSlotRequest
from tests.conftest import pay
from tests.test_posts import make_post


async def _brand(make_user, name: str, *, plan: str | None = "brand_starter"):
    owner = await make_user(name, account_type="brand")
    async with SessionLocal() as s:
        b = BrandProfile(owner_user_id=owner.id, name=name.title(), slug=name)
        s.add(b)
        await s.flush()
        s.add(BrandMember(brand_id=b.id, user_id=owner.id, role="owner"))
        if plan:
            p = (await s.execute(select(SubscriptionPlan).where(SubscriptionPlan.code == plan))).scalar_one()
            now = utcnow()
            s.add(Subscription(user_id=owner.id, plan_id=p.id, status="active", billing_cycle="monthly",
                               price_paise=p.price_monthly_paise, current_period_start=now,
                               current_period_end=now + timedelta(days=30)))
        await s.commit()
        return owner, b.id


def _campaign_payload(brand_id: int, **over) -> dict:
    now = utcnow()
    return {"brand_id": brand_id, "name": "Winter drop", "objective": "awareness", "placement": "feed",
            "budget_paise": 100_000, "daily_budget_paise": 50_000, "targeting": {},
            "starts_at": (now - timedelta(days=3)).isoformat(), "ends_at": (now + timedelta(days=7)).isoformat(), **over}


async def _active_campaign(client, payments, make_user, name="acme", admin=None, **over):
    owner, brand_id = await _brand(make_user, name)
    r = await client.post("/ads/campaigns", headers=owner.headers, json=_campaign_payload(brand_id, **over))
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    post_id = (await make_post(client, owner, caption="Winter drop is live"))["id"]
    r = await client.post(f"/ads/campaigns/{cid}/creatives", headers=owner.headers,
                          json={"post_id": post_id, "headline": "Shop now", "cta_url": "https://acme.example/winter"})
    assert r.status_code == 201, r.text
    checkout = (await client.post(f"/ads/campaigns/{cid}/submit", headers=owner.headers)).json()
    await pay(client, payments, owner, checkout)
    admin = admin or await make_user(f"{name}admin", roles=("admin",))
    r = await client.post(f"/admin/ads/campaigns/{cid}/approve", headers=admin.headers, json={})
    assert r.status_code == 200 and r.json()["status"] == "active"
    return owner, brand_id, cid, post_id, admin


async def test_ads_require_plan_with_ads_enabled(client, make_user):
    owner, brand_id = await _brand(make_user, "freebrand", plan=None)
    r = await client.post("/ads/campaigns", headers=owner.headers, json=_campaign_payload(brand_id))
    assert r.status_code == 402 and r.json()["error"]["code"] == "plan_limit_reached"
    user = await make_user("notbrand")
    assert (await client.post("/ads/campaigns", headers=user.headers,
                              json=_campaign_payload(brand_id))).status_code == 403
    other_owner, _ = await _brand(make_user, "otherbrand")
    r = await client.post("/ads/campaigns", headers=other_owner.headers, json=_campaign_payload(brand_id))
    assert r.status_code == 403  # tenancy: not their brand


async def test_campaign_validation(client, make_user):
    owner, brand_id = await _brand(make_user, "validbrand")
    r = await client.post("/ads/campaigns", headers=owner.headers, json=_campaign_payload(brand_id, daily_budget_paise=100))
    assert r.json()["error"]["code"] == "daily_budget_too_low"
    r = await client.post("/ads/campaigns", headers=owner.headers,
                          json=_campaign_payload(brand_id, targeting={"religion": ["x"]}))
    assert r.json()["error"]["code"] == "invalid_targeting"
    cid = (await client.post("/ads/campaigns", headers=owner.headers, json=_campaign_payload(brand_id))).json()["id"]
    assert (await client.post(f"/ads/campaigns/{cid}/submit", headers=owner.headers)).json()["error"]["code"] == "no_creatives"
    r = await client.post(f"/ads/campaigns/{cid}/creatives", headers=owner.headers,
                          json={"post_id": 5, "cta_url": "http://insecure.example"})
    assert r.json()["error"]["code"] == "invalid_cta_url"
    r = await client.post(f"/ads/campaigns/{cid}/creatives", headers=owner.headers, json={"product_id": 5})
    assert r.json()["error"]["code"] == "creative_post_required"
    # Creatives can only promote real, published posts by the brand's team (or sponsored for the brand).
    r = await client.post(f"/ads/campaigns/{cid}/creatives", headers=owner.headers, json={"post_id": 999_999})
    assert r.status_code == 404
    outsider = await make_user("adoutsider")
    foreign = await make_post(client, outsider)
    r = await client.post(f"/ads/campaigns/{cid}/creatives", headers=owner.headers, json={"post_id": foreign["id"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "post_not_owned"


async def test_funding_review_and_ledger(client, payments, make_user):
    owner, brand_id, cid, _, admin = await _active_campaign(client, payments, make_user)
    async with SessionLocal() as s:
        assert await ledger.user_balance(s, owner.id, "ad_escrow") == 100_000
        assert await ledger.trial_balance(s) == {"INR": 0}
        c = await s.get(AdCampaign, cid)
        inv = (await s.execute(select(Invoice).where(Invoice.payment_id == c.funded_payment_id))).scalar_one()
        assert inv.kind == "ad_campaign" and inv.brand_id == brand_id
    summary = (await client.get("/billing/summary", headers=owner.headers, params={"brand_id": brand_id})).json()
    assert summary["ad_budget_remaining_paise"] == 100_000


async def test_admin_reject_refunds_budget(client, payments, make_user):
    owner, brand_id = await _brand(make_user, "rejectme")
    admin = await make_user("radmin", roles=("admin",))
    cid = (await client.post("/ads/campaigns", headers=owner.headers, json=_campaign_payload(brand_id))).json()["id"]
    post_id = (await make_post(client, owner))["id"]
    await client.post(f"/ads/campaigns/{cid}/creatives", headers=owner.headers, json={"post_id": post_id})
    checkout = (await client.post(f"/ads/campaigns/{cid}/submit", headers=owner.headers)).json()
    await pay(client, payments, owner, checkout)
    assert (await client.post(f"/admin/ads/campaigns/{cid}/reject", headers=owner.headers, json={})).status_code == 403
    r = await client.post(f"/admin/ads/campaigns/{cid}/reject", headers=admin.headers, json={"note": "Misleading claim"})
    assert r.json()["status"] == "rejected"
    async with SessionLocal() as s:
        assert await ledger.user_balance(s, owner.id, "ad_escrow") == 0
        assert (await s.get(Payment, checkout["payment_id"])).status == "refunded"
        assert await ledger.trial_balance(s) == {"INR": 0}


async def test_injector_serves_disclosed_targeted_ads(client, payments, make_user):
    owner, brand_id, cid, post_id, _ = await _active_campaign(client, payments, make_user,
                                                              targeting={"interests": ["Streetwear"]})
    fan = await make_user("fan")
    stranger = await make_user("stranger")
    async with SessionLocal() as s:
        await s.execute(text("UPDATE user_preferences SET fashion_interests = ARRAY['streetwear'] WHERE user_id = :u"),
                        {"u": fan.id})
        await s.commit()
    assert ads_svc.feed_injector in FEED_INJECTORS
    async with SessionLocal() as s:
        items = await ads_svc.feed_injector(s, FeedSlotRequest(user_id=fan.id, placement="feed", count=3))
        assert len(items) == 1
        assert items[0]["label"] == "Sponsored" and items[0]["sponsor_brand_id"] == brand_id and items[0]["post_id"] == post_id
        assert await ads_svc.feed_injector(s, FeedSlotRequest(user_id=stranger.id, placement="feed", count=3)) == []
        assert await ads_svc.feed_injector(s, FeedSlotRequest(user_id=None, placement="feed", count=3)) == []
        assert await ads_svc.feed_injector(s, FeedSlotRequest(user_id=fan.id, placement="explore", count=3)) == []
    r = await client.get("/ads/serve", headers=fan.headers, params={"placement": "feed"})
    assert r.status_code == 200 and r.json()[0]["label"] == "Sponsored"
    # Paused campaigns are not served.
    await client.post(f"/ads/campaigns/{cid}/pause", headers=owner.headers)
    assert (await client.get("/ads/serve", headers=fan.headers, params={"placement": "feed"})).json() == []


async def test_injector_swallows_errors():
    class Broken:
        def begin_nested(self):
            raise RuntimeError("db down")

    assert await ads_svc.feed_injector(Broken(), FeedSlotRequest(user_id=None, placement="feed", count=1)) == []


async def test_impression_dedupe_and_report(client, payments, make_user):
    owner, brand_id, cid, _, _ = await _active_campaign(client, payments, make_user)
    viewer = await make_user("viewer")
    creative_id = (await client.get(f"/ads/campaigns/{cid}/creatives", headers=owner.headers)).json()[0]["id"]
    r1 = await client.post("/ads/impressions", headers=viewer.headers, json={"creative_id": creative_id})
    r2 = await client.post("/ads/impressions", headers=viewer.headers, json={"creative_id": creative_id})
    assert r1.json() == {"recorded": True, "billable": True} and r2.json() == {"recorded": True, "billable": False}
    r3 = await client.post("/ads/impressions", json={"creative_id": creative_id})  # anonymous
    assert r3.json()["billable"] is True
    r4 = await client.post("/ads/impressions", headers=owner.headers, json={"creative_id": creative_id})
    assert r4.json()["billable"] is False  # sponsor's own team
    c1 = await client.post("/ads/clicks", headers=viewer.headers, json={"creative_id": creative_id})
    assert c1.json()["billable"] is True
    report = (await client.get(f"/ads/campaigns/{cid}/report", headers=owner.headers)).json()
    assert report["impressions"] == 2 and report["impressions_total"] == 4 and report["reach"] == 3
    assert report["clicks"] == 1 and report["ctr_bps"] == 5_000 and report["measurement"] == "platform"
    stranger = await make_user("strangerbrand", account_type="brand")
    assert (await client.get(f"/ads/campaigns/{cid}/report", headers=stranger.headers)).status_code == 403


async def _insert_impressions(cid: int, day, n: int) -> None:
    async with SessionLocal() as s:
        creative_id = (await s.execute(text("SELECT id FROM ad_creatives WHERE ad_campaign_id = :c"), {"c": cid})).scalar()
        await s.execute(text(
            "INSERT INTO ad_impressions (creative_id, campaign_id, viewer_key, day, billable, created_at) "
            "SELECT :cr, :c, 'u:' || g, :d, true, now() FROM generate_series(1, :n) g"),
            {"cr": creative_id, "c": cid, "d": day, "n": n})
        await s.execute(text("UPDATE ad_campaigns SET cpm_paise = 100000 WHERE id = :c"), {"c": cid})  # 100 paise each
        await s.commit()


async def _recognize(now) -> int:
    async with SessionLocal() as s:
        n = await ads_svc.recognize_ad_spend(s, now)
        await s.commit()
        return n


async def test_spend_recognition_capped_by_daily_budget_and_refund_on_end(client, payments, make_user):
    owner, brand_id, cid, _, admin = await _active_campaign(client, payments, make_user)
    today = utcnow().date()
    await _insert_impressions(cid, today - timedelta(days=2), 600)  # 60_000 -> capped at daily 50_000
    await _insert_impressions(cid, today - timedelta(days=1), 300)  # 30_000
    await _insert_impressions(cid, today, 100)  # today's day is not complete yet
    assert await _recognize(utcnow()) == 2
    assert await _recognize(utcnow()) == 0  # one transaction per campaign per day
    async with SessionLocal() as s:
        c = await s.get(AdCampaign, cid)
        assert c.spent_paise == 80_000 and c.status == "active"
        assert await ledger.user_balance(s, owner.id, "ad_escrow") == 20_000
        taxable_a, _ = split_inclusive(50_000, 1800)
        taxable_b, _ = split_inclusive(30_000, 1800)
        assert await ledger.balance(s, await ledger.get_account(s, "revenue:ads")) == taxable_a + taxable_b
        ends_at = c.ends_at
    # Campaign ends: today's 100 impressions (10_000) recognised, remaining 10_000 refunded.
    assert await _recognize(ends_at + timedelta(hours=1)) == 1
    async with SessionLocal() as s:
        c = await s.get(AdCampaign, cid)
        assert c.status == "completed" and c.spent_paise == 90_000
        payment = await s.get(Payment, c.funded_payment_id)
        assert payment.refunded_paise == 10_000 and payment.status == "partially_refunded"
        assert await ledger.user_balance(s, owner.id, "ad_escrow") == 0
        assert await ledger.trial_balance(s) == {"INR": 0}
    rev = (await client.get("/admin/revenue/summary", headers=admin.headers)).json()
    assert rev["revenue_by_source"]["ads"] == sum(split_inclusive(x, 1800)[0] for x in (50_000, 30_000, 10_000))
    assert rev["escrow_balances"]["ad_escrow"] == 0


async def test_spend_capped_by_total_budget_completes_campaign(client, payments, make_user):
    owner, _, cid, _, _ = await _active_campaign(client, payments, make_user, name="bigspender")
    today = utcnow().date()
    for back in (3, 2, 1):
        await _insert_impressions(cid, today - timedelta(days=back), 500)  # 50_000 per day
    assert await _recognize(utcnow()) == 2  # third day has no budget left
    async with SessionLocal() as s:
        c = await s.get(AdCampaign, cid)
        assert c.spent_paise == 100_000 and c.status == "completed"
        assert (await s.get(Payment, c.funded_payment_id)).refunded_paise == 0
        assert await ledger.user_balance(s, owner.id, "ad_escrow") == 0
        assert await ledger.trial_balance(s) == {"INR": 0}
    # Exhausted campaigns are no longer served.
    async with SessionLocal() as s:
        assert await ads_svc.sponsored_items(s, FeedSlotRequest(user_id=None, placement="feed", count=1)) == []
