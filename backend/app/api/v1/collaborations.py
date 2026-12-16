"""Collaborations: negotiation, contract, escrow funding, deliverables, cancellation, disputes, reviews."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query, status

from app.api.deps import DbSession, Pagination, Principal
from app.db.models.marketplace import (
    CollaborationContract,
    CollaborationDeliverable,
    CollaborationOffer,
    CollaborationReview,
)
from app.db.models.moderation import Dispute
from app.schemas.common import Page
from app.schemas.marketplace import (
    CancelIn,
    CollaborationDetailOut,
    CollaborationOut,
    ContractAcceptIn,
    ContractOut,
    DeliverableOut,
    DeliverableReview,
    DeliverableSubmit,
    DisputeOpen,
    DisputeOut,
    FundingOut,
    OfferCreate,
    OfferOut,
    ReviewCreate,
    ReviewOut,
    RevisionRequest,
)
from app.services import collaborations as svc

router = APIRouter(prefix="/collaborations", tags=["collaborations"])

CollabStatus = Literal["negotiating", "awaiting_funding", "active", "in_review", "completed", "cancelled", "disputed"]


@router.get("", response_model=Page[CollaborationOut])
async def list_collaborations(
    principal: Principal, db: DbSession, page: Pagination,
    as_role: Literal["creator", "brand"] | None = Query(None, alias="as"),
    status_: Annotated[CollabStatus | None, Query(alias="status")] = None,
    campaign_id: int | None = None,
    brand_id: int | None = None,
) -> dict:
    return await svc.list_mine(db, principal.id, page, as_role=as_role, status=status_, campaign_id=campaign_id,
                               brand_id=brand_id)


@router.get("/{collab_id}", response_model=CollaborationDetailOut)
async def get_collaboration(collab_id: int, principal: Principal, db: DbSession) -> dict:
    return await svc.get_detail(db, principal.id, principal.permissions, collab_id)


@router.post("/{collab_id}/offers", response_model=OfferOut, status_code=status.HTTP_201_CREATED)
async def make_offer(collab_id: int, body: OfferCreate, principal: Principal, db: DbSession) -> CollaborationOffer:
    return await svc.make_offer(db, principal.id, principal.permissions, collab_id, body)


@router.post("/{collab_id}/offers/{offer_id}/accept", response_model=ContractOut)
async def accept_offer(collab_id: int, offer_id: int, principal: Principal, db: DbSession) -> CollaborationContract:
    return await svc.accept_offer(db, principal.id, principal.permissions, collab_id, offer_id)


@router.post("/{collab_id}/offers/{offer_id}/reject", response_model=OfferOut)
async def reject_offer(collab_id: int, offer_id: int, principal: Principal, db: DbSession) -> CollaborationOffer:
    return await svc.reject_offer(db, principal.id, principal.permissions, collab_id, offer_id)


@router.post("/{collab_id}/contract/accept", response_model=ContractOut)
async def accept_contract(collab_id: int, body: ContractAcceptIn, principal: Principal, db: DbSession
                          ) -> CollaborationContract:
    return await svc.accept_contract(db, principal.id, principal.permissions, collab_id, body.version)


@router.post("/{collab_id}/fund", response_model=FundingOut)
async def fund(collab_id: int, principal: Principal, db: DbSession) -> dict:
    return await svc.fund(db, principal.id, principal.permissions, collab_id)


@router.post("/{collab_id}/deliverables/{deliverable_id}/submit", response_model=DeliverableOut)
async def submit(collab_id: int, deliverable_id: int, body: DeliverableSubmit, principal: Principal, db: DbSession
                 ) -> CollaborationDeliverable:
    return await svc.submit_deliverable(db, principal.id, principal.permissions, collab_id, deliverable_id, body)


@router.post("/{collab_id}/deliverables/{deliverable_id}/approve", response_model=DeliverableOut)
async def approve(collab_id: int, deliverable_id: int, principal: Principal, db: DbSession,
                  body: DeliverableReview | None = None) -> CollaborationDeliverable:
    return await svc.approve_deliverable(db, principal.id, principal.permissions, collab_id, deliverable_id,
                                         body.feedback if body else None)


@router.post("/{collab_id}/deliverables/{deliverable_id}/request-revision", response_model=DeliverableOut)
async def request_revision(collab_id: int, deliverable_id: int, body: RevisionRequest, principal: Principal,
                           db: DbSession) -> CollaborationDeliverable:
    return await svc.request_revision(db, principal.id, principal.permissions, collab_id, deliverable_id,
                                      body.feedback)


@router.post("/{collab_id}/cancel", response_model=CollaborationOut)
async def cancel(collab_id: int, body: CancelIn, principal: Principal, db: DbSession) -> dict:
    collab = await svc.cancel(db, principal.id, principal.permissions, collab_id, body.reason)
    return await svc.summary(db, collab, principal.id)


@router.post("/{collab_id}/dispute", response_model=DisputeOut, status_code=status.HTTP_201_CREATED)
async def open_dispute(collab_id: int, body: DisputeOpen, principal: Principal, db: DbSession) -> Dispute:
    return await svc.open_dispute(db, principal.id, principal.permissions, collab_id, body)


@router.post("/{collab_id}/reviews", response_model=ReviewOut, status_code=status.HTTP_201_CREATED)
async def create_review(collab_id: int, body: ReviewCreate, principal: Principal, db: DbSession
                        ) -> CollaborationReview:
    return await svc.create_review(db, principal.id, principal.permissions, collab_id, body)


@router.get("/{collab_id}/reviews", response_model=list[ReviewOut])
async def list_reviews(collab_id: int, principal: Principal, db: DbSession) -> list[CollaborationReview]:
    return await svc.list_reviews(db, principal.id, principal.permissions, collab_id)
