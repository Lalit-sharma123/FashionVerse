"""Virtual try-on: consent, entitlements, graceful failure with refunds, mocked success, sharing, deletion
and expiry."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest

from app.ai import client as ai_client
from app.core.config import settings
from app.core.security import utcnow
from app.db.models.ai import TryOnJob
from app.db.session import SessionLocal
from app.integrations import storage
from app.tasks import ai_jobs, queue
from tests.test_ai_stylist import credit_balance, grant_credits, png, set_limits, usage_count

PERSON = png((230, 200, 180), size=(96, 128))
GARMENT = png((40, 90, 200), size=(96, 96))


def _files(with_garment: bool = True) -> dict:
    files = {"person_image": ("me.png", PERSON, "image/png")}
    if with_garment:
        files["garment_image"] = ("g.png", GARMENT, "image/png")
    return files


async def _create(client, user, **data):
    form = {"garment_source": "upload", "consent": "true", **data}
    return await client.post("/ai/try-on", headers=user.headers, data=form, files=_files())


async def _run(job_id: int) -> dict:
    async with SessionLocal() as s:
        res = await ai_jobs.run_try_on_job(s, job_id)
        await s.commit()
    return res


async def _job(job_id: int) -> TryOnJob:
    async with SessionLocal() as s:
        return await s.get(TryOnJob, job_id)


@pytest.fixture
async def tryer(make_user):
    user = await make_user()
    await set_limits(user.id, {"ai_requests_per_month": 10, "try_on_per_month": 3})
    return user


async def test_consent_required(client, tryer):
    resp = await client.post("/ai/try-on", headers=tryer.headers, data={"garment_source": "upload"}, files=_files())
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "consent_required"
    resp = await _create(client, tryer, consent="false")
    assert resp.status_code == 400
    resp = await client.post("/ai/try-on", headers=tryer.headers, data={"garment_source": "upload", "consent": "true"},
                             files=_files(with_garment=False))
    assert resp.status_code == 400
    assert await usage_count(tryer.id, "try_on_per_month") == 0


async def test_job_fails_gracefully_and_refunds_quota(client, tryer):
    resp = await _create(client, tryer)
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "queued" and "do not guarantee fit" in body["disclaimer"]
    assert "person" not in str(body).lower().replace("person_", "")  # no person photo URL exposed
    assert ("ai.run_try_on", (body["id"],), {}) in queue.SENT
    assert await usage_count(tryer.id, "try_on_per_month") == 1
    job = await _job(body["id"])
    assert storage.is_private(job.person_image_key)
    person_path = storage._local_root(job.person_image_key) / job.person_image_key
    assert person_path.exists()

    assert (await _run(body["id"]))["status"] == "failed"
    got = (await client.get(f"/ai/try-on/{body['id']}", headers=tryer.headers)).json()
    assert got["status"] == "failed" and "temporarily unavailable" in got["error"] and got["result_url"] is None
    assert await usage_count(tryer.id, "try_on_per_month") == 0  # refunded
    assert not person_path.exists()  # person photo deleted immediately
    assert (await _run(body["id"]))["status"] == "failed"  # idempotent
    assert await usage_count(tryer.id, "try_on_per_month") == 0


async def test_credits_charged_and_refunded(client, make_user):
    user = await make_user()
    await set_limits(user.id, {"try_on_per_month": 0})
    assert (await _create(client, user)).status_code == 402
    await grant_credits(user.id, 25, f"g:{user.id}")
    resp = await _create(client, user)
    assert resp.status_code == 202
    assert await credit_balance(user.id) == 15  # try_on costs 10
    await _run(resp.json()["id"])
    assert await credit_balance(user.id) == 25


async def test_success_share_delete_and_expiry(client, tryer, make_user, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/try-on"
        assert b'name="person"' in request.content and b'name="garment"' in request.content
        return httpx.Response(200, content=png((10, 10, 10)), headers={"content-type": "image/png"})

    monkeypatch.setattr(settings, "AI_SERVICE_URL", "http://ai.test")
    ai_client.set_transport(httpx.MockTransport(handler))
    try:
        job_id = (await _create(client, tryer)).json()["id"]
        assert (await _run(job_id))["status"] == "succeeded"
    finally:
        ai_client.set_transport(None)
    got = (await client.get(f"/ai/try-on/{job_id}", headers=tryer.headers)).json()
    assert got["status"] == "succeeded" and got["result_url"] and got["expires_at"]
    job = await _job(job_id)
    assert job.person_image_key is None and job.refunded is False
    assert await usage_count(tryer.id, "try_on_per_month") == 1

    other = await make_user()
    assert (await client.get(f"/ai/try-on/{job_id}", headers=other.headers)).status_code == 404
    assert (await client.get(f"/ai/try-on/{job_id}/image", headers=other.headers)).status_code == 404
    assert (await client.get(f"/ai/try-on/{job_id}/image", headers=tryer.headers)).status_code == 200
    assert (await client.post(f"/ai/try-on/{job_id}/share", headers=other.headers)).status_code == 404
    assert (await client.post(f"/ai/try-on/{job_id}/share", headers=tryer.headers)).json()["is_shared"] is True
    shared = (await client.get(f"/ai/try-on/{job_id}", headers=other.headers)).json()
    assert shared["result_url"] and shared["error"] is None
    image = await client.get(f"/ai/try-on/{job_id}/image", headers=other.headers)
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert storage.is_private(job.result_key)

    listing = (await client.get("/ai/try-on", headers=tryer.headers)).json()
    assert listing["total"] == 1

    # expiry removes the stored result
    result_path = storage._local_root(job.result_key) / job.result_key
    assert result_path.exists()
    async with SessionLocal() as s:
        res = await ai_jobs.expire_try_on_results(s, utcnow() + timedelta(days=31))
        await s.commit()
    assert res == {"expired": 1}
    assert not result_path.exists()
    assert (await client.get(f"/ai/try-on/{job_id}", headers=tryer.headers)).json()["status"] == "expired"
    assert (await client.get(f"/ai/try-on/{job_id}", headers=other.headers)).status_code == 404

    assert (await client.delete(f"/ai/try-on/{job_id}", headers=tryer.headers)).status_code == 204
    assert (await client.get(f"/ai/try-on/{job_id}", headers=tryer.headers)).status_code == 404
    assert (await client.get("/ai/try-on", headers=tryer.headers)).json()["total"] == 0
