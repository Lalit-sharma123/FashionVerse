"""Tenant ownership checks for brand and agency data.

`require_brand_access(session, user_id, brand_id, min_role=...)` is the single gate every module must use
before reading or writing brand-private data (catalog edits, campaigns, analytics, billing).
Access is granted to brand members with a sufficient role, and to members of an agency that has an
*active* client relationship with the brand (agency members act with their agency role).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Forbidden, NotFound
from app.db.models.business import AgencyClient, AgencyMember, AgencyProfile, BrandMember, BrandProfile

ROLE_RANK = {"analyst": 1, "manager": 2, "admin": 3, "owner": 4}


async def get_brand_or_404(session: AsyncSession, brand_id: int) -> BrandProfile:
    brand = await session.get(BrandProfile, brand_id)
    if brand is None or brand.deleted_at is not None:
        raise NotFound("Brand not found")
    return brand


async def brand_role(session: AsyncSession, user_id: int, brand_id: int) -> str | None:
    """Effective role of `user_id` for `brand_id` (direct membership or via an active agency)."""
    direct = (
        await session.execute(
            select(BrandMember.role).where(BrandMember.brand_id == brand_id, BrandMember.user_id == user_id)
        )
    ).scalar_one_or_none()
    via_agency = (
        await session.execute(
            select(AgencyMember.role)
            .join(AgencyClient, AgencyClient.agency_id == AgencyMember.agency_id)
            .join(AgencyProfile, AgencyProfile.id == AgencyMember.agency_id)
            .where(AgencyMember.user_id == user_id, AgencyClient.brand_id == brand_id,
                   AgencyClient.status == "active", AgencyProfile.deleted_at.is_(None))
        )
    ).scalars().all()
    # Agencies never get "owner" rights over a client brand.
    candidates = [r for r in [direct] if r] + [("admin" if r == "owner" else r) for r in via_agency]
    if not candidates:
        return None
    return max(candidates, key=lambda r: ROLE_RANK[r])


async def require_brand_access(
    session: AsyncSession, user_id: int, brand_id: int, *, min_role: str = "manager"
) -> BrandProfile:
    brand = await get_brand_or_404(session, brand_id)
    role = await brand_role(session, user_id, brand_id)
    if role is None or ROLE_RANK[role] < ROLE_RANK[min_role]:
        raise Forbidden("You do not have access to this brand")
    return brand


async def user_brand_ids(session: AsyncSession, user_id: int) -> list[int]:
    direct = (await session.execute(select(BrandMember.brand_id).where(BrandMember.user_id == user_id))).scalars().all()
    agency = (
        await session.execute(
            select(AgencyClient.brand_id)
            .join(AgencyMember, AgencyMember.agency_id == AgencyClient.agency_id)
            .where(AgencyMember.user_id == user_id, AgencyClient.status == "active")
        )
    ).scalars().all()
    return sorted(set(direct) | set(agency))


async def require_agency_access(session: AsyncSession, user_id: int, agency_id: int, *, min_role: str = "manager"
                                ) -> AgencyProfile:
    agency = await session.get(AgencyProfile, agency_id)
    if agency is None or agency.deleted_at is not None:
        raise NotFound("Agency not found")
    role = (
        await session.execute(
            select(AgencyMember.role).where(AgencyMember.agency_id == agency_id, AgencyMember.user_id == user_id)
        )
    ).scalar_one_or_none()
    if role is None or ROLE_RANK[role] < ROLE_RANK[min_role]:
        raise Forbidden("You do not have access to this agency")
    return agency
