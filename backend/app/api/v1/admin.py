"""Staff back-office: reports & moderation, users, roles/permissions, platform settings, audit logs.

Every route checks a specific permission server-side; every mutation is audited.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DbSession, Pagination, require_permissions
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.permissions import PERMISSIONS
from app.core.rate_limit import client_ip
from app.db.models.identity import LoginHistory, Permission, Role, RolePermission, User, UserProfile, UserRole
from app.db.models.moderation import ModerationAction, Report
from app.db.models.platform import AuditLog
from app.schemas.admin import (
    AdminUserDetail,
    AdminUserOut,
    AuditLogOut,
    ModerationActionCreate,
    ModerationActionOut,
    ReportOut,
    ReportResolve,
    RoleCreate,
    RoleOut,
    RolePermissionsUpdate,
    SettingOut,
    SettingUpdate,
    UserStatusChange,
)
from app.schemas.common import Message, Page
from app.services import moderation
from app.services.audit import audit
from app.services.platform_settings import DEFAULT_SETTINGS, get_all_settings, set_setting
from app.services.rbac import get_user_roles, grant_role, revoke_role

router = APIRouter(prefix="/admin", tags=["admin"])


def staff(*codes: str):
    return Annotated[CurrentUser, Depends(require_permissions(*codes))]


# ---------------------------------------------------------------- reports & moderation
@router.get("/reports", response_model=Page[ReportOut])
async def list_reports(
    db: DbSession, principal: staff("moderation:review"), page: Pagination,
    status: str | None = Query(None, pattern="^(open|reviewing|actioned|dismissed)$"),
    target_type: str | None = None, reason: str | None = None, assigned_to_me: bool = False,
) -> dict:
    filters = []
    if status:
        filters.append(Report.status == status)
    if target_type:
        filters.append(Report.target_type == target_type)
    if reason:
        filters.append(Report.reason == reason)
    if assigned_to_me:
        filters.append(Report.assigned_to_id == principal.id)
    total = (await db.execute(select(func.count()).select_from(Report).where(*filters))).scalar_one()
    items = (await db.execute(select(Report).where(*filters).order_by(Report.created_at.asc())
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/reports/{report_id}", response_model=ReportOut)
async def get_report(report_id: int, db: DbSession, _: staff("moderation:review")) -> Report:
    report = await db.get(Report, report_id)
    if report is None:
        raise NotFound("Report not found")
    return report


@router.post("/reports/{report_id}/assign", response_model=ReportOut)
async def assign_report(report_id: int, db: DbSession, principal: staff("moderation:review")) -> Report:
    return await moderation.assign_report(db, report_id, principal.id)


@router.post("/reports/{report_id}/resolve", response_model=ReportOut)
async def resolve_report(report_id: int, body: ReportResolve, db: DbSession,
                         principal: staff("moderation:review")) -> Report:
    return await moderation.resolve_report(db, report_id=report_id, actor_id=principal.id,
                                           actor_permissions=principal.permissions, action=body.action,
                                           reason=body.reason, suspend_days=body.suspend_days)


@router.post("/moderation/actions", response_model=ModerationActionOut, status_code=201)
async def moderation_action(body: ModerationActionCreate, db: DbSession,
                            principal: staff("moderation:review")) -> ModerationAction:
    return await moderation.apply_action(db, actor_id=principal.id, actor_permissions=principal.permissions,
                                         target_type=body.target_type, target_id=body.target_id, action=body.action,
                                         reason=body.reason, suspend_days=body.suspend_days)


@router.get("/moderation/actions", response_model=Page[ModerationActionOut])
async def moderation_history(db: DbSession, _: staff("moderation:review"), page: Pagination,
                             target_type: str | None = None, target_id: int | None = None) -> dict:
    filters = []
    if target_type:
        filters.append(ModerationAction.target_type == target_type)
    if target_id:
        filters.append(ModerationAction.target_id == target_id)
    total = (await db.execute(select(func.count()).select_from(ModerationAction).where(*filters))).scalar_one()
    items = (await db.execute(select(ModerationAction).where(*filters).order_by(ModerationAction.id.desc())
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


# ---------------------------------------------------------------- users
async def _user_rows(db: AsyncSession, users: list[User]) -> list[AdminUserOut]:
    if not users:
        return []
    ids = [u.id for u in users]
    profiles = {p.user_id: p for p in (await db.execute(select(UserProfile).where(UserProfile.user_id.in_(ids))))
                .scalars()}
    roles: dict[int, list[str]] = {}
    for uid, name in (await db.execute(select(UserRole.user_id, Role.name).join(Role, Role.id == UserRole.role_id)
                                       .where(UserRole.user_id.in_(ids)))).all():
        roles.setdefault(uid, []).append(name)
    open_reports = dict((await db.execute(
        select(Report.target_owner_id, func.count()).where(Report.target_owner_id.in_(ids),
                                                           Report.status.in_(("open", "reviewing")))
        .group_by(Report.target_owner_id))).all())
    out = []
    for u in users:
        p = profiles.get(u.id)
        out.append(AdminUserOut(
            id=u.id, email=u.email, username=u.username, display_name=p.display_name if p else None,
            account_type=u.account_type, status=u.status, status_reason=u.status_reason,
            suspended_until=u.suspended_until, is_verified=u.is_verified, email_verified=u.email_verified_at is not None,
            phone_verified=u.phone_verified_at is not None, two_factor_enabled=u.two_factor_enabled,
            roles=sorted(roles.get(u.id, [])), followers_count=p.followers_count if p else 0,
            posts_count=p.posts_count if p else 0, open_reports=int(open_reports.get(u.id, 0)),
            last_login_at=u.last_login_at, created_at=u.created_at))
    return out


@router.get("/users", response_model=Page[AdminUserOut])
async def list_users(
    db: DbSession, _: staff("admin:users"), page: Pagination, q: str | None = Query(None, max_length=100),
    status: str | None = None, account_type: str | None = None, role: str | None = None,
    created_from: datetime | None = None, created_to: datetime | None = None, verified: bool | None = None,
) -> dict:
    filters = [User.deleted_at.is_(None)]
    if q:
        like = f"%{q.lower()}%"
        filters.append(or_(func.lower(User.email).like(like), func.lower(User.username).like(like)))
    if status:
        filters.append(User.status == status)
    if account_type:
        filters.append(User.account_type == account_type)
    if verified is not None:
        filters.append(User.is_verified.is_(verified))
    if created_from:
        filters.append(User.created_at >= created_from)
    if created_to:
        filters.append(User.created_at < created_to)
    if role:
        filters.append(User.id.in_(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id)
                                   .where(Role.name == role)))
    total = (await db.execute(select(func.count()).select_from(User).where(*filters))).scalar_one()
    users = list((await db.execute(select(User).where(*filters).order_by(User.id.desc())
                                   .limit(page.limit).offset(page.offset))).scalars())
    return {"items": await _user_rows(db, users), "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/users/{user_id}", response_model=AdminUserDetail)
async def user_detail(user_id: int, db: DbSession, _: staff("admin:users")) -> AdminUserDetail:
    user = await db.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    base = (await _user_rows(db, [user]))[0]
    logins = (await db.execute(select(LoginHistory).where(LoginHistory.user_id == user_id)
                               .order_by(LoginHistory.id.desc()).limit(20))).scalars().all()
    actions = (await db.execute(
        select(ModerationAction).where(ModerationAction.target_type == "user", ModerationAction.target_id == user_id)
        .order_by(ModerationAction.id.desc()).limit(50))).scalars().all()
    reports = (await db.execute(select(Report).where(Report.target_owner_id == user_id)
                                .order_by(Report.id.desc()).limit(50))).scalars().all()
    return AdminUserDetail(
        **base.model_dump(),
        recent_logins=[{"at": r.created_at, "method": r.method, "success": r.success,
                        "ip": str(r.ip_address) if r.ip_address else None, "suspicious": r.is_suspicious}
                       for r in logins],
        moderation_history=[ModerationActionOut.model_validate(a) for a in actions],
        reports_against=[ReportOut.model_validate(r) for r in reports],
    )


async def _status_action(db: AsyncSession, principal: CurrentUser, user_id: int, action: str,
                         body: UserStatusChange) -> Message:
    await moderation.apply_action(db, actor_id=principal.id, actor_permissions=principal.permissions,
                                  target_type="user", target_id=user_id, action=action, reason=body.reason,
                                  suspend_days=body.days)
    return Message(message="Done")


@router.post("/users/{user_id}/suspend", response_model=Message)
async def suspend_user(user_id: int, body: UserStatusChange, db: DbSession,
                       principal: staff("moderation:suspend")) -> Message:
    return await _status_action(db, principal, user_id, "suspend_user", body)


@router.post("/users/{user_id}/ban", response_model=Message)
async def ban_user(user_id: int, body: UserStatusChange, db: DbSession,
                   principal: staff("moderation:suspend")) -> Message:
    return await _status_action(db, principal, user_id, "ban_user", body)


@router.post("/users/{user_id}/restore", response_model=Message)
async def restore_user(user_id: int, body: UserStatusChange, db: DbSession,
                       principal: staff("moderation:suspend")) -> Message:
    return await _status_action(db, principal, user_id, "restore_user", body)


@router.post("/users/{user_id}/roles/{role_name}", response_model=Message)
async def add_role(user_id: int, role_name: str, request: Request, db: DbSession,
                   principal: staff("admin:roles")) -> Message:
    if await db.get(User, user_id) is None:
        raise NotFound("User not found")
    if role_name == "admin" and "admin" not in await get_user_roles(db, principal.id):
        raise Forbidden("Only admins can grant the admin role")
    await grant_role(db, user_id, role_name, granted_by_id=principal.id)
    await audit(db, actor_id=principal.id, action="role.grant", entity_type="user", entity_id=user_id,
                after={"role": role_name}, ip_address=client_ip(request), request_id=request.state.request_id)
    return Message(message=f"Granted {role_name}")


@router.delete("/users/{user_id}/roles/{role_name}", response_model=Message)
async def remove_role(user_id: int, role_name: str, request: Request, db: DbSession,
                      principal: staff("admin:roles")) -> Message:
    if user_id == principal.id and role_name == "admin":
        raise BadRequest("You cannot remove your own admin role")
    if role_name == "admin" and "admin" not in await get_user_roles(db, principal.id):
        raise Forbidden("Only admins can revoke the admin role")
    if role_name == "user":
        raise BadRequest("The base user role cannot be removed")
    await revoke_role(db, user_id, role_name)
    await audit(db, actor_id=principal.id, action="role.revoke", entity_type="user", entity_id=user_id,
                before={"role": role_name}, ip_address=client_ip(request), request_id=request.state.request_id)
    return Message(message=f"Revoked {role_name}")


# ---------------------------------------------------------------- roles & permissions
async def _role_out(db: AsyncSession, role: Role) -> RoleOut:
    codes = (await db.execute(select(Permission.code).join(RolePermission, RolePermission.permission_id == Permission.id)
                              .where(RolePermission.role_id == role.id))).scalars().all()
    return RoleOut(id=role.id, name=role.name, description=role.description, is_system=role.is_system,
                   permissions=sorted(codes))


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(db: DbSession, _: staff("admin:roles")) -> list[RoleOut]:
    roles = (await db.execute(select(Role).order_by(Role.id))).scalars().all()
    return [await _role_out(db, r) for r in roles]


@router.get("/permissions")
async def list_permissions(_: staff("admin:roles")) -> list[dict]:
    return [{"code": c, "description": d} for c, d in PERMISSIONS.items()]


async def _set_role_permissions(db: AsyncSession, role: Role, codes: list[str]) -> None:
    unknown = sorted(set(codes) - set(PERMISSIONS))
    if unknown:
        raise BadRequest("Unknown permissions", details={"unknown": unknown})
    perm_ids = (await db.execute(select(Permission.id).where(Permission.code.in_(codes)))).scalars().all()
    await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    db.add_all(RolePermission(role_id=role.id, permission_id=pid) for pid in perm_ids)
    await db.flush()


@router.post("/roles", response_model=RoleOut, status_code=201)
async def create_role(body: RoleCreate, db: DbSession, principal: staff("admin:roles")) -> RoleOut:
    if (await db.execute(select(Role.id).where(Role.name == body.name))).first():
        raise Conflict("Role already exists")
    role = Role(name=body.name, description=body.description, is_system=False)
    db.add(role)
    await db.flush()
    await _set_role_permissions(db, role, body.permissions)
    await audit(db, actor_id=principal.id, action="role.create", entity_type="role", entity_id=role.id,
                after={"name": role.name, "permissions": sorted(body.permissions)})
    return await _role_out(db, role)


@router.put("/roles/{role_name}/permissions", response_model=RoleOut)
async def update_role_permissions(role_name: str, body: RolePermissionsUpdate, db: DbSession,
                                  principal: staff("admin:roles")) -> RoleOut:
    role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one_or_none()
    if role is None:
        raise NotFound("Role not found")
    if role.name == "admin":
        raise BadRequest("The admin role always holds every permission")
    before = await _role_out(db, role)
    await _set_role_permissions(db, role, body.permissions)
    await audit(db, actor_id=principal.id, action="role.permissions.update", entity_type="role", entity_id=role.id,
                before={"permissions": before.permissions}, after={"permissions": sorted(set(body.permissions))})
    return await _role_out(db, role)


# ---------------------------------------------------------------- settings & audit
@router.get("/settings", response_model=list[SettingOut])
async def list_settings(db: DbSession, _: staff("admin:settings")) -> list[SettingOut]:
    values = await get_all_settings(db)
    return [SettingOut(key=k, value=v, description=DEFAULT_SETTINGS.get(k, (None, None))[1])
            for k, v in sorted(values.items())]


@router.put("/settings/{key}", response_model=SettingOut)
async def update_setting(key: str, body: SettingUpdate, request: Request, db: DbSession,
                         principal: staff("admin:settings")) -> SettingOut:
    previous = await set_setting(db, key, body.value, updated_by_id=principal.id)
    await audit(db, actor_id=principal.id, action="setting.update", entity_type="platform_setting", entity_id=key,
                before={"value": previous}, after={"value": body.value}, reason=body.reason,
                ip_address=client_ip(request), request_id=request.state.request_id)
    return SettingOut(key=key, value=body.value, description=DEFAULT_SETTINGS[key][1])


@router.get("/audit-logs", response_model=Page[AuditLogOut])
async def audit_logs(db: DbSession, _: staff("admin:audit"), page: Pagination, actor_id: int | None = None,
                     action: str | None = None, entity_type: str | None = None, entity_id: str | None = None,
                     since: datetime | None = None) -> dict:
    filters = []
    if actor_id:
        filters.append(AuditLog.actor_id == actor_id)
    if action:
        filters.append(AuditLog.action.like(f"{action}%"))
    if entity_type:
        filters.append(AuditLog.entity_type == entity_type)
    if entity_id:
        filters.append(AuditLog.entity_id == entity_id)
    if since:
        filters.append(AuditLog.created_at >= since)
    total = (await db.execute(select(func.count()).select_from(AuditLog).where(*filters))).scalar_one()
    items = (await db.execute(select(AuditLog).where(*filters).order_by(AuditLog.id.desc())
                              .limit(page.limit).offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}
