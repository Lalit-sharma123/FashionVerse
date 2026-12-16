from __future__ import annotations

import io

from PIL import Image
from sqlalchemy import select

from app.db.models.business import AgencyMember, AgencyProfile, BrandMember, BrandProfile, CreatorProfile
from app.db.models.identity import User
from app.db.models.notifications import Notification
from app.db.models.platform import AuditLog
from app.db.session import SessionLocal

CREATOR = {"kind": "creator", "details": {
    "category": "Streetwear", "niche": "sneakers", "portfolio_links": ["https://portfolio.example.com"],
    "social_links": ["https://instagram.com/someone"]}}


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), (9, 9, 9)).save(buf, "PNG")
    return buf.getvalue()


async def make_brand(owner_id: int, *, member_id: int | None = None) -> int:
    async with SessionLocal() as s:
        brand = BrandProfile(owner_user_id=owner_id, name="Acme Wear", slug=f"acme-{owner_id}", categories=[])
        s.add(brand)
        await s.flush()
        s.add(BrandMember(brand_id=brand.id, user_id=owner_id, role="owner"))
        if member_id:
            s.add(BrandMember(brand_id=brand.id, user_id=member_id, role="manager"))
        await s.commit()
        return brand.id


async def test_creator_application_lifecycle(client, make_user):
    u = await make_user("vc_user")
    admin = await make_user("vc_admin", roles=("admin",))
    r = await client.post("/verifications", headers=u.headers, json=CREATOR)
    assert r.status_code == 201, r.text
    app = r.json()
    assert app["status"] == "pending" and app["details"]["niche"] == "sneakers" and app["documents_count"] == 0

    dup = await client.post("/verifications", headers=u.headers, json=CREATOR)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "application_pending"

    r = await client.post(f"/verifications/{app['id']}/documents", headers=u.headers,
                          files={"file": ("id.png", png(), "image/png")})
    assert r.status_code == 200 and r.json()["documents_count"] == 1
    assert "verification-docs" not in r.text  # storage key is never exposed to clients

    r = await client.get("/admin/verifications", headers=admin.headers, params={"status": "pending", "kind": "creator"})
    assert r.status_code == 200 and r.json()["total"] == 1
    assert r.json()["items"][0]["applicant"]["username"] == "vc_user"
    assert "email" not in r.json()["items"][0]["applicant"]
    doc = await client.get(f"/admin/verifications/{app['id']}/documents/0", headers=admin.headers)
    assert doc.status_code == 200 and doc.headers["content-type"] == "image/png"
    assert (await client.get(f"/admin/verifications/{app['id']}/documents/5", headers=admin.headers)).status_code == 404

    r = await client.post(f"/admin/verifications/{app['id']}/approve", headers=admin.headers, json={"notes": "ok"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved" and r.json()["reviewed_by_id"] == admin.id

    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert "creator" in me["roles"] and me["is_verified"] is True and me["account_type"] == "creator"
    async with SessionLocal() as s:
        cp = await s.get(CreatorProfile, u.id)
        assert cp.is_verified and cp.verified_at is not None and cp.category == "Streetwear" and "sneakers" in cp.niches
        logs = (await s.execute(select(AuditLog).where(AuditLog.action == "verification.approve"))).scalars().all()
        assert len(logs) == 1 and logs[0].actor_id == admin.id
        notes = (await s.execute(select(Notification).where(Notification.user_id == u.id,
                                                            Notification.type == "system"))).scalars().all()
        assert any("approved" in n.title for n in notes)

    # Cannot be reviewed twice; already-verified creators cannot re-apply.
    r = await client.post(f"/admin/verifications/{app['id']}/reject", headers=admin.headers, json={"notes": "nope"})
    assert r.status_code == 409
    r = await client.post("/verifications", headers=u.headers, json=CREATOR)
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_verified"
    profile = (await client.get("/profiles/vc_user")).json()
    assert profile["is_verified"] is True and profile["creator"]["is_verified"] is True


async def test_validation_per_kind(client, make_user):
    u = await make_user("vv_user")
    bad = [
        {"kind": "creator", "details": {"category": "x" * 60, "niche": "n", "social_links": []}},
        {"kind": "creator", "details": {"category": "Street", "niche": "kicks", "social_links": ["not-a-url"]}},
        {"kind": "stylist", "details": {"specialization": "Bridal", "experience_years": -1}},
        {"kind": "brand", "details": {"brand_id": 1, "legal_name": "Acme", "gstin": "BAD", "website": "https://a.in"}},
        {"kind": "agency", "details": {}},
        {"kind": "wizard", "details": {}},
    ]
    for body in bad:
        r = await client.post("/verifications", headers=u.headers, json=body)
        assert r.status_code == 422, body


async def test_withdraw_and_reapply(client, make_user):
    u = await make_user("vw_user")
    other = await make_user("vw_other")
    app = (await client.post("/verifications", headers=u.headers, json=CREATOR)).json()
    assert (await client.post(f"/verifications/{app['id']}/withdraw", headers=other.headers)).status_code == 404
    r = await client.post(f"/verifications/{app['id']}/withdraw", headers=u.headers)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"
    assert (await client.post(f"/verifications/{app['id']}/withdraw", headers=u.headers)).status_code == 409
    r = await client.post(f"/verifications/{app['id']}/documents", headers=u.headers,
                          files={"file": ("id.png", png(), "image/png")})
    assert r.status_code == 409
    assert (await client.post("/verifications", headers=u.headers, json=CREATOR)).status_code == 201
    mine = (await client.get("/verifications/mine", headers=u.headers)).json()
    assert [a["status"] for a in mine] == ["pending", "withdrawn"]
    assert (await client.get("/verifications/mine", headers=other.headers)).json() == []


async def test_staff_permissions_and_self_review(client, make_user):
    u = await make_user("vp_user")
    mod = await make_user("vp_mod", roles=("moderator",))
    app = (await client.post("/verifications", headers=u.headers, json=CREATOR)).json()
    assert (await client.get("/admin/verifications", headers=u.headers)).status_code == 403
    assert (await client.get("/admin/verifications", headers=mod.headers)).status_code == 403
    assert (await client.post(f"/admin/verifications/{app['id']}/approve", headers=u.headers)).status_code == 403

    admin = await make_user("vp_admin", roles=("admin",))
    own = (await client.post("/verifications", headers=admin.headers, json=CREATOR)).json()
    r = await client.post(f"/admin/verifications/{own['id']}/approve", headers=admin.headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_review"

    assert (await client.post(f"/admin/verifications/{app['id']}/reject", headers=admin.headers,
                              json={})).status_code == 422
    r = await client.post(f"/admin/verifications/{app['id']}/reject", headers=admin.headers,
                          json={"notes": "Links do not work"})
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["review_notes"] == "Links do not work"
    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert "creator" not in me["roles"] and me["is_verified"] is False
    assert (await client.get("/admin/verifications/999999", headers=admin.headers)).status_code == 404


async def test_stylist_approval(client, make_user):
    u = await make_user("vs_user")
    admin = await make_user("vs_admin", roles=("admin",))
    app = (await client.post("/verifications", headers=u.headers, json={"kind": "stylist", "details": {
        "specialization": "Bridal", "experience_years": 6, "certifications": ["NIFT Styling"]}})).json()
    r = await client.post(f"/admin/verifications/{app['id']}/approve", headers=admin.headers)
    assert r.status_code == 200, r.text
    assert r.json()["details"]["granted_role"] == "stylist"
    me = (await client.get("/auth/me", headers=u.headers)).json()
    assert "stylist" in me["roles"] and "stylist:manage" in me["permissions"] and me["is_verified"] is True


async def test_brand_application_requires_owner(client, make_user):
    owner = await make_user("vb_owner", account_type="brand")
    manager = await make_user("vb_mgr")
    admin = await make_user("vb_admin", roles=("admin",))
    brand_id = await make_brand(owner.id, member_id=manager.id)
    body = {"kind": "brand", "details": {"brand_id": brand_id, "legal_name": "Acme Wear Pvt Ltd",
                                         "gstin": "27AAPFU0939F1ZV", "website": "https://acme.example.com"}}
    assert (await client.post("/verifications", headers=manager.headers, json=body)).status_code == 403
    missing = {"kind": "brand", "details": {**body["details"], "brand_id": 999999}}
    assert (await client.post("/verifications", headers=owner.headers, json=missing)).status_code == 404
    app = (await client.post("/verifications", headers=owner.headers, json=body)).json()
    r = await client.post(f"/admin/verifications/{app['id']}/approve", headers=admin.headers)
    assert r.status_code == 200, r.text
    async with SessionLocal() as s:
        brand = await s.get(BrandProfile, brand_id)
        assert brand.is_verified and brand.verified_at and brand.gstin == "27AAPFU0939F1ZV"
        assert brand.legal_name == "Acme Wear Pvt Ltd"
    r = await client.post("/verifications", headers=owner.headers, json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_verified"


async def test_agency_approval(client, make_user):
    owner = await make_user("va_owner", account_type="agency")
    admin = await make_user("va_admin", roles=("admin",))
    async with SessionLocal() as s:
        agency = AgencyProfile(owner_user_id=owner.id, name="Hype Agency")
        s.add(agency)
        await s.flush()
        s.add(AgencyMember(agency_id=agency.id, user_id=owner.id, role="owner"))
        await s.commit()
        agency_id = agency.id
    app = (await client.post("/verifications", headers=owner.headers,
                             json={"kind": "agency", "details": {"agency_id": agency_id}})).json()
    assert (await client.post(f"/admin/verifications/{app['id']}/approve", headers=admin.headers)).status_code == 200
    async with SessionLocal() as s:
        assert (await s.get(AgencyProfile, agency_id)).is_verified is True
        assert (await s.get(User, owner.id)).is_verified is False  # agency verification is about the business


async def test_document_limit(client, make_user):
    from app.services.platform_settings import set_setting

    async with SessionLocal() as s:
        await set_setting(s, "verification.max_documents", 1, updated_by_id=None)
        await s.commit()
    u = await make_user("vd_user")
    app = (await client.post("/verifications", headers=u.headers, json=CREATOR)).json()
    files = {"file": ("id.png", png(), "image/png")}
    assert (await client.post(f"/verifications/{app['id']}/documents", headers=u.headers, files=files)).status_code == 200
    r = await client.post(f"/verifications/{app['id']}/documents", headers=u.headers,
                          files={"file": ("id2.png", png(), "image/png")})
    assert r.status_code == 400 and r.json()["error"]["code"] == "too_many_documents"


async def test_private_storage_keys_are_not_publicly_served(client):
    from httpx import ASGITransport, AsyncClient

    from app.integrations import storage
    from app.main import app

    await storage._put("verification-docs/1/secret.png", b"kyc", "image/png")
    assert storage.public_url("verification-docs/1/secret.png") == ""
    assert await storage.read_bytes("verification-docs/1/secret.png") == b"kyc"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as raw:
        assert (await raw.get("/media/verification-docs/1/secret.png")).status_code == 404
