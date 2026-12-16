from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, text

from app.core.security import utcnow
from app.db.models.billing import Invoice
from app.db.models.business import BrandMember, BrandProfile
from app.db.models.payments import Payment
from app.db.session import SessionLocal
from app.services import entitlements, ledger
from app.services import payments as payment_svc
from app.services.invoices import backfill_invoices, financial_year, split_inclusive
from tests.conftest import pay


async def _buy_pack(client, payments, user, code="small") -> dict:
    r = await client.post("/ai-credits/purchase", headers=user.headers, json={"pack_code": code})
    assert r.status_code == 201, r.text
    await pay(client, payments, user, r.json())
    return r.json()


async def test_ai_credit_purchase_grants_credits_and_invoice(client, payments, make_user):
    u = await make_user("aibuyer")
    r = await client.get("/ai-credits", headers=u.headers)
    assert r.json()["balance"] == 0 and [p["code"] for p in r.json()["packs"]] == ["small", "medium", "large"]
    assert (await client.post("/ai-credits/purchase", headers=u.headers, json={"pack_code": "nope"})).status_code == 404
    checkout = await _buy_pack(client, payments, u, "medium")
    assert checkout["amount_paise"] == 49_900
    assert (await client.get("/ai-credits", headers=u.headers)).json()["balance"] == 150
    taxable, tax = split_inclusive(49_900, 1800)
    async with SessionLocal() as s:
        assert await ledger.balance(s, await ledger.get_account(s, "revenue:ai_credits")) == taxable
        assert await ledger.balance(s, await ledger.get_account(s, "tax_payable")) == tax
        assert await ledger.trial_balance(s) == {"INR": 0, "CRD": 0}
        inv = (await s.execute(select(Invoice).where(Invoice.payment_id == checkout["payment_id"]))).scalar_one()
        assert inv.kind == "ai_credits" and inv.subtotal_paise == taxable and inv.total_paise == 49_900


async def test_ai_credit_refund_claws_back_unspent_only(client, payments, make_user):
    u = await make_user("airefund")
    checkout = await _buy_pack(client, payments, u, "small")  # 50 credits
    async with SessionLocal() as s:
        await entitlements.spend_ai_credits(s, u.id, 40, idempotency_key="t-spend", operation="try_on")
        await payment_svc.refund_payment(s, payment_id=checkout["payment_id"], amount_paise=None, reason="test",
                                         actor_id=None)
        await s.commit()
    async with SessionLocal() as s:
        assert await entitlements.ai_credit_balance(s, u.id) == 0  # only the 10 unspent were reclaimed
        assert await ledger.balance(s, await ledger.get_account(s, "revenue:ai_credits")) == 0
        assert await ledger.balance(s, await ledger.get_account(s, "tax_payable")) == 0
        assert await ledger.trial_balance(s) == {"INR": 0, "CRD": 0}
        inv = (await s.execute(select(Invoice).where(Invoice.payment_id == checkout["payment_id"]))).scalar_one()
        assert inv.status == "refunded" and inv.refunded_paise == 19_900
    tx = (await client.get("/billing/transactions", headers=u.headers)).json()
    assert tx["total"] == 2 and {i["type"] for i in tx["items"]} == {"payment", "refund"}


async def test_invoice_numbers_are_sequential_per_financial_year(client, payments, make_user):
    u = await make_user("numbered")
    await _buy_pack(client, payments, u)
    await _buy_pack(client, payments, u)
    items = (await client.get("/billing/invoices", headers=u.headers)).json()["items"]
    fy = financial_year(utcnow())
    assert sorted(i["number"] for i in items) == [f"FV/{fy}/000001", f"FV/{fy}/000002"]


def test_financial_year_boundaries():
    from datetime import UTC, datetime

    assert financial_year(datetime(2026, 3, 31, 19, 0, tzinfo=UTC)) == "2026-27"  # 00:30 IST, 1 Apr 2026
    assert financial_year(datetime(2026, 3, 31, 12, 0, tzinfo=UTC)) == "2025-26"
    assert financial_year(datetime(2027, 1, 15, tzinfo=UTC)) == "2026-27"


async def test_backfill_creates_invoices_for_other_modules_payments(make_user):
    u = await make_user("booker")
    async with SessionLocal() as s:
        p = Payment(user_id=u.id, purpose="booking", reference_type="booking", reference_id="77", amount_paise=150_000,
                    tax_paise=0, currency="INR", provider="fake", idempotency_key="booking:77", status="captured",
                    captured_at=utcnow(), meta={})
        s.add(p)
        await s.commit()
        pid = p.id
    async with SessionLocal() as s:
        assert await backfill_invoices(s) == 1
        assert await backfill_invoices(s) == 0
        await s.commit()
        inv = (await s.execute(select(Invoice).where(Invoice.payment_id == pid))).scalar_one()
        assert inv.kind == "booking" and inv.total_paise == 150_000 and inv.tax_paise == 0


async def test_invoice_html_is_escaped_and_access_controlled(client, payments, make_user):
    u = await make_user("htmler")
    other = await make_user("snooper")
    async with SessionLocal() as s:
        await s.execute(text("UPDATE user_profiles SET display_name = '<script>alert(1)</script>' WHERE user_id = :u"),
                        {"u": u.id})
        await s.commit()
    await _buy_pack(client, payments, u)
    inv_id = (await client.get("/billing/invoices", headers=u.headers)).json()["items"][0]["id"]
    r = await client.get(f"/billing/invoices/{inv_id}/html", headers=u.headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "<script>" not in r.text and "&lt;script&gt;" in r.text and "IGST @ 18%" in r.text
    assert (await client.get(f"/billing/invoices/{inv_id}", headers=other.headers)).status_code == 404
    assert (await client.get(f"/billing/invoices/{inv_id}/html", headers=other.headers)).status_code == 404


async def test_brand_invoice_bill_to_and_billing_summary(client, payments, make_user):
    owner = await make_user("brandowner", account_type="brand")
    manager = await make_user("brandmgr", account_type="brand")
    outsider = await make_user("outsider", account_type="brand")
    async with SessionLocal() as s:
        b = BrandProfile(owner_user_id=owner.id, name="Acme", slug="acme", legal_name="Acme Fashion Pvt Ltd",
                         gstin="29ABCDE1234F1Z5")
        s.add(b)
        await s.flush()
        s.add_all([BrandMember(brand_id=b.id, user_id=owner.id, role="owner"),
                   BrandMember(brand_id=b.id, user_id=manager.id, role="manager")])
        await s.commit()
        brand_id = b.id
    r = await client.post("/subscriptions/checkout", headers=owner.headers,
                          json={"plan_code": "brand_growth", "billing_cycle": "monthly"})
    await pay(client, payments, owner, r.json()["checkout"])
    inv = (await client.get("/billing/invoices", headers=owner.headers)).json()["items"][0]
    assert inv["brand_id"] == brand_id and inv["bill_to"]["gstin"] == "29ABCDE1234F1Z5"
    assert inv["bill_to"]["name"] == "Acme Fashion Pvt Ltd"
    # Brand team can see it, outsiders cannot.
    assert (await client.get(f"/billing/invoices/{inv['id']}", headers=manager.headers)).status_code == 200
    assert (await client.get(f"/billing/invoices/{inv['id']}", headers=outsider.headers)).status_code == 404
    r = await client.get("/billing/invoices", headers=manager.headers, params={"brand_id": brand_id})
    assert r.json()["total"] == 1
    r = await client.get("/billing/summary", headers=manager.headers, params={"brand_id": brand_id})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["spend_by_kind"] == {"subscription": 699_900}
    assert body["subscription"]["plan_code"] == "brand_growth" and body["ad_budget_remaining_paise"] == 0
    assert (await client.get("/billing/summary", headers=outsider.headers,
                             params={"brand_id": brand_id})).status_code == 403
    async with SessionLocal() as s:
        assert await ledger.balance(s, await ledger.get_account(s, "revenue:brand_subscriptions")) == \
            split_inclusive(699_900, 1800)[0]


async def test_revenue_summary_monthly_and_reconciliation(client, payments, make_user):
    admin = await make_user("finadmin", roles=("admin",))
    u = await make_user("payer")
    await _buy_pack(client, payments, u, "large")
    r = await client.post("/subscriptions/checkout", headers=u.headers, json={"plan_code": "pro"})
    await pay(client, payments, u, r.json()["checkout"])
    assert (await client.get("/admin/revenue/summary", headers=u.headers)).status_code == 403

    r = await client.get("/admin/revenue/summary", headers=admin.headers,
                         params={"from": (utcnow() - timedelta(days=1)).isoformat(),
                                 "to": (utcnow() + timedelta(days=1)).isoformat()})
    assert r.status_code == 200, r.text
    body = r.json()
    ai_taxable, ai_tax = split_inclusive(149_900, 1800)
    sub_taxable, sub_tax = split_inclusive(69_900, 1800)
    assert body["revenue_by_source"] == {"ai_credits": ai_taxable, "subscriptions": sub_taxable}
    assert body["tax_collected_paise"] == ai_tax + sub_tax
    assert body["gross_captured_paise"] == 149_900 + 69_900
    assert body["mrr_paise"] == 69_900

    monthly = (await client.get("/admin/revenue/monthly", headers=admin.headers)).json()
    assert len(monthly) == 12 and monthly[-1]["total_paise"] == ai_taxable + sub_taxable

    rec = (await client.get("/admin/finance/reconciliation", headers=admin.headers)).json()
    assert rec["trial_balance_ok"] is True and rec["capture_difference_paise"] == 0
    assert rec["payments_missing_invoice"] == [] and rec["payments_missing_ledger"] == []
    assert rec["payout_reserve_mismatches"] == []


async def test_enterprise_inquiry_public_rate_limited_and_admin_list(client, make_user):
    admin = await make_user("salesadmin", roles=("admin",))
    payload = {"company_name": "Big Retail Co", "contact_name": "Asha", "email": "asha@bigretail.example",
               "needs": "We need creator campaigns across 50 stores."}
    r = await client.post("/enterprise/inquiries", json=payload)
    assert r.status_code == 201 and r.json()["status"] == "new"
    for _ in range(4):
        await client.post("/enterprise/inquiries", json=payload)
    assert (await client.post("/enterprise/inquiries", json=payload)).status_code == 429
    r = await client.get("/admin/enterprise/inquiries", headers=admin.headers)
    assert r.json()["total"] == 5
    iid = r.json()["items"][0]["id"]
    r = await client.patch(f"/admin/enterprise/inquiries/{iid}", headers=admin.headers, json={"status": "contacted"})
    assert r.json()["status"] == "contacted"
