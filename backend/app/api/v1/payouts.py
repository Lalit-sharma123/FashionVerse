"""Payout methods, payout requests and the admin payout queue."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, DbSession, Pagination, Principal, require_permissions
from app.core.exceptions import Forbidden
from app.db.models.payouts import PayoutMethod, PayoutRequest
from app.schemas.common import Page
from app.schemas.payouts import (
    AdminPayoutOut,
    MarkPaidRequest,
    PayoutMethodCreate,
    PayoutMethodOut,
    PayoutRequestCreate,
    PayoutRequestOut,
    ReasonRequest,
)
from app.services import payouts as svc

router = APIRouter(tags=["payouts"])

FinanceWrite = Depends(require_permissions("admin:finance:write"))


def _require_payee(principal: CurrentUser) -> None:
    if not svc.can_request_payouts(principal.permissions):
        raise Forbidden("You do not have permission to receive payouts")


@router.get("/payouts/methods", response_model=list[PayoutMethodOut])
async def methods(principal: Principal, db: DbSession) -> list[PayoutMethod]:
    _require_payee(principal)
    return await svc.list_methods(db, principal.id)


@router.post("/payouts/methods", response_model=PayoutMethodOut, status_code=status.HTTP_201_CREATED)
async def add_method(body: PayoutMethodCreate, principal: Principal, db: DbSession) -> PayoutMethod:
    _require_payee(principal)
    return await svc.add_method(db, principal.id, method_type=body.method_type, vpa=body.vpa,
                                account_number=body.account_number, ifsc=body.ifsc,
                                account_holder_name=body.account_holder_name, make_default=body.make_default)


@router.post("/payouts/methods/{method_id}/default", response_model=PayoutMethodOut)
async def make_default(method_id: int, principal: Principal, db: DbSession) -> PayoutMethod:
    _require_payee(principal)
    return await svc.set_default_method(db, principal.id, method_id)


@router.delete("/payouts/methods/{method_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_method(method_id: int, principal: Principal, db: DbSession) -> Response:
    _require_payee(principal)
    await svc.delete_method(db, principal.id, method_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/payouts/requests", response_model=Page[PayoutRequestOut])
async def my_requests(principal: Principal, db: DbSession, page: Pagination) -> dict:
    items, total = await svc.list_requests(db, principal.id, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/payouts/requests", response_model=PayoutRequestOut, status_code=status.HTTP_201_CREATED)
async def request_payout(body: PayoutRequestCreate, principal: Principal, db: DbSession) -> PayoutRequest:
    return await svc.request_payout(db, principal.user, principal.permissions, amount_paise=body.amount_paise,
                                    method_id=body.method_id)


@router.post("/payouts/requests/{request_id}/cancel", response_model=PayoutRequestOut)
async def cancel_request(request_id: int, principal: Principal, db: DbSession) -> PayoutRequest:
    return await svc.cancel_request(db, principal.id, request_id)


# ---------------------------------------------------------------- admin
@router.get("/admin/payouts", response_model=Page[AdminPayoutOut])
async def admin_queue(db: DbSession, page: Pagination, _: CurrentUser = Depends(require_permissions("admin:finance")),
                      status_: str | None = Query(default=None, alias="status")) -> dict:
    items, total = await svc.admin_queue(db, status=status_, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/admin/payouts/{request_id}/approve", response_model=PayoutRequestOut)
async def admin_approve(request_id: int, db: DbSession, principal: CurrentUser = FinanceWrite) -> PayoutRequest:
    return await svc.admin_approve(db, request_id, actor_id=principal.id)


@router.post("/admin/payouts/{request_id}/mark-paid", response_model=PayoutRequestOut)
async def admin_mark_paid(request_id: int, body: MarkPaidRequest, db: DbSession,
                          principal: CurrentUser = FinanceWrite) -> PayoutRequest:
    return await svc.admin_mark_paid(db, request_id, reference=body.reference, actor_id=principal.id)


@router.post("/admin/payouts/{request_id}/settle", response_model=PayoutRequestOut)
async def admin_settle(request_id: int, db: DbSession, principal: CurrentUser = FinanceWrite) -> PayoutRequest:
    return await svc.admin_settle(db, request_id, actor_id=principal.id)


@router.post("/admin/payouts/{request_id}/reject", response_model=PayoutRequestOut)
async def admin_reject(request_id: int, body: ReasonRequest, db: DbSession,
                       principal: CurrentUser = FinanceWrite) -> PayoutRequest:
    return await svc.admin_reject(db, request_id, reason=body.reason, actor_id=principal.id)


@router.post("/admin/payouts/{request_id}/fail", response_model=PayoutRequestOut)
async def admin_fail(request_id: int, body: ReasonRequest, db: DbSession,
                     principal: CurrentUser = FinanceWrite) -> PayoutRequest:
    return await svc.admin_fail(db, request_id, reason=body.reason, actor_id=principal.id)
