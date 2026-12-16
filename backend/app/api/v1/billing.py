"""Invoices, billing history, brand billing summary, platform revenue reporting and enterprise inquiries."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import HTMLResponse

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.core.rate_limit import client_ip
from app.db.models.billing import EnterpriseInquiry, Invoice
from app.schemas.billing import (
    BillingSummaryOut,
    BillingTransactionOut,
    EnterpriseInquiryAck,
    EnterpriseInquiryCreate,
    EnterpriseInquiryOut,
    EnterpriseInquiryUpdate,
    InvoiceOut,
)
from app.schemas.common import Page
from app.services import invoices as svc

router = APIRouter(tags=["billing"])

Finance = Depends(require_permissions("admin:finance"))


@router.get("/billing/invoices", response_model=Page[InvoiceOut])
async def invoices(principal: Principal, db: DbSession, page: Pagination, brand_id: int | None = None) -> dict:
    if brand_id is not None:
        principal.require("billing:manage")
    items, total = await svc.list_invoices(db, user_id=principal.id, brand_id=brand_id, limit=page.limit,
                                           offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/billing/invoices/{invoice_id}", response_model=InvoiceOut)
async def invoice(invoice_id: int, principal: Principal, db: DbSession) -> Invoice:
    return await svc.get_invoice_for_viewer(db, user_id=principal.id, permissions=principal.permissions,
                                            invoice_id=invoice_id)


@router.get("/billing/invoices/{invoice_id}/html", response_class=HTMLResponse)
async def invoice_html(invoice_id: int, principal: Principal, db: DbSession) -> HTMLResponse:
    inv = await svc.get_invoice_for_viewer(db, user_id=principal.id, permissions=principal.permissions,
                                           invoice_id=invoice_id)
    return HTMLResponse(svc.render_invoice_html(inv), headers={"Content-Security-Policy": "default-src 'none'; "
                                                               "style-src 'unsafe-inline'"})


@router.get("/billing/transactions", response_model=Page[BillingTransactionOut])
async def transactions(principal: Principal, db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_transactions(db, principal.id, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/billing/summary", response_model=BillingSummaryOut)
async def summary(brand_id: int, db: DbSession,
                  principal: CurrentUser = Depends(require_permissions("billing:manage"))) -> dict:
    return await svc.brand_billing_summary(db, principal.id, brand_id)


# ---------------------------------------------------------------- admin finance
@router.get("/admin/revenue/summary")
async def revenue_summary(db: DbSession, _: CurrentUser = Finance,
                          from_: datetime | None = Query(default=None, alias="from"), to: datetime | None = None) -> dict:
    start, end = svc.parse_range(from_, to)
    return await svc.revenue_summary(db, start, end)


@router.get("/admin/revenue/monthly")
async def revenue_monthly(db: DbSession, _: CurrentUser = Finance) -> list[dict]:
    return await svc.revenue_monthly(db)


@router.get("/admin/finance/reconciliation")
async def reconciliation(db: DbSession, _: CurrentUser = Finance) -> dict:
    return await svc.reconciliation(db)


# ---------------------------------------------------------------- enterprise
@router.post("/enterprise/inquiries", response_model=EnterpriseInquiryAck, status_code=status.HTTP_201_CREATED)
async def create_inquiry(body: EnterpriseInquiryCreate, request: Request, db: DbSession,
                         principal: OptionalPrincipal) -> EnterpriseInquiry:
    return await svc.create_enterprise_inquiry(db, data=body.model_dump(), user_id=principal.id if principal else None,
                                               client_ip=client_ip(request))


@router.get("/admin/enterprise/inquiries", response_model=Page[EnterpriseInquiryOut])
async def list_inquiries(db: DbSession, page: Pagination, _: CurrentUser = Depends(require_permissions("admin:settings")),
                         status_: str | None = Query(default=None, alias="status")) -> dict:
    items, total = await svc.list_enterprise_inquiries(db, status=status_, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.patch("/admin/enterprise/inquiries/{inquiry_id}", response_model=EnterpriseInquiryOut)
async def update_inquiry(inquiry_id: int, body: EnterpriseInquiryUpdate, db: DbSession,
                         principal: CurrentUser = Depends(require_permissions("admin:settings"))) -> EnterpriseInquiry:
    return await svc.update_enterprise_inquiry(db, inquiry_id, status=body.status, notes=body.notes,
                                               actor_id=principal.id)
