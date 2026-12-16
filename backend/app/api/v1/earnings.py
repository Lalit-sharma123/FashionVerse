"""Creator/stylist earnings wallet and statement."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentUser, DbSession, Pagination, Principal
from app.core.exceptions import Forbidden
from app.schemas.common import Page
from app.schemas.earnings import EarningsOut, StatementLineOut
from app.services import earnings as svc
from app.services.invoices import parse_range

router = APIRouter(prefix="/earnings", tags=["earnings"])

EARNER_PERMISSIONS = ("payouts:request", "creator:dashboard", "stylist:manage")


def _require_earner(principal: CurrentUser) -> None:
    if not any(principal.has(p) for p in EARNER_PERMISSIONS):
        raise Forbidden("Earnings are available to creators and stylists")


@router.get("", response_model=EarningsOut)
async def wallet(principal: Principal, db: DbSession) -> dict:
    _require_earner(principal)
    return await svc.wallet_summary(db, principal.id)


@router.get("/statement", response_model=Page[StatementLineOut])
async def statement(
    principal: Principal, db: DbSession, page: Pagination,
    from_: datetime | None = Query(default=None, alias="from"), to: datetime | None = None,
    format: Literal["json", "csv"] = "json",
):
    _require_earner(principal)
    start, end = (parse_range(from_, to) if (from_ or to) else (None, None))
    if format == "csv":
        gen = await svc.statement_csv(db, principal.id, start=start, end=end)
        return StreamingResponse(gen, media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="earnings-statement.csv"'})
    items, total = await svc.statement(db, principal.id, start=start, end=end, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}
