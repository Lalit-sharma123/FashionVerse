"""RBAC: seed defaults, resolve a user's permissions, grant and revoke roles."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFound
from app.core.permissions import DEFAULT_ROLES, PERMISSIONS
from app.db.models.identity import Permission, Role, RolePermission, UserRole


async def bootstrap_rbac(session: AsyncSession, *, reset_system_roles: bool = False) -> None:
    """Idempotently insert the permission catalog and default roles.

    Existing role->permission assignments are left alone (admins may have customised them) unless
    `reset_system_roles` is set; new permissions are always added to the admin role.
    """
    await session.execute(
        pg_insert(Permission)
        .values([{"code": c, "description": d} for c, d in PERMISSIONS.items()])
        .on_conflict_do_update(
            index_elements=["code"], set_={"description": pg_insert(Permission).excluded.description}
        )
    )
    await session.execute(
        pg_insert(Role)
        .values([{"name": n, "description": d, "is_system": True} for n, (d, _) in DEFAULT_ROLES.items()])
        .on_conflict_do_nothing(index_elements=["name"])
    )
    perm_ids = dict((await session.execute(select(Permission.code, Permission.id))).all())
    role_ids = dict((await session.execute(select(Role.name, Role.id))).all())

    for name, (_, codes) in DEFAULT_ROLES.items():
        rid = role_ids[name]
        existing = (await session.execute(select(RolePermission).where(RolePermission.role_id == rid))).first()
        if existing is not None and not reset_system_roles and name != "admin":
            continue
        if reset_system_roles:
            await session.execute(delete(RolePermission).where(RolePermission.role_id == rid))
        await session.execute(
            pg_insert(RolePermission)
            .values([{"role_id": rid, "permission_id": perm_ids[c]} for c in codes])
            .on_conflict_do_nothing()
        )
    await session.flush()


async def get_user_permissions(session: AsyncSession, user_id: int) -> set[str]:
    stmt = (
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user_id)
    )
    return set((await session.execute(stmt)).scalars().all())


async def get_user_roles(session: AsyncSession, user_id: int) -> list[str]:
    stmt = select(Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user_id)
    return sorted((await session.execute(stmt)).scalars().all())


async def _role_id(session: AsyncSession, role_name: str) -> int:
    rid = (await session.execute(select(Role.id).where(Role.name == role_name))).scalar_one_or_none()
    if rid is None:
        raise NotFound(f"Role '{role_name}' does not exist")
    return rid


async def grant_role(
    session: AsyncSession, user_id: int, role_name: str, *, granted_by_id: int | None = None
) -> None:
    rid = await _role_id(session, role_name)
    await session.execute(
        pg_insert(UserRole)
        .values(user_id=user_id, role_id=rid, granted_by_id=granted_by_id)
        .on_conflict_do_nothing()
    )


async def revoke_role(session: AsyncSession, user_id: int, role_name: str) -> None:
    rid = await _role_id(session, role_name)
    await session.execute(delete(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == rid))
