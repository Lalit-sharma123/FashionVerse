from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select, text

from app.core.security import utcnow
from app.db.models.ledger import LedgerTransaction
from app.db.models.payments import Payment
from app.db.models.platform import AuditLog
from app.db.models.subscriptions import Coupon, Subscription, SubscriptionPlan
from app.db.session import SessionLocal
from app.services import ledger
from app.services.invoices import split_inclusive
from app.services.plans_seed import DEFAULT_PLANS, seed_plans
from app.services.subscriptions import add_months, process_subscription_lifecycle
from tests.conftest import pay


async def _plan(s, code: str) -> SubscriptionPlan:
    return (await s.execute(select(SubscriptionPlan).where(SubscriptionPlan.code == code))).scalar_one()


async def _make_sub(user_id: int, code: str, *, status: str = "active", cycle: str = "monthly", start_ago_days: int = 10,
                    period_days: int = 30, price: int | None = None) -> int:
    now = utcnow()
    async with SessionLocal() as s:
        plan = await _plan(s, code)
        start = now - timedelta(days=start_ago_days)
        sub = Subscription(user_id=user_id, plan_id=plan.id, status=status, billing_cycle=cycle,
                           price_paise=plan.price_monthly_paise if price is None else price,
                           current_period_start=start, current_period_end=start + timedelta(days=period_days),
                           trial_end=start + timedelta(days=period_days) if status == "trialing" else None)
        s.add(sub)
        await s.commit()
        return sub.id


async def _sub(sub_id: int) -> Subscription:
    async with SessionLocal() as s:
        return await s.get(Subscription, sub_id)


async def _lifecycle(now):
    async with SessionLocal() as s:
        result = await process_subscription_lifecycle(s, now)
        await s.commit()
        return result


async def test_plan_seed_is_idempotent_and_never_overwrites():
    async with SessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(SubscriptionPlan))).scalar_one() == len(DEFAULT_PLANS)
        premium = await _plan(s, "premium")
        premium.price_monthly_paise = 12_345
        await s.commit()
    async with SessionLocal() as s:
        await seed_plans(s)
        await seed_plans(s)
        await s.commit()
        assert (await s.execute(select(func.count()).select_from(SubscriptionPlan))).scalar_one() == len(DEFAULT_PLANS)
        assert (await _plan(s, "premium")).price_monthly_paise == 12_345
        defaults = (await s.execute(select(SubscriptionPlan.code).where(SubscriptionPlan.is_default.is_(True)))).scalars()
        assert set(defaults) == {"free", "brand_free"}


async def test_list_plans_by_audience(client):
    r = await client.get("/subscriptions/plans", params={"audience": "brand"})
    assert r.status_code == 200
    codes = [p["code"] for p in r.json()]
    assert codes == ["brand_free", "brand_starter", "brand_growth", "brand_enterprise"]
    assert "contact_sales" in r.json()[-1]["features"]


async def test_checkout_pay_activates_and_posts_balanced_ledger_with_gst(client, payments, make_user):
    u = await make_user("subber")
    r = await client.post("/subscriptions/checkout", headers=u.headers, json={"plan_code": "pro", "billing_cycle": "monthly"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["subscription"]["status"] == "pending" and body["checkout"]["amount_paise"] == 69_900
    # Same checkout again reuses the pending subscription and payment.
    again = (await client.post("/subscriptions/checkout", headers=u.headers,
                               json={"plan_code": "pro", "billing_cycle": "monthly"})).json()
    assert again["checkout"]["payment_id"] == body["checkout"]["payment_id"]

    await pay(client, payments, u, body["checkout"])
    me = (await client.get("/subscriptions/me", headers=u.headers)).json()
    assert me["plan"]["code"] == "pro" and me["subscription"]["status"] == "active"
    ai = next(x for x in me["usage"] if x["key"] == "ai_requests_per_month")
    assert ai["limit"] is None and ai["used"] == 0

    taxable, tax = split_inclusive(69_900, 1800)
    assert (taxable, tax) == (59_237, 10_663)
    async with SessionLocal() as s:
        assert await ledger.trial_balance(s) == {"INR": 0}
        assert await ledger.balance(s, await ledger.get_account(s, "revenue:subscriptions")) == taxable
        assert await ledger.balance(s, await ledger.get_account(s, "tax_payable")) == tax
        assert await ledger.balance(s, await ledger.get_account(s, "gateway_clearing")) == 69_900
        payment = await s.get(Payment, body["checkout"]["payment_id"])
        assert payment.tax_paise == tax
    inv = (await client.get("/billing/invoices", headers=u.headers)).json()
    assert inv["total"] == 1 and inv["items"][0]["tax_paise"] == tax and inv["items"][0]["kind"] == "subscription"

    r = await client.post("/subscriptions/checkout", headers=u.headers, json={"plan_code": "premium"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_subscribed"


async def test_trial_without_charge_only_once(client, make_user):
    u = await make_user("trialer")
    r = await client.post("/subscriptions/checkout", headers=u.headers, json={"plan_code": "premium"})
    assert r.status_code == 201
    body = r.json()
    assert body["subscription"]["status"] == "trialing" and body["checkout"] is None
    async with SessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(Payment))).scalar_one() == 0
        sub = await s.get(Subscription, body["subscription"]["id"])
        assert abs((sub.trial_end - utcnow()) - timedelta(days=7)) < timedelta(minutes=1)
        sub.status = "expired"
        await s.commit()
    # Second time: no trial, a pending subscription with a payment.
    r = await client.post("/subscriptions/checkout", headers=u.headers, json={"plan_code": "premium"})
    assert r.json()["subscription"]["status"] == "pending" and r.json()["checkout"]["amount_paise"] == 29_900


async def test_trial_ends_expired_without_payment(make_user):
    u = await make_user("trial2")
    sub_id = await _make_sub(u.id, "premium", status="trialing", start_ago_days=6, period_days=7)
    end = (await _sub(sub_id)).current_period_end
    stats = await _lifecycle(end - timedelta(days=1))
    assert stats["renewal_payments"] == 1
    stats = await _lifecycle(end + timedelta(minutes=1))
    assert stats["expired"] == 1 and (await _sub(sub_id)).status == "expired"


async def test_audience_and_free_plan_rules(client, make_user):
    brand = await make_user("brandy", account_type="brand")
    user = await make_user("normal")
    r = await client.post("/subscriptions/checkout", headers=brand.headers, json={"plan_code": "premium"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "plan_audience_mismatch"
    r = await client.post("/subscriptions/checkout", headers=user.headers, json={"plan_code": "brand_starter"})
    assert r.json()["error"]["code"] == "plan_audience_mismatch"
    r = await client.post("/subscriptions/checkout", headers=user.headers, json={"plan_code": "free"})
    assert r.json()["error"]["code"] == "free_plan"
    r = await client.post("/subscriptions/checkout", headers=brand.headers, json={"plan_code": "brand_enterprise"})
    assert r.json()["error"]["code"] == "contact_sales"
    r = await client.post("/subscriptions/checkout", headers=brand.headers, json={"plan_code": "brand_growth",
                                                                                  "billing_cycle": "yearly"})
    assert r.status_code == 201 and r.json()["checkout"]["amount_paise"] == 6_999_000


async def test_coupon_math_and_limits(client, payments, make_user):
    admin = await make_user("admin1", roles=("admin",))
    u1, u2 = await make_user("cu1"), await make_user("cu2")
    r = await client.post("/admin/coupons", headers=admin.headers, json={
        "code": "PRO20", "discount_type": "percent", "discount_value": 2000, "applies_to_plan_codes": ["pro"],
        "max_redemptions": 1})
    assert r.status_code == 201, r.text
    r = await client.post("/admin/coupons", headers=admin.headers, json={
        "code": "BAD", "discount_type": "percent", "discount_value": 20_000})
    assert r.status_code == 400

    r = await client.post("/subscriptions/checkout", headers=u1.headers,
                          json={"plan_code": "premium", "coupon_code": "pro20"})
    assert r.json()["error"]["code"] == "coupon_not_applicable"
    r = await client.post("/subscriptions/checkout", headers=u1.headers, json={"plan_code": "pro", "coupon_code": "pro20"})
    checkout = r.json()["checkout"]
    assert checkout["amount_paise"] == 69_900 - 13_980
    async with SessionLocal() as s:
        assert (await s.execute(select(Coupon.redemptions).where(Coupon.code == "PRO20"))).scalar_one() == 0
    await pay(client, payments, u1, checkout)
    async with SessionLocal() as s:
        assert (await s.execute(select(Coupon.redemptions).where(Coupon.code == "PRO20"))).scalar_one() == 1
        assert (await s.execute(select(Subscription.price_paise).where(Subscription.user_id == u1.id))).scalar_one() == 55_920
    r = await client.post("/subscriptions/checkout", headers=u2.headers, json={"plan_code": "pro", "coupon_code": "PRO20"})
    assert r.json()["error"]["code"] == "coupon_exhausted"

    # Flat discount larger than the price is capped: free activation, no payment.
    await client.post("/admin/coupons", headers=admin.headers, json={
        "code": "COMP", "discount_type": "flat", "discount_value": 1_000_000})
    r = await client.post("/subscriptions/checkout", headers=u2.headers, json={"plan_code": "pro", "coupon_code": "COMP"})
    assert r.status_code == 201 and r.json()["checkout"] is None and r.json()["subscription"]["status"] == "active"

    # Expired coupon.
    await client.post("/admin/coupons", headers=admin.headers, json={
        "code": "OLD", "discount_type": "flat", "discount_value": 100,
        "valid_until": (utcnow() - timedelta(days=1)).isoformat()})
    u3 = await make_user("cu3")
    r = await client.post("/subscriptions/checkout", headers=u3.headers, json={"plan_code": "pro", "coupon_code": "OLD"})
    assert r.json()["error"]["code"] == "coupon_expired"


async def test_upgrade_with_proration(client, payments, make_user):
    u = await make_user("upgrader")
    sub_id = await _make_sub(u.id, "premium", start_ago_days=10, period_days=30, price=29_900)
    r = await client.post("/subscriptions/change", headers=u.headers, json={"plan_code": "pro", "billing_cycle": "monthly"})
    assert r.status_code == 200, r.text
    body = r.json()
    expected_credit = 29_900 * 20 // 30  # 19_933
    assert expected_credit - 2 <= body["credit_paise"] <= expected_credit
    assert body["charge_paise"] + body["credit_paise"] == 69_900
    assert body["checkout"]["amount_paise"] == body["charge_paise"]
    # Plan unchanged until paid.
    assert (await _sub(sub_id)).plan_id != (await _plan_id("pro"))
    await pay(client, payments, u, body["checkout"])
    sub = await _sub(sub_id)
    assert sub.plan_id == await _plan_id("pro") and sub.status == "active" and sub.price_paise == 69_900
    assert abs(sub.current_period_start - utcnow()) < timedelta(minutes=1)
    assert sub.current_period_end == add_months(sub.current_period_start, 1)
    async with SessionLocal() as s:
        assert await ledger.trial_balance(s) == {"INR": 0}


async def _plan_id(code: str) -> int:
    async with SessionLocal() as s:
        return (await _plan(s, code)).id


async def test_downgrade_is_scheduled_and_applied_at_period_end(client, make_user):
    u = await make_user("downer")
    sub_id = await _make_sub(u.id, "pro", start_ago_days=25, period_days=30, price=69_900)
    r = await client.post("/subscriptions/change", headers=u.headers,
                          json={"plan_code": "premium", "billing_cycle": "monthly"})
    assert r.status_code == 200 and r.json()["checkout"] is None
    me = (await client.get("/subscriptions/me", headers=u.headers)).json()
    assert me["scheduled_plan"]["code"] == "premium" and me["plan"]["code"] == "pro"
    end = (await _sub(sub_id)).current_period_end
    stats = await _lifecycle(end - timedelta(days=2))
    assert stats["renewal_payments"] == 1
    async with SessionLocal() as s:
        renewal = (await s.execute(select(Payment).where(Payment.user_id == u.id))).scalar_one()
        assert renewal.amount_paise == 29_900 and renewal.meta["kind"] == "renewal"
    stats = await _lifecycle(end + timedelta(minutes=5))
    sub = await _sub(sub_id)
    assert stats["downgraded"] == 1 and sub.plan_id == await _plan_id("premium") and sub.status == "past_due"
    assert sub.scheduled_plan_id is None


async def test_renewal_payment_extends_period(client, payments, make_user):
    u = await make_user("renewer")
    sub_id = await _make_sub(u.id, "premium", start_ago_days=28, period_days=30, price=29_900)
    old_end = (await _sub(sub_id)).current_period_end
    stats = await _lifecycle(utcnow())
    assert stats["renewal_payments"] == 1
    assert (await _lifecycle(utcnow()))["renewal_payments"] == 0  # idempotent per period
    me = (await client.get("/subscriptions/me", headers=u.headers)).json()
    checkout = me["renewal_checkout"]
    assert checkout["amount_paise"] == 29_900
    await pay(client, payments, u, checkout)
    sub = await _sub(sub_id)
    assert sub.status == "active" and sub.current_period_start == old_end
    assert sub.current_period_end == add_months(old_end, 1)
    async with SessionLocal() as s:
        notes = (await s.execute(text("SELECT count(*) FROM notifications WHERE user_id=:u AND type='subscription'"),
                                 {"u": u.id})).scalar_one()
        assert notes >= 2


async def test_unpaid_goes_past_due_then_expires(make_user):
    u = await make_user("lapser")
    sub_id = await _make_sub(u.id, "premium", start_ago_days=31, period_days=30)
    end = (await _sub(sub_id)).current_period_end
    stats = await _lifecycle(utcnow())
    assert stats["past_due"] == 1 and (await _sub(sub_id)).status == "past_due"
    assert (await _lifecycle(end + timedelta(days=4)))["expired"] == 0
    assert (await _lifecycle(end + timedelta(days=5, minutes=1)))["expired"] == 1
    assert (await _sub(sub_id)).status == "expired"


async def test_failed_renewal_marks_past_due_and_retry(client, payments, make_user):
    import json

    u = await make_user("failer")
    sub_id = await _make_sub(u.id, "premium", start_ago_days=28, period_days=30)
    await _lifecycle(utcnow())
    async with SessionLocal() as s:
        p = (await s.execute(select(Payment).where(Payment.user_id == u.id))).scalar_one()
    body = json.dumps({"event": "payment.failed", "id": "evt_1", "payload": {"payment": {"entity": {
        "id": "pay_x", "order_id": p.provider_order_id, "error_description": "Card declined"}}}}).encode()
    r = await client.post("/payments/webhook", content=body, headers={"X-Razorpay-Signature": payments.sign_webhook(body)})
    assert r.status_code == 200
    assert (await _sub(sub_id)).status == "past_due"
    r = await client.post("/subscriptions/renew", headers=u.headers)
    assert r.status_code == 200 and r.json()["checkout"]["payment_id"] != p.id
    await pay(client, payments, u, r.json()["checkout"])
    assert (await _sub(sub_id)).status == "active"


async def test_cancel_resume_and_cancel_at_period_end(client, make_user):
    u = await make_user("canceller")
    sub_id = await _make_sub(u.id, "premium", start_ago_days=5)
    r = await client.post("/subscriptions/cancel", headers=u.headers)
    assert r.status_code == 200 and r.json()["cancel_at_period_end"] is True
    r = await client.post("/subscriptions/resume", headers=u.headers)
    assert r.json()["cancel_at_period_end"] is False
    await client.post("/subscriptions/cancel", headers=u.headers)
    end = (await _sub(sub_id)).current_period_end
    stats = await _lifecycle(end - timedelta(days=1))
    assert stats["renewal_payments"] == 0  # no renewal for cancelling subscriptions
    stats = await _lifecycle(end + timedelta(seconds=1))
    assert stats["cancelled"] == 1 and (await _sub(sub_id)).status == "cancelled"


async def test_admin_plans_validation_permissions_and_audit(client, make_user):
    admin = await make_user("padmin", roles=("admin",))
    user = await make_user("pleb")
    payload = {"code": "student", "name": "Student", "audience": "user", "price_monthly_paise": 9_900,
               "price_yearly_paise": 99_000, "limits": {"ai_requests_per_month": 100, "wardrobe_items": None},
               "features": ["ad_free"]}
    assert (await client.post("/admin/plans", headers=user.headers, json=payload)).status_code == 403
    bad = {**payload, "limits": {"made_up": 3}}
    r = await client.post("/admin/plans", headers=admin.headers, json=bad)
    assert r.status_code == 400
    r = await client.post("/admin/plans", headers=admin.headers, json={**payload, "limits": {"wardrobe_items": "10"}})
    assert r.status_code == 400
    r = await client.post("/admin/plans", headers=admin.headers, json=payload)
    assert r.status_code == 201, r.text
    plan_id = r.json()["id"]
    r = await client.patch(f"/admin/plans/{plan_id}", headers=admin.headers, json={"price_monthly_paise": 4_900})
    assert r.json()["price_monthly_paise"] == 4_900
    r = await client.delete(f"/admin/plans/{plan_id}", headers=admin.headers)
    assert r.json()["is_active"] is False
    async with SessionLocal() as s:
        actions = set((await s.execute(select(AuditLog.action).where(AuditLog.entity_type == "subscription_plan"))).scalars())
        assert {"plan.create", "plan.update", "plan.deactivate"} <= actions


async def test_admin_extend_and_list(client, make_user):
    admin = await make_user("eadmin", roles=("admin",))
    u = await make_user("comped")
    sub_id = await _make_sub(u.id, "premium", start_ago_days=31, period_days=30)
    await _lifecycle(utcnow())
    assert (await _sub(sub_id)).status == "past_due"
    r = await client.post(f"/admin/subscriptions/{sub_id}/extend", headers=admin.headers,
                          json={"days": 10, "reason": "Support goodwill"})
    assert r.status_code == 200 and r.json()["status"] == "active"
    sub = await _sub(sub_id)
    assert abs(sub.current_period_end - (utcnow() + timedelta(days=10))) < timedelta(minutes=1)
    r = await client.get("/admin/subscriptions", headers=admin.headers, params={"plan_code": "premium"})
    assert r.json()["total"] == 1 and r.json()["items"][0]["username"] == "comped"
    async with SessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(LedgerTransaction))).scalar_one() == 0


async def test_scheduled_downgrade_can_change_billing_cycle(client, make_user):
    u = await make_user("cyclechanger")
    sub_id = await _make_sub(u.id, "pro", cycle="yearly", start_ago_days=360, period_days=365, price=699_000)
    r = await client.post("/subscriptions/change", headers=u.headers,
                          json={"plan_code": "premium", "billing_cycle": "monthly"})
    assert r.status_code == 200, r.text
    sub = await _sub(sub_id)
    assert sub.scheduled_billing_cycle == "monthly"
    end = sub.current_period_end
    await _lifecycle(end - timedelta(days=2))
    async with SessionLocal() as s:
        premium = await _plan(s, "premium")
        renewal = (await s.execute(select(Payment).where(Payment.user_id == u.id))).scalar_one()
        # The renewal is billed at the *monthly* price of the scheduled plan.
        assert renewal.amount_paise == premium.price_monthly_paise and renewal.meta["billing_cycle"] == "monthly"
    await _lifecycle(end + timedelta(minutes=5))
    sub = await _sub(sub_id)
    assert sub.billing_cycle == "monthly" and sub.scheduled_billing_cycle is None


async def test_yearly_to_monthly_same_plan_is_scheduled(client, make_user):
    u = await make_user("yearlyuser")
    sub_id = await _make_sub(u.id, "premium", cycle="yearly", start_ago_days=10, period_days=365, price=299_000)
    r = await client.post("/subscriptions/change", headers=u.headers,
                          json={"plan_code": "premium", "billing_cycle": "monthly"})
    assert r.status_code == 200 and r.json()["checkout"] is None
    sub = await _sub(sub_id)
    assert sub.billing_cycle == "yearly" and sub.scheduled_billing_cycle == "monthly"
