"""Points, levels and daily streaks. Point values come from the `gamification.points` setting."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import RateLimited
from app.core.rate_limit import hit
from app.core.security import utcnow
from app.db.models.gamification import PointsEvent
from app.db.models.identity import User
from app.services.platform_settings import get_setting


def level_for(points: int) -> int:
    """Level n+1 is reached at 100 * (n+1)^2 - 100 points (2→300, 3→800, 4→1500...)."""
    level = 1
    while points >= 100 * (level + 1) ** 2 - 100 * 1:
        level += 1
    return level


async def award_points(
    session: AsyncSession, user_id: int, action: str, *, multiplier: int = 1, community_id: int | None = None
) -> int:
    """Award points for `action`; returns points granted. Capped per action per day to resist farming."""
    table = await get_setting(session, "gamification.points")
    points = int(table.get(action, 0)) * multiplier
    if points <= 0:
        return 0
    try:
        await hit(f"points:{user_id}:{action}", limit=50, window_seconds=86_400)
    except RateLimited:
        return 0
    user = (await session.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()
    user.points += points
    session.add(PointsEvent(user_id=user_id, action=action, points=points, community_id=community_id))
    bonus = await _touch_streak(session, user)
    if bonus:
        session.add(PointsEvent(user_id=user_id, action="daily_streak", points=bonus))
    user.level = level_for(user.points)
    await session.flush()
    return points


async def _touch_streak(session: AsyncSession, user: User) -> int:
    today = utcnow().date()
    if user.last_streak_date == today:
        return 0
    if user.last_streak_date == today - timedelta(days=1):
        user.streak_days += 1
    else:
        user.streak_days = 1
    user.last_streak_date = today
    bonus = int((await get_setting(session, "gamification.points")).get("daily_streak", 0))
    user.points += bonus
    return bonus
