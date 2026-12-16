"""Agencies: profile, team, and client relationships with brands.

An agency requests access to a brand (`pending`); a direct brand owner/admin approves it (`active`,
optionally with `budget_cap_paise`) or revokes it. While active, agency members act on the brand
through `tenancy.require_brand_access` (never with owner rights). The budget cap limits the total
budget of non-cancelled campaigns the agency creates for that brand.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Conflict, NotFound
from app.db.models.business import AgencyClient, AgencyMember, AgencyProfile, BrandMember, BrandProfile
from app.db.models.marketplace import Campaign
from app.schemas.marketplace import AgencyCreate, AgencyUpdate
from app.services import brands as brand_svc
from app.services import tenancy
from app.services.audit import audit
from app.services.notifications import notify

CAP_COUNTED_STATUSES = ("draft", "published", "closed", "completed")


async def create_agency(session: AsyncSession, owner_id: int, data: AgencyCreate) -> AgencyProfile:
    agency = AgencyProfile(owner_user_id=owner_id, **data.model_dump())
    session.add(agency)
    await session.flush()
    session.add(AgencyMember(agency_id=agency.id, user_id=owner_id, role="owner"))
    await session.flush()
    await audit(session, actor_id=owner_id, action="agency.create", entity_type="agency", entity_id=agency.id,
                after={"name": agency.name})
    return agency


async def get_agency(session: AsyncSession, agency_id: int) -> AgencyProfile:
    agency = await session.get(AgencyProfile, agency_id)
    if agency is None or agency.deleted_at is not None:
        raise NotFound("Agency not found")
    return agency


async def update_agency(session: AsyncSession, actor_id: int, agency_id: int, data: AgencyUpdate) -> AgencyProfile:
    agency = await tenancy.require_agency_access(session, actor_id, agency_id, min_role="admin")
    for key, value in data.model_dump(exclude_unset=True).items():
        if key == "name" and value is None:
            continue
        setattr(agency, key, value)
    await session.flush()
    return agency


async def my_agencies(session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(AgencyProfile, AgencyMember.role)
            .join(AgencyMember, AgencyMember.agency_id == AgencyProfile.id)
            .where(AgencyMember.user_id == user_id, AgencyProfile.deleted_at.is_(None))
            .order_by(AgencyProfile.name)
        )
    ).all()
    return [{**{c.key: getattr(a, c.key) for c in AgencyProfile.__table__.columns}, "role": role} for a, role in rows]


# ---------------------------------------------------------------- team
async def members(session: AsyncSession, actor_id: int, agency_id: int) -> list[dict[str, Any]]:
    await tenancy.require_agency_access(session, actor_id, agency_id, min_role="analyst")
    return await brand_svc.list_members(session, AgencyMember, "agency_id", agency_id)


async def add_member(session: AsyncSession, actor_id: int, agency_id: int, username: str, role: str) -> dict:
    await get_agency(session, agency_id)
    return await brand_svc.add_member(session, AgencyMember, "agency_id", agency_id, actor_id, username, role,
                                      "agency")


async def update_member(session: AsyncSession, actor_id: int, agency_id: int, user_id: int, role: str) -> dict:
    await get_agency(session, agency_id)
    return await brand_svc.update_member(session, AgencyMember, "agency_id", agency_id, actor_id, user_id, role,
                                         "agency")


async def remove_member(session: AsyncSession, actor_id: int, agency_id: int, user_id: int) -> None:
    await get_agency(session, agency_id)
    await brand_svc.remove_member(session, AgencyMember, "agency_id", agency_id, actor_id, user_id, "agency")


# ---------------------------------------------------------------- clients
async def committed_for(session: AsyncSession, agency_id: int, brand_id: int, *, exclude_campaign_id: int | None = None
                        ) -> int:
    stmt = select(func.coalesce(func.sum(Campaign.budget_paise), 0)).where(
        Campaign.agency_id == agency_id, Campaign.brand_id == brand_id, Campaign.deleted_at.is_(None),
        Campaign.status.in_(CAP_COUNTED_STATUSES),
    )
    if exclude_campaign_id is not None:
        stmt = stmt.where(Campaign.id != exclude_campaign_id)
    return int((await session.execute(stmt)).scalar_one())


async def _client_out(session: AsyncSession, client: AgencyClient) -> dict[str, Any]:
    agency = await session.get(AgencyProfile, client.agency_id)
    brand = await session.get(BrandProfile, client.brand_id)
    return {
        **{c.key: getattr(client, c.key) for c in AgencyClient.__table__.columns},
        "agency_name": agency.name if agency else None, "brand_name": brand.name if brand else None,
        "committed_paise": await committed_for(session, client.agency_id, client.brand_id),
    }


async def request_client(session: AsyncSession, actor_id: int, agency_id: int, brand_id: int) -> dict[str, Any]:
    await tenancy.require_agency_access(session, actor_id, agency_id, min_role="admin")
    brand = await tenancy.get_brand_or_404(session, brand_id)
    client = (
        await session.execute(
            select(AgencyClient).where(AgencyClient.agency_id == agency_id, AgencyClient.brand_id == brand_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if client is not None and client.status in ("pending", "active"):
        raise Conflict(f"A {client.status} client relationship already exists", code="client_exists")
    if client is None:
        client = AgencyClient(agency_id=agency_id, brand_id=brand_id, status="pending")
        session.add(client)
    else:
        client.status, client.approved_by_id, client.budget_cap_paise = "pending", None, None
    await session.flush()
    agency = await get_agency(session, agency_id)
    await notify(session, user_id=brand.owner_user_id, type="system", title="Agency access request",
                 body=f"{agency.name} wants to manage campaigns for {brand.name}.",
                 data={"agency_client_id": client.id, "agency_id": agency_id, "brand_id": brand_id},
                 actor_id=actor_id)
    return await _client_out(session, client)


async def agency_clients(session: AsyncSession, actor_id: int, agency_id: int) -> list[dict[str, Any]]:
    await tenancy.require_agency_access(session, actor_id, agency_id, min_role="analyst")
    rows = (
        await session.execute(select(AgencyClient).where(AgencyClient.agency_id == agency_id)
                              .order_by(AgencyClient.created_at.desc()))
    ).scalars().all()
    return [await _client_out(session, c) for c in rows]


async def end_client(session: AsyncSession, actor_id: int, agency_id: int, client_id: int) -> dict[str, Any]:
    """The agency withdraws its request or ends the relationship."""
    await tenancy.require_agency_access(session, actor_id, agency_id, min_role="admin")
    client = await _lock_client(session, client_id)
    if client.agency_id != agency_id:
        raise NotFound("Client relationship not found")
    if client.status == "revoked":
        raise Conflict("Relationship already ended", code="invalid_transition")
    client.status = "revoked"
    await session.flush()
    await audit(session, actor_id=actor_id, action="agency_client.end", entity_type="agency_client",
                entity_id=client.id, after={"status": "revoked"})
    return await _client_out(session, client)


async def _lock_client(session: AsyncSession, client_id: int) -> AgencyClient:
    client = (
        await session.execute(select(AgencyClient).where(AgencyClient.id == client_id).with_for_update())
    ).scalar_one_or_none()
    if client is None:
        raise NotFound("Client relationship not found")
    return client


async def brand_agencies(session: AsyncSession, actor_id: int, brand_id: int) -> list[dict[str, Any]]:
    await tenancy.get_brand_or_404(session, brand_id)
    await brand_svc.require_team_admin(session, BrandMember, "brand_id", brand_id, actor_id)
    rows = (
        await session.execute(select(AgencyClient).where(AgencyClient.brand_id == brand_id)
                              .order_by(AgencyClient.created_at.desc()))
    ).scalars().all()
    return [await _client_out(session, c) for c in rows]


async def approve_client(
    session: AsyncSession, actor_id: int, brand_id: int, client_id: int, budget_cap_paise: int | None
) -> dict[str, Any]:
    await tenancy.get_brand_or_404(session, brand_id)
    await brand_svc.require_team_admin(session, BrandMember, "brand_id", brand_id, actor_id)
    client = await _lock_client(session, client_id)
    if client.brand_id != brand_id:
        raise NotFound("Client relationship not found")
    if client.status == "revoked":
        raise Conflict("This relationship was revoked; the agency must request again", code="invalid_transition")
    before = {"status": client.status, "budget_cap_paise": client.budget_cap_paise}
    if budget_cap_paise is not None and budget_cap_paise < await committed_for(session, client.agency_id, brand_id):
        raise Conflict("Budget cap is below what the agency has already committed", code="cap_below_committed")
    client.status = "active"
    client.budget_cap_paise = budget_cap_paise
    client.approved_by_id = actor_id
    await session.flush()
    await audit(session, actor_id=actor_id, action="agency_client.approve", entity_type="agency_client",
                entity_id=client.id, before=before,
                after={"status": "active", "budget_cap_paise": budget_cap_paise})
    agency = await get_agency(session, client.agency_id)
    await notify(session, user_id=agency.owner_user_id, type="system", title="Brand access approved",
                 data={"agency_client_id": client.id, "brand_id": brand_id}, actor_id=actor_id)
    return await _client_out(session, client)


async def revoke_client(session: AsyncSession, actor_id: int, brand_id: int, client_id: int) -> dict[str, Any]:
    await tenancy.get_brand_or_404(session, brand_id)
    await brand_svc.require_team_admin(session, BrandMember, "brand_id", brand_id, actor_id)
    client = await _lock_client(session, client_id)
    if client.brand_id != brand_id:
        raise NotFound("Client relationship not found")
    if client.status == "revoked":
        raise Conflict("Relationship already revoked", code="invalid_transition")
    before = client.status
    client.status = "revoked"
    await session.flush()
    await audit(session, actor_id=actor_id, action="agency_client.revoke", entity_type="agency_client",
                entity_id=client.id, before={"status": before}, after={"status": "revoked"})
    return await _client_out(session, client)


# ---------------------------------------------------------------- used by campaigns
async def acting_agency_id(session: AsyncSession, user_id: int, brand_id: int) -> int | None:
    """None if the user is a direct brand member; otherwise the agency through which they act."""
    direct = (
        await session.execute(select(BrandMember.role).where(BrandMember.brand_id == brand_id,
                                                              BrandMember.user_id == user_id))
    ).scalar_one_or_none()
    if direct is not None:
        return None
    return (
        await session.execute(
            select(AgencyClient.agency_id)
            .join(AgencyMember, AgencyMember.agency_id == AgencyClient.agency_id)
            .join(AgencyProfile, AgencyProfile.id == AgencyClient.agency_id)
            .where(AgencyMember.user_id == user_id, AgencyClient.brand_id == brand_id,
                   AgencyClient.status == "active", AgencyProfile.deleted_at.is_(None))
            .order_by(AgencyClient.id).limit(1)
        )
    ).scalar_one_or_none()


async def enforce_budget_cap(
    session: AsyncSession, agency_id: int, brand_id: int, new_budget: int, *, campaign_id: int | None = None
) -> None:
    """Lock the client relationship and ensure the agency's committed campaign budgets stay within its cap."""
    client = (
        await session.execute(
            select(AgencyClient).where(AgencyClient.agency_id == agency_id, AgencyClient.brand_id == brand_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if client is None or client.status != "active":
        raise Conflict("The agency no longer has access to this brand", code="agency_access_revoked")
    if client.budget_cap_paise is None:
        return
    committed = await committed_for(session, agency_id, brand_id, exclude_campaign_id=campaign_id)
    if committed + new_budget > client.budget_cap_paise:
        raise Conflict(
            "This exceeds the budget cap the brand granted your agency", code="agency_budget_cap",
            details={"cap_paise": client.budget_cap_paise, "committed_paise": committed,
                     "requested_paise": new_budget},
        )
