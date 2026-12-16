"""Collaborations: negotiation, contract, budget guard, escrow funding, deliverables & release,
cancellation refunds, disputes and reviews — with ledger balance checks on every money movement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.exceptions import Conflict
from app.db.models.ledger import LedgerTransaction
from app.db.models.moderation import Dispute
from app.db.session import SessionLocal
from app.services import ledger
from app.services.platform_settings import set_setting
from app.services.rbac import grant_role
from app.services.registries import DISPUTE_SUBJECTS
from tests.conftest import pay
from tests.test_campaigns import make_brand, make_campaign, make_creator, sql, start_collab

FEE = 500_000
BRAND_FEE = 50_000  # 10% default campaign.service_fee_bps


async def balances(owner_id: int, creator_id: int) -> dict:
    async with SessionLocal() as s:
        out = {
            "escrow": await ledger.user_balance(s, owner_id, "campaign_escrow"),
            "pending": await ledger.user_balance(s, creator_id, "earnings_pending"),
            "brand_fees": await ledger.balance(s, await ledger.get_account(s, "revenue:campaign_fees")),
            "creator_fees": await ledger.balance(s, await ledger.get_account(s, "revenue:marketplace_fees")),
            "clearing": await ledger.balance(s, await ledger.get_account(s, "gateway_clearing")),
            "trial": await ledger.trial_balance(s),
        }
        await s.commit()
    assert all(v == 0 for v in out["trial"].values())
    return out


async def detail(client, user, collab_id: int) -> dict:
    r = await client.get(f"/collaborations/{collab_id}", headers=user.headers)
    assert r.status_code == 200, r.text
    return r.json()


async def to_awaiting_funding(client, owner, creator, campaign_id: int, fee: int = FEE) -> int:
    collab_id = (await start_collab(client, owner, creator, campaign_id, fee))["collaboration_id"]
    offer = (await detail(client, owner, collab_id))["offers"][0]
    r = await client.post(f"/collaborations/{collab_id}/offers/{offer['id']}/accept", headers=owner.headers)
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    for user in (owner, creator):
        r = await client.post(f"/collaborations/{collab_id}/contract/accept", headers=user.headers,
                              json={"version": version})
        assert r.status_code == 200, r.text
    assert (await detail(client, owner, collab_id))["status"] == "awaiting_funding"
    return collab_id


async def fund(client, payments, owner, collab_id: int) -> dict:
    r = await client.post(f"/collaborations/{collab_id}/fund", headers=owner.headers)
    assert r.status_code == 200, r.text
    return await pay(client, payments, owner, r.json()["checkout"])


async def funded(client, payments, make_user, owner, campaign_id: int, fee: int = FEE):
    creator = await make_creator(client, make_user)
    collab_id = await to_awaiting_funding(client, owner, creator, campaign_id, fee)
    await fund(client, payments, owner, collab_id)
    return creator, collab_id


async def resolve(dispute_id: int, resolution: str, amount: int | None, actor_id: int) -> None:
    async with SessionLocal() as s:
        dispute = await s.get(Dispute, dispute_id)
        await DISPUTE_SUBJECTS["collaboration"].resolve(s, dispute, resolution, amount, actor_id)
        await s.commit()


# ---------------------------------------------------------------- negotiation
async def test_negotiation_and_contract(client, make_user):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"])
    creator = await make_creator(client, make_user)
    outsider = await make_user(account_type="brand")
    collab_id = (await start_collab(client, owner, creator, campaign["id"], 300_000))["collaboration_id"]
    d = await detail(client, creator, collab_id)
    assert d["status"] == "negotiating" and d["my_side"] == "creator"
    creator_offer = d["offers"][0]
    assert creator_offer["side"] == "creator" and creator_offer["fee_paise"] == 300_000
    assert (await client.get(f"/collaborations/{collab_id}", headers=outsider.headers)).status_code == 403

    # The same side can never accept its own offer.
    r = await client.post(f"/collaborations/{collab_id}/offers/{creator_offer['id']}/accept", headers=creator.headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "own_offer"
    # Brand counters; the creator's offer is superseded.
    r = await client.post(f"/collaborations/{collab_id}/offers", headers=owner.headers,
                          json={"fee_paise": 250_000, "terms": "Two revisions max"})
    assert r.status_code == 201
    brand_offer = r.json()
    assert brand_offer["deliverables"][0]["type"] == "reel"
    r = await client.post(f"/collaborations/{collab_id}/offers/{creator_offer['id']}/accept", headers=owner.headers)
    assert r.status_code == 409
    r = await client.post(f"/collaborations/{collab_id}/offers/{brand_offer['id']}/accept", headers=owner.headers)
    assert r.status_code == 403
    assert (await client.post(f"/collaborations/{collab_id}/contract/accept", headers=owner.headers,
                              json={"version": 1})).json()["error"]["code"] == "no_contract"
    r = await client.post(f"/collaborations/{collab_id}/offers/{brand_offer['id']}/accept", headers=creator.headers)
    assert r.status_code == 200
    contract = r.json()
    assert contract["version"] == 1 and contract["fee_paise"] == 250_000
    assert "Paid partnership with" in contract["terms_text"] and "Two revisions max" in contract["terms_text"]
    d = await detail(client, owner, collab_id)
    assert d["agreed_fee_paise"] == 250_000 and d["brand_fee_paise"] == 25_000 and d["creator_fee_paise"] == 0

    r = await client.post(f"/collaborations/{collab_id}/contract/accept", headers=owner.headers, json={"version": 2})
    assert r.status_code == 409 and r.json()["error"]["code"] == "contract_outdated"
    r = await client.post(f"/collaborations/{collab_id}/contract/accept", headers=owner.headers, json={"version": 1})
    assert r.status_code == 200 and r.json()["brand_accepted_at"] and not r.json()["creator_accepted_at"]
    # Funding before both signatures is an invalid transition.
    assert (await client.post(f"/collaborations/{collab_id}/fund", headers=owner.headers)).status_code == 409
    r = await client.post(f"/collaborations/{collab_id}/contract/accept", headers=creator.headers, json={"version": 1})
    assert r.status_code == 200
    assert (await detail(client, owner, collab_id))["status"] == "awaiting_funding"
    assert (await client.post(f"/collaborations/{collab_id}/offers", headers=owner.headers,
                              json={"fee_paise": 1})).status_code == 409
    # Creators cannot fund.
    assert (await client.post(f"/collaborations/{collab_id}/fund", headers=creator.headers)).status_code == 403


async def test_budget_overspend_rejected(client, make_user):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"], budget_paise=800_000)
    first = await make_creator(client, make_user)
    second = await make_creator(client, make_user)
    await to_awaiting_funding(client, owner, first, campaign["id"], 500_000)
    collab_id = (await start_collab(client, owner, second, campaign["id"], 500_000))["collaboration_id"]
    offer = (await detail(client, owner, collab_id))["offers"][0]
    await client.post(f"/collaborations/{collab_id}/offers/{offer['id']}/accept", headers=owner.headers)
    await client.post(f"/collaborations/{collab_id}/contract/accept", headers=owner.headers, json={"version": 1})
    r = await client.post(f"/collaborations/{collab_id}/contract/accept", headers=second.headers, json={"version": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "campaign_budget_exceeded"
    assert (await detail(client, owner, collab_id))["status"] == "negotiating"
    # Budget cannot be cut below what is committed either.
    r = await client.patch(f"/campaigns/{campaign['id']}", headers=owner.headers, json={"budget_paise": 400_000})
    assert r.status_code == 409


# ---------------------------------------------------------------- funding, deliverables, release
async def test_full_lifecycle_with_ledger(client, make_user, payments):
    async with SessionLocal() as s:
        await set_setting(s, "campaign.creator_fee_bps", 500, updated_by_id=None)
        await s.commit()
    owner, brand = await make_brand(client, make_user, name="Urban Thread")
    campaign = await make_campaign(client, owner, brand["id"], deliverables=[{"type": "reel", "quantity": 2}])
    creator = await make_creator(client, make_user)
    collab_id = await to_awaiting_funding(client, owner, creator, campaign["id"])
    d = await detail(client, owner, collab_id)
    assert d["creator_fee_paise"] == 25_000

    r = await client.post(f"/collaborations/{collab_id}/fund", headers=owner.headers)
    body = r.json()
    assert body["total_paise"] == FEE + BRAND_FEE and body["checkout"]["amount_paise"] == FEE + BRAND_FEE
    # Funding is idempotent per collaboration.
    again = (await client.post(f"/collaborations/{collab_id}/fund", headers=owner.headers)).json()
    assert again["checkout"]["payment_id"] == body["checkout"]["payment_id"]
    payment = await pay(client, payments, owner, body["checkout"])
    assert payment["status"] == "captured"

    bal = await balances(owner.id, creator.id)
    assert bal["escrow"] == FEE and bal["brand_fees"] == BRAND_FEE and bal["clearing"] == FEE + BRAND_FEE
    assert bal["pending"] == 0
    d = await detail(client, creator, collab_id)
    assert d["status"] == "active" and d["funded_payment_id"] == payment["id"] and len(d["deliverables"]) == 2
    first, second = d["deliverables"]

    # Submit the first deliverable as a post: it becomes a disclosed sponsored post.
    post_id = (await sql("INSERT INTO posts (author_id, post_type, visibility, status, published_at, categories, colors, "
                         "is_sponsored, like_count, comment_count, share_count, save_count, repost_count, view_count, "
                         "quality_score) VALUES (:a, 'image', 'public', 'published', now(), '{}', '{}', false, 10, 2, 1, 3, "
                         "0, 0, 0.5) RETURNING id", a=creator.id)).scalar_one()
    other_user = await make_user()
    foreign_post = (await sql("INSERT INTO posts (author_id, post_type, visibility, status, categories, colors, is_sponsored, "
                              "like_count, comment_count, share_count, save_count, repost_count, view_count, quality_score) "
                              "VALUES (:a, 'image', 'public', 'published', '{}', '{}', false, 0, 0, 0, 0, 0, 0, 0.5) "
                              "RETURNING id", a=other_user.id)).scalar_one()
    url = f"/collaborations/{collab_id}/deliverables"
    r = await client.post(f"{url}/{first['id']}/submit", headers=creator.headers, json={"post_id": foreign_post})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_post"
    assert (await client.post(f"{url}/{first['id']}/submit", headers=owner.headers,
                              json={"content_urls": ["https://x.test/a"]})).status_code == 403
    r = await client.post(f"{url}/{first['id']}/submit", headers=creator.headers,
                          json={"post_id": post_id, "note": "Live!"})
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    row = (await sql("SELECT is_sponsored, sponsor_brand_id, disclosure_label FROM posts WHERE id = :p", p=post_id)).one()
    assert row == (True, brand["id"], "Paid partnership with Urban Thread")
    assert (await detail(client, owner, collab_id))["status"] == "in_review"

    # The creator can never approve their own work, even as a member of the brand team.
    async with SessionLocal() as s:
        await grant_role(s, creator.id, "brand")
        await s.commit()
    r = await client.post(f"/brands/{brand['id']}/members", headers=owner.headers,
                          json={"username": creator.username, "role": "manager"})
    assert r.status_code == 201
    r = await client.post(f"{url}/{first['id']}/approve", headers=creator.headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_review"
    await client.delete(f"/brands/{brand['id']}/members/{creator.id}", headers=owner.headers)

    r = await client.post(f"{url}/{first['id']}/approve", headers=owner.headers, json={"feedback": "Great"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert (await detail(client, owner, collab_id))["status"] == "active"
    r = await client.post(f"{url}/{second['id']}/submit", headers=creator.headers,
                          json={"content_urls": ["https://cdn.test/reel.mp4"]})
    assert r.status_code == 200
    r = await client.post(f"{url}/{second['id']}/request-revision", headers=owner.headers,
                          json={"feedback": "Show the logo"})
    assert r.json()["status"] == "revision_requested" and r.json()["revision_count"] == 1
    assert (await client.post(f"{url}/{second['id']}/approve", headers=owner.headers)).status_code == 409
    await client.post(f"{url}/{second['id']}/submit", headers=creator.headers,
                      json={"content_urls": ["https://cdn.test/reel2.mp4"]})
    r = await client.post(f"{url}/{second['id']}/approve", headers=owner.headers)
    assert r.status_code == 200

    d = await detail(client, creator, collab_id)
    assert d["status"] == "completed" and d["completed_at"]
    bal = await balances(owner.id, creator.id)
    assert bal["escrow"] == 0
    assert bal["pending"] == FEE - 25_000 and bal["creator_fees"] == 25_000 and bal["brand_fees"] == BRAND_FEE
    async with SessionLocal() as s:
        txn = (await s.execute(select(LedgerTransaction).where(
            LedgerTransaction.idempotency_key == f"collab-release:{collab_id}"))).scalar_one()
        available_at = datetime.fromisoformat(txn.meta["available_at"])
        assert timedelta(days=6) < available_at - datetime.now(UTC) <= timedelta(days=7)
    profile = (await client.get(f"/creators/{creator.id}")).json()
    assert profile["metrics"]["completed_collaborations"]["value"] == 1

    # Stats (platform-measured engagement of the sponsored post).
    stats = (await client.get(f"/campaigns/{campaign['id']}/stats", headers=owner.headers)).json()
    assert stats["committed_paise"] == FEE and stats["released_paise"] == FEE and stats["escrow_balance_paise"] == 0
    assert stats["deliverables"]["approved"] == 2 and stats["collaborations"]["completed"] == 1
    assert stats["engagement"]["likes"] == 10 and stats["engagement"]["source"] == "platform_measured"
    assert (await client.get(f"/campaigns/{campaign['id']}/stats", headers=creator.headers)).status_code == 403

    # Reviews: once per side, average rating maintained.
    r = await client.post(f"/collaborations/{collab_id}/reviews", headers=owner.headers, json={"rating": 4})
    assert r.status_code == 201 and r.json()["reviewee_id"] == creator.id
    assert (await client.post(f"/collaborations/{collab_id}/reviews", headers=owner.headers,
                              json={"rating": 5})).status_code == 409
    r = await client.post(f"/collaborations/{collab_id}/reviews", headers=creator.headers,
                          json={"rating": 5, "comment": "Paid on time"})
    assert r.status_code == 201 and r.json()["reviewee_id"] == owner.id
    profile = (await client.get(f"/creators/{creator.id}")).json()
    assert profile["profile"]["avg_campaign_rating"] == 4.0
    assert (await client.get(f"/creators/{creator.id}/reviews")).json()["total"] == 1
    assert (await client.post(f"/collaborations/{collab_id}/cancel", headers=owner.headers,
                              json={"reason": "too late"})).status_code == 409


async def test_revision_limit(client, make_user, payments):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"])
    creator, collab_id = await funded(client, payments, make_user, owner, campaign["id"])
    d_id = (await detail(client, owner, collab_id))["deliverables"][0]["id"]
    url = f"/collaborations/{collab_id}/deliverables/{d_id}"
    for _ in range(2):
        await client.post(f"{url}/submit", headers=creator.headers, json={"content_urls": ["https://c.test/x"]})
        r = await client.post(f"{url}/request-revision", headers=owner.headers, json={"feedback": "again"})
        assert r.status_code == 200
    await client.post(f"{url}/submit", headers=creator.headers, json={"content_urls": ["https://c.test/x"]})
    r = await client.post(f"{url}/request-revision", headers=owner.headers, json={"feedback": "again"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "revision_limit"


# ---------------------------------------------------------------- cancellation
async def test_cancellation_policy_and_refund(client, make_user, payments):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"], budget_paise=5_000_000)
    # Before funding: either party cancels freely.
    early = await make_creator(client, make_user)
    early_id = (await start_collab(client, owner, early, campaign["id"]))["collaboration_id"]
    r = await client.post(f"/collaborations/{early_id}/cancel", headers=early.headers, json={"reason": "Busy"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["cancel_reason"] == "Busy"

    # After funding, before submission: the brand cancels and gets everything back.
    creator, collab_id = await funded(client, payments, make_user, owner, campaign["id"])
    bal = await balances(owner.id, creator.id)
    assert bal["escrow"] == FEE and bal["brand_fees"] == BRAND_FEE
    r = await client.post(f"/collaborations/{collab_id}/cancel", headers=owner.headers, json={"reason": "Plans changed"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    bal = await balances(owner.id, creator.id)
    assert bal["escrow"] == 0 and bal["brand_fees"] == 0 and bal["clearing"] == 0
    payment = (await client.get(f"/payments/{r.json()['funded_payment_id']}", headers=owner.headers)).json()
    assert payment["status"] == "refunded"
    audit_rows = await sql("SELECT count(*) FROM audit_logs WHERE action = 'collaboration.cancel'")
    assert audit_rows.scalar_one() == 2

    # After a submission: only a dispute can end it.
    creator2, collab2 = await funded(client, payments, make_user, owner, campaign["id"])
    d_id = (await detail(client, owner, collab2))["deliverables"][0]["id"]
    await client.post(f"/collaborations/{collab2}/deliverables/{d_id}/submit", headers=creator2.headers,
                      json={"content_urls": ["https://c.test/x"]})
    r = await client.post(f"/collaborations/{collab2}/cancel", headers=creator2.headers, json={"reason": "Nope"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "dispute_required"


async def test_payment_for_cancelled_collaboration_is_refunded(client, make_user, payments):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"])
    creator = await make_creator(client, make_user)
    collab_id = await to_awaiting_funding(client, owner, creator, campaign["id"])
    checkout = (await client.post(f"/collaborations/{collab_id}/fund", headers=owner.headers)).json()["checkout"]
    await client.post(f"/collaborations/{collab_id}/cancel", headers=creator.headers, json={"reason": "Changed mind"})
    payment = await pay(client, payments, owner, checkout)
    assert payment["status"] == "refunded"
    bal = await balances(owner.id, creator.id)
    assert bal["escrow"] == 0 and bal["brand_fees"] == 0 and bal["clearing"] == 0
    assert (await detail(client, owner, collab_id))["status"] == "cancelled"


# ---------------------------------------------------------------- disputes
async def _open_dispute(client, opener, collab_id: int) -> int:
    r = await client.post(f"/collaborations/{collab_id}/dispute", headers=opener.headers,
                          json={"reason": "quality", "description": "The delivered reel is off-brief."})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_dispute_resolution_paths(client, make_user, payments):
    owner, brand = await make_brand(client, make_user)
    admin = await make_user(roles=("admin",))
    campaign = await make_campaign(client, owner, brand["id"], budget_paise=10_000_000)
    outsider = await make_user(account_type="creator")

    # refund_full
    c1, k1 = await funded(client, payments, make_user, owner, campaign["id"])
    r = await client.post(f"/collaborations/{k1}/dispute", headers=outsider.headers,
                          json={"reason": "quality", "description": "I am not part of this at all"})
    assert r.status_code == 403
    d1 = await _open_dispute(client, owner, k1)
    assert (await detail(client, owner, k1))["status"] == "disputed"
    r = await client.post(f"/collaborations/{k1}/dispute", headers=c1.headers,
                          json={"reason": "again", "description": "Opening a second one"})
    assert r.status_code == 409
    dispute = (await sql("SELECT against_user_id, status FROM disputes WHERE id = :d", d=d1)).one()
    assert dispute == (c1.id, "open")
    await resolve(d1, "refund_full", None, admin.id)
    assert (await detail(client, owner, k1))["status"] == "cancelled"
    bal = await balances(owner.id, c1.id)
    assert bal["escrow"] == 0 and bal["brand_fees"] == 0 and bal["pending"] == 0

    # refund_partial: 220,000 of the 550,000 payment goes back (200,000 escrow + 20,000 fee); rest released.
    c2, k2 = await funded(client, payments, make_user, owner, campaign["id"])
    d2 = await _open_dispute(client, c2, k2)
    await resolve(d2, "refund_partial", 220_000, admin.id)
    assert (await detail(client, owner, k2))["status"] == "completed"
    bal = await balances(owner.id, c2.id)
    assert bal["escrow"] == 0 and bal["pending"] == 300_000 and bal["brand_fees"] == BRAND_FEE - 20_000

    # release_payment
    c3, k3 = await funded(client, payments, make_user, owner, campaign["id"])
    d3 = await _open_dispute(client, c3, k3)
    await resolve(d3, "release_payment", None, admin.id)
    bal = await balances(owner.id, c3.id)
    assert bal["escrow"] == 0 and bal["pending"] == FEE
    assert (await detail(client, c3, k3))["status"] == "completed"

    # no_action: back to where it was
    c4, k4 = await funded(client, payments, make_user, owner, campaign["id"])
    d_id = (await detail(client, owner, k4))["deliverables"][0]["id"]
    await client.post(f"/collaborations/{k4}/deliverables/{d_id}/submit", headers=c4.headers,
                      json={"content_urls": ["https://c.test/x"]})
    d4 = await _open_dispute(client, owner, k4)
    await resolve(d4, "no_action", None, admin.id)
    assert (await detail(client, owner, k4))["status"] == "in_review"
    bal = await balances(owner.id, c4.id)
    assert bal["escrow"] == FEE

    # Resolving an already-resolved dispute is rejected (no double payout).
    with pytest.raises(Conflict):
        await resolve(d3, "release_payment", None, admin.id)
    audits = await sql("SELECT count(*) FROM audit_logs WHERE action = 'collaboration.dispute_resolve'")
    assert audits.scalar_one() == 4


async def test_list_collaborations(client, make_user, payments):
    owner, brand = await make_brand(client, make_user)
    campaign = await make_campaign(client, owner, brand["id"])
    creator = await make_creator(client, make_user)
    await start_collab(client, owner, creator, campaign["id"])
    r = await client.get("/collaborations", headers=creator.headers, params={"as": "creator"})
    assert r.json()["total"] == 1 and r.json()["items"][0]["campaign_title"] == "Winter drop"
    r = await client.get("/collaborations", headers=owner.headers, params={"as": "brand", "status": "negotiating"})
    assert r.json()["total"] == 1 and r.json()["items"][0]["creator_username"] == creator.username
    other = await make_user(account_type="brand")
    assert (await client.get("/collaborations", headers=other.headers)).json()["total"] == 0
