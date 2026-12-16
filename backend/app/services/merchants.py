"""Merchant administration (admin:settings). Postback secrets are encrypted at rest and only revealed
once, at creation or rotation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Conflict, NotFound
from app.core.security import decrypt_field, encrypt_field, generate_token
from app.db.models.commerce import Merchant
from app.schemas.commerce import MerchantCreate, MerchantUpdate
from app.schemas.common import PaginationParams
from app.services import tenancy
from app.services.audit import audit
from app.services.products import slugify

_AUDIT_FIELDS = ("name", "slug", "website", "logo_url", "affiliate_network", "default_commission_bps", "cookie_days",
                 "is_active", "brand_id")


def merchant_out(m: Merchant, secret: str | None = None) -> dict[str, Any]:
    data = {k: getattr(m, k) for k in ("id", "created_at", *_AUDIT_FIELDS)}
    data["has_postback_secret"] = bool(m.postback_secret_encrypted)
    data["postback_secret"] = secret
    return data


def _snapshot(m: Merchant) -> dict[str, Any]:
    return {k: getattr(m, k) for k in _AUDIT_FIELDS}


async def get_merchant(session: AsyncSession, merchant_id: int, *, lock: bool = False) -> Merchant:
    stmt = select(Merchant).where(Merchant.id == merchant_id)
    if lock:
        stmt = stmt.with_for_update()
    merchant = (await session.execute(stmt)).scalar_one_or_none()
    if merchant is None:
        raise NotFound("Merchant not found")
    return merchant


async def get_active_merchant_by_slug(session: AsyncSession, slug: str) -> Merchant:
    merchant = (await session.execute(select(Merchant).where(Merchant.slug == slug))).scalar_one_or_none()
    if merchant is None or not merchant.is_active:
        raise NotFound("Merchant not found")
    return merchant


def postback_secret(merchant: Merchant) -> str | None:
    if not merchant.postback_secret_encrypted:
        return None
    return decrypt_field(merchant.postback_secret_encrypted)


async def create_merchant(session: AsyncSession, actor_id: int, data: MerchantCreate) -> tuple[Merchant, str]:
    slug = data.slug or slugify(data.name, 80)
    if (await session.execute(select(Merchant.id).where(Merchant.slug == slug))).first():
        raise Conflict("A merchant with this slug already exists", code="slug_taken")
    if data.brand_id is not None:
        await tenancy.get_brand_or_404(session, data.brand_id)
    secret = data.postback_secret or generate_token(32)
    merchant = Merchant(
        name=data.name, slug=slug, website=data.website, logo_url=data.logo_url,
        affiliate_network=data.affiliate_network, default_commission_bps=data.default_commission_bps,
        cookie_days=data.cookie_days, is_active=data.is_active, brand_id=data.brand_id,
        postback_secret_encrypted=encrypt_field(secret),
    )
    session.add(merchant)
    await session.flush()
    await audit(session, actor_id=actor_id, action="merchant.create", entity_type="merchant", entity_id=merchant.id,
                after=_snapshot(merchant))
    return merchant, secret


async def update_merchant(session: AsyncSession, actor_id: int, merchant_id: int, data: MerchantUpdate) -> Merchant:
    merchant = await get_merchant(session, merchant_id, lock=True)
    before = _snapshot(merchant)
    changes = data.model_dump(exclude_unset=True)
    for key in ("name", "affiliate_network", "default_commission_bps", "cookie_days", "is_active"):
        if key in changes and changes[key] is None:
            changes.pop(key)
    if changes.get("brand_id") is not None:
        await tenancy.get_brand_or_404(session, changes["brand_id"])
    for key, value in changes.items():
        setattr(merchant, key, value)
    await session.flush()
    await audit(session, actor_id=actor_id, action="merchant.update", entity_type="merchant", entity_id=merchant.id,
                before=before, after=_snapshot(merchant))
    return merchant


async def rotate_secret(session: AsyncSession, actor_id: int, merchant_id: int) -> tuple[Merchant, str]:
    merchant = await get_merchant(session, merchant_id, lock=True)
    secret = generate_token(32)
    merchant.postback_secret_encrypted = encrypt_field(secret)
    await session.flush()
    await audit(session, actor_id=actor_id, action="merchant.rotate_postback_secret", entity_type="merchant",
                entity_id=merchant.id)
    return merchant, secret


async def list_merchants(session: AsyncSession, page: PaginationParams, *, active: bool | None = None
                         ) -> tuple[list[Merchant], int]:
    where = [] if active is None else [Merchant.is_active.is_(active)]
    total = (await session.execute(select(func.count()).select_from(Merchant).where(*where))).scalar_one()
    items = (await session.execute(
        select(Merchant).where(*where).order_by(Merchant.name, Merchant.id).limit(page.limit).offset(page.offset)
    )).scalars().all()
    return list(items), total
