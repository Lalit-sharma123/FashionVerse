"""Badges/achievements: seeded catalogue, criteria evaluation and awarding.

Criteria are JSON so admins can tune thresholds without a deploy. Supported criteria types:
  * {"type": "points_action", "action": "post", "min": 1}       count of points_events with that action
  * {"type": "wardrobe_items", "min": 10}                       live wardrobe items
  * {"type": "streak", "min": 7}                                current daily streak (users.streak_days)
  * {"type": "battle_wins", "min": 1}                           battles won
  * {"type": "challenge_wins", "min": 1}                        challenges finished at rank 1
  * {"type": "community_members", "min": 25}                    owns a live community with this many members
  * {"type": "votes_cast", "min": 50}                           counted challenge + battle votes
  * {"type": "points_total", "min": 1000}                       lifetime points
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFound
from app.db.models.challenges import Badge, BattleVote, ChallengeEntry, ChallengeVote, FashionBattle, UserBadge
from app.db.models.communities import Community
from app.db.models.gamification import PointsEvent
from app.db.models.identity import User
from app.db.models.wardrobe import WardrobeItem
from app.services.bootstrap import register_bootstrap_hook
from app.services.notifications import notify

DEFAULT_BADGES: list[dict] = [
    {"code": "first_post", "name": "First Look", "description": "Shared your first post.", "icon": "sparkles",
     "category": "user", "criteria": {"type": "points_action", "action": "post", "min": 1}},
    {"code": "wardrobe_10", "name": "Closet Starter", "description": "Added 10 items to your wardrobe.",
     "icon": "hanger", "category": "user", "criteria": {"type": "wardrobe_items", "min": 10}},
    {"code": "wardrobe_50", "name": "Wardrobe Curator", "description": "Added 50 items to your wardrobe.",
     "icon": "wardrobe", "category": "user", "criteria": {"type": "wardrobe_items", "min": 50}},
    {"code": "streak_7", "name": "Style Week", "description": "Active 7 days in a row.", "icon": "flame",
     "category": "user", "criteria": {"type": "streak", "min": 7}},
    {"code": "streak_30", "name": "Style Month", "description": "Active 30 days in a row.", "icon": "fire",
     "category": "user", "criteria": {"type": "streak", "min": 30}},
    {"code": "battle_winner", "name": "Battle Champion", "description": "Won a style battle.", "icon": "swords",
     "category": "user", "criteria": {"type": "battle_wins", "min": 1}},
    {"code": "challenge_winner", "name": "Challenge Winner", "description": "Took first place in a challenge.",
     "icon": "trophy", "category": "user", "criteria": {"type": "challenge_wins", "min": 1}},
    {"code": "community_builder", "name": "Community Builder",
     "description": "Grew a community you own to 25 members.", "icon": "people", "category": "creator",
     "criteria": {"type": "community_members", "min": 25}},
    {"code": "top_voter", "name": "Top Voter", "description": "Cast 50 votes in challenges and battles.",
     "icon": "ballot", "category": "user", "criteria": {"type": "votes_cast", "min": 50}},
    {"code": "rising_star", "name": "Rising Star", "description": "Earned 1,000 points.", "icon": "star",
     "category": "creator", "criteria": {"type": "points_total", "min": 1000}},
]


@register_bootstrap_hook
async def seed_badges(session: AsyncSession) -> None:
    # Insert-only: thresholds edited by admins are never reset by a deploy.
    await session.execute(pg_insert(Badge).values(DEFAULT_BADGES).on_conflict_do_nothing(index_elements=["code"]))
    await session.flush()


# ------------------------------------------------------------------ metrics
Metric = Callable[[AsyncSession, int, dict], Awaitable[int]]


async def _scalar(session: AsyncSession, stmt) -> int:
    return int((await session.execute(stmt)).scalar_one() or 0)


async def _points_action(session: AsyncSession, user_id: int, c: dict) -> int:
    return await _scalar(session, select(func.count()).select_from(PointsEvent).where(
        PointsEvent.user_id == user_id, PointsEvent.action == str(c.get("action", ""))))


async def _wardrobe_items(session: AsyncSession, user_id: int, c: dict) -> int:
    return await _scalar(session, select(func.count()).select_from(WardrobeItem).where(
        WardrobeItem.owner_id == user_id, WardrobeItem.deleted_at.is_(None)))


async def _streak(session: AsyncSession, user_id: int, c: dict) -> int:
    return await _scalar(session, select(User.streak_days).where(User.id == user_id))


async def _points_total(session: AsyncSession, user_id: int, c: dict) -> int:
    return await _scalar(session, select(User.points).where(User.id == user_id))


async def _battle_wins(session: AsyncSession, user_id: int, c: dict) -> int:
    return await _scalar(session, select(func.count()).select_from(FashionBattle).where(
        FashionBattle.winner_id == user_id, FashionBattle.status == "closed"))


async def _challenge_wins(session: AsyncSession, user_id: int, c: dict) -> int:
    return await _scalar(session, select(func.count()).select_from(ChallengeEntry).where(
        ChallengeEntry.user_id == user_id, ChallengeEntry.rank == 1))


async def _community_members(session: AsyncSession, user_id: int, c: dict) -> int:
    return await _scalar(session, select(func.coalesce(func.max(Community.members_count), 0)).where(
        Community.owner_id == user_id, Community.deleted_at.is_(None)))


async def _votes_cast(session: AsyncSession, user_id: int, c: dict) -> int:
    challenge = await _scalar(session, select(func.count()).select_from(ChallengeVote).where(
        ChallengeVote.user_id == user_id, ChallengeVote.counted.is_(True)))
    battle = await _scalar(session, select(func.count()).select_from(BattleVote).where(
        BattleVote.user_id == user_id, BattleVote.counted.is_(True)))
    return challenge + battle


METRICS: dict[str, Metric] = {
    "points_action": _points_action,
    "wardrobe_items": _wardrobe_items,
    "streak": _streak,
    "points_total": _points_total,
    "battle_wins": _battle_wins,
    "challenge_wins": _challenge_wins,
    "community_members": _community_members,
    "votes_cast": _votes_cast,
}


async def check_and_award_badges(session: AsyncSession, user_id: int) -> list[Badge]:
    """Evaluate every active badge the user does not hold yet; award and notify for those now earned."""
    owned = select(UserBadge.badge_id).where(UserBadge.user_id == user_id)
    candidates = (await session.execute(
        select(Badge).where(Badge.is_active.is_(True), Badge.id.not_in(owned)).order_by(Badge.id)
    )).scalars().all()
    cache: dict[tuple, int] = {}
    awarded: list[Badge] = []
    for badge in candidates:
        criteria = badge.criteria or {}
        metric = METRICS.get(str(criteria.get("type")))
        if metric is None:
            continue
        key = (criteria.get("type"), criteria.get("action"))
        if key not in cache:
            cache[key] = await metric(session, user_id, criteria)
        if cache[key] < int(criteria.get("min", 1)):
            continue
        inserted = (await session.execute(
            pg_insert(UserBadge).values(user_id=user_id, badge_id=badge.id).on_conflict_do_nothing()
            .returning(UserBadge.badge_id)
        )).first()
        if inserted is None:
            continue
        awarded.append(badge)
        await notify(session, user_id=user_id, type="system", title=f"New badge unlocked: {badge.name}",
                     body=badge.description, data={"kind": "badge", "badge_code": badge.code})
    if awarded:
        await session.flush()
    return awarded


async def award_badge(session: AsyncSession, user_id: int, code: str) -> bool:
    """Directly award a badge by code (idempotent). Returns True if newly awarded."""
    badge = (await session.execute(select(Badge).where(Badge.code == code))).scalar_one_or_none()
    if badge is None or not badge.is_active:
        return False
    inserted = (await session.execute(
        pg_insert(UserBadge).values(user_id=user_id, badge_id=badge.id).on_conflict_do_nothing()
        .returning(UserBadge.badge_id)
    )).first()
    if inserted is None:
        return False
    await notify(session, user_id=user_id, type="system", title=f"New badge unlocked: {badge.name}",
                 body=badge.description, data={"kind": "badge", "badge_code": badge.code})
    return True


async def list_badges(session: AsyncSession) -> list[Badge]:
    return list((await session.execute(select(Badge).where(Badge.is_active.is_(True))
                                       .order_by(Badge.category, Badge.id))).scalars())


async def user_badges(session: AsyncSession, user_id: int) -> list[tuple[Badge, UserBadge]]:
    user = await session.get(User, user_id)
    if user is None or user.deleted_at is not None or user.status in ("banned", "deleted"):
        raise NotFound("User not found")
    rows = (await session.execute(
        select(Badge, UserBadge).join(UserBadge, UserBadge.badge_id == Badge.id)
        .where(UserBadge.user_id == user_id).order_by(UserBadge.awarded_at.desc(), Badge.id)
    )).all()
    return [(b, ub) for b, ub in rows]
