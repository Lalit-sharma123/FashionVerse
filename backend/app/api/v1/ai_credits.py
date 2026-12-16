"""Prepaid AI credit packs."""

from __future__ import annotations

from fastapi import APIRouter, Header, status

from app.api.deps import DbSession, Principal
from app.schemas.billing import AICreditPurchaseRequest, AICreditsOut
from app.schemas.payments import CheckoutOut
from app.services import ai_credit_packs as svc
from app.services.payments import checkout_payload

router = APIRouter(prefix="/ai-credits", tags=["ai-credits"])


@router.get("", response_model=AICreditsOut)
async def overview(principal: Principal, db: DbSession) -> dict:
    return await svc.overview(db, principal.id)


@router.post("/purchase", response_model=CheckoutOut, status_code=status.HTTP_201_CREATED)
async def purchase(body: AICreditPurchaseRequest, principal: Principal, db: DbSession,
                   idempotency_key: str | None = Header(default=None, max_length=64)) -> dict:
    principal.require("ai:use")
    payment = await svc.purchase(db, principal.id, body.pack_code, idempotency_key)
    return checkout_payload(payment)
