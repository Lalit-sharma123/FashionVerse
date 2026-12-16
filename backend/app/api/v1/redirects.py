"""Public affiliate short links: `/go/{code}` records the click and 302-redirects to the merchant."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import RedirectResponse

from app.api.deps import DbSession, OptionalPrincipal
from app.core.rate_limit import client_ip
from app.schemas.commerce import ClickSource
from app.services import affiliates as svc

router = APIRouter(tags=["affiliates"])


@router.get("/go/{code}", status_code=302, response_class=RedirectResponse,
            responses={302: {"description": "Redirect to the merchant product page with tracking parameters"}})
async def go(code: str, request: Request, db: DbSession, principal: OptionalPrincipal,
             src: Annotated[ClickSource | None, Query()] = None) -> RedirectResponse:
    url = await svc.follow_link(db, code[:32], user_id=principal.id if principal else None, ip=client_ip(request),
                                user_agent=request.headers.get("user-agent"), source=src)
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "origin"})
