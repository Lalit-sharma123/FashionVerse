"""AI background jobs as plain async functions; `app.tasks.jobs` wraps them as Celery tasks:

  ai.classify_wardrobe_item(item_id)   ai.index_post_media(post_id)   ai.index_product(product_id)
  ai.run_try_on(job_id)                ai.expire_try_on_results()  (beat)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_wardrobe, try_on, visual_search


async def classify_wardrobe_item(session: AsyncSession, item_id: int) -> dict[str, Any]:
    result = await ai_wardrobe.classify_item(session, item_id)
    return {k: result.get(k) for k in ("item_id", "ai_status", "provider", "duplicate_of_id")}


async def index_post_media(session: AsyncSession, post_id: int) -> dict[str, Any]:
    return await visual_search.index_post(session, post_id)


async def index_product(session: AsyncSession, product_id: int) -> dict[str, Any]:
    return await visual_search.index_product(session, product_id)


async def run_try_on_job(session: AsyncSession, job_id: int) -> dict[str, Any]:
    return await try_on.run_job(session, job_id)


async def expire_try_on_results(session: AsyncSession, now: datetime) -> dict[str, int]:
    return await try_on.expire_results(session, now)
