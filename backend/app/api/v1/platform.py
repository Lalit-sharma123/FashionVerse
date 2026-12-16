"""Public platform configuration for clients (announcement banner, featured categories, limits)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.services.platform_settings import get_setting

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/config")
async def public_config(db: DbSession) -> dict:
    return {
        "announcement": await get_setting(db, "announcement"),
        "featured_categories": await get_setting(db, "featured.categories"),
    }
