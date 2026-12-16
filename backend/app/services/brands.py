"""Brand profiles: creation, public directory/page, profile edits, media, team management and follows.

Team management (members, roles) and agency approvals require a *direct* brand membership with role
owner/admin; agency staff act on client brands through `tenancy.require_brand_access` but never manage
the brand's own team. A brand always keeps at least one owner.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import UploadFile
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.db.models.business import AgencyMember, BrandFollow, BrandMember, BrandProfile
from app.db.models.identity import User, UserProfile
from app.integrations import storage
from app.schemas.common import PaginationParams
from app.schemas.marketplace import BrandCreate, BrandUpdate
from app.services import tenancy
from app.services.audit import audit
from app.services.notifications import notify
from app.services.rbac import grant_role, revoke_role

ROLE_RANK = tenancy.ROLE_RANK


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:70].strip("-")
    if not slug or slug.isdigit():
        slug = f"brand-{slug}" if slug else "brand"
    return slug


async def _slug_taken(session: AsyncSession, slug: str) -> bool:
    return (await session.execute(select(BrandProfile.id).where(BrandProfile.slug == slug))).first() is not None


async def create_brand(session: AsyncSession, owner_id: int, data: BrandCreate) -> BrandProfile:
    values = data.model_dump(exclude={"slug"})
    if data.slug:
        slug = data.slug
        if await _slug_taken(session, slug):
            raise Conflict("This brand handle is already taken", code="slug_taken")
    else:
        base = slugify(data.name)
        slug, n = base, 1
        while await _slug_taken(session, slug):
            n += 1
            slug = f"{base}-{n}"
    brand = BrandProfile(owner_user_id=owner_id, slug=slug, **values)
    session.add(brand)
    await session.flush()
    session.add(BrandMember(brand_id=brand.id, user_id=owner_id, role="owner"))
    await session.flush()
    await audit(session, actor_id=owner_id, action="brand.create", entity_type="brand", entity_id=brand.id,
                after={"name": brand.name, "slug": brand.slug})
    return brand


async def get_public_brand(session: AsyncSession, slug_or_id: str) -> BrandProfile:
    stmt = select(BrandProfile).where(BrandProfile.deleted_at.is_(None))
    if slug_or_id.isdigit():
        stmt = stmt.where(BrandProfile.id == int(slug_or_id))
    else:
        stmt = stmt.where(BrandProfile.slug == slug_or_id.lower())
    brand = (await session.execute(stmt)).scalar_one_or_none()
    if brand is None:
        raise NotFound("Brand not found")
    return brand


async def brand_page(session: AsyncSession, slug_or_id: str, viewer_id: int | None) -> dict[str, Any]:
    brand = await get_public_brand(session, slug_or_id)
    out = {c.key: getattr(brand, c.key) for c in BrandProfile.__table__.columns}
    out["is_following"] = False
    out["my_role"] = None
    if viewer_id is not None:
        out["is_following"] = (
            await session.execute(select(BrandFollow.user_id).where(BrandFollow.brand_id == brand.id,
                                                                     BrandFollow.user_id == viewer_id))
        ).first() is not None
        out["my_role"] = await tenancy.brand_role(session, viewer_id, brand.id)
    return out


async def list_brands(
    session: AsyncSession, page: PaginationParams, *, q: str | None, category: str | None, verified: bool | None
) -> dict[str, Any]:
    where: list[Any] = [BrandProfile.deleted_at.is_(None)]
    if q:
        like = f"%{q.lower()}%"
        where.append(or_(func.lower(BrandProfile.name).like(like), BrandProfile.slug.like(like)))
    if category:
        where.append(BrandProfile.categories.any(category.lower()))
    if verified is not None:
        where.append(BrandProfile.is_verified.is_(verified))
    total = (await session.execute(select(func.count()).select_from(BrandProfile).where(*where))).scalar_one()
    items = (
        await session.execute(
            select(BrandProfile).where(*where)
            .order_by(BrandProfile.is_verified.desc(), BrandProfile.followers_count.desc(), BrandProfile.id)
            .limit(page.limit).offset(page.offset)
        )
    ).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


async def update_brand(session: AsyncSession, actor_id: int, brand_id: int, data: BrandUpdate) -> BrandProfile:
    brand = await tenancy.require_brand_access(session, actor_id, brand_id, min_role="admin")
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if not (k == "name" and v is None)}
    before = {k: getattr(brand, k) for k in changes}
    for key, value in changes.items():
        setattr(brand, key, [] if key == "categories" and value is None else value)
    await session.flush()
    if {"legal_name", "gstin", "name"} & changes.keys():
        await audit(session, actor_id=actor_id, action="brand.update", entity_type="brand", entity_id=brand.id,
                    before={k: before[k] for k in ("legal_name", "gstin", "name") if k in before},
                    after={k: changes[k] for k in ("legal_name", "gstin", "name") if k in changes})
    return brand


async def upload_brand_image(
    session: AsyncSession, actor_id: int, brand_id: int, upload: UploadFile, kind: str
) -> BrandProfile:
    if kind not in ("logo", "cover"):
        raise BadRequest("Unknown image kind")
    brand = await tenancy.require_brand_access(session, actor_id, brand_id, min_role="admin")
    stored = await storage.save_image(upload, folder=f"brands/{kind}", owner_id=brand.id)
    setattr(brand, f"{kind}_url", stored.url)
    await session.flush()
    return brand


# ---------------------------------------------------------------- follows
async def follow_brand(session: AsyncSession, user_id: int, brand_id: int) -> BrandProfile:
    brand = await tenancy.get_brand_or_404(session, brand_id)
    inserted = (
        await session.execute(
            pg_insert(BrandFollow).values(brand_id=brand_id, user_id=user_id).on_conflict_do_nothing()
            .returning(BrandFollow.user_id)
        )
    ).first()
    if inserted is not None:
        await session.execute(update(BrandProfile).where(BrandProfile.id == brand_id)
                              .values(followers_count=BrandProfile.followers_count + 1))
    await session.flush()
    await session.refresh(brand)
    return brand


async def unfollow_brand(session: AsyncSession, user_id: int, brand_id: int) -> BrandProfile:
    brand = await tenancy.get_brand_or_404(session, brand_id)
    deleted = (
        await session.execute(
            delete(BrandFollow).where(BrandFollow.brand_id == brand_id, BrandFollow.user_id == user_id)
            .returning(BrandFollow.user_id)
        )
    ).first()
    if deleted is not None:
        await session.execute(update(BrandProfile).where(BrandProfile.id == brand_id)
                              .values(followers_count=func.greatest(BrandProfile.followers_count - 1, 0)))
    await session.flush()
    await session.refresh(brand)
    return brand


# ---------------------------------------------------------------- my brands
async def my_brands(session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for brand_id in await tenancy.user_brand_ids(session, user_id):
        brand = await session.get(BrandProfile, brand_id)
        if brand is None or brand.deleted_at is not None:
            continue
        direct = (
            await session.execute(select(BrandMember.role).where(BrandMember.brand_id == brand_id,
                                                                  BrandMember.user_id == user_id))
        ).scalar_one_or_none()
        role = await tenancy.brand_role(session, user_id, brand_id)
        if role is None:
            continue
        row = {c.key: getattr(brand, c.key) for c in BrandProfile.__table__.columns}
        row.update(role=role, via_agency=direct is None)
        out[brand_id] = row
    return sorted(out.values(), key=lambda b: b["name"].lower())


# ---------------------------------------------------------------- team management (generic)
async def _direct_role(session: AsyncSession, model: type, key: str, entity_id: int, user_id: int) -> str | None:
    return (
        await session.execute(select(model.role).where(getattr(model, key) == entity_id, model.user_id == user_id))
    ).scalar_one_or_none()


async def require_team_admin(session: AsyncSession, model: type, key: str, entity_id: int, actor_id: int) -> str:
    role = await _direct_role(session, model, key, entity_id, actor_id)
    if role is None or ROLE_RANK[role] < ROLE_RANK["admin"]:
        raise Forbidden("Only owners and admins can manage the team")
    return role


async def list_members(session: AsyncSession, model: type, key: str, entity_id: int) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(model, User.username, UserProfile.display_name, UserProfile.avatar_url)
            .join(User, User.id == model.user_id)
            .outerjoin(UserProfile, UserProfile.user_id == model.user_id)
            .where(getattr(model, key) == entity_id)
            .order_by(model.created_at)
        )
    ).all()
    return [
        {"user_id": m.user_id, "username": username, "display_name": dn, "avatar_url": av, "role": m.role,
         "created_at": m.created_at}
        for m, username, dn, av in rows
    ]


async def _member_out(session: AsyncSession, model: type, key: str, entity_id: int, user_id: int) -> dict[str, Any]:
    return next(m for m in await list_members(session, model, key, entity_id) if m["user_id"] == user_id)


async def _lock_members(session: AsyncSession, model: type, key: str, entity_id: int) -> list[Any]:
    # Serialise concurrent role changes so the "at least one owner" invariant holds.
    return list(
        (await session.execute(select(model).where(getattr(model, key) == entity_id).with_for_update())).scalars()
    )


# Team membership carries the matching RBAC role, so teammates pass permission gates such as campaigns:manage.
# Which brand they may act on is still decided by tenancy (membership rows), never by the role alone.
TEAM_RBAC_ROLE = {"brand": "brand", "agency": "agency"}


async def _sync_team_role_on_leave(session: AsyncSession, model: type, user_id: int, entity_label: str) -> None:
    role_name = TEAM_RBAC_ROLE.get(entity_label)
    if role_name is None:
        return
    user = await session.get(User, user_id)
    if user is None or user.account_type == role_name:
        return  # the role belongs to the account itself
    remaining = (await session.execute(select(func.count()).select_from(model).where(model.user_id == user_id))).scalar_one()
    if remaining == 0:
        await revoke_role(session, user_id, role_name)


async def add_member(
    session: AsyncSession, model: type, key: str, entity_id: int, actor_id: int, username: str, role: str,
    entity_label: str,
) -> dict[str, Any]:
    actor_role = await require_team_admin(session, model, key, entity_id, actor_id)
    if role == "owner" and actor_role != "owner":
        raise Forbidden("Only an owner can add another owner")
    user = (
        await session.execute(select(User).where(func.lower(User.username) == username.lower(),
                                                 User.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if user is None or user.status != "active":
        raise NotFound("User not found")
    await _lock_members(session, model, key, entity_id)
    if await _direct_role(session, model, key, entity_id, user.id) is not None:
        raise Conflict("User is already a team member", code="already_member")
    session.add(model(**{key: entity_id, "user_id": user.id, "role": role}))
    await session.flush()
    if entity_label in TEAM_RBAC_ROLE:
        await grant_role(session, user.id, TEAM_RBAC_ROLE[entity_label], granted_by_id=actor_id)
    await audit(session, actor_id=actor_id, action=f"{entity_label}.member_add", entity_type=entity_label,
                entity_id=entity_id, after={"user_id": user.id, "role": role})
    await notify(session, user_id=user.id, type="system", title=f"You were added to a {entity_label} team",
                 body=f"Your role: {role}", data={f"{entity_label}_id": entity_id, "role": role}, actor_id=actor_id)
    return await _member_out(session, model, key, entity_id, user.id)


async def update_member(
    session: AsyncSession, model: type, key: str, entity_id: int, actor_id: int, user_id: int, role: str,
    entity_label: str,
) -> dict[str, Any]:
    actor_role = await require_team_admin(session, model, key, entity_id, actor_id)
    members = await _lock_members(session, model, key, entity_id)
    member = next((m for m in members if m.user_id == user_id), None)
    if member is None:
        raise NotFound("Member not found")
    if (member.role == "owner" or role == "owner") and actor_role != "owner":
        raise Forbidden("Only an owner can change owner roles")
    if member.role == "owner" and role != "owner" and sum(m.role == "owner" for m in members) <= 1:
        raise Conflict("A team must keep at least one owner", code="last_owner")
    before = member.role
    member.role = role
    await session.flush()
    await audit(session, actor_id=actor_id, action=f"{entity_label}.member_role", entity_type=entity_label,
                entity_id=entity_id, before={"user_id": user_id, "role": before},
                after={"user_id": user_id, "role": role})
    return await _member_out(session, model, key, entity_id, user_id)


async def remove_member(
    session: AsyncSession, model: type, key: str, entity_id: int, actor_id: int, user_id: int, entity_label: str,
) -> None:
    if actor_id != user_id:
        actor_role = await require_team_admin(session, model, key, entity_id, actor_id)
    else:
        actor_role = await _direct_role(session, model, key, entity_id, actor_id)
        if actor_role is None:
            raise NotFound("Member not found")
    members = await _lock_members(session, model, key, entity_id)
    member = next((m for m in members if m.user_id == user_id), None)
    if member is None:
        raise NotFound("Member not found")
    if member.role == "owner" and actor_role != "owner":
        raise Forbidden("Only an owner can remove an owner")
    if member.role == "owner" and sum(m.role == "owner" for m in members) <= 1:
        raise Conflict("A team must keep at least one owner", code="last_owner")
    await session.delete(member)
    await session.flush()
    await _sync_team_role_on_leave(session, model, user_id, entity_label)
    await audit(session, actor_id=actor_id, action=f"{entity_label}.member_remove", entity_type=entity_label,
                entity_id=entity_id, before={"user_id": user_id, "role": member.role})


# ---------------------------------------------------------------- brand team wrappers
async def brand_members(session: AsyncSession, actor_id: int, brand_id: int) -> list[dict[str, Any]]:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role="analyst")
    return await list_members(session, BrandMember, "brand_id", brand_id)


async def add_brand_member(session: AsyncSession, actor_id: int, brand_id: int, username: str, role: str
                           ) -> dict[str, Any]:
    await tenancy.get_brand_or_404(session, brand_id)
    return await add_member(session, BrandMember, "brand_id", brand_id, actor_id, username, role, "brand")


async def update_brand_member(session: AsyncSession, actor_id: int, brand_id: int, user_id: int, role: str
                              ) -> dict[str, Any]:
    brand = await tenancy.get_brand_or_404(session, brand_id)
    out = await update_member(session, BrandMember, "brand_id", brand_id, actor_id, user_id, role, "brand")
    await _sync_brand_owner(session, brand)
    return out


async def remove_brand_member(session: AsyncSession, actor_id: int, brand_id: int, user_id: int) -> None:
    brand = await tenancy.get_brand_or_404(session, brand_id)
    await remove_member(session, BrandMember, "brand_id", brand_id, actor_id, user_id, "brand")
    await _sync_brand_owner(session, brand)


async def _sync_brand_owner(session: AsyncSession, brand: BrandProfile) -> None:
    """Keep brand_profiles.owner_user_id pointing at a current owner (plans/escrow are keyed on it)."""
    owners = (
        await session.execute(select(BrandMember.user_id).where(BrandMember.brand_id == brand.id,
                                                                 BrandMember.role == "owner")
                              .order_by(BrandMember.created_at))
    ).scalars().all()
    if owners and brand.owner_user_id not in owners:
        brand.owner_user_id = owners[0]
        await session.flush()


async def is_agency_member(session: AsyncSession, user_id: int, agency_id: int) -> bool:
    return (
        await session.execute(select(AgencyMember.user_id).where(AgencyMember.agency_id == agency_id,
                                                                 AgencyMember.user_id == user_id))
    ).first() is not None
