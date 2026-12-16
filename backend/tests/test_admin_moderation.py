from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app.db.models.moderation import Dispute
from app.db.models.platform import AuditLog
from app.db.session import SessionLocal
from app.services.registries import (
    DISPUTE_SUBJECTS,
    MODERATION_TARGETS,
    DisputeSubject,
    ModerationTarget,
    register_dispute_subject,
    register_moderation_target,
)

# A test-only content type, so moderation can be exercised independently of other modules.
_ITEMS: dict[int, dict] = {}


async def _owner_of(session, target_id):
    item = _ITEMS.get(target_id)
    return item["owner"] if item else None


async def _hide(session, target_id, reason):
    _ITEMS[target_id]["hidden"] = reason


async def _restore(session, target_id):
    _ITEMS[target_id]["hidden"] = None


_RESOLVED: list[tuple] = []


async def _counterparty(session, subject_id, opener_id):
    return None


async def _resolve(session, dispute, resolution, amount, actor_id):
    _RESOLVED.append((dispute.id, resolution, amount))


@pytest.fixture(autouse=True)
def _registries():
    register_moderation_target("test_item", ModerationTarget(_owner_of, _hide, _restore))
    register_dispute_subject("test_subject", DisputeSubject(_counterparty, _resolve))
    _ITEMS.clear()
    _RESOLVED.clear()
    yield
    MODERATION_TARGETS.pop("test_item", None)
    DISPUTE_SUBJECTS.pop("test_subject", None)


async def test_report_flow_and_moderator_removal(client, make_user):
    owner, reporter = await make_user("owner1"), await make_user("rep1")
    mod = await make_user("mod1", roles=("moderator",))
    _ITEMS[1] = {"owner": owner.id, "hidden": None}

    r = await client.post("/reports", headers=reporter.headers,
                          json={"target_type": "test_item", "target_id": 1, "reason": "spam"})
    assert r.status_code == 201, r.text
    report = r.json()
    assert report["target_owner_id"] == owner.id
    dup = await client.post("/reports", headers=reporter.headers,
                            json={"target_type": "test_item", "target_id": 1, "reason": "spam"})
    assert dup.status_code == 409

    # Regular users cannot see the queue.
    assert (await client.get("/admin/reports", headers=reporter.headers)).status_code == 403
    queue = (await client.get("/admin/reports?status=open", headers=mod.headers)).json()
    assert queue["total"] == 1

    r = await client.post(f"/admin/reports/{report['id']}/resolve", headers=mod.headers,
                          json={"action": "remove_content", "reason": "Spam content"})
    assert r.status_code == 200 and r.json()["status"] == "actioned"
    assert _ITEMS[1]["hidden"] == "Spam content"


async def test_unknown_target_rejected(client, make_user):
    u = await make_user()
    r = await client.post("/reports", headers=u.headers, json={"target_type": "nope", "target_id": 1, "reason": "spam"})
    assert r.status_code == 400
    r = await client.post("/reports", headers=u.headers,
                          json={"target_type": "test_item", "target_id": 999, "reason": "spam"})
    assert r.status_code == 404


async def test_auto_hide_threshold_and_dismiss_restores(client, make_user, db):
    owner = await make_user("own2")
    mod = await make_user("mod2", roles=("moderator",))
    _ITEMS[7] = {"owner": owner.id, "hidden": None}
    await db.execute(text("INSERT INTO platform_settings (key, value) VALUES ('moderation.auto_hide_threshold', '2')"))
    await db.commit()
    a, b = await make_user("rep_a"), await make_user("rep_b")
    for u in (a, b):
        r = await client.post("/reports", headers=u.headers,
                              json={"target_type": "test_item", "target_id": 7, "reason": "harassment"})
        assert r.status_code == 201
    assert _ITEMS[7]["hidden"] == "auto_hidden_pending_review"
    rid = (await client.get("/admin/reports", headers=mod.headers)).json()["items"][0]["id"]
    r = await client.post(f"/admin/reports/{rid}/resolve", headers=mod.headers,
                          json={"action": "dismiss", "reason": "No violation found"})
    assert r.status_code == 200
    assert _ITEMS[7]["hidden"] is None
    # Both reports closed together.
    assert (await client.get("/admin/reports?status=open", headers=mod.headers)).json()["total"] == 0


async def test_moderator_cannot_ban_without_permission_admin_can(client, make_user):
    target = await make_user("baddie")
    mod = await make_user("mod3", roles=("moderator",))
    admin = await make_user("adm3", roles=("admin",))
    r = await client.post(f"/admin/users/{target.id}/ban", headers=mod.headers, json={"reason": "Repeated abuse"})
    assert r.status_code == 403
    r = await client.post(f"/admin/users/{target.id}/suspend", headers=admin.headers,
                          json={"reason": "Cooling off", "days": 3})
    assert r.status_code == 200
    # Suspension kills existing tokens and blocks login.
    assert (await client.get("/auth/me", headers=target.headers)).status_code == 401
    login = await client.post("/auth/login", json={"identifier": "baddie", "password": target.password})
    assert login.status_code == 403 and login.json()["error"]["code"] == "account_suspended"
    r = await client.post(f"/admin/users/{target.id}/restore", headers=admin.headers, json={"reason": "Appeal OK"})
    assert r.status_code == 200
    assert (await client.post("/auth/login", json={"identifier": "baddie", "password": target.password})).status_code == 200
    async with SessionLocal() as s:
        actions = (await s.execute(select(AuditLog.action).where(AuditLog.entity_id == str(target.id)))).scalars().all()
    assert "moderation.suspend_user" in actions and "moderation.restore_user" in actions


async def test_cannot_sanction_self(client, make_user):
    admin = await make_user("adm4", roles=("admin",))
    r = await client.post(f"/admin/users/{admin.id}/ban", headers=admin.headers, json={"reason": "oops"})
    assert r.status_code == 400


async def test_admin_user_listing_and_detail(client, make_user):
    admin = await make_user("adm5", roles=("admin",))
    await make_user("findme")
    r = await client.get("/admin/users?q=findme", headers=admin.headers)
    assert r.status_code == 200 and r.json()["total"] == 1
    uid = r.json()["items"][0]["id"]
    detail = (await client.get(f"/admin/users/{uid}", headers=admin.headers)).json()
    assert detail["roles"] == ["user"] and detail["recent_logins"]
    assert (await client.get("/admin/users", headers=(await make_user()).headers)).status_code == 403


async def test_role_management_rules(client, make_user):
    admin = await make_user("adm6", roles=("admin",))
    u = await make_user("promo")
    r = await client.post(f"/admin/users/{u.id}/roles/creator", headers=admin.headers)
    assert r.status_code == 200
    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert "creator:dashboard" in me["permissions"]
    assert (await client.delete(f"/admin/users/{admin.id}/roles/admin", headers=admin.headers)).status_code == 400
    assert (await client.post(f"/admin/users/{u.id}/roles/nosuchrole", headers=admin.headers)).status_code == 404

    r = await client.put("/admin/roles/support/permissions", headers=admin.headers,
                         json={"permissions": ["support:handle", "made:up"]})
    assert r.status_code == 400
    r = await client.post("/admin/roles", headers=admin.headers,
                          json={"name": "finance_analyst", "permissions": ["admin:finance"]})
    assert r.status_code == 201 and r.json()["permissions"] == ["admin:finance"]
    assert (await client.put("/admin/roles/admin/permissions", headers=admin.headers,
                             json={"permissions": []})).status_code == 400


async def test_settings_update_validated_and_audited(client, make_user):
    admin = await make_user("adm7", roles=("admin",))
    r = await client.put("/admin/settings/stylist.commission_bps", headers=admin.headers,
                         json={"value": 1200, "reason": "promo"})
    assert r.status_code == 200
    assert (await client.put("/admin/settings/stylist.commission_bps", headers=admin.headers,
                             json={"value": 20000})).status_code == 400
    assert (await client.put("/admin/settings/stylist.commission_bps", headers=admin.headers,
                             json={"value": "12%"})).status_code == 400
    assert (await client.put("/admin/settings/unknown.key", headers=admin.headers, json={"value": 1})).status_code == 400
    logs = (await client.get("/admin/audit-logs?action=setting.update", headers=admin.headers)).json()
    assert logs["total"] == 1 and logs["items"][0]["before"]["value"] == 1500
    assert logs["items"][0]["after"]["value"] == 1200


async def test_support_ticket_flow(client, make_user):
    user = await make_user("needhelp")
    agent = await make_user("agent1", roles=("support",))
    t = (await client.post("/support/tickets", headers=user.headers,
                           json={"subject": "Payout delayed", "category": "payouts", "message": "Hi, where is it?"})).json()
    assert t["priority"] == "high" and len(t["messages"]) == 1
    other = await make_user("nosy")
    assert (await client.get(f"/support/tickets/{t['id']}", headers=other.headers)).status_code == 404
    await client.post(f"/support/tickets/{t['id']}/messages", headers=agent.headers,
                      json={"body": "internal: check ledger", "is_internal": True})
    await client.post(f"/support/tickets/{t['id']}/messages", headers=agent.headers, json={"body": "Looking into it"})
    seen_by_user = (await client.get(f"/support/tickets/{t['id']}", headers=user.headers)).json()
    assert [m["body"] for m in seen_by_user["messages"]] == ["Hi, where is it?", "Looking into it"]
    assert seen_by_user["status"] == "pending"
    seen_by_agent = (await client.get(f"/support/tickets/{t['id']}", headers=agent.headers)).json()
    assert len(seen_by_agent["messages"]) == 3
    r = await client.patch(f"/admin/support/tickets/{t['id']}", headers=agent.headers, json={"status": "resolved"})
    assert r.status_code == 200 and r.json()["status"] == "resolved"


async def test_dispute_resolution_by_staff_only(client, make_user):
    a, b = await make_user("party_a"), await make_user("party_b")
    mod = await make_user("mod8", roles=("moderator",))
    async with SessionLocal() as s:
        d = Dispute(subject_type="test_subject", subject_id=1, opened_by_id=a.id, against_user_id=b.id,
                    reason="not_delivered", description="Nothing delivered")
        s.add(d)
        await s.commit()
        did = d.id
    assert (await client.post(f"/disputes/{did}/messages", headers=b.headers, json={"body": "I did deliver"})).status_code == 201
    outsider = await make_user("outsider")
    assert (await client.get(f"/disputes/{did}", headers=outsider.headers)).status_code == 404
    r = await client.post(f"/admin/disputes/{did}/resolve", headers=a.headers,
                          json={"resolution": "refund_full", "note": "self-serve"})
    assert r.status_code == 403
    r = await client.post(f"/admin/disputes/{did}/resolve", headers=mod.headers,
                          json={"resolution": "refund_partial", "note": "Half delivered"})
    assert r.status_code == 400  # partial needs amount
    r = await client.post(f"/admin/disputes/{did}/resolve", headers=mod.headers,
                          json={"resolution": "refund_partial", "amount_paise": 5000, "note": "Half delivered"})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    assert _RESOLVED == [(did, "refund_partial", 5000)]
    assert (await client.post(f"/admin/disputes/{did}/resolve", headers=mod.headers,
                              json={"resolution": "no_action", "note": "again"})).status_code == 409


async def test_public_platform_config(client):
    r = await client.get("/platform/config")
    assert r.status_code == 200 and "featured_categories" in r.json()
