"""Virtual try-on jobs (IDM-VTON / CatVTON behind the AI microservice).

Privacy: explicit consent is required; person photos are stored under unguessable keys, never exposed
as URLs, and deleted as soon as the job finishes. Results are kept for `ai.try_on_retention_days`
and are visible only to the owner unless explicitly shared.

Billing: the job is charged at creation (`try_on_per_month` quota, then credits). If the AI service
cannot produce a result the charge is refunded exactly as it was taken.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import client, load_image, table_exists
from app.ai.prompts import TRY_ON_DISCLAIMER
from app.core.config import settings
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.ai import TryOnJob
from app.integrations import storage
from app.services import ai_usage
from app.services.notifications import notify
from app.services.platform_settings import get_setting
from app.tasks.queue import enqueue

log = get_logger(__name__)

UNAVAILABLE = ("Virtual try-on is temporarily unavailable, so no preview was generated. "
               "Your try-on credit/quota has been refunded.")


def to_out(job: TryOnJob, viewer_id: int) -> dict[str, Any]:
    own = job.user_id == viewer_id
    return {"id": job.id, "status": job.status, "garment_source": job.garment_source,
            "garment_ref_id": job.garment_ref_id if own or job.garment_source != "upload" else None,
            "garment_image_url": job.garment_image_url if job.garment_source != "upload" else None,
            "result_url": job.result_url, "error": job.error if own else None, "is_shared": job.is_shared,
            "expires_at": job.expires_at, "created_at": job.created_at, "updated_at": job.updated_at,
            "disclaimer": TRY_ON_DISCLAIMER}


async def _garment_from_ref(session: AsyncSession, user_id: int, source: str, ref_id: int | None) -> str:
    if ref_id is None:
        raise BadRequest("garment_ref_id is required for this garment source")
    if source == "product":
        if not await table_exists(session, "products"):
            raise NotFound("Product not found")
        row = (await session.execute(text(
            "SELECT image_urls FROM products WHERE id = :id AND is_active AND deleted_at IS NULL"), {"id": ref_id})).first()
        if row is None or not row.image_urls:
            raise NotFound("Product not found or has no image")
        return row.image_urls[0]
    if not await table_exists(session, "wardrobe_items"):
        raise NotFound("Wardrobe item not found")
    row = (await session.execute(text(
        "SELECT owner_id, image_url, cutout_url FROM wardrobe_items WHERE id = :id AND deleted_at IS NULL"),
        {"id": ref_id})).first()
    if row is None:
        raise NotFound("Wardrobe item not found")
    if row.owner_id != user_id:
        raise Forbidden("You can only try on your own wardrobe items")
    url = row.cutout_url or row.image_url
    if not url:
        raise BadRequest("This wardrobe item has no image")
    return url


async def create_job(session: AsyncSession, user_id: int, *, person_image: bytes, consent: bool, garment_source: str,
                     garment_ref_id: int | None, garment_image: bytes | None) -> TryOnJob:
    if not consent:
        raise BadRequest("Consent is required: confirm you are the person in the photo (or have their permission) "
                         "and agree to it being processed for this preview.", code="consent_required")
    if garment_source not in ("product", "wardrobe_item", "upload"):
        raise BadRequest("garment_source must be product, wardrobe_item or upload")
    garment_url: str | None = None
    if garment_source == "upload":
        if garment_image is None:
            raise BadRequest("Upload a garment image or choose a product / wardrobe item")
    else:
        garment_url = await _garment_from_ref(session, user_id, garment_source, garment_ref_id)

    charged = await ai_usage.charge(session, user_id, "try_on", idempotency_key=f"try-on:{user_id}:{uuid.uuid4().hex}")
    person = await storage.save_bytes_image(person_image, folder="private/try-on", owner_id=user_id)
    garment_key = None
    if garment_image is not None:
        garment_key = (await storage.save_bytes_image(garment_image, folder="private/try-on", owner_id=user_id)).key
    job = TryOnJob(user_id=user_id, person_image_key=person.key, garment_source=garment_source,
                   garment_ref_id=garment_ref_id if garment_source != "upload" else None,
                   garment_image_url=garment_url, garment_image_key=garment_key, status="queued",
                   consent_given_at=utcnow(), charged_via=charged.charged_via, credits_charged=charged.credits,
                   usage_period=charged.period)
    session.add(job)
    await session.flush()
    await ai_usage.record(session, user_id=user_id, operation="try_on", provider="ai_service", model=None,
                          fallback_used=False, input_hash=ai_usage.stable_hash("try_on", job.id), latency_ms=0,
                          charged=charged)
    enqueue("ai.run_try_on", job.id, session=session)
    return job


async def get_job(session: AsyncSession, viewer_id: int, job_id: int) -> TryOnJob:
    job = await session.get(TryOnJob, job_id)
    if job is None or job.status == "deleted":
        raise NotFound("Try-on not found")
    if job.user_id != viewer_id and not (job.is_shared and job.status == "succeeded"):
        raise NotFound("Try-on not found")
    return job


async def result_image(session: AsyncSession, viewer_id: int, job_id: int) -> tuple[bytes, str]:
    job = await get_job(session, viewer_id, job_id)
    if job.status != "succeeded" or not job.result_key:
        raise NotFound("No try-on result available")
    data = await storage.read_bytes(job.result_key)
    ext = job.result_key.rsplit(".", 1)[-1]
    return data, {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext, "application/octet-stream")


async def list_jobs(session: AsyncSession, user_id: int, *, limit: int, offset: int) -> tuple[list[TryOnJob], int]:
    cond = (TryOnJob.user_id == user_id, TryOnJob.status != "deleted")
    total = (await session.execute(select(func.count()).select_from(TryOnJob).where(*cond))).scalar_one()
    rows = (await session.execute(select(TryOnJob).where(*cond).order_by(TryOnJob.created_at.desc(), TryOnJob.id.desc())
                                  .limit(limit).offset(offset))).scalars().all()
    return list(rows), int(total)


async def _delete_files(job: TryOnJob, *, result: bool) -> None:
    keys = [job.person_image_key, job.garment_image_key] + ([job.result_key] if result else [])
    for key in keys:
        if key:
            try:
                await storage.delete(key)
            except Exception:
                log.warning("try_on_file_delete_failed", job_id=job.id)
    job.person_image_key = None
    job.garment_image_key = None
    if result:
        job.result_key = None
        job.result_url = None


async def delete_job(session: AsyncSession, user_id: int, job_id: int) -> None:
    job = (await session.execute(select(TryOnJob).where(TryOnJob.id == job_id).with_for_update())).scalar_one_or_none()
    if job is None or job.user_id != user_id or job.status == "deleted":
        raise NotFound("Try-on not found")
    await _delete_files(job, result=True)
    job.status = "deleted"
    job.is_shared = False
    await session.flush()


async def share_job(session: AsyncSession, user_id: int, job_id: int) -> TryOnJob:
    job = await session.get(TryOnJob, job_id)
    if job is None or job.user_id != user_id or job.status == "deleted":
        raise NotFound("Try-on not found")
    if job.status != "succeeded":
        raise Conflict("Only completed try-ons can be shared")
    job.is_shared = True
    await session.flush()
    return job


async def _fail(session: AsyncSession, job: TryOnJob, message: str) -> None:
    job.status = "failed"
    job.error = message
    job.expires_at = utcnow()
    await _delete_files(job, result=True)
    if not job.refunded:
        await ai_usage.refund(session, job.user_id, "try_on",
                              ai_usage.Charge(job.charged_via, job.credits_charged, job.usage_period),
                              idempotency_key=f"try-on-refund:{job.id}")
        job.refunded = True
    await session.flush()
    await notify(session, user_id=job.user_id, type="ai_result", title="Your try-on preview couldn't be generated",
                 body=message, data={"try_on_id": job.id})


async def run_job(session: AsyncSession, job_id: int) -> dict[str, Any]:
    job = (await session.execute(select(TryOnJob).where(TryOnJob.id == job_id).with_for_update())).scalar_one_or_none()
    if job is None or job.status not in ("queued", "processing"):
        return {"job_id": job_id, "status": job.status if job else "missing"}
    job.status = "processing"
    await session.flush()
    if not client.is_configured():
        await _fail(session, job, UNAVAILABLE)
        return {"job_id": job_id, "status": "failed"}
    person = await load_image(key=job.person_image_key)
    garment = await load_image(key=job.garment_image_key, url=job.garment_image_url)
    if person is None or garment is None:
        await _fail(session, job, "The photo or garment image could not be loaded. Your try-on has been refunded.")
        return {"job_id": job_id, "status": "failed"}
    output = await client.post_files_for_image(
        "/v1/try-on",
        {"person": ("person", person, "application/octet-stream"), "garment": ("garment", garment,
                                                                             "application/octet-stream")},
        fields={"garment_source": job.garment_source}, timeout_s=300.0)
    if output is None:
        await _fail(session, job, UNAVAILABLE)
        return {"job_id": job_id, "status": "failed"}
    try:
        stored = await storage.save_bytes_image(output, folder="private/try-on-results", owner_id=job.user_id)
    except BadRequest:
        await _fail(session, job, "The try-on service returned an invalid image. Your try-on has been refunded.")
        return {"job_id": job_id, "status": "failed"}
    days = int(await get_setting(session, "ai.try_on_retention_days"))
    await _delete_files(job, result=False)  # person photo no longer needed
    job.status = "succeeded"
    job.result_key = stored.key
    # Results show the person, so they live in private storage and are streamed by the API to the owner
    # (or anyone, once the owner shares it).
    job.result_url = f"{settings.API_V1_PREFIX}/ai/try-on/{job.id}/image"
    job.error = None
    job.expires_at = utcnow() + timedelta(days=days)
    await session.flush()
    await notify(session, user_id=job.user_id, type="ai_result", title="Your virtual try-on is ready",
                 body=TRY_ON_DISCLAIMER, data={"try_on_id": job.id})
    return {"job_id": job_id, "status": "succeeded"}


async def expire_results(session: AsyncSession, now: datetime) -> dict[str, int]:
    jobs = (await session.execute(
        select(TryOnJob).where(TryOnJob.status.in_(("succeeded", "failed")), TryOnJob.expires_at < now)
        .with_for_update(skip_locked=True).limit(500)
    )).scalars().all()
    for job in jobs:
        await _delete_files(job, result=True)
        job.status = "expired"
        job.is_shared = False
    await session.flush()
    return {"expired": len(jobs)}
