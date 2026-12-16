"""Global search (public; personalised visibility when signed in)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import DbSession, OptionalPrincipal
from app.core.rate_limit import client_ip, hit
from app.schemas.analytics import SearchResults
from app.services import search as svc
from app.services.platform_settings import get_setting

router = APIRouter(tags=["search"])

SearchType = Literal["all", "users", "creators", "brands", "posts", "products", "communities", "hashtags"]


async def _search_rate_limit(request: Request, principal: OptionalPrincipal, db: DbSession) -> None:
    ident = f"u{principal.id}" if principal else f"ip{client_ip(request)}"
    await hit(f"search:{ident}", limit=int(await get_setting(db, "search.requests_per_minute")), window_seconds=60)


@router.get("/search", response_model=SearchResults, dependencies=[Depends(_search_rate_limit)])
async def search(
    principal: OptionalPrincipal, db: DbSession,
    q: Annotated[str, Query(min_length=1, max_length=svc.MAX_QUERY)],
    type: SearchType = "all",  # noqa: A002 - public query parameter name
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> dict:
    return await svc.search(db, principal, q=q, type_=type, limit=limit, cursor=cursor)
