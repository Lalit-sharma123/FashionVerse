"""Shared FastAPI dependencies: DB session, current user, permission checks, pagination."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Forbidden, Unauthorized
from app.core.security import decode_access_token, utcnow
from app.db.models.identity import User, UserSession
from app.db.session import get_db
from app.schemas.common import PaginationParams
from app.services.rbac import get_user_permissions

DbSession = Annotated[AsyncSession, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    """The authenticated principal for this request."""

    user: User
    session_id: int
    permissions: set[str]

    @property
    def id(self) -> int:
        return self.user.id

    def has(self, *codes: str) -> bool:
        return all(c in self.permissions for c in codes)

    def require(self, *codes: str) -> None:
        missing = [c for c in codes if c not in self.permissions]
        if missing:
            raise Forbidden("You do not have permission to perform this action", details={"missing": missing})


async def _resolve_user(
    request: Request, db: AsyncSession, creds: HTTPAuthorizationCredentials | None
) -> CurrentUser | None:
    if creds is None or creds.scheme.lower() != "bearer":
        return None
    payload = decode_access_token(creds.credentials)
    user_id, session_id = int(payload["sub"]), int(payload["sid"])
    row = (
        await db.execute(
            select(User, UserSession)
            .join(UserSession, UserSession.user_id == User.id)
            .where(User.id == user_id, UserSession.id == session_id)
        )
    ).first()
    if row is None:
        raise Unauthorized("Session not found", code="invalid_token")
    user, sess = row
    if sess.revoked_at is not None:
        raise Unauthorized("Session has been revoked", code="session_revoked")
    if payload.get("tv") != user.token_version:
        raise Unauthorized("Token is no longer valid", code="token_revoked")
    if user.deleted_at is not None or user.status in ("banned", "deleted"):
        raise Forbidden("This account is not available", code="account_disabled")
    if user.status == "suspended":
        if user.suspended_until is None or user.suspended_until > utcnow():
            raise Forbidden("This account is suspended", code="account_suspended")
    perms = await get_user_permissions(db, user.id)
    principal = CurrentUser(user=user, session_id=session_id, permissions=perms)
    request.state.user = user
    return principal


async def get_current_user(
    request: Request,
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CurrentUser:
    principal = await _resolve_user(request, db, creds)
    if principal is None:
        raise Unauthorized("Authentication required")
    if principal.user.status == "deactivated":
        # Deactivated accounts may only reactivate or delete; enforced by those endpoints using
        # get_current_user_allow_inactive.
        raise Forbidden("Account is deactivated. Reactivate to continue.", code="account_deactivated")
    return principal


async def get_current_user_allow_inactive(
    request: Request,
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CurrentUser:
    principal = await _resolve_user(request, db, creds)
    if principal is None:
        raise Unauthorized("Authentication required")
    return principal


async def get_optional_user(
    request: Request,
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CurrentUser | None:
    try:
        principal = await _resolve_user(request, db, creds)
    except (Unauthorized, Forbidden):
        return None
    if principal is not None and principal.user.status != "active":
        return None
    return principal


Principal = Annotated[CurrentUser, Depends(get_current_user)]
OptionalPrincipal = Annotated[CurrentUser | None, Depends(get_optional_user)]


def require_permissions(*codes: str):
    """Dependency: authenticated user holding every permission in `codes`."""

    async def _dep(principal: Principal) -> CurrentUser:
        principal.require(*codes)
        return principal

    return _dep


def pagination(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> PaginationParams:
    return PaginationParams(limit=limit, offset=offset)


Pagination = Annotated[PaginationParams, Depends(pagination)]
