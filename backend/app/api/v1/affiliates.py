"""Affiliate marketing: creator links & reports, programs, merchant postbacks, and admin finance operations."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, status

from app.api.deps import CurrentUser, DbSession, Pagination, Principal, require_permissions
from app.schemas.affiliates import (
    AdminOverviewOut,
    AdminProgramCreate,
    ApproveRequest,
    ClicksSummaryOut,
    ConversionOut,
    CreatorConversionOut,
    EarningsOut,
    LinkCreate,
    LinkOut,
    ManualConversionImport,
    PostbackResult,
    ProgramCreate,
    ProgramOut,
    ProgramUpdate,
    RejectRequest,
    RuleCreate,
    RuleOut,
    RulePreviewOut,
    RuleScope,
    RuleUpdate,
    SettlementCreate,
    SettlementOut,
)
from app.schemas.common import Page
from app.services import affiliates as svc
from app.services import commission_rules as rules
from app.services.merchants import get_active_merchant_by_slug, get_merchant

router = APIRouter(tags=["affiliates"])

Creator = Annotated[CurrentUser, Depends(require_permissions("affiliate:links"))]
ProgramManager = Annotated[CurrentUser, Depends(require_permissions("affiliate:programs"))]
SettingsAdmin = Annotated[CurrentUser, Depends(require_permissions("admin:settings"))]
FinanceReader = Annotated[CurrentUser, Depends(require_permissions("admin:finance"))]
FinanceWriter = Annotated[CurrentUser, Depends(require_permissions("admin:finance:write"))]


def _page(items: list, total: int, page) -> dict:
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


# ---------------------------------------------------------------- creator links
@router.post("/affiliates/links", response_model=LinkOut, status_code=status.HTTP_201_CREATED)
async def create_link(body: LinkCreate, principal: Creator, db: DbSession) -> dict:
    link, _ = await svc.create_link(db, principal.id, body)
    return (await svc.links_out(db, [link]))[0]


@router.get("/affiliates/links", response_model=Page[LinkOut])
async def my_links(principal: Creator, db: DbSession, page: Pagination, active: bool | None = None) -> dict:
    items, total = await svc.list_links(db, principal.id, page, active=active)
    return _page(items, total, page)


@router.delete("/affiliates/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_link(link_id: int, principal: Creator, db: DbSession) -> None:
    await svc.deactivate_link(db, principal.id, link_id)


# ---------------------------------------------------------------- creator reports
@router.get("/affiliates/earnings", response_model=EarningsOut)
async def earnings(principal: Creator, db: DbSession) -> dict:
    return await svc.creator_earnings(db, principal.id)


@router.get("/affiliates/conversions", response_model=Page[CreatorConversionOut])
async def my_conversions(principal: Creator, db: DbSession, page: Pagination,
                         status_: Annotated[Literal["pending", "approved", "rejected", "reversed"] | None,
                                            Query(alias="status")] = None) -> dict:
    items, total = await svc.creator_conversions(db, principal.id, page, status_)
    return _page(items, total, page)


@router.get("/affiliates/clicks/summary", response_model=ClicksSummaryOut)
async def clicks_summary(principal: Creator, db: DbSession, days: Annotated[int, Query(ge=1, le=365)] = 30) -> dict:
    return await svc.clicks_summary(db, principal.id, days)


@router.get("/affiliates/rules/preview", response_model=RulePreviewOut)
async def preview_rule(principal: Principal, db: DbSession, creator_id: int | None = None,
                       product_id: int | None = None, program_id: int | None = None,
                       campaign_id: int | None = None) -> dict:
    if not (principal.has("affiliate:links") or principal.has("admin:settings")):
        principal.require("affiliate:links")
    target = await svc.require_creator_scope(principal.id, principal.has("admin:settings"), creator_id)
    return await rules.preview(db, creator_id=target, product_id=product_id, program_id=program_id,
                               campaign_id=campaign_id)


# ---------------------------------------------------------------- programs
@router.get("/affiliates/programs", response_model=Page[ProgramOut])
async def live_programs(principal: Principal, db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_live_programs(db, page)
    return _page(items, total, page)


@router.get("/brands/{brand_id}/affiliate-programs", response_model=list[ProgramOut])
async def brand_programs(brand_id: int, principal: ProgramManager, db: DbSession) -> list:
    return await svc.list_brand_programs(db, principal.id, brand_id)


@router.post("/brands/{brand_id}/affiliate-programs", response_model=ProgramOut, status_code=status.HTTP_201_CREATED)
async def create_brand_program(brand_id: int, body: ProgramCreate, principal: ProgramManager, db: DbSession):
    return await svc.create_program(db, principal.id, body, brand_id=brand_id)


@router.patch("/brands/{brand_id}/affiliate-programs/{program_id}", response_model=ProgramOut)
async def update_brand_program(brand_id: int, program_id: int, body: ProgramUpdate, principal: ProgramManager,
                               db: DbSession):
    program = await svc.get_brand_program(db, principal.id, brand_id, program_id)
    return await svc.update_program(db, principal.id, program, body)


@router.delete("/brands/{brand_id}/affiliate-programs/{program_id}", response_model=ProgramOut)
async def end_brand_program(brand_id: int, program_id: int, principal: ProgramManager, db: DbSession):
    program = await svc.get_brand_program(db, principal.id, brand_id, program_id)
    return await svc.update_program(db, principal.id, program, ProgramUpdate(status="ended"))


@router.post("/admin/affiliates/programs", response_model=ProgramOut, status_code=status.HTTP_201_CREATED)
async def admin_create_program(body: AdminProgramCreate, principal: SettingsAdmin, db: DbSession):
    return await svc.create_program(db, principal.id, body, brand_id=body.brand_id, merchant_id=body.merchant_id,
                                    check_brand_access=False)


@router.patch("/admin/affiliates/programs/{program_id}", response_model=ProgramOut)
async def admin_update_program(program_id: int, body: ProgramUpdate, principal: SettingsAdmin, db: DbSession):
    return await svc.update_program(db, principal.id, await svc.get_program(db, program_id), body)


# ---------------------------------------------------------------- merchant postbacks
@router.post("/affiliates/postback/{merchant_slug}", response_model=PostbackResult,
             summary="Server-to-server conversion postback (HMAC-SHA256 of the raw body in X-FV-Signature)")
async def postback(merchant_slug: str, request: Request, db: DbSession,
                   x_fv_signature: Annotated[str | None, Header()] = None) -> dict:
    merchant = await get_active_merchant_by_slug(db, merchant_slug)
    raw = await request.body()
    svc.verify_postback_signature(merchant, raw, x_fv_signature)
    payload = svc.parse_postback(raw)
    conv, created, changed = await svc.ingest_conversion(db, merchant, payload, source="postback")
    return {"conversion_id": conv.id, "status": conv.status, "order_status": conv.order_status, "created": created,
            "changed": changed}


# ---------------------------------------------------------------- admin finance
@router.post("/admin/affiliates/conversions", response_model=PostbackResult, status_code=status.HTTP_200_OK)
async def admin_import_conversion(body: ManualConversionImport, principal: FinanceWriter, db: DbSession) -> dict:
    merchant = await get_merchant(db, body.merchant_id)
    conv, created, changed = await svc.ingest_conversion(db, merchant, body, source="manual", actor_id=principal.id)
    return {"conversion_id": conv.id, "status": conv.status, "order_status": conv.order_status, "created": created,
            "changed": changed}


@router.get("/admin/affiliates/conversions", response_model=Page[ConversionOut])
async def admin_conversions(principal: FinanceReader, db: DbSession, page: Pagination,
                            status_: Annotated[Literal["pending", "approved", "rejected", "reversed"] | None,
                                               Query(alias="status")] = None,
                            held: bool | None = None, merchant_id: int | None = None) -> dict:
    items, total = await svc.admin_conversions(db, page, status=status_, held=held, merchant_id=merchant_id)
    return _page(items, total, page)


@router.post("/admin/affiliates/commissions/{commission_id}/approve", response_model=ConversionOut)
async def approve_commission(commission_id: int, body: ApproveRequest, principal: FinanceWriter, db: DbSession):
    conv, commission = await svc.admin_approve(db, principal.id, commission_id, release_hold=body.release_hold,
                                               note=body.note)
    return svc.conversion_out(conv, commission)


@router.post("/admin/affiliates/commissions/{commission_id}/reject", response_model=ConversionOut)
async def reject_commission(commission_id: int, body: RejectRequest, principal: FinanceWriter, db: DbSession):
    conv, commission = await svc.admin_reject(db, principal.id, commission_id, reason=body.reason)
    return svc.conversion_out(conv, commission)


@router.post("/admin/affiliates/settlements", response_model=SettlementOut, status_code=status.HTTP_201_CREATED)
async def record_settlement(body: SettlementCreate, principal: FinanceWriter, db: DbSession) -> dict:
    return svc.settlement_out(await svc.record_settlement(db, principal.id, body))


@router.get("/admin/affiliates/settlements", response_model=Page[SettlementOut])
async def list_settlements(principal: FinanceReader, db: DbSession, page: Pagination,
                           merchant_id: int | None = None) -> dict:
    items, total = await svc.list_settlements(db, page, merchant_id)
    return _page(items, total, page)


@router.get("/admin/affiliates/overview", response_model=AdminOverviewOut)
async def overview(principal: FinanceReader, db: DbSession, days: Annotated[int, Query(ge=1, le=365)] = 30) -> dict:
    return await svc.admin_overview(db, days)


# ---------------------------------------------------------------- commission rules
@router.get("/admin/commission-rules", response_model=Page[RuleOut])
async def list_rules(principal: SettingsAdmin, db: DbSession, page: Pagination, scope: RuleScope | None = None,
                     creator_id: int | None = None, active: bool | None = None) -> dict:
    items, total = await rules.list_rules(db, page, scope=scope, creator_id=creator_id, active=active)
    return _page(items, total, page)


@router.post("/admin/commission-rules", response_model=RuleOut, status_code=status.HTTP_201_CREATED)
async def create_rule(body: RuleCreate, principal: SettingsAdmin, db: DbSession):
    return await rules.create_rule(db, principal.id, body)


@router.get("/admin/commission-rules/{rule_id}", response_model=RuleOut)
async def get_rule(rule_id: int, principal: SettingsAdmin, db: DbSession):
    return await rules.get_rule(db, rule_id)


@router.patch("/admin/commission-rules/{rule_id}", response_model=RuleOut)
async def update_rule(rule_id: int, body: RuleUpdate, principal: SettingsAdmin, db: DbSession):
    return await rules.update_rule(db, principal.id, rule_id, body)


@router.delete("/admin/commission-rules/{rule_id}", response_model=RuleOut)
async def deactivate_rule(rule_id: int, principal: SettingsAdmin, db: DbSession):
    return await rules.deactivate_rule(db, principal.id, rule_id)
