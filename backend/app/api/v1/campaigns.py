"""Campaigns: brand CRUD/lifecycle, public directory, applications, invitations, recommendations, stats."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.db.models.marketplace import Campaign
from app.schemas.common import Page
from app.schemas.marketplace import (
    ApplicationCreate,
    ApplicationOut,
    CampaignCancelIn,
    CampaignCreate,
    CampaignOut,
    CampaignUpdate,
    InvitationCreate,
    InvitationOut,
    RecommendedCreatorOut,
)
from app.services import campaigns as svc

router = APIRouter(tags=["campaigns"])

Manager = Annotated[CurrentUser, Depends(require_permissions("campaigns:manage"))]
Applicant = Annotated[CurrentUser, Depends(require_permissions("campaigns:apply"))]
Discoverer = Annotated[CurrentUser, Depends(require_permissions("creators:discover"))]

ApplicationStatus = Literal["submitted", "shortlisted", "accepted", "rejected", "withdrawn"]
InvitationStatus = Literal["pending", "accepted", "declined", "expired", "cancelled"]


async def _out(db: DbSession, campaign: Campaign, viewer_id: int | None = None) -> dict:
    return await svc.campaign_out(db, campaign, viewer_id)


# ---------------------------------------------------------------- brand side CRUD & lifecycle
@router.post("/campaigns", response_model=CampaignOut, status_code=status.HTTP_201_CREATED)
async def create_campaign(body: CampaignCreate, principal: Manager, db: DbSession) -> dict:
    return await _out(db, await svc.create_campaign(db, principal.id, body))


@router.patch("/campaigns/{campaign_id}", response_model=CampaignOut)
async def update_campaign(campaign_id: int, body: CampaignUpdate, principal: Manager, db: DbSession) -> dict:
    return await _out(db, await svc.update_campaign(db, principal.id, campaign_id, body))


@router.delete("/campaigns/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_campaign(campaign_id: int, principal: Manager, db: DbSession) -> None:
    await svc.delete_campaign(db, principal.id, campaign_id)


@router.post("/campaigns/{campaign_id}/publish", response_model=CampaignOut)
async def publish(campaign_id: int, principal: Manager, db: DbSession) -> dict:
    return await _out(db, await svc.publish_campaign(db, principal.id, campaign_id))


@router.post("/campaigns/{campaign_id}/close", response_model=CampaignOut)
async def close(campaign_id: int, principal: Manager, db: DbSession) -> dict:
    return await _out(db, await svc.close_campaign(db, principal.id, campaign_id))


@router.post("/campaigns/{campaign_id}/cancel", response_model=CampaignOut)
async def cancel(campaign_id: int, principal: Manager, db: DbSession, body: CampaignCancelIn | None = None) -> dict:
    return await _out(db, await svc.cancel_campaign(db, principal.id, campaign_id, body.reason if body else None))


@router.post("/campaigns/{campaign_id}/complete", response_model=CampaignOut)
async def complete(campaign_id: int, principal: Manager, db: DbSession) -> dict:
    return await _out(db, await svc.complete_campaign(db, principal.id, campaign_id))


@router.get("/brands/{brand_id}/campaigns", response_model=Page[CampaignOut])
async def brand_campaigns(
    brand_id: int, principal: Principal, db: DbSession, page: Pagination,
    status_: Annotated[Literal["draft", "published", "closed", "completed", "cancelled"] | None,
                       Query(alias="status")] = None,
) -> dict:
    return await svc.brand_campaigns(db, principal.id, brand_id, page, status_)


@router.get("/campaigns/{campaign_id}/stats")
async def stats(campaign_id: int, principal: Principal, db: DbSession) -> dict:
    return await svc.campaign_stats(db, principal.id, campaign_id)


@router.get("/campaigns/{campaign_id}/recommended-creators", response_model=list[RecommendedCreatorOut])
async def recommended(campaign_id: int, principal: Discoverer, db: DbSession,
                      limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[dict]:
    return await svc.recommended_creators(db, principal.id, campaign_id, limit)


# ---------------------------------------------------------------- directory
@router.get("/campaigns", response_model=Page[CampaignOut])
async def directory(
    principal: OptionalPrincipal,
    db: DbSession,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=80)] = None,
    category: Annotated[str | None, Query(max_length=50)] = None,
    objective: Literal["awareness", "engagement", "traffic", "sales", "ugc"] | None = None,
    min_budget_paise: Annotated[int | None, Query(ge=0)] = None,
    max_budget_paise: Annotated[int | None, Query(ge=0)] = None,
    fits_me: bool = False,
    deadline_before: date | None = None,
    sort: Literal["newest", "deadline", "budget"] = "newest",
) -> dict:
    return await svc.list_public(
        db, page, principal.id if principal else None, q=q, category=category, objective=objective,
        min_budget_paise=min_budget_paise, max_budget_paise=max_budget_paise, fits_me=fits_me,
        deadline_before=deadline_before, sort=sort,
    )


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
async def get_campaign(campaign_id: int, principal: OptionalPrincipal, db: DbSession) -> dict:
    return await svc.get_visible_campaign(db, campaign_id, principal.id if principal else None)


# ---------------------------------------------------------------- applications
@router.post("/campaigns/{campaign_id}/apply", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
async def apply(campaign_id: int, body: ApplicationCreate, principal: Applicant, db: DbSession) -> dict:
    application = await svc.apply(db, principal.id, campaign_id, body)
    return (await svc.application_out(db, [application]))[0]


@router.get("/campaigns/{campaign_id}/applications", response_model=Page[ApplicationOut])
async def list_applications(
    campaign_id: int, principal: Manager, db: DbSession, page: Pagination,
    status_: Annotated[ApplicationStatus | None, Query(alias="status")] = None,
    min_followers: Annotated[int | None, Query(ge=0)] = None,
    max_fee_paise: Annotated[int | None, Query(ge=0)] = None,
) -> dict:
    return await svc.list_applications(db, principal.id, campaign_id, page, status=status_,
                                       min_followers=min_followers, max_fee_paise=max_fee_paise)


@router.get("/creators/me/applications", response_model=Page[ApplicationOut])
async def my_applications(principal: Applicant, db: DbSession, page: Pagination,
                          status_: Annotated[ApplicationStatus | None, Query(alias="status")] = None) -> dict:
    return await svc.my_applications(db, principal.id, page, status_)


@router.post("/campaign-applications/{application_id}/withdraw", response_model=ApplicationOut)
async def withdraw(application_id: int, principal: Applicant, db: DbSession) -> dict:
    application = await svc.withdraw_application(db, principal.id, application_id)
    return (await svc.application_out(db, [application]))[0]


@router.post("/campaign-applications/{application_id}/{action}", response_model=ApplicationOut)
async def review_application(application_id: int, action: Literal["shortlist", "reject", "accept"],
                             principal: Manager, db: DbSession) -> dict:
    return await svc.review_application(db, principal.id, application_id, action)


# ---------------------------------------------------------------- invitations
@router.post("/campaigns/{campaign_id}/invite", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
async def invite(campaign_id: int, body: InvitationCreate, principal: Discoverer, db: DbSession) -> dict:
    principal.require("campaigns:manage")
    inv = await svc.invite(db, principal.id, campaign_id, body)
    return (await svc.invitation_out(db, [inv]))[0]


@router.get("/campaigns/{campaign_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(campaign_id: int, principal: Manager, db: DbSession,
                           status_: Annotated[InvitationStatus | None, Query(alias="status")] = None) -> list[dict]:
    return await svc.list_invitations(db, principal.id, campaign_id, status_)


@router.get("/creators/me/invitations", response_model=Page[InvitationOut])
async def my_invitations(principal: Applicant, db: DbSession, page: Pagination,
                         status_: Annotated[InvitationStatus | None, Query(alias="status")] = None) -> dict:
    return await svc.my_invitations(db, principal.id, page, status_)


@router.post("/campaign-invitations/{invitation_id}/accept", response_model=InvitationOut)
async def accept_invitation(invitation_id: int, principal: Applicant, db: DbSession) -> dict:
    return await svc.respond_invitation(db, principal.id, invitation_id, accept=True)


@router.post("/campaign-invitations/{invitation_id}/decline", response_model=InvitationOut)
async def decline_invitation(invitation_id: int, principal: Applicant, db: DbSession) -> dict:
    return await svc.respond_invitation(db, principal.id, invitation_id, accept=False)


@router.post("/campaign-invitations/{invitation_id}/cancel", response_model=InvitationOut)
async def cancel_invitation(invitation_id: int, principal: Manager, db: DbSession) -> dict:
    return await svc.cancel_invitation(db, principal.id, invitation_id)
