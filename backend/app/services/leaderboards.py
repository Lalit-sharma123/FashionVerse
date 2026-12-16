"""Leaderboards from the points event log (rolling week/month windows) or lifetime points, plus the
viewer's own gamification summary. Also hosts the shared user-summary loader used by this module's
public listings."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, NotFound
from app.core.security import utcnow
from app.db.models.gamification import PointsEvent
from app.db.models.identity import User, UserProfile
from app.schemas.challenges import (
    BadgeOut,
    GamificationOut,
    LeaderboardOut,
    LeaderboardRow,
    UserBadgeOut,
    UserSummary,
)
from app.services import badges as badges_svc
from app.services.gamification import level_for

PERIODS = {"week": timedelta(days=7), "month": timedelta(days=30), "all": None}


async def load_user_summaries(session: AsyncSession, user_ids: list[int] | set[int]) -> dict[int, UserSummary]:
    ids = sorted({i for i in user_ids if i is not None})
    if not ids:
        return {}
    rows = (await session.execute(
        select(User.id, User.username, User.is_verified, UserProfile.display_name, UserProfile.avatar_url)
        .outerjoin(UserProfile, UserProfile.user_id == User.id).where(User.id.in_(ids))
    )).all()
    return {r.id: UserSummary(id=r.id, username=r.username, display_name=r.display_name,
                              avatar_url=r.avatar_url, is_verified=r.is_verified) for r in rows}


def _since(period: str, now: datetime | None = None) -> datetime | None:
    if period not in PERIODS:
        raise BadRequest("period must be one of week, month, all")
    delta = PERIODS[period]
    return None if delta is None else (now or utcnow()) - delta


def _active_user_filter():
    return (User.deleted_at.is_(None), User.status == "active")


async def leaderboard(session: AsyncSession, *, period: str = "week", community_id: int | None = None,
                      limit: int = 50, viewer_id: int | None = None) -> LeaderboardOut:
    since = _since(period)
    if period == "all" and community_id is None:
        score = User.points.label("points")
        stmt = select(User.id.label("user_id"), score).where(*_active_user_filter(), User.points > 0)
    else:
        score = func.sum(PointsEvent.points).label("points")
        stmt = (select(PointsEvent.user_id.label("user_id"), score)
                .join(User, User.id == PointsEvent.user_id).where(*_active_user_filter())
                .group_by(PointsEvent.user_id).having(func.sum(PointsEvent.points) > 0))
        if since is not None:
            stmt = stmt.where(PointsEvent.created_at >= since)
        if community_id is not None:
            stmt = stmt.where(PointsEvent.community_id == community_id)
    ranked = stmt.subquery()
    ordered = select(ranked.c.user_id, ranked.c.points,
                     func.rank().over(order_by=ranked.c.points.desc()).label("rank")).subquery()
    rows = (await session.execute(
        select(ordered).order_by(ordered.c.rank, ordered.c.user_id).limit(limit)
    )).all()
    me_row = None
    if viewer_id is not None:
        me_row = (await session.execute(select(ordered).where(ordered.c.user_id == viewer_id))).first()
    users = await load_user_summaries(session, [r.user_id for r in rows] + ([viewer_id] if me_row else []))
    items = [LeaderboardRow(rank=r.rank, user=users[r.user_id], points=int(r.points)) for r in rows
             if r.user_id in users]
    me = None
    if me_row is not None and viewer_id in users:
        me = LeaderboardRow(rank=me_row.rank, user=users[viewer_id], points=int(me_row.points))
    return LeaderboardOut(period=period, scope="community" if community_id else "global",
                          community_id=community_id, items=items, me=me)


def next_level_threshold(level: int) -> int:
    # Mirrors gamification.level_for: level n+1 is reached at 100 * (n+1)^2 - 100 points.
    return 100 * (level + 1) ** 2 - 100


def _live_streak(user: User) -> int:
    """A streak not extended yesterday or today has lapsed, even before the next award resets it."""
    today = utcnow().date()
    if user.last_streak_date is None or user.last_streak_date < today - timedelta(days=1):
        return 0
    return user.streak_days


async def my_gamification(session: AsyncSession, user_id: int) -> GamificationOut:
    await badges_svc.check_and_award_badges(session, user_id)
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    await session.refresh(user)
    level = level_for(user.points)
    nxt = next_level_threshold(level)
    higher = (await session.execute(select(func.count()).select_from(User).where(
        *_active_user_filter(), User.points > user.points))).scalar_one()
    weekly = (await session.execute(select(func.coalesce(func.sum(PointsEvent.points), 0)).where(
        PointsEvent.user_id == user_id, PointsEvent.created_at >= _since("week")))).scalar_one()
    owned = await badges_svc.user_badges(session, user_id)
    return GamificationOut(
        points=user.points, level=level, next_level_points=nxt, points_to_next_level=max(0, nxt - user.points),
        streak_days=_live_streak(user), weekly_points=int(weekly), rank=int(higher) + 1,
        badges=[UserBadgeOut(badge=BadgeOut.model_validate(b), awarded_at=ub.awarded_at) for b, ub in owned],
    )
