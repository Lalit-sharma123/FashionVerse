"""Follow graph, follow requests, blocks and mutes.

Counter invariants: `user_profiles.followers_count` / `following_count` count only *accepted* follows.
Every transition that creates or removes an accepted edge adjusts both counters in the same transaction,
with atomic `UPDATE ... SET n = n + delta` statements; edge rows are inserted/deleted with RETURNING so a
concurrent duplicate request can never double count.

Helpers other modules should use: `is_blocked_either`, `can_view_user_content`, `visible_user_filter`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, delete, exists, func, or_, select, true, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Forbidden, NotFound
from app.core.rate_limit import hit
from app.db.models.follows import Follow
from app.db.models.identity import BlockedUser, MutedUser, User, UserPrivacySettings, UserProfile
from app.schemas.common import Page, PaginationParams
from app.services.notifications import notify
from app.services.platform_settings import get_setting

# Accounts in these states are visible to other users. Deactivated, pending-deletion, deleted and banned
# accounts disappear from profiles, lists and search.
VISIBLE_STATUSES = ("active", "suspended")


def visible_user_filter():
    """SQL predicate selecting users that may be shown to others (join/select `User` first)."""
    return and_(User.deleted_at.is_(None), User.status.in_(VISIBLE_STATUSES))


def is_visible(user: User | None) -> bool:
    return user is not None and user.deleted_at is None and user.status in VISIBLE_STATUSES


def not_blocked_with(viewer_id: int | None, other_id_col: Any):
    """SQL predicate: no block in either direction between `viewer_id` and the user in `other_id_col`."""
    if viewer_id is None:
        return true()
    return ~exists().where(
        or_(
            and_(BlockedUser.blocker_id == viewer_id, BlockedUser.blocked_id == other_id_col),
            and_(BlockedUser.blocker_id == other_id_col, BlockedUser.blocked_id == viewer_id),
        )
    )


# ---------------------------------------------------------------- read helpers (public API)
async def is_blocked_either(session: AsyncSession, a: int, b: int) -> bool:
    if a == b:
        return False
    row = (
        await session.execute(
            select(BlockedUser.blocker_id).where(
                or_(
                    and_(BlockedUser.blocker_id == a, BlockedUser.blocked_id == b),
                    and_(BlockedUser.blocker_id == b, BlockedUser.blocked_id == a),
                )
            ).limit(1)
        )
    ).first()
    return row is not None


async def has_blocked(session: AsyncSession, blocker_id: int, blocked_id: int) -> bool:
    return await session.get(BlockedUser, (blocker_id, blocked_id)) is not None


async def follow_status(session: AsyncSession, follower_id: int, followee_id: int) -> str | None:
    return (
        await session.execute(
            select(Follow.status).where(Follow.follower_id == follower_id, Follow.followee_id == followee_id)
        )
    ).scalar_one_or_none()


async def is_private(session: AsyncSession, user_id: int) -> bool:
    value = (
        await session.execute(select(UserPrivacySettings.is_private).where(UserPrivacySettings.user_id == user_id))
    ).scalar_one_or_none()
    return bool(value)


async def can_view_user_content(session: AsyncSession, viewer_id: int | None, owner_id: int) -> bool:
    """Whether `viewer_id` (None = anonymous) may see content owned by `owner_id`.

    Owner must be a visible account; blocks in either direction hide everything; private accounts are
    visible only to themselves and accepted followers.
    """
    if viewer_id is not None and viewer_id == owner_id:
        return True
    owner = await session.get(User, owner_id)
    if not is_visible(owner):
        return False
    if viewer_id is not None and await is_blocked_either(session, viewer_id, owner_id):
        return False
    if not await is_private(session, owner_id):
        return True
    if viewer_id is None:
        return False
    return await follow_status(session, viewer_id, owner_id) == "accepted"


async def get_visible_user(session: AsyncSession, user_id: int) -> User:
    user = await session.get(User, user_id)
    if not is_visible(user):
        raise NotFound("User not found")
    return user  # type: ignore[return-value]


# ---------------------------------------------------------------- counters
async def _adjust_counts(session: AsyncSession, follower_id: int, followee_id: int, delta: int) -> None:
    await session.execute(
        update(UserProfile).where(UserProfile.user_id == followee_id)
        .values(followers_count=func.greatest(UserProfile.followers_count + delta, 0))
    )
    await session.execute(
        update(UserProfile).where(UserProfile.user_id == follower_id)
        .values(following_count=func.greatest(UserProfile.following_count + delta, 0))
    )


async def _delete_edge(session: AsyncSession, follower_id: int, followee_id: int) -> str | None:
    """Delete one follow edge (any status), fixing counters. Returns the removed edge's status."""
    removed = (
        await session.execute(
            delete(Follow).where(Follow.follower_id == follower_id, Follow.followee_id == followee_id)
            .returning(Follow.status)
        )
    ).scalar_one_or_none()
    if removed == "accepted":
        await _adjust_counts(session, follower_id, followee_id, -1)
    return removed


async def _display_name(session: AsyncSession, user: User) -> str:
    name = (
        await session.execute(select(UserProfile.display_name).where(UserProfile.user_id == user.id))
    ).scalar_one_or_none()
    return name or user.username


# ---------------------------------------------------------------- follow / unfollow
async def follow(session: AsyncSession, actor: User, target_id: int) -> str:
    """Follow `target_id`. Returns the resulting edge status ('accepted' or 'pending'). Idempotent."""
    if actor.id == target_id:
        raise BadRequest("You cannot follow yourself")
    target = await get_visible_user(session, target_id)
    if await has_blocked(session, target_id, actor.id):
        raise NotFound("User not found")
    if await has_blocked(session, actor.id, target_id):
        raise Forbidden("Unblock this user before following them", code="user_blocked")
    existing = await follow_status(session, actor.id, target_id)
    if existing is not None:
        return existing

    limit = int(await get_setting(session, "social.follows_per_hour"))
    await hit(f"follow:u{actor.id}", limit=limit, window_seconds=3600)

    status = "pending" if await is_private(session, target_id) else "accepted"
    inserted = (
        await session.execute(
            pg_insert(Follow)
            .values(follower_id=actor.id, followee_id=target_id, status=status)
            .on_conflict_do_nothing()
            .returning(Follow.status)
        )
    ).scalar_one_or_none()
    if inserted is None:  # concurrent duplicate request won the race
        return await follow_status(session, actor.id, target_id) or status
    name = await _display_name(session, actor)
    if status == "accepted":
        await _adjust_counts(session, actor.id, target_id, +1)
        await notify(session, user_id=target.id, type="follow", title=f"{name} started following you",
                     data={"user_id": actor.id, "username": actor.username}, actor_id=actor.id)
    else:
        await notify(session, user_id=target.id, type="follow_request", title=f"{name} requested to follow you",
                     data={"user_id": actor.id, "username": actor.username}, actor_id=actor.id)
    await session.flush()
    return status


async def unfollow(session: AsyncSession, actor_id: int, target_id: int) -> None:
    """Unfollow or cancel a pending request. Idempotent."""
    await _delete_edge(session, actor_id, target_id)
    await session.flush()


async def accept_request(session: AsyncSession, owner: User, follower_id: int) -> None:
    accepted = (
        await session.execute(
            update(Follow)
            .where(Follow.follower_id == follower_id, Follow.followee_id == owner.id, Follow.status == "pending")
            .values(status="accepted")
            .returning(Follow.follower_id)
        )
    ).scalar_one_or_none()
    if accepted is None:
        raise NotFound("Follow request not found")
    await _adjust_counts(session, follower_id, owner.id, +1)
    name = await _display_name(session, owner)
    await notify(session, user_id=follower_id, type="follow", title=f"{name} accepted your follow request",
                 data={"user_id": owner.id, "username": owner.username}, actor_id=owner.id)
    await session.flush()


async def reject_request(session: AsyncSession, owner_id: int, follower_id: int) -> None:
    removed = (
        await session.execute(
            delete(Follow)
            .where(Follow.follower_id == follower_id, Follow.followee_id == owner_id, Follow.status == "pending")
            .returning(Follow.follower_id)
        )
    ).scalar_one_or_none()
    if removed is None:
        raise NotFound("Follow request not found")
    await session.flush()


async def remove_follower(session: AsyncSession, owner_id: int, follower_id: int) -> None:
    if await _delete_edge(session, follower_id, owner_id) is None:
        raise NotFound("This user does not follow you")
    await session.flush()


async def accept_all_pending(session: AsyncSession, owner_id: int) -> int:
    """Accept every pending request (used when a private account becomes public). Returns the count."""
    follower_ids = (
        await session.execute(
            update(Follow)
            .where(Follow.followee_id == owner_id, Follow.status == "pending")
            .values(status="accepted")
            .returning(Follow.follower_id)
        )
    ).scalars().all()
    if follower_ids:
        await session.execute(
            update(UserProfile).where(UserProfile.user_id == owner_id)
            .values(followers_count=UserProfile.followers_count + len(follower_ids))
        )
        await session.execute(
            update(UserProfile).where(UserProfile.user_id.in_(follower_ids))
            .values(following_count=UserProfile.following_count + 1)
        )
        await session.flush()
    return len(follower_ids)


async def remove_all_edges(session: AsyncSession, user_id: int) -> None:
    """Delete every follow edge touching `user_id` and fix counters on the other side (account erasure)."""
    following = (
        await session.execute(
            delete(Follow).where(Follow.follower_id == user_id).returning(Follow.followee_id, Follow.status)
        )
    ).all()
    followers = (
        await session.execute(
            delete(Follow).where(Follow.followee_id == user_id).returning(Follow.follower_id, Follow.status)
        )
    ).all()
    followee_ids = [uid for uid, st in following if st == "accepted"]
    follower_ids = [uid for uid, st in followers if st == "accepted"]
    if followee_ids:
        await session.execute(
            update(UserProfile).where(UserProfile.user_id.in_(followee_ids))
            .values(followers_count=func.greatest(UserProfile.followers_count - 1, 0))
        )
    if follower_ids:
        await session.execute(
            update(UserProfile).where(UserProfile.user_id.in_(follower_ids))
            .values(following_count=func.greatest(UserProfile.following_count - 1, 0))
        )
    await session.execute(
        update(UserProfile).where(UserProfile.user_id == user_id).values(followers_count=0, following_count=0)
    )
    await session.flush()


# ---------------------------------------------------------------- lists
def _summary_columns():
    return (User.id, User.username, UserProfile.display_name, UserProfile.avatar_url, User.is_verified,
            User.account_type)


def _summary(row: Any, *, ts_key: str | None = None) -> dict[str, Any]:
    out = {"id": row[0], "username": row[1], "display_name": row[2], "avatar_url": row[3],
           "is_verified": row[4], "account_type": row[5]}
    if ts_key:
        out[ts_key] = row[6]
    return out


async def _ensure_graph_visible(session: AsyncSession, viewer_id: int | None, owner_id: int) -> None:
    await get_visible_user(session, owner_id)
    if viewer_id is not None and viewer_id != owner_id and await is_blocked_either(session, viewer_id, owner_id):
        raise NotFound("User not found")
    if not await can_view_user_content(session, viewer_id, owner_id):
        raise Forbidden("This account is private", code="private_account")


async def _page(session: AsyncSession, stmt: Any, page: PaginationParams, ts_key: str) -> Page[dict]:
    total = (await session.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one()
    rows = (await session.execute(stmt.limit(page.limit).offset(page.offset))).all()
    return Page(items=[_summary(r, ts_key=ts_key) for r in rows], total=total, limit=page.limit, offset=page.offset)


async def list_followers(
    session: AsyncSession, viewer_id: int | None, owner_id: int, page: PaginationParams
) -> Page[dict]:
    await _ensure_graph_visible(session, viewer_id, owner_id)
    stmt = (
        select(*_summary_columns(), Follow.created_at)
        .join(Follow, Follow.follower_id == User.id)
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(Follow.followee_id == owner_id, Follow.status == "accepted", visible_user_filter(),
               not_blocked_with(viewer_id, User.id))
        .order_by(Follow.created_at.desc(), User.id.desc())
    )
    return await _page(session, stmt, page, "followed_at")


async def list_following(
    session: AsyncSession, viewer_id: int | None, owner_id: int, page: PaginationParams
) -> Page[dict]:
    await _ensure_graph_visible(session, viewer_id, owner_id)
    stmt = (
        select(*_summary_columns(), Follow.created_at)
        .join(Follow, Follow.followee_id == User.id)
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(Follow.follower_id == owner_id, Follow.status == "accepted", visible_user_filter(),
               not_blocked_with(viewer_id, User.id))
        .order_by(Follow.created_at.desc(), User.id.desc())
    )
    return await _page(session, stmt, page, "followed_at")


async def list_follow_requests(session: AsyncSession, owner_id: int, page: PaginationParams) -> Page[dict]:
    stmt = (
        select(*_summary_columns(), Follow.created_at)
        .join(Follow, Follow.follower_id == User.id)
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(Follow.followee_id == owner_id, Follow.status == "pending", visible_user_filter())
        .order_by(Follow.created_at.desc(), User.id.desc())
    )
    return await _page(session, stmt, page, "followed_at")


# ---------------------------------------------------------------- blocks & mutes
async def block(session: AsyncSession, actor_id: int, target_id: int) -> None:
    if actor_id == target_id:
        raise BadRequest("You cannot block yourself")
    target = await session.get(User, target_id)
    if target is None or target.status == "deleted":
        raise NotFound("User not found")
    await session.execute(
        pg_insert(BlockedUser).values(blocker_id=actor_id, blocked_id=target_id).on_conflict_do_nothing()
    )
    # Blocking severs the relationship both ways, including pending requests.
    await _delete_edge(session, actor_id, target_id)
    await _delete_edge(session, target_id, actor_id)
    await session.flush()


async def unblock(session: AsyncSession, actor_id: int, target_id: int) -> None:
    await session.execute(
        delete(BlockedUser).where(BlockedUser.blocker_id == actor_id, BlockedUser.blocked_id == target_id)
    )
    await session.flush()


async def list_blocked(session: AsyncSession, actor_id: int, page: PaginationParams) -> Page[dict]:
    stmt = (
        select(*_summary_columns(), BlockedUser.created_at)
        .join(BlockedUser, BlockedUser.blocked_id == User.id)
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(BlockedUser.blocker_id == actor_id)
        .order_by(BlockedUser.created_at.desc(), User.id.desc())
    )
    return await _page(session, stmt, page, "since")


async def mute(session: AsyncSession, actor_id: int, target_id: int) -> None:
    if actor_id == target_id:
        raise BadRequest("You cannot mute yourself")
    await get_visible_user(session, target_id)
    await session.execute(
        pg_insert(MutedUser).values(muter_id=actor_id, muted_id=target_id).on_conflict_do_nothing()
    )
    await session.flush()


async def unmute(session: AsyncSession, actor_id: int, target_id: int) -> None:
    await session.execute(delete(MutedUser).where(MutedUser.muter_id == actor_id, MutedUser.muted_id == target_id))
    await session.flush()


async def list_muted(session: AsyncSession, actor_id: int, page: PaginationParams) -> Page[dict]:
    stmt = (
        select(*_summary_columns(), MutedUser.created_at)
        .join(MutedUser, MutedUser.muted_id == User.id)
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(MutedUser.muter_id == actor_id)
        .order_by(MutedUser.created_at.desc(), User.id.desc())
    )
    return await _page(session, stmt, page, "since")


async def is_muted(session: AsyncSession, muter_id: int, muted_id: int) -> bool:
    return await session.get(MutedUser, (muter_id, muted_id)) is not None
