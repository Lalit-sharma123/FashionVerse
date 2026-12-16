"""Sponsored advertising: brand campaign management, serving, delivery events, reports and admin review."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, require_permissions
from app.core.rate_limit import client_ip, rate_limit
from app.db.models.ads import AdCampaign, AdClick, AdCreative, AdImpression
from app.schemas.ads import (
    AdCampaignCreate,
    AdCampaignOut,
    AdCampaignUpdate,
    AdCreativeCreate,
    AdCreativeOut,
    AdEventOut,
    AdEventRequest,
    AdReportOut,
    AdReviewRequest,
    SponsoredItemOut,
)
from app.schemas.common import Page
from app.schemas.payments import CheckoutOut
from app.services import ads as svc
from app.services.payments import checkout_payload
from app.services.registries import FeedSlotRequest

router = APIRouter(tags=["ads"])

AdsManage = Depends(require_permissions("ads:manage"))
AdminCampaigns = Depends(require_permissions("admin:campaigns"))


@router.get("/ads/campaigns", response_model=Page[AdCampaignOut])
async def list_campaigns(brand_id: int, db: DbSession, page: Pagination, principal: CurrentUser = AdsManage,
                         status_: str | None = Query(default=None, alias="status")) -> dict:
    items, total = await svc.list_campaigns(db, principal.id, brand_id, status=status_, limit=page.limit,
                                            offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/ads/campaigns", response_model=AdCampaignOut, status_code=status.HTTP_201_CREATED)
async def create_campaign(body: AdCampaignCreate, db: DbSession, principal: CurrentUser = AdsManage) -> AdCampaign:
    return await svc.create_campaign(db, principal.id, body.model_dump())


@router.get("/ads/campaigns/{campaign_id}", response_model=AdCampaignOut)
async def get_campaign(campaign_id: int, db: DbSession, principal: CurrentUser = AdsManage) -> AdCampaign:
    return await svc.get_campaign(db, principal.id, campaign_id)


@router.patch("/ads/campaigns/{campaign_id}", response_model=AdCampaignOut)
async def update_campaign(campaign_id: int, body: AdCampaignUpdate, db: DbSession,
                          principal: CurrentUser = AdsManage) -> AdCampaign:
    return await svc.update_campaign(db, principal.id, campaign_id, body.model_dump(exclude_unset=True))


@router.delete("/ads/campaigns/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_campaign(campaign_id: int, db: DbSession, principal: CurrentUser = AdsManage) -> Response:
    await svc.delete_campaign(db, principal.id, campaign_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/ads/campaigns/{campaign_id}/creatives", response_model=list[AdCreativeOut])
async def list_creatives(campaign_id: int, db: DbSession, principal: CurrentUser = AdsManage) -> list[AdCreative]:
    await svc.get_campaign(db, principal.id, campaign_id)
    return await svc.list_creatives(db, campaign_id)


@router.post("/ads/campaigns/{campaign_id}/creatives", response_model=AdCreativeOut, status_code=status.HTTP_201_CREATED)
async def add_creative(campaign_id: int, body: AdCreativeCreate, db: DbSession,
                       principal: CurrentUser = AdsManage) -> AdCreative:
    return await svc.add_creative(db, principal.id, campaign_id, body.model_dump())


@router.delete("/ads/campaigns/{campaign_id}/creatives/{creative_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_creative(campaign_id: int, creative_id: int, db: DbSession,
                          principal: CurrentUser = AdsManage) -> Response:
    await svc.remove_creative(db, principal.id, campaign_id, creative_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/ads/campaigns/{campaign_id}/submit", response_model=CheckoutOut)
async def submit(campaign_id: int, db: DbSession, principal: CurrentUser = AdsManage) -> dict:
    """Fund the campaign budget; once paid it goes to review."""
    return checkout_payload(await svc.submit_campaign(db, principal.id, campaign_id))


@router.post("/ads/campaigns/{campaign_id}/pause", response_model=AdCampaignOut)
async def pause(campaign_id: int, db: DbSession, principal: CurrentUser = AdsManage) -> AdCampaign:
    return await svc.set_paused(db, principal.id, campaign_id, True)


@router.post("/ads/campaigns/{campaign_id}/resume", response_model=AdCampaignOut)
async def resume(campaign_id: int, db: DbSession, principal: CurrentUser = AdsManage) -> AdCampaign:
    return await svc.set_paused(db, principal.id, campaign_id, False)


@router.get("/ads/campaigns/{campaign_id}/report", response_model=AdReportOut)
async def report(campaign_id: int, db: DbSession, principal: CurrentUser = AdsManage) -> dict:
    return await svc.campaign_report(db, principal.id, campaign_id)


# ---------------------------------------------------------------- serving & events
@router.get("/ads/serve", response_model=list[SponsoredItemOut])
async def serve(db: DbSession, principal: OptionalPrincipal, placement: Literal["feed", "explore", "product"],
                count: int = Query(default=1, ge=1, le=5)) -> list[dict]:
    """Sponsored items for a placement. Every item is labelled "Sponsored" and must be displayed as such."""
    return await svc.feed_injector(db, FeedSlotRequest(user_id=principal.id if principal else None,
                                                       placement=placement, count=count))


@router.post("/ads/impressions", response_model=AdEventOut,
             dependencies=[Depends(rate_limit("ad-impressions", limit=600, window_seconds=60))])
async def impression(body: AdEventRequest, request: Request, db: DbSession, principal: OptionalPrincipal) -> dict:
    return await svc.record_event(db, AdImpression, creative_id=body.creative_id,
                                  user_id=principal.id if principal else None, client_ip=client_ip(request))


@router.post("/ads/clicks", response_model=AdEventOut,
             dependencies=[Depends(rate_limit("ad-clicks", limit=120, window_seconds=60))])
async def click(body: AdEventRequest, request: Request, db: DbSession, principal: OptionalPrincipal) -> dict:
    return await svc.record_event(db, AdClick, creative_id=body.creative_id,
                                  user_id=principal.id if principal else None, client_ip=client_ip(request))


# ---------------------------------------------------------------- admin
@router.get("/admin/ads/campaigns", response_model=Page[AdCampaignOut])
async def admin_list(db: DbSession, page: Pagination, _: CurrentUser = AdminCampaigns,
                     status_: str | None = Query(default=None, alias="status")) -> dict:
    items, total = await svc.admin_list(db, status=status_, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/admin/ads/campaigns/{campaign_id}/approve", response_model=AdCampaignOut)
async def admin_approve(campaign_id: int, body: AdReviewRequest, db: DbSession,
                        principal: CurrentUser = AdminCampaigns) -> AdCampaign:
    return await svc.admin_review(db, campaign_id, approve=True, note=body.note, actor_id=principal.id)


@router.post("/admin/ads/campaigns/{campaign_id}/reject", response_model=AdCampaignOut)
async def admin_reject(campaign_id: int, body: AdReviewRequest, db: DbSession,
                       principal: CurrentUser = AdminCampaigns) -> AdCampaign:
    return await svc.admin_review(db, campaign_id, approve=False, note=body.note, actor_id=principal.id)
