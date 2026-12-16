"""Campaigns (brand side): CRUD, publish validation and plan limits, directory, applications,
invitations, creator recommendations and campaign statistics.

Campaign lifecycle: draft -> published -> closed -> completed, or -> cancelled from any non-final state.
Closing or cancelling a campaign withdraws pending applications/invitations; cancelling also cancels
unfunded collaborations, while funded ones must be cancelled (refunded) or disputed individually first.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound, PaymentRequired
from app.core.security import utcnow
from app.db.models.business import BrandMember, BrandProfile, CreatorProfile
from app.db.models.identity import BlockedUser, UserProfile
from app.db.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.db.models.marketplace import (
    Campaign,
    CampaignApplication,
    CampaignInvitation,
    CampaignProduct,
    Collaboration,
    CollaborationDeliverable,
)
from app.db.models.payments import Payment
from app.schemas.common import PaginationParams
from app.schemas.marketplace import ApplicationCreate, CampaignCreate, CampaignUpdate, InvitationCreate
from app.services import agencies as agency_svc
from app.services import collaborations as collab_svc
from app.services import creators as creator_svc
from app.services import entitlements, tenancy
from app.services.audit import audit
from app.services.notifications import notify
from app.services.platform_settings import get_setting

EDITABLE_STATUSES = ("draft", "published")
OPEN_APPLICATION_STATUSES = ("submitted", "shortlisted")


def _today() -> date:
    return utcnow().date()


# ---------------------------------------------------------------- lookups & serialisation
async def get_campaign_or_404(session: AsyncSession, campaign_id: int, *, lock: bool = False) -> Campaign:
    stmt = select(Campaign).where(Campaign.id == campaign_id, Campaign.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    campaign = (await session.execute(stmt)).scalar_one_or_none()
    if campaign is None:
        raise NotFound("Campaign not found")
    return campaign


async def _team_campaign(session: AsyncSession, actor_id: int, campaign_id: int, *, min_role: str = "manager",
                         lock: bool = False) -> Campaign:
    campaign = await get_campaign_or_404(session, campaign_id, lock=lock)
    await tenancy.require_brand_access(session, actor_id, campaign.brand_id, min_role=min_role)
    return campaign


async def campaign_out(session: AsyncSession, campaign: Campaign, viewer_id: int | None = None) -> dict[str, Any]:
    out = {c.key: getattr(campaign, c.key) for c in Campaign.__table__.columns}
    brand = await session.get(BrandProfile, campaign.brand_id)
    out["brand"] = None if brand is None else {
        "id": brand.id, "name": brand.name, "slug": brand.slug, "logo_url": brand.logo_url,
        "is_verified": brand.is_verified,
    }
    out["product_ids"] = list((await session.execute(
        select(CampaignProduct.product_id).where(CampaignProduct.campaign_id == campaign.id)
        .order_by(CampaignProduct.product_id))).scalars())
    if viewer_id is not None:
        out["my_application_status"] = (await session.execute(
            select(CampaignApplication.status).where(CampaignApplication.campaign_id == campaign.id,
                                                     CampaignApplication.creator_id == viewer_id))).scalar_one_or_none()
        out["my_invitation_status"] = (await session.execute(
            select(CampaignInvitation.status).where(CampaignInvitation.campaign_id == campaign.id,
                                                    CampaignInvitation.creator_id == viewer_id)
            .order_by(CampaignInvitation.created_at.desc()).limit(1))).scalar_one_or_none()
    return out


async def _set_products(session: AsyncSession, campaign: Campaign, product_ids: list[int]) -> None:
    ids = sorted(set(product_ids))
    if ids:
        if not await creator_svc.table_exists(session, "products"):
            raise BadRequest("Product catalog is not available", code="products_unavailable")
        found = set((await session.execute(
            text("SELECT id FROM products WHERE id = ANY(:ids) AND brand_id = :b"),
            {"ids": ids, "b": campaign.brand_id})).scalars())
        missing = [i for i in ids if i not in found]
        if missing:
            raise BadRequest("Some products do not belong to this brand", code="invalid_products",
                             details={"product_ids": missing})
    await session.execute(CampaignProduct.__table__.delete().where(CampaignProduct.campaign_id == campaign.id))
    if ids:
        await session.execute(pg_insert(CampaignProduct).values(
            [{"campaign_id": campaign.id, "product_id": i} for i in ids]))
    await session.flush()


def _validate_schedule(campaign: Campaign, *, require_future_deadline: bool) -> None:
    missing = [f for f in ("application_deadline", "start_date", "end_date") if getattr(campaign, f) is None]
    if missing:
        raise BadRequest("Set the application deadline, start and end dates before publishing",
                         code="schedule_incomplete", details={"missing": missing})
    if not campaign.application_deadline <= campaign.start_date <= campaign.end_date:  # type: ignore[operator]
        raise BadRequest("Dates must satisfy application deadline <= start date <= end date", code="invalid_dates")
    if require_future_deadline and campaign.application_deadline < _today():  # type: ignore[operator]
        raise BadRequest("The application deadline is in the past", code="invalid_dates")


# ---------------------------------------------------------------- CRUD
def _apply_fields(campaign: Campaign, values: dict[str, Any]) -> None:
    for key, value in values.items():
        if key == "product_ids":
            continue
        if key == "target_audience":
            value = value or {}
        if key == "deliverables":
            value = value or []
        if value is None and key in ("objective", "visibility", "budget_paise", "title"):
            continue
        setattr(campaign, key, value)


async def create_campaign(session: AsyncSession, actor_id: int, data: CampaignCreate) -> Campaign:
    await tenancy.require_brand_access(session, actor_id, data.brand_id, min_role="manager")
    agency_id = await agency_svc.acting_agency_id(session, actor_id, data.brand_id)
    values = data.model_dump(mode="json", exclude={"brand_id"})
    for key in ("start_date", "end_date", "application_deadline"):
        values[key] = getattr(data, key)
    budget = data.budget_paise or 0
    if agency_id is not None:
        await agency_svc.enforce_budget_cap(session, agency_id, data.brand_id, budget)
    campaign = Campaign(brand_id=data.brand_id, agency_id=agency_id, created_by_id=actor_id, status="draft",
                        service_fee_bps=int(await get_setting(session, "campaign.service_fee_bps")),
                        objective="awareness", visibility="public", budget_paise=0, target_audience={},
                        deliverables=[])
    _apply_fields(campaign, values)
    session.add(campaign)
    await session.flush()
    if data.product_ids:
        await _set_products(session, campaign, data.product_ids)
    return campaign


async def update_campaign(session: AsyncSession, actor_id: int, campaign_id: int, data: CampaignUpdate) -> Campaign:
    campaign = await _team_campaign(session, actor_id, campaign_id, lock=True)
    if campaign.status not in EDITABLE_STATUSES:
        raise Conflict(f"A {campaign.status} campaign cannot be edited", code="invalid_transition")
    values = data.model_dump(mode="json", exclude_unset=True)
    for key in ("start_date", "end_date", "application_deadline"):
        if key in values:
            values[key] = getattr(data, key)
    old_budget = campaign.budget_paise
    old_deadline = campaign.application_deadline
    _apply_fields(campaign, values)
    if campaign.min_followers is not None and campaign.max_followers is not None \
            and campaign.max_followers < campaign.min_followers:
        raise BadRequest("max_followers must be >= min_followers")
    if campaign.budget_paise != old_budget:
        committed = await collab_svc.committed_fee(session, campaign.id)
        if campaign.budget_paise < committed:
            raise Conflict("Budget cannot go below fees already committed to creators", code="budget_below_committed",
                           details={"committed_paise": committed})
        if campaign.agency_id is not None:
            await agency_svc.enforce_budget_cap(session, campaign.agency_id, campaign.brand_id, campaign.budget_paise,
                                                campaign_id=campaign.id)
    if campaign.status == "published":
        if campaign.budget_paise <= 0:
            raise BadRequest("Budget must be positive", code="invalid_budget")
        if not campaign.deliverables:
            raise BadRequest("A published campaign needs at least one deliverable", code="no_deliverables")
        _validate_schedule(campaign, require_future_deadline=campaign.application_deadline != old_deadline)
    if "product_ids" in values:
        await _set_products(session, campaign, values["product_ids"] or [])
    await session.flush()
    return campaign


async def delete_campaign(session: AsyncSession, actor_id: int, campaign_id: int) -> None:
    campaign = await _team_campaign(session, actor_id, campaign_id, lock=True)
    if campaign.status != "draft":
        raise Conflict("Only draft campaigns can be deleted; cancel published campaigns instead",
                       code="invalid_transition")
    campaign.deleted_at = utcnow()
    await session.flush()


async def publish_campaign(session: AsyncSession, actor_id: int, campaign_id: int) -> Campaign:
    campaign = await _team_campaign(session, actor_id, campaign_id, lock=True)
    if campaign.status != "draft":
        raise Conflict(f"Only draft campaigns can be published (this one is {campaign.status})",
                       code="invalid_transition")
    _validate_schedule(campaign, require_future_deadline=True)
    if campaign.budget_paise <= 0:
        raise BadRequest("Budget must be positive", code="invalid_budget")
    if not campaign.deliverables:
        raise BadRequest("Add at least one deliverable", code="no_deliverables")
    # Serialise publishes per brand so the active-campaign limit cannot be raced.
    brand = (await session.execute(select(BrandProfile).where(BrandProfile.id == campaign.brand_id)
                                   .with_for_update())).scalar_one()
    limit = await entitlements.get_limit(session, brand.owner_user_id, "active_campaigns")
    if limit is not None:
        active = (await session.execute(select(func.count()).select_from(Campaign).where(
            Campaign.brand_id == brand.id, Campaign.status == "published", Campaign.deleted_at.is_(None)))).scalar_one()
        if active >= limit:
            raise PaymentRequired("Your plan's active campaign limit has been reached. Upgrade or close a campaign.",
                                  code="plan_limit_reached", details={"limit": limit, "feature": "active_campaigns"})
    if campaign.agency_id is not None:
        await agency_svc.enforce_budget_cap(session, campaign.agency_id, campaign.brand_id, campaign.budget_paise,
                                            campaign_id=campaign.id)
    campaign.status = "published"
    campaign.published_at = utcnow()
    await session.flush()
    await audit(session, actor_id=actor_id, action="campaign.publish", entity_type="campaign", entity_id=campaign.id,
                after={"budget_paise": campaign.budget_paise})
    return campaign


async def _withdraw_pending(session: AsyncSession, campaign: Campaign, actor_id: int, reason: str) -> None:
    now = utcnow()
    apps = (await session.execute(select(CampaignApplication).where(
        CampaignApplication.campaign_id == campaign.id,
        CampaignApplication.status.in_(OPEN_APPLICATION_STATUSES)).with_for_update())).scalars().all()
    for a in apps:
        a.status, a.reviewed_at, a.reviewed_by_id = "rejected", now, actor_id
        await notify(session, user_id=a.creator_id, type="creator_application", title=f"{campaign.title}: {reason}",
                     data={"campaign_id": campaign.id, "application_id": a.id}, actor_id=actor_id)
    invites = (await session.execute(select(CampaignInvitation).where(
        CampaignInvitation.campaign_id == campaign.id, CampaignInvitation.status == "pending")
        .with_for_update())).scalars().all()
    for inv in invites:
        inv.status, inv.responded_at = "cancelled", now
        await notify(session, user_id=inv.creator_id, type="brand_invitation", title=f"{campaign.title}: {reason}",
                     data={"campaign_id": campaign.id, "invitation_id": inv.id}, actor_id=actor_id)
    await session.flush()


async def close_campaign(session: AsyncSession, actor_id: int, campaign_id: int) -> Campaign:
    campaign = await _team_campaign(session, actor_id, campaign_id, lock=True)
    if campaign.status != "published":
        raise Conflict("Only published campaigns can be closed", code="invalid_transition")
    campaign.status = "closed"
    campaign.closed_at = utcnow()
    await _withdraw_pending(session, campaign, actor_id, "campaign closed")
    await audit(session, actor_id=actor_id, action="campaign.close", entity_type="campaign", entity_id=campaign.id,
                before={"status": "published"}, after={"status": "closed"})
    return campaign


async def cancel_campaign(session: AsyncSession, actor_id: int, campaign_id: int, reason: str | None) -> Campaign:
    campaign = await _team_campaign(session, actor_id, campaign_id, lock=True)
    if campaign.status not in ("draft", "published", "closed"):
        raise Conflict(f"A {campaign.status} campaign cannot be cancelled", code="invalid_transition")
    funded = (await session.execute(select(func.count()).select_from(Collaboration).where(
        Collaboration.campaign_id == campaign.id, Collaboration.status.in_(collab_svc.FUNDED_STATUSES)))).scalar_one()
    if funded:
        raise Conflict("Cancel or resolve the funded collaborations of this campaign first",
                       code="funded_collaborations", details={"funded_collaborations": funded})
    before = campaign.status
    campaign.status = "cancelled"
    campaign.cancelled_at = utcnow()
    await _withdraw_pending(session, campaign, actor_id, "campaign cancelled")
    cancelled = await collab_svc.cancel_unfunded_for_campaign(session, campaign.id, actor_id,
                                                               reason or "The brand cancelled the campaign")
    await audit(session, actor_id=actor_id, action="campaign.cancel", entity_type="campaign", entity_id=campaign.id,
                before={"status": before}, after={"status": "cancelled", "collaborations_cancelled": cancelled},
                reason=reason)
    return campaign


async def complete_campaign(session: AsyncSession, actor_id: int, campaign_id: int) -> Campaign:
    campaign = await _team_campaign(session, actor_id, campaign_id, lock=True)
    if campaign.status not in ("published", "closed"):
        raise Conflict("Only running campaigns can be completed", code="invalid_transition")
    live = (await session.execute(select(func.count()).select_from(Collaboration).where(
        Collaboration.campaign_id == campaign.id, Collaboration.status.in_(collab_svc.LIVE_STATUSES)))).scalar_one()
    if live:
        raise Conflict("Some collaborations are still in progress", code="collaborations_in_progress",
                       details={"in_progress": live})
    campaign.status = "completed"
    await _withdraw_pending(session, campaign, actor_id, "campaign completed")
    return campaign


# ---------------------------------------------------------------- visibility & listings
async def _is_invited_or_party(session: AsyncSession, campaign_id: int, user_id: int) -> bool:
    inv = (await session.execute(select(CampaignInvitation.id).where(
        CampaignInvitation.campaign_id == campaign_id, CampaignInvitation.creator_id == user_id).limit(1))).first()
    if inv is not None:
        return True
    return (await session.execute(select(Collaboration.id).where(
        Collaboration.campaign_id == campaign_id, Collaboration.creator_id == user_id).limit(1))).first() is not None


async def get_visible_campaign(session: AsyncSession, campaign_id: int, viewer_id: int | None) -> dict[str, Any]:
    campaign = await get_campaign_or_404(session, campaign_id)
    team = viewer_id is not None and await tenancy.brand_role(session, viewer_id, campaign.brand_id) is not None
    if not team:
        if campaign.status == "draft":
            raise NotFound("Campaign not found")
        if campaign.visibility == "invite_only" and (
                viewer_id is None or not await _is_invited_or_party(session, campaign.id, viewer_id)):
            raise NotFound("Campaign not found")
        brand = await session.get(BrandProfile, campaign.brand_id)
        if viewer_id is not None and brand is not None \
                and await creator_svc.is_blocked_between(session, viewer_id, brand.owner_user_id):
            raise NotFound("Campaign not found")
    return await campaign_out(session, campaign, viewer_id)


async def list_public(
    session: AsyncSession, page: PaginationParams, viewer_id: int | None, *, q: str | None, category: str | None,
    objective: str | None, min_budget_paise: int | None, max_budget_paise: int | None, fits_me: bool,
    deadline_before: date | None, sort: str,
) -> dict[str, Any]:
    where: list[Any] = [Campaign.deleted_at.is_(None), Campaign.status == "published", Campaign.visibility == "public",
                        Campaign.application_deadline >= _today()]
    if q:
        like = f"%{q.lower()}%"
        where.append(or_(func.lower(Campaign.title).like(like), func.lower(func.coalesce(Campaign.description, ""))
                         .like(like)))
    if category:
        where.append(Campaign.category == category.lower())
    if objective:
        where.append(Campaign.objective == objective)
    if min_budget_paise is not None:
        where.append(Campaign.budget_paise >= min_budget_paise)
    if max_budget_paise is not None:
        where.append(Campaign.budget_paise <= max_budget_paise)
    if deadline_before is not None:
        where.append(Campaign.application_deadline <= deadline_before)
    if viewer_id is not None:
        # Hide campaigns of brands whose owner blocked (or was blocked by) the viewer.
        blocked_brands = select(BrandProfile.id).join(BlockedUser, or_(
            and_(BlockedUser.blocker_id == BrandProfile.owner_user_id, BlockedUser.blocked_id == viewer_id),
            and_(BlockedUser.blocker_id == viewer_id, BlockedUser.blocked_id == BrandProfile.owner_user_id)))
        where.append(Campaign.brand_id.not_in(blocked_brands))
    if fits_me:
        if viewer_id is None:
            raise BadRequest("Sign in to filter by your eligibility")
        followers = (await session.execute(select(UserProfile.followers_count).where(
            UserProfile.user_id == viewer_id))).scalar_one_or_none() or 0
        cp = await session.get(CreatorProfile, viewer_id)
        engagement = cp.engagement_rate_bps if cp else 0
        where += [
            or_(Campaign.min_followers.is_(None), Campaign.min_followers <= followers),
            or_(Campaign.max_followers.is_(None), Campaign.max_followers >= followers),
            or_(Campaign.min_engagement_bps.is_(None), Campaign.min_engagement_bps <= engagement),
        ]
    order = {
        "deadline": [Campaign.application_deadline.asc()],
        "budget": [Campaign.budget_paise.desc()],
    }.get(sort, [Campaign.published_at.desc()])
    total = (await session.execute(select(func.count()).select_from(Campaign).where(*where))).scalar_one()
    rows = (await session.execute(select(Campaign).where(*where).order_by(*order, Campaign.id.desc())
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": [await campaign_out(session, c, viewer_id) for c in rows], "total": total, "limit": page.limit,
            "offset": page.offset}


async def brand_campaigns(session: AsyncSession, actor_id: int, brand_id: int, page: PaginationParams,
                          status: str | None) -> dict[str, Any]:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role="analyst")
    where: list[Any] = [Campaign.brand_id == brand_id, Campaign.deleted_at.is_(None)]
    if status:
        where.append(Campaign.status == status)
    total = (await session.execute(select(func.count()).select_from(Campaign).where(*where))).scalar_one()
    rows = (await session.execute(select(Campaign).where(*where).order_by(Campaign.created_at.desc(), Campaign.id.desc())
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": [await campaign_out(session, c) for c in rows], "total": total, "limit": page.limit,
            "offset": page.offset}


# ---------------------------------------------------------------- applications
async def _check_creator_eligible(session: AsyncSession, campaign: Campaign, creator_id: int) -> None:
    _, profile = await creator_svc.get_active_creator(session, creator_id)
    brand = await tenancy.get_brand_or_404(session, campaign.brand_id)
    if await creator_svc.is_blocked_between(session, creator_id, brand.owner_user_id):
        raise Forbidden("You cannot work with this brand", code="blocked")
    if await tenancy.brand_role(session, creator_id, campaign.brand_id) is not None:
        raise Forbidden("Brand team members cannot collaborate on their own brand's campaigns",
                        code="conflict_of_interest")
    followers = (await session.execute(select(UserProfile.followers_count).where(
        UserProfile.user_id == creator_id))).scalar_one_or_none() or 0
    unmet: list[str] = []
    if campaign.min_followers is not None and followers < campaign.min_followers:
        unmet.append(f"at least {campaign.min_followers} followers")
    if campaign.max_followers is not None and followers > campaign.max_followers:
        unmet.append(f"at most {campaign.max_followers} followers")
    if campaign.min_engagement_bps is not None and profile.engagement_rate_bps < campaign.min_engagement_bps:
        unmet.append(f"engagement rate of at least {campaign.min_engagement_bps / 100:.2f}%")
    if unmet:
        raise Forbidden("Campaign requirements not met: " + ", ".join(unmet), code="requirements_not_met",
                        details={"unmet": unmet, "followers": followers,
                                 "engagement_rate_bps": profile.engagement_rate_bps})


async def apply(session: AsyncSession, creator_id: int, campaign_id: int, data: ApplicationCreate) -> CampaignApplication:
    campaign = await get_campaign_or_404(session, campaign_id)
    if campaign.status != "published" or campaign.visibility != "public":
        raise Conflict("This campaign is not accepting applications", code="campaign_not_open")
    if campaign.application_deadline is not None and campaign.application_deadline < _today():
        raise Conflict("The application deadline has passed", code="deadline_passed")
    if await session.get(CreatorProfile, creator_id) is None:
        raise Conflict("Set up your creator profile before applying", code="creator_profile_missing")
    await _check_creator_eligible(session, campaign, creator_id)
    live = (await session.execute(select(Collaboration.id).where(
        Collaboration.campaign_id == campaign.id, Collaboration.creator_id == creator_id,
        Collaboration.status != "cancelled"))).first()
    if live is not None:
        raise Conflict("You already collaborate on this campaign", code="collaboration_exists")
    new_id = (await session.execute(
        pg_insert(CampaignApplication).values(campaign_id=campaign.id, creator_id=creator_id, pitch=data.pitch,
                                              proposed_fee_paise=data.proposed_fee_paise, status="submitted")
        .on_conflict_do_nothing(index_elements=["campaign_id", "creator_id"]).returning(CampaignApplication.id)
    )).scalar_one_or_none()
    if new_id is None:
        raise Conflict("You have already applied to this campaign", code="already_applied")
    application = await session.get(CampaignApplication, new_id)
    assert application is not None
    brand = await session.get(BrandProfile, campaign.brand_id)
    if brand is not None:
        await notify(session, user_id=brand.owner_user_id, type="creator_application",
                     title=f"New application for {campaign.title}",
                     data={"campaign_id": campaign.id, "application_id": new_id}, actor_id=creator_id)
    return application


async def _lock_application(session: AsyncSession, application_id: int) -> CampaignApplication:
    app_row = (await session.execute(select(CampaignApplication).where(CampaignApplication.id == application_id)
                                     .with_for_update())).scalar_one_or_none()
    if app_row is None:
        raise NotFound("Application not found")
    return app_row


async def withdraw_application(session: AsyncSession, creator_id: int, application_id: int) -> CampaignApplication:
    app_row = await _lock_application(session, application_id)
    if app_row.creator_id != creator_id:
        raise NotFound("Application not found")
    if app_row.status not in OPEN_APPLICATION_STATUSES:
        raise Conflict(f"An {app_row.status} application cannot be withdrawn", code="invalid_transition")
    app_row.status = "withdrawn"
    await session.flush()
    return app_row


async def application_out(session: AsyncSession, apps: list[CampaignApplication]) -> list[dict[str, Any]]:
    cards = await creator_svc.creator_cards(session, [a.creator_id for a in apps])
    collab_ids = dict((await session.execute(select(Collaboration.application_id, Collaboration.id).where(
        Collaboration.application_id.in_([a.id for a in apps] or [-1])))).all())
    return [{**{c.key: getattr(a, c.key) for c in CampaignApplication.__table__.columns},
             "creator": cards.get(a.creator_id), "collaboration_id": collab_ids.get(a.id)} for a in apps]


async def list_applications(
    session: AsyncSession, actor_id: int, campaign_id: int, page: PaginationParams, *, status: str | None,
    min_followers: int | None, max_fee_paise: int | None,
) -> dict[str, Any]:
    campaign = await _team_campaign(session, actor_id, campaign_id, min_role="analyst")
    where: list[Any] = [CampaignApplication.campaign_id == campaign.id]
    if status:
        where.append(CampaignApplication.status == status)
    if max_fee_paise is not None:
        where.append(CampaignApplication.proposed_fee_paise <= max_fee_paise)
    stmt = select(CampaignApplication).join(UserProfile, UserProfile.user_id == CampaignApplication.creator_id)
    if min_followers is not None:
        where.append(UserProfile.followers_count >= min_followers)
    total = (await session.execute(select(func.count()).select_from(stmt.where(*where).subquery()))).scalar_one()
    rows = (await session.execute(stmt.where(*where).order_by(CampaignApplication.created_at.desc())
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": await application_out(session, list(rows)), "total": total, "limit": page.limit,
            "offset": page.offset}


async def my_applications(session: AsyncSession, creator_id: int, page: PaginationParams, status: str | None
                          ) -> dict[str, Any]:
    where: list[Any] = [CampaignApplication.creator_id == creator_id]
    if status:
        where.append(CampaignApplication.status == status)
    total = (await session.execute(select(func.count()).select_from(CampaignApplication).where(*where))).scalar_one()
    rows = (await session.execute(select(CampaignApplication).where(*where)
                                  .order_by(CampaignApplication.created_at.desc())
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": await application_out(session, list(rows)), "total": total, "limit": page.limit,
            "offset": page.offset}


async def review_application(session: AsyncSession, actor_id: int, application_id: int, action: str
                             ) -> dict[str, Any]:
    app_row = await _lock_application(session, application_id)
    campaign = await _team_campaign(session, actor_id, app_row.campaign_id)
    allowed = {"shortlist": ("submitted",), "reject": OPEN_APPLICATION_STATUSES, "accept": OPEN_APPLICATION_STATUSES}
    if app_row.status not in allowed[action]:
        raise Conflict(f"Cannot {action} an application that is {app_row.status}", code="invalid_transition")
    app_row.reviewed_by_id, app_row.reviewed_at = actor_id, utcnow()
    collab = None
    if action == "accept":
        if campaign.status not in ("published", "closed"):
            raise Conflict("The campaign is not running", code="campaign_not_active")
        await _check_creator_eligible(session, campaign, app_row.creator_id)
        collab = await collab_svc.start_collaboration(
            session, campaign=campaign, creator_id=app_row.creator_id, fee_paise=app_row.proposed_fee_paise,
            side="creator", proposer_id=app_row.creator_id, application_id=app_row.id)
        app_row.status = "accepted"
        await collab_svc.link_application_if_any(session, collab)
    else:
        app_row.status = "shortlisted" if action == "shortlist" else "rejected"
    await session.flush()
    titles = {"shortlist": "You were shortlisted", "reject": "Application not selected",
              "accept": "Application accepted — let's agree terms"}
    await notify(session, user_id=app_row.creator_id, type="creator_application",
                 title=f"{titles[action]}: {campaign.title}",
                 data={"campaign_id": campaign.id, "application_id": app_row.id,
                       "collaboration_id": collab.id if collab else None}, actor_id=actor_id)
    return (await application_out(session, [app_row]))[0]


# ---------------------------------------------------------------- invitations
def _effective_status(inv: CampaignInvitation) -> str:
    if inv.status == "pending" and inv.expires_at is not None and inv.expires_at < utcnow():
        return "expired"
    return inv.status


async def invitation_out(session: AsyncSession, invs: list[CampaignInvitation]) -> list[dict[str, Any]]:
    titles = dict((await session.execute(select(Campaign.id, Campaign.title).where(
        Campaign.id.in_({i.campaign_id for i in invs} or {-1})))).all())
    collab_ids = dict((await session.execute(select(Collaboration.invitation_id, Collaboration.id).where(
        Collaboration.invitation_id.in_([i.id for i in invs] or [-1])))).all())
    return [{**{c.key: getattr(i, c.key) for c in CampaignInvitation.__table__.columns},
             "status": _effective_status(i), "campaign_title": titles.get(i.campaign_id),
             "collaboration_id": collab_ids.get(i.id)} for i in invs]


async def invite(session: AsyncSession, actor_id: int, campaign_id: int, data: InvitationCreate) -> CampaignInvitation:
    campaign = await _team_campaign(session, actor_id, campaign_id)
    if campaign.status != "published":
        raise Conflict("Publish the campaign before inviting creators", code="campaign_not_open")
    cp = await session.get(CreatorProfile, data.creator_id)
    if cp is None:
        raise NotFound("Creator not found")
    await _check_creator_eligible(session, campaign, data.creator_id)
    if not cp.available_for_collaborations:
        raise Conflict("This creator is not taking collaborations right now", code="creator_unavailable")
    live = (await session.execute(select(Collaboration.id).where(
        Collaboration.campaign_id == campaign.id, Collaboration.creator_id == data.creator_id,
        Collaboration.status != "cancelled"))).first()
    if live is not None:
        raise Conflict("This creator already collaborates on this campaign", code="collaboration_exists")
    pending = (await session.execute(select(CampaignInvitation).where(
        CampaignInvitation.campaign_id == campaign.id, CampaignInvitation.creator_id == data.creator_id,
        CampaignInvitation.status == "pending").with_for_update())).scalar_one_or_none()
    if pending is not None:
        if _effective_status(pending) != "expired":
            raise Conflict("This creator already has a pending invitation", code="already_invited")
        pending.status = "expired"
        await session.flush()
    brand = await tenancy.get_brand_or_404(session, campaign.brand_id)
    await entitlements.consume(session, brand.owner_user_id, "creator_invites_per_month")
    days = int(await get_setting(session, "campaign.invitation_expiry_days"))
    inv = CampaignInvitation(campaign_id=campaign.id, creator_id=data.creator_id, invited_by_id=actor_id,
                             message=data.message, offered_fee_paise=data.offered_fee_paise, status="pending",
                             expires_at=utcnow() + timedelta(days=days))
    session.add(inv)
    await session.flush()
    await notify(session, user_id=data.creator_id, type="brand_invitation",
                 title=f"{brand.name} invited you to {campaign.title}",
                 body=f"Offered fee: ₹{data.offered_fee_paise / 100:,.2f}",
                 data={"campaign_id": campaign.id, "invitation_id": inv.id}, actor_id=actor_id)
    return inv


async def list_invitations(session: AsyncSession, actor_id: int, campaign_id: int, status: str | None
                           ) -> list[dict[str, Any]]:
    campaign = await _team_campaign(session, actor_id, campaign_id, min_role="analyst")
    stmt = select(CampaignInvitation).where(CampaignInvitation.campaign_id == campaign.id)
    if status:
        stmt = stmt.where(CampaignInvitation.status == status)
    rows = (await session.execute(stmt.order_by(CampaignInvitation.created_at.desc()))).scalars().all()
    return await invitation_out(session, list(rows))


async def my_invitations(session: AsyncSession, creator_id: int, page: PaginationParams, status: str | None
                         ) -> dict[str, Any]:
    where: list[Any] = [CampaignInvitation.creator_id == creator_id]
    if status:
        where.append(CampaignInvitation.status == status)
    total = (await session.execute(select(func.count()).select_from(CampaignInvitation).where(*where))).scalar_one()
    rows = (await session.execute(select(CampaignInvitation).where(*where)
                                  .order_by(CampaignInvitation.created_at.desc())
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": await invitation_out(session, list(rows)), "total": total, "limit": page.limit,
            "offset": page.offset}


async def _lock_invitation(session: AsyncSession, invitation_id: int) -> CampaignInvitation:
    inv = (await session.execute(select(CampaignInvitation).where(CampaignInvitation.id == invitation_id)
                                 .with_for_update())).scalar_one_or_none()
    if inv is None:
        raise NotFound("Invitation not found")
    return inv


async def respond_invitation(session: AsyncSession, creator_id: int, invitation_id: int, accept: bool
                             ) -> dict[str, Any]:
    inv = await _lock_invitation(session, invitation_id)
    if inv.creator_id != creator_id:
        raise NotFound("Invitation not found")
    status = _effective_status(inv)
    if status != "pending":
        raise Conflict(f"This invitation is {status}", code="invalid_transition")
    campaign = await get_campaign_or_404(session, inv.campaign_id)
    inv.responded_at = utcnow()
    collab = None
    if accept:
        if campaign.status != "published":
            raise Conflict("The campaign is no longer open", code="campaign_not_open")
        await _check_creator_eligible(session, campaign, creator_id)
        collab = await collab_svc.start_collaboration(
            session, campaign=campaign, creator_id=creator_id, fee_paise=inv.offered_fee_paise, side="brand",
            proposer_id=inv.invited_by_id, invitation_id=inv.id)
        inv.status = "accepted"
        await collab_svc.link_application_if_any(session, collab)
    else:
        inv.status = "declined"
    await session.flush()
    brand = await session.get(BrandProfile, campaign.brand_id)
    for uid in {inv.invited_by_id, brand.owner_user_id if brand else None} - {None}:
        await notify(session, user_id=uid, type="brand_invitation",  # type: ignore[arg-type]
                     title=f"Invitation {'accepted' if accept else 'declined'}: {campaign.title}",
                     data={"campaign_id": campaign.id, "invitation_id": inv.id,
                           "collaboration_id": collab.id if collab else None}, actor_id=creator_id)
    return (await invitation_out(session, [inv]))[0]


async def cancel_invitation(session: AsyncSession, actor_id: int, invitation_id: int) -> dict[str, Any]:
    inv = await _lock_invitation(session, invitation_id)
    await _team_campaign(session, actor_id, inv.campaign_id)
    if inv.status != "pending":
        raise Conflict(f"This invitation is {inv.status}", code="invalid_transition")
    inv.status, inv.responded_at = "cancelled", utcnow()
    await session.flush()
    return (await invitation_out(session, [inv]))[0]


# ---------------------------------------------------------------- recommendations
async def recommended_creators(session: AsyncSession, actor_id: int, campaign_id: int, limit: int = 20
                               ) -> list[dict[str, Any]]:
    campaign = await _team_campaign(session, actor_id, campaign_id, min_role="analyst")
    brand = await tenancy.get_brand_or_404(session, campaign.brand_id)
    engaged = select(CampaignApplication.creator_id).where(CampaignApplication.campaign_id == campaign.id).union(
        select(CampaignInvitation.creator_id).where(CampaignInvitation.campaign_id == campaign.id,
                                                    CampaignInvitation.status.in_(("pending", "accepted"))),
        select(Collaboration.creator_id).where(Collaboration.campaign_id == campaign.id,
                                               Collaboration.status != "cancelled"))
    team = select(BrandMember.user_id).where(BrandMember.brand_id == brand.id)
    blocked = select(BlockedUser.blocked_id).where(BlockedUser.blocker_id == brand.owner_user_id).union(
        select(BlockedUser.blocker_id).where(BlockedUser.blocked_id == brand.owner_user_id))
    stmt = creator_svc.creator_card_query().where(
        CreatorProfile.available_for_collaborations.is_(True), CreatorProfile.user_id.not_in(engaged),
        CreatorProfile.user_id.not_in(team), CreatorProfile.user_id.not_in(blocked))
    if campaign.min_followers is not None:
        stmt = stmt.where(UserProfile.followers_count >= campaign.min_followers)
    if campaign.max_followers is not None:
        stmt = stmt.where(UserProfile.followers_count <= campaign.max_followers)
    if campaign.min_engagement_bps is not None:
        stmt = stmt.where(CreatorProfile.engagement_rate_bps >= campaign.min_engagement_bps)
    rows = (await session.execute(stmt.order_by(CreatorProfile.quality_score.desc(),
                                                UserProfile.followers_count.desc()).limit(300))).all()
    interests = {str(i).lower() for i in (campaign.target_audience or {}).get("interests", [])}
    regions = {str(r).lower() for r in (campaign.target_audience or {}).get("regions", [])}
    location = (campaign.location or "").lower()
    n_deliverables = sum(int(d.get("quantity", 1)) for d in campaign.deliverables or []) or 1
    per_deliverable = campaign.budget_paise // n_deliverables if campaign.budget_paise else None
    results = []
    for row in rows:
        card = creator_svc.card_from_row(row)
        score, reasons = 20, ["Meets follower and engagement requirements"]
        if campaign.category and card["category"] == campaign.category:
            score += 30
            reasons.append(f"Creates {campaign.category} content")
        overlap = interests & set(card["niches"])
        if overlap:
            score += min(30, 10 * len(overlap))
            reasons.append("Niche overlap: " + ", ".join(sorted(overlap)))
        if (card["city"] or "").lower() and ((card["city"] or "").lower() in location
                                              or (card["city"] or "").lower() in regions):
            score += 10
            reasons.append(f"Based in {card['city']}")
        if card["avg_campaign_rating"]:
            score += int(card["avg_campaign_rating"] * 3)
            reasons.append(f"Rated {card['avg_campaign_rating']:.1f}/5 by brands")
        if card["completed_collaborations"]:
            score += min(10, card["completed_collaborations"] * 2)
            reasons.append(f"{card['completed_collaborations']} completed collaborations")
        if card["is_verified"]:
            score += 5
            reasons.append("Verified creator")
        price = card["min_rate_paise"] or card["min_budget_paise"]
        if per_deliverable is not None and price is not None:
            if price <= per_deliverable:
                score += 5
                reasons.append("Rates fit the campaign budget")
            else:
                score -= 15
        card["match_score"] = max(0, min(100, score))
        card["reasons"] = reasons
        results.append(card)
    results.sort(key=lambda c: (-c["match_score"], -c["followers_count"]))
    return results[:limit]


# ---------------------------------------------------------------- statistics
async def campaign_stats(session: AsyncSession, actor_id: int, campaign_id: int) -> dict[str, Any]:
    campaign = await _team_campaign(session, actor_id, campaign_id, min_role="analyst")
    apps = dict((await session.execute(select(CampaignApplication.status, func.count()).where(
        CampaignApplication.campaign_id == campaign.id).group_by(CampaignApplication.status))).all())
    invs = dict((await session.execute(select(CampaignInvitation.status, func.count()).where(
        CampaignInvitation.campaign_id == campaign.id).group_by(CampaignInvitation.status))).all())
    collabs = (await session.execute(select(Collaboration).where(Collaboration.campaign_id == campaign.id))).scalars().all()
    by_status: dict[str, int] = {}
    for c in collabs:
        by_status[c.status] = by_status.get(c.status, 0) + 1
    committed = await collab_svc.committed_fee(session, campaign.id)
    ref_ids = [str(c.id) for c in collabs] or ["-1"]
    escrow_rows = (await session.execute(
        select(LedgerEntry.direction, LedgerTransaction.kind, func.sum(LedgerEntry.amount_paise))
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(LedgerAccount.code == "campaign_escrow", LedgerTransaction.reference_type == "collaboration",
               LedgerTransaction.reference_id.in_(ref_ids))
        .group_by(LedgerEntry.direction, LedgerTransaction.kind))).all()
    funded = sum(int(a) for d, k, a in escrow_rows if d == "credit")
    released = sum(int(a) for d, k, a in escrow_rows if d == "debit" and k == "collaboration_release")
    refunded_escrow = sum(int(a) for d, k, a in escrow_rows if d == "debit" and k == "campaign_refund")
    payment_ids = [c.funded_payment_id for c in collabs if c.funded_payment_id]
    refunded_total = int((await session.execute(select(func.coalesce(func.sum(Payment.refunded_paise), 0)).where(
        Payment.id.in_(payment_ids or [-1])))).scalar_one())
    deliverables = dict((await session.execute(select(CollaborationDeliverable.status, func.count()).join(
        Collaboration, Collaboration.id == CollaborationDeliverable.collaboration_id).where(
        Collaboration.campaign_id == campaign.id).group_by(CollaborationDeliverable.status))).all())
    engagement: dict[str, Any] | None = None
    post_ids = list((await session.execute(select(CollaborationDeliverable.post_id).join(
        Collaboration, Collaboration.id == CollaborationDeliverable.collaboration_id).where(
        Collaboration.campaign_id == campaign.id, CollaborationDeliverable.post_id.is_not(None)))).scalars())
    if post_ids and await creator_svc.table_exists(session, "posts"):
        row = (await session.execute(text(
            "SELECT count(*), coalesce(sum(like_count),0), coalesce(sum(comment_count),0), "
            "coalesce(sum(save_count),0), coalesce(sum(share_count),0) FROM posts "
            "WHERE id = ANY(:ids) AND is_sponsored AND sponsor_brand_id = :b"),
            {"ids": post_ids, "b": campaign.brand_id})).one()
        engagement = {"posts": int(row[0]), "likes": int(row[1]), "comments": int(row[2]), "saves": int(row[3]),
                      "shares": int(row[4]), "source": creator_svc.PLATFORM}
    return {
        "campaign_id": campaign.id, "status": campaign.status,
        "applications": {"total": sum(apps.values()), **apps},
        "invitations": {"total": sum(invs.values()), **invs},
        "collaborations": {"total": len(collabs), **by_status},
        "budget_paise": campaign.budget_paise, "committed_paise": committed,
        "remaining_budget_paise": campaign.budget_paise - committed,
        "funded_paise": funded, "escrow_balance_paise": funded - released - refunded_escrow,
        "released_paise": released, "refunded_paise": refunded_total,
        "brand_fees_paise": sum(c.brand_fee_paise for c in collabs if c.funded_payment_id),
        "deliverables": {"total": sum(deliverables.values()), **deliverables},
        "engagement": engagement,
    }

