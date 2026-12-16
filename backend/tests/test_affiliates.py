from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import func, select

from app.db.models.affiliates import AffiliateCommission, AffiliateConversion
from app.db.models.commerce import ProductClick
from app.db.models.ledger import LedgerEntry, LedgerTransaction
from app.db.models.notifications import Notification
from app.db.session import SessionLocal
from app.services import ledger
from app.services.affiliates import admin_approve, approve_eligible_commissions
from app.services.platform_settings import set_setting
from tests.test_products import BROWSER_UA, admin_merchant, ip_client, make_brand, merchant_product, product_body


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def postback(client, merchant: dict, payload: dict, *, secret: str | None = None, signature: str | None = None):
    body = json.dumps(payload).encode()
    sig = signature if signature is not None else sign(secret or merchant["postback_secret"], body)
    return await client.post(f"/affiliates/postback/{merchant['slug']}", content=body,
                             headers={"X-FV-Signature": sig, "content-type": "application/json"})


def order(order_id: str, *, click_id: int | None = None, ref: str | None = None, amount: int = 100_000,
          commission: int | None = 10_000, status: str = "pending", ordered_at: datetime | None = None) -> dict:
    data = {"order_id": order_id, "order_amount_paise": amount, "status": status,
            "ordered_at": (ordered_at or datetime.now(UTC)).isoformat()}
    if click_id is not None:
        data["click_id"] = click_id
    if ref is not None:
        data["ref"] = ref
    if commission is not None:
        data["commission_paise"] = commission
    return data


async def setting(key: str, value) -> None:
    async with SessionLocal() as s:
        await set_setting(s, key, value, updated_by_id=None)
        await s.commit()


async def approve_all(days_ahead: int = 31) -> int:
    async with SessionLocal() as s:
        n = await approve_eligible_commissions(s, datetime.now(UTC) + timedelta(days=days_ahead))
        await s.commit()
        return n


async def balances(creator_id: int) -> dict[str, int]:
    async with SessionLocal() as s:
        out = {
            "receivable": await ledger.balance(s, await ledger.get_account(s, "affiliate_receivable")),
            "revenue": await ledger.balance(s, await ledger.get_account(s, "revenue:affiliate")),
            "clearing": await ledger.balance(s, await ledger.get_account(s, "gateway_clearing")),
            "pending": await ledger.user_balance(s, creator_id, "earnings_pending"),
            "available": await ledger.user_balance(s, creator_id, "earnings_available"),
            "trial": sum((await ledger.trial_balance(s)).values()),
        }
        await s.commit()
        return out


@pytest.fixture
async def env(client, make_user):
    admin = await make_user("finadmin", roles=("admin",))
    creator = await make_user("creatorx", account_type="creator")
    merchant = await admin_merchant(client, admin)
    product = await merchant_product(client, admin, merchant["id"],
                                     product_url="https://shop.example.com/p/dress-1?color=red")
    r = await client.post("/affiliates/links", headers=creator.headers, json={"product_id": product["id"]})
    assert r.status_code == 201, r.text
    return {"admin": admin, "creator": creator, "merchant": merchant, "product": product, "link": r.json()}


async def shopper_click(code: str, ip: str = "203.0.113.10", ua: str = BROWSER_UA) -> tuple[int, dict]:
    async with ip_client(ip) as c:
        r = await c.get(f"/go/{code}", headers={"user-agent": ua})
    assert r.status_code == 302, r.text
    qs = parse_qs(urlsplit(r.headers["location"]).query)
    return int(qs["fv_click"][0]), qs


# ---------------------------------------------------------------- links
async def test_link_creation_rules(client, make_user, env):
    plain = await make_user("nocreator")
    pid = env["product"]["id"]
    assert (await client.post("/affiliates/links", headers=plain.headers, json={"product_id": pid})).status_code == 403
    # Idempotent for the same product/context.
    again = (await client.post("/affiliates/links", headers=env["creator"].headers, json={"product_id": pid})).json()
    assert again["code"] == env["link"]["code"] and len(again["code"]) == 10
    assert env["link"]["url"].endswith(f"/api/v1/go/{again['code']}")

    # Brand products need a live brand program.
    owner = await make_user("progbrand", account_type="brand")
    brand_id = await make_brand(owner.id)
    bp = (await client.post(f"/brands/{brand_id}/products", headers=owner.headers, json=product_body())).json()
    r = await client.post("/affiliates/links", headers=env["creator"].headers, json={"product_id": bp["id"]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "not_affiliatable"
    outsider = await make_user("progoutsider", account_type="brand")
    assert (await client.post(f"/brands/{brand_id}/affiliate-programs", headers=outsider.headers,
                              json={"name": "Spring", "commission_bps": 1200})).status_code == 403
    prog = (await client.post(f"/brands/{brand_id}/affiliate-programs", headers=owner.headers,
                              json={"name": "Spring", "commission_bps": 1200, "cookie_days": 7})).json()
    r = await client.post("/affiliates/links", headers=env["creator"].headers, json={"product_id": bp["id"]})
    assert r.status_code == 201 and r.json()["program_id"] == prog["id"]
    progs = (await client.get("/affiliates/programs", headers=env["creator"].headers)).json()
    assert [p["id"] for p in progs["items"]] == [prog["id"]]
    # Post and campaign contexts are validated by app.services.references: the post must exist and be the creator's,
    # and campaign links need a live collaboration in that campaign.
    r = await client.post("/affiliates/links", headers=env["creator"].headers, json={"product_id": pid, "post_id": 999_999})
    assert r.status_code == 404
    r = await client.post("/affiliates/links", headers=env["creator"].headers,
                          json={"product_id": pid, "campaign_id": 999_999})
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_collaborating"

    mine = (await client.get("/affiliates/links", headers=env["creator"].headers)).json()
    assert mine["total"] == 2
    assert (await client.delete(f"/affiliates/links/{env['link']['id']}", headers=plain.headers)).status_code == 403
    assert (await client.delete(f"/affiliates/links/{env['link']['id']}",
                                headers=env["creator"].headers)).status_code == 204


# ---------------------------------------------------------------- clicks & fraud
async def test_go_redirect_tracking_and_dedupe(client, env):
    code = env["link"]["code"]
    async with ip_client("203.0.113.10") as c:
        r = await c.get(f"/go/{code}")
        assert r.status_code == 302
        loc = urlsplit(r.headers["location"])
        qs = parse_qs(loc.query)
        assert loc.netloc == "shop.example.com" and loc.path == "/p/dress-1"
        assert qs["color"] == ["red"] and qs["utm_source"] == ["fashionverse"] and qs["fv_ref"] == [code]
        first_click = int(qs["fv_click"][0])
        # Same visitor again inside the dedupe window: recorded, not counted.
        r2 = await c.get(f"/go/{code}")
        assert r2.status_code == 302
    assert (await client.get("/go/doesnotexist")).status_code == 404
    async with SessionLocal() as s:
        rows = (await s.execute(select(ProductClick).order_by(ProductClick.id))).scalars().all()
        assert [(r.id == first_click, r.is_unique, r.is_suspected_fraud) for r in rows] == [(True, True, False),
                                                                                           (False, False, False)]
    links = (await client.get("/affiliates/links", headers=env["creator"].headers)).json()["items"]
    assert links[0]["clicks_count"] == 1
    assert (await client.get(f"/products/{env['product']['id']}")).json()["click_count"] == 1

    # Lowering the dedupe window via settings makes a repeat count again.
    await setting("affiliate.click_dedupe_seconds", 0)
    await shopper_click(code)
    links = (await client.get("/affiliates/links", headers=env["creator"].headers)).json()["items"]
    assert links[0]["clicks_count"] == 2


async def test_fraud_controls(client, env):
    code, pid = env["link"]["code"], env["product"]["id"]
    # Bot user agent.
    await shopper_click(code, ua="Googlebot/2.1 (+http://www.google.com/bot.html)")
    # Creator clicking their own link while signed in.
    r = await client.post(f"/products/{pid}/click", headers={**env["creator"].headers, "user-agent": BROWSER_UA},
                          json={"source": "post", "ref": code})
    assert r.status_code == 200 and r.json()["counted"] is False
    # Creator's IP (the creator registered from 127.0.0.1): anonymous /go from that IP is a self-click.
    await shopper_click(code, ip="127.0.0.1")
    # IP velocity: more than N clicks/hour from one IP.
    await setting("affiliate.max_clicks_per_ip_per_hour", 2)
    for i in range(3):
        await shopper_click(code, ip="198.51.100.99", ua=f"{BROWSER_UA} v{i}")
    async with SessionLocal() as s:
        reasons = (await s.execute(select(ProductClick.fraud_reason).order_by(ProductClick.id))).scalars().all()
    assert reasons == ["bot", "self_click", "self_click", None, None, "ip_velocity"]
    link = (await client.get("/affiliates/links", headers=env["creator"].headers)).json()["items"][0]
    assert link["clicks_count"] == 2
    summary = (await client.get("/affiliates/clicks/summary", headers=env["creator"].headers)).json()
    assert summary["total_clicks"] == 6 and summary["unique_clicks"] == 2 and summary["flagged_clicks"] == 4
    assert summary["by_source"] == [{"source": "post", "clicks": 2}]


# ---------------------------------------------------------------- postbacks
async def test_postback_signature_and_idempotency(client, env):
    click_id, _ = await shopper_click(env["link"]["code"])
    m = env["merchant"]
    payload = order("ORD-1", click_id=click_id)
    assert (await postback(client, m, payload, signature="")).status_code == 401
    assert (await postback(client, m, payload, signature="deadbeef" * 8)).status_code == 401
    assert (await postback(client, m, payload, secret="wrong-secret-wrong-secret-123")).status_code == 401
    bad = await client.post(f"/affiliates/postback/{m['slug']}", content=b"{not json",
                            headers={"X-FV-Signature": sign(m["postback_secret"], b"{not json")})
    assert bad.status_code == 400

    r = await postback(client, m, payload)
    assert r.status_code == 200 and r.json()["created"] is True and r.json()["status"] == "pending"
    r = await postback(client, m, payload)
    assert r.json() == {**r.json(), "created": False, "changed": False}
    async with SessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(AffiliateConversion))).scalar_one() == 1
        conv = (await s.execute(select(AffiliateConversion))).scalar_one()
        assert conv.creator_id == env["creator"].id and conv.link_id == env["link"]["id"]
        assert conv.held_for_review is False
    link = (await client.get("/affiliates/links", headers=env["creator"].headers)).json()["items"][0]
    assert link["conversions_count"] == 1 and link["pending_earnings_paise"] == 7000  # default share 70%

    # Commission computed from merchant rate when omitted (10% of 50,000).
    r = await postback(client, m, order("ORD-2", ref=env["link"]["code"], amount=50_000, commission=None))
    async with SessionLocal() as s:
        conv = await s.get(AffiliateConversion, r.json()["conversion_id"])
        assert conv.commission_paise == 5_000 and conv.click_id == click_id


async def test_attribution_cookie_window_and_hold(client, env):
    m, code = env["merchant"], env["link"]["code"]
    click_id, _ = await shopper_click(code)
    # Order placed beyond the 30-day cookie window: unattributed (platform keeps it all).
    late = datetime.now(UTC) + timedelta(days=31)
    r = await postback(client, m, order("LATE-1", click_id=click_id, ordered_at=late))
    # Order before the click is not attributable either.
    early = datetime.now(UTC) - timedelta(days=1)
    r2 = await postback(client, m, order("EARLY-1", click_id=click_id, ordered_at=early))
    # A self-click conversion is held for review.
    self_click = (await client.post(f"/products/{env['product']['id']}/click",
                                    headers={**env["creator"].headers, "user-agent": BROWSER_UA},
                                    json={"ref": code})).json()["click_id"]
    r3 = await postback(client, m, order("SELF-1", click_id=self_click, status="confirmed"))
    async with SessionLocal() as s:
        late_c = await s.get(AffiliateConversion, r.json()["conversion_id"])
        early_c = await s.get(AffiliateConversion, r2.json()["conversion_id"])
        held = await s.get(AffiliateConversion, r3.json()["conversion_id"])
        assert late_c.creator_id is None and late_c.review_reason == "outside_cookie_window"
        assert early_c.creator_id is None and early_c.review_reason == "click_after_order"
        late_comm = (await s.execute(select(AffiliateCommission).where(
            AffiliateCommission.conversion_id == late_c.id))).scalar_one()
        assert late_comm.creator_amount_paise == 0 and late_comm.platform_amount_paise == 10_000
        assert held.creator_id == env["creator"].id and held.held_for_review is True
        assert held.review_reason == "click_flagged:self_click"
        held_comm_id = (await s.execute(select(AffiliateCommission.id).where(
            AffiliateCommission.conversion_id == held.id))).scalar_one()

    assert await approve_all() == 0  # held → never auto-approved; others not confirmed
    admin = env["admin"]
    r = await client.post(f"/admin/affiliates/commissions/{held_comm_id}/approve", headers=admin.headers, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "held_for_review"
    overview = (await client.get("/admin/affiliates/overview", headers=admin.headers)).json()
    assert overview["held_for_review_count"] == 1 and overview["held_for_review"][0]["id"] == held.id
    # Releasing the hold still requires the return window to have passed.
    r = await client.post(f"/admin/affiliates/commissions/{held_comm_id}/approve", headers=admin.headers,
                          json={"release_hold": True, "note": "verified with merchant"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_eligible_yet"
    async with SessionLocal() as s:
        await admin_approve(s, admin.id, held_comm_id, release_hold=True, note="ok",
                            now=datetime.now(UTC) + timedelta(days=31))
        await s.commit()
        released = await s.get(AffiliateConversion, held.id)
        assert released.status == "approved" and released.held_for_review is False
    b = await balances(env["creator"].id)
    assert b["pending"] == 7000 and b["trial"] == 0


# ---------------------------------------------------------------- split rules
async def test_commission_split_rules(client, env):
    admin, creator, m = env["admin"], env["creator"], env["merchant"]
    pid = env["product"]["id"]

    async def preview(**params):
        r = await client.get("/affiliates/rules/preview", headers=creator.headers, params={"product_id": pid, **params})
        assert r.status_code == 200, r.text
        return r.json()

    # Default comes from the setting — prove it is not hardcoded.
    await setting("affiliate.default_creator_share_bps", 6000)
    p = await preview()
    assert p["creator_share_bps"] == 6000 and p["source"] == "default_setting"

    async def rule(**body):
        r = await client.post("/admin/commission-rules", headers=admin.headers, json=body)
        assert r.status_code == 201, r.text
        return r.json()

    assert (await client.post("/admin/commission-rules", headers=creator.headers,
                              json={"scope": "global", "creator_share_bps": 1})).status_code == 403
    assert (await client.post("/admin/commission-rules", headers=admin.headers,
                              json={"scope": "merchant", "creator_share_bps": 1})).status_code == 422
    g = await rule(scope="global", creator_share_bps=5000)
    assert (await preview())["rule"]["id"] == g["id"]
    mr = await rule(scope="merchant", scope_id=m["id"], creator_share_bps=7500)
    await rule(scope="global", creator_share_bps=1000, priority=100)  # priority never beats specificity
    p = await preview()
    assert p["creator_share_bps"] == 7500 and p["rule"]["id"] == mr["id"]
    assert any(c["reason"] == "outranked" for c in p["candidates"])
    await rule(scope="campaign", scope_id=777, creator_share_bps=8000)
    assert (await preview(campaign_id=777))["creator_share_bps"] == 8000
    ca = await rule(scope="creator_agreement", creator_id=creator.id, creator_share_bps=9000)
    await rule(scope="creator_agreement", creator_id=admin.id, creator_share_bps=9500)
    assert (await preview(campaign_id=777))["rule"]["id"] == ca["id"]
    # Creators may only preview their own split.
    assert (await client.get("/affiliates/rules/preview", headers=creator.headers,
                             params={"creator_id": admin.id})).status_code == 403

    click_id, _ = await shopper_click(env["link"]["code"])
    r = await postback(client, m, order("SPLIT-1", click_id=click_id, commission=12_345))
    async with SessionLocal() as s:
        comm = (await s.execute(select(AffiliateCommission).where(
            AffiliateCommission.conversion_id == r.json()["conversion_id"]))).scalar_one()
        assert (comm.rule_id, comm.creator_share_bps) == (ca["id"], 9000)
        assert comm.creator_amount_paise == 11_111 and comm.platform_amount_paise == 1_234

    # Deactivating the agreement falls back to the merchant rule for new conversions.
    assert (await client.delete(f"/admin/commission-rules/{ca['id']}", headers=admin.headers)).json()["is_active"] is False
    assert (await preview())["rule"]["id"] == mr["id"]
    lst = (await client.get("/admin/commission-rules", headers=admin.headers, params={"scope": "global"})).json()
    assert lst["total"] == 2


# ---------------------------------------------------------------- approval, ledger, reversal, settlement
async def _confirmed_conversion(client, env, order_id: str, commission: int = 10_000) -> tuple[int, int]:
    click_id, _ = await shopper_click(env["link"]["code"], ip=f"203.0.113.{len(order_id) + 20}")
    r = await postback(client, env["merchant"], order(order_id, click_id=click_id, commission=commission))
    await postback(client, env["merchant"], order(order_id, click_id=click_id, commission=commission,
                                                   status="confirmed"))
    async with SessionLocal() as s:
        comm_id = (await s.execute(select(AffiliateCommission.id).where(
            AffiliateCommission.conversion_id == r.json()["conversion_id"]))).scalar_one()
    return r.json()["conversion_id"], comm_id


async def test_approval_requires_confirmed_and_window(client, env):
    click_id, _ = await shopper_click(env["link"]["code"])
    r = await postback(client, env["merchant"], order("APP-1", click_id=click_id))
    conv_id = r.json()["conversion_id"]
    assert await approve_all() == 0  # still pending at the merchant
    r = await postback(client, env["merchant"], order("APP-1", click_id=click_id, status="confirmed"))
    assert r.json()["changed"] is True
    assert await approve_all(days_ahead=5) == 0  # inside the return window
    assert await approve_all() == 1
    assert await approve_all() == 0  # idempotent

    async with SessionLocal() as s:
        conv = await s.get(AffiliateConversion, conv_id)
        comm = (await s.execute(select(AffiliateCommission).where(AffiliateCommission.conversion_id == conv_id))).scalar_one()
        assert conv.status == "approved" and comm.status == "approved"
        txn = (await s.execute(select(LedgerTransaction).where(
            LedgerTransaction.idempotency_key == f"affiliate-commission:{comm.id}"))).scalar_one()
        assert "available_at" in txn.meta
        legs = (await s.execute(select(LedgerEntry.direction, LedgerEntry.amount_paise)
                                .where(LedgerEntry.transaction_id == txn.id))).all()
        assert sorted(legs) == [("credit", 3000), ("credit", 7000), ("debit", 10_000)]
    b = await balances(env["creator"].id)
    assert b == {**b, "receivable": 10_000, "revenue": 3000, "pending": 7000, "available": 0, "trial": 0}
    # Approved amounts are frozen; a later "confirmed" postback with a new amount changes nothing.
    r = await postback(client, env["merchant"], order("APP-1", click_id=click_id, status="confirmed", commission=1))
    assert r.json()["changed"] is False

    earnings = (await client.get("/affiliates/earnings", headers=env["creator"].headers)).json()
    assert earnings["totals"] == {"pending_paise": 0, "approved_paise": 7000, "reversed_paise": 0}
    assert earnings["conversions"] == 1 and earnings["unique_clicks"] == 1 and earnings["conversion_rate_bps"] == 10_000
    assert earnings["by_product"][0]["product_id"] == env["product"]["id"] and earnings["by_month"][0]["approved_paise"] == 7000
    convs = (await client.get("/affiliates/conversions", headers=env["creator"].headers)).json()
    assert convs["items"][0]["creator_amount_paise"] == 7000 and convs["items"][0]["commission_status"] == "approved"


async def test_cancel_before_approval_has_no_ledger(client, env):
    conv_id, comm_id = await _confirmed_conversion(client, env, "CXL-1")
    click = (await shopper_click(env["link"]["code"], ip="203.0.113.77"))[0]
    r = await postback(client, env["merchant"], order("CXL-1", click_id=click, status="cancelled"))
    assert r.json()["status"] == "rejected"
    assert await approve_all() == 0
    async with SessionLocal() as s:
        assert (await s.get(AffiliateCommission, comm_id)).status == "reversed"
        assert (await s.execute(select(func.count()).select_from(LedgerTransaction))).scalar_one() == 0
    # Terminal: a late "confirmed" does not resurrect it.
    r = await postback(client, env["merchant"], order("CXL-1", click_id=click, status="confirmed"))
    assert r.json()["changed"] is False and r.json()["status"] == "rejected"


async def test_reversal_before_release(client, env):
    conv_id, comm_id = await _confirmed_conversion(client, env, "RET-1")
    assert await approve_all() == 1
    r = await postback(client, env["merchant"], order("RET-1", status="returned"))
    assert r.json()["status"] == "reversed"
    async with SessionLocal() as s:
        txn = (await s.execute(select(LedgerTransaction).where(
            LedgerTransaction.idempotency_key == f"affiliate-reversal:{comm_id}"))).scalar_one()
        assert txn.meta["released"] is False
    b = await balances(env["creator"].id)
    assert b == {**b, "receivable": 0, "revenue": 0, "pending": 0, "available": 0, "trial": 0}
    async with SessionLocal() as s:
        titles = (await s.execute(select(Notification.title).where(
            Notification.user_id == env["creator"].id, Notification.type == "commission_update"))).scalars().all()
    assert {"New affiliate sale", "Affiliate commission approved", "Affiliate commission reversed"} <= set(titles)


async def test_reversal_after_release_debits_available(client, env):
    conv_id, comm_id = await _confirmed_conversion(client, env, "REL-1")
    assert await approve_all() == 1
    # Simulate the earnings-release task (owned by the monetization module).
    async with SessionLocal() as s:
        approval = (await s.execute(select(LedgerTransaction).where(
            LedgerTransaction.idempotency_key == f"affiliate-commission:{comm_id}"))).scalar_one()
        await ledger.transfer(
            s, kind="earning_release", idempotency_key=f"earning-release:{approval.id}",
            debit=await ledger.get_account(s, "earnings_pending", owner_user_id=env["creator"].id),
            credit=await ledger.get_account(s, "earnings_available", owner_user_id=env["creator"].id), amount=7000)
        await s.commit()
    r = await client.post(f"/admin/affiliates/commissions/{comm_id}/reject", headers=env["admin"].headers,
                          json={"reason": "merchant clawback"})
    assert r.status_code == 200 and r.json()["status"] == "reversed"
    assert r.json()["commission"]["reversal_txn_key"] == f"affiliate-reversal:{comm_id}"
    b = await balances(env["creator"].id)
    assert b == {**b, "receivable": 0, "revenue": 0, "pending": 0, "available": 0, "trial": 0}
    r = await client.post(f"/admin/affiliates/commissions/{comm_id}/reject", headers=env["admin"].headers,
                          json={"reason": "again"})
    assert r.status_code == 409


async def test_settlement_and_admin_reports(client, make_user, env):
    admin = env["admin"]
    await _confirmed_conversion(client, env, "SET-1", commission=20_000)
    assert await approve_all() == 1
    body = {"merchant_id": env["merchant"]["id"], "amount_paise": 20_000, "reference": "UTR-123"}
    plain = await make_user("nofinance")
    assert (await client.post("/admin/affiliates/settlements", headers=plain.headers, json=body)).status_code == 403
    r = await client.post("/admin/affiliates/settlements", headers=admin.headers, json=body)
    assert r.status_code == 201 and r.json()["ledger_txn_key"] == f"affiliate-settlement:{r.json()['id']}"
    assert (await client.post("/admin/affiliates/settlements", headers=admin.headers, json=body)).status_code == 409
    b = await balances(env["creator"].id)
    assert b == {**b, "receivable": 0, "clearing": 20_000, "revenue": 6000, "pending": 14_000, "trial": 0}
    lst = (await client.get("/admin/affiliates/settlements", headers=admin.headers)).json()
    assert lst["total"] == 1

    ov = (await client.get("/admin/affiliates/overview", headers=admin.headers)).json()
    assert ov["conversions"] == 1 and ov["commission_totals"]["approved_paise"] == 20_000
    assert ov["platform_revenue_by_merchant"][0] == {
        "merchant_id": env["merchant"]["id"], "merchant_name": "Shop Co", "conversions": 1, "commission_paise": 20_000,
        "platform_revenue_paise": 6000, "creator_earnings_paise": 14_000, "settled_paise": 20_000}
    assert ov["affiliate_receivable_paise"] == 0 and ov["clicks"] >= 1
    assert (await client.get("/admin/affiliates/overview", headers=env["creator"].headers)).status_code == 403
    convs = (await client.get("/admin/affiliates/conversions", headers=admin.headers, params={"status": "approved"})).json()
    assert convs["total"] == 1 and convs["items"][0]["commission"]["status"] == "approved"


async def test_manual_import_and_verified_purchase_review(client, make_user, env):
    admin, shopper = env["admin"], await make_user("buyer1")
    pid = env["product"]["id"]
    async with ip_client("192.0.2.44") as c:
        r = await c.post(f"/products/{pid}/click", headers=shopper.headers,
                         json={"source": "product_page", "ref": env["link"]["code"]})
    assert r.status_code == 200 and r.json()["counted"] is True
    click_id = r.json()["click_id"]
    body = {**order("MAN-1", click_id=click_id, status="confirmed"), "merchant_id": env["merchant"]["id"]}
    assert (await client.post("/admin/affiliates/conversions", headers=env["creator"].headers, json=body)).status_code == 403
    r = await client.post("/admin/affiliates/conversions", headers=admin.headers, json=body)
    assert r.status_code == 200 and r.json()["created"] is True
    async with SessionLocal() as s:
        conv = await s.get(AffiliateConversion, r.json()["conversion_id"])
        assert conv.source == "manual" and conv.creator_id == env["creator"].id
    # Not yet approved → not a verified purchase.
    r = await client.post(f"/products/{pid}/reviews", headers=shopper.headers, json={"rating": 4})
    assert r.json()["is_verified_purchase"] is False
    assert await approve_all() == 1
    r = await client.patch(f"/reviews/{r.json()['id']}", headers=shopper.headers, json={"rating": 5})
    assert r.json()["is_verified_purchase"] is True
