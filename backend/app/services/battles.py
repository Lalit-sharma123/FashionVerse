"""1-v-1 style battles. A challenger invites an opponent with an entry and theme; the opponent accepts with
their own entry (battle becomes active for the chosen duration) or declines. Anyone except the two players
votes once, for side a or b, with no changes and no paid voting. Votes from unverified/new accounts or users
blocked by a player are stored with counted=false and excluded from the tallies. Votes are rate limited per
user (`battles.max_votes_per_hour`)."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.security import utcnow
from app.db.models.challenges import BattleVote, FashionBattle
from app.db.models.communities import Community
from app.db.models.identity import User
from app.schemas.challenges import BattleCreate, BattleEntryOut, BattleOut, EntrySource, MyBattleVote
from app.schemas.common import Page, PaginationParams
from app.services import badges, communities, gamification
from app.services.challenges import resolve_entry_source, vote_eligibility
from app.services.leaderboards import load_user_summaries
from app.services.notifications import notify
from app.services.outfits import is_blocked_between
from app.services.platform_settings import get_setting

log = get_logger(__name__)
OPEN_STATUSES = ("pending", "active")


# ------------------------------------------------------------------ serialisation
async def battles_out(session: AsyncSession, rows: list[FashionBattle], viewer_id: int | None) -> list[BattleOut]:
    users = await load_user_summaries(session, [u for b in rows for u in (b.challenger_id, b.opponent_id)])
    my_votes: dict[int, BattleVote] = {}
    if viewer_id is not None and rows:
        my_votes = {v.battle_id: v for v in (await session.execute(select(BattleVote).where(
            BattleVote.user_id == viewer_id, BattleVote.battle_id.in_([b.id for b in rows])))).scalars()}
    out = []
    for b in rows:
        v = my_votes.get(b.id)
        out.append(BattleOut(
            id=b.id, theme=b.theme, status=b.status, challenger=users[b.challenger_id], opponent=users[b.opponent_id],
            entry_a=BattleEntryOut(user=users[b.challenger_id], post_id=b.entry_a_post_id,
                                   outfit_id=b.entry_a_outfit_id, image_url=b.entry_a_image_url),
            entry_b=BattleEntryOut(user=users[b.opponent_id], post_id=b.entry_b_post_id, outfit_id=b.entry_b_outfit_id,
                                   image_url=b.entry_b_image_url)
            if (b.entry_b_post_id or b.entry_b_outfit_id or b.entry_b_image_url) else None,
            duration_hours=b.duration_hours, starts_at=b.starts_at, ends_at=b.ends_at, votes_a=b.votes_a,
            votes_b=b.votes_b, total_votes=b.votes_a + b.votes_b, winner_id=b.winner_id,
            is_draw=b.status == "closed" and b.winner_id is None, community_id=b.community_id, created_at=b.created_at,
            my_vote=MyBattleVote(side=v.side, counted=v.counted) if v else None,
        ))
    return out


async def battle_out(session: AsyncSession, b: FashionBattle, viewer_id: int | None) -> BattleOut:
    return (await battles_out(session, [b], viewer_id))[0]


async def _get(session: AsyncSession, battle_id: int, *, lock: bool = False) -> FashionBattle:
    stmt = select(FashionBattle).where(FashionBattle.id == battle_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    b = (await session.execute(stmt)).scalar_one_or_none()
    if b is None:
        raise NotFound("Battle not found")
    return b


async def _check_visible(session: AsyncSession, b: FashionBattle, viewer_id: int | None) -> None:
    if b.community_id is not None:
        community = await communities.get_community(session, b.community_id)
        await communities.require_read(session, community, viewer_id)
    if b.status in ("pending", "declined", "cancelled") and viewer_id not in (b.challenger_id, b.opponent_id):
        raise NotFound("Battle not found")


# ------------------------------------------------------------------ lifecycle
async def create(session: AsyncSession, user_id: int, body: BattleCreate) -> FashionBattle:
    if body.opponent_id == user_id:
        raise BadRequest("You cannot battle yourself")
    max_hours = int(await get_setting(session, "battles.max_duration_hours"))
    if body.duration_hours > max_hours:
        raise BadRequest(f"Battles can last at most {max_hours} hours", code="duration_too_long")
    opponent = await session.get(User, body.opponent_id)
    if opponent is None or not opponent.is_active:
        raise NotFound("Opponent not found")
    if await is_blocked_between(session, user_id, opponent.id):
        raise Forbidden("You cannot battle this user", code="blocked")
    if body.community_id is not None:
        community = await communities.get_community(session, body.community_id)
        await communities.require_active_member(session, community, user_id)
        await communities.require_active_member(session, community, opponent.id)
    clash = (await session.execute(select(FashionBattle.id).where(
        FashionBattle.status.in_(OPEN_STATUSES),
        or_((FashionBattle.challenger_id == user_id) & (FashionBattle.opponent_id == opponent.id),
            (FashionBattle.challenger_id == opponent.id) & (FashionBattle.opponent_id == user_id))).limit(1))).first()
    if clash:
        raise Conflict("You already have an open battle with this user", code="battle_exists")
    communities.check_text(body.theme)
    post_id, outfit_id, image_url = await resolve_entry_source(session, user_id, body.entry)
    b = FashionBattle(challenger_id=user_id, opponent_id=opponent.id, theme=body.theme, status="pending",
                      duration_hours=body.duration_hours, community_id=body.community_id, entry_a_post_id=post_id,
                      entry_a_outfit_id=outfit_id, entry_a_image_url=image_url)
    session.add(b)
    await session.flush()
    await session.refresh(b)
    await notify(session, user_id=opponent.id, type="battle", actor_id=user_id,
                 title=f"You've been challenged to a style battle: {b.theme}", data={"battle_id": b.id})
    return b


async def accept(session: AsyncSession, user_id: int, battle_id: int, entry: EntrySource) -> FashionBattle:
    b = await _get(session, battle_id, lock=True)
    if b.opponent_id != user_id:
        raise Forbidden("Only the invited opponent can accept", code="not_opponent")
    if b.status != "pending":
        raise Conflict(f"This battle is {b.status}", code="battle_not_pending")
    post_id, outfit_id, image_url = await resolve_entry_source(session, user_id, entry)
    now = utcnow()
    b.entry_b_post_id, b.entry_b_outfit_id, b.entry_b_image_url = post_id, outfit_id, image_url
    b.status, b.starts_at, b.ends_at = "active", now, now + timedelta(hours=b.duration_hours)
    await session.flush()
    await notify(session, user_id=b.challenger_id, type="battle", actor_id=user_id,
                 title=f"Your battle '{b.theme}' is live!", data={"battle_id": b.id})
    return b


async def decline(session: AsyncSession, user_id: int, battle_id: int) -> FashionBattle:
    b = await _get(session, battle_id, lock=True)
    if b.opponent_id != user_id:
        raise Forbidden("Only the invited opponent can decline", code="not_opponent")
    if b.status != "pending":
        raise Conflict(f"This battle is {b.status}", code="battle_not_pending")
    b.status = "declined"
    await session.flush()
    await notify(session, user_id=b.challenger_id, type="battle", actor_id=user_id,
                 title=f"Your battle invite '{b.theme}' was declined", data={"battle_id": b.id})
    return b


async def cancel(session: AsyncSession, user_id: int, battle_id: int) -> FashionBattle:
    b = await _get(session, battle_id, lock=True)
    if b.challenger_id != user_id:
        raise Forbidden("Only the challenger can cancel", code="not_challenger")
    if b.status != "pending":
        raise Conflict("Only pending battles can be cancelled", code="battle_not_pending")
    b.status = "cancelled"
    await session.flush()
    return b


async def _finish(session: AsyncSession, b: FashionBattle, now: datetime) -> None:
    b.status, b.closed_at = "closed", now
    if b.votes_a != b.votes_b:
        b.winner_id = b.challenger_id if b.votes_a > b.votes_b else b.opponent_id
    await session.flush()
    score = f"{b.votes_a}–{b.votes_b}"
    for uid in (b.challenger_id, b.opponent_id):
        if b.winner_id is None:
            title = f"Battle '{b.theme}' ended in a draw ({score})"
        elif uid == b.winner_id:
            title = f"You won the battle '{b.theme}' ({score})!"
        else:
            title = f"Battle '{b.theme}' is over ({score})"
        await notify(session, user_id=uid, type="battle", title=title,
                     data={"battle_id": b.id, "winner_id": b.winner_id})
    if b.winner_id is not None:
        await gamification.award_points(session, b.winner_id, "battle_win", community_id=b.community_id)
        await badges.check_and_award_badges(session, b.winner_id)


async def close_due_battles(session: AsyncSession, now: datetime | None = None) -> int:
    """Scheduler: close active battles past ends_at (winner, points, badge, notifications) and cancel stale
    invitations. Returns the number of battles closed."""
    now = now or utcnow()
    due = (await session.execute(select(FashionBattle).where(
        FashionBattle.status == "active", FashionBattle.ends_at <= now
    ).order_by(FashionBattle.id).with_for_update(skip_locked=True))).scalars().all()
    for b in due:
        await _finish(session, b, now)
    expiry = int(await get_setting(session, "battles.pending_expiry_hours"))
    stale = (await session.execute(select(FashionBattle).where(
        FashionBattle.status == "pending", FashionBattle.created_at <= now - timedelta(hours=expiry)
    ).with_for_update(skip_locked=True))).scalars().all()
    for b in stale:
        b.status = "cancelled"
        await notify(session, user_id=b.challenger_id, type="battle",
                     title=f"Your battle invite '{b.theme}' expired", data={"battle_id": b.id})
    await session.flush()
    return len(due)


# ------------------------------------------------------------------ voting
async def vote(session: AsyncSession, voter: User, battle_id: int, side: str) -> FashionBattle:
    limit = int(await get_setting(session, "battles.max_votes_per_hour"))
    await hit(f"battle_vote:{voter.id}", limit=limit, window_seconds=3600)
    b = await _get(session, battle_id, lock=True)
    await _check_visible(session, b, voter.id)
    if voter.id in (b.challenger_id, b.opponent_id):
        raise Forbidden("Players cannot vote in their own battle", code="participant")
    if b.status != "active" or b.ends_at is None or b.ends_at <= utcnow():
        raise Conflict("Voting is closed for this battle", code="voting_closed")
    if await session.get(BattleVote, (b.id, voter.id)) is not None:
        raise Conflict("You have already voted in this battle; votes cannot be changed", code="already_voted")
    counted, reason = await vote_eligibility(session, voter, [b.challenger_id, b.opponent_id])
    session.add(BattleVote(battle_id=b.id, user_id=voter.id, side=side, counted=counted))
    if counted:
        if side == "a":
            b.votes_a += 1
        else:
            b.votes_b += 1
    else:
        log.info("battle_vote_not_counted", battle_id=b.id, voter_id=voter.id, reason=reason)
    await session.flush()
    if counted:
        await gamification.award_points(session, voter.id, "battle_vote", community_id=b.community_id)
        await badges.check_and_award_badges(session, voter.id)
    return b


# ------------------------------------------------------------------ queries
async def get(session: AsyncSession, battle_id: int, viewer_id: int | None) -> FashionBattle:
    b = await _get(session, battle_id)
    await _check_visible(session, b, viewer_id)
    return b


async def list_battles(session: AsyncSession, page: PaginationParams, *, filter_: str, viewer_id: int | None
                       ) -> Page[BattleOut]:
    public_or_none = or_(FashionBattle.community_id.is_(None), FashionBattle.community_id.in_(
        select(Community.id).where(Community.visibility == "public", Community.deleted_at.is_(None))))
    stmt = select(FashionBattle)
    if filter_ == "active":
        stmt = stmt.where(FashionBattle.status == "active", public_or_none)
        order = (FashionBattle.ends_at.asc(), FashionBattle.id)
    elif filter_ == "trending":
        since = utcnow() - timedelta(days=7)
        stmt = stmt.where(FashionBattle.status.in_(("active", "closed")), FashionBattle.starts_at >= since,
                          public_or_none)
        order = ((FashionBattle.votes_a + FashionBattle.votes_b).desc(), FashionBattle.id.desc())
    elif filter_ == "closed":
        stmt = stmt.where(FashionBattle.status == "closed", public_or_none)
        order = (FashionBattle.closed_at.desc(), FashionBattle.id.desc())
    elif filter_ == "mine":
        if viewer_id is None:
            raise BadRequest("Sign in to see your battles")
        stmt = stmt.where(or_(FashionBattle.challenger_id == viewer_id, FashionBattle.opponent_id == viewer_id))
        order = (FashionBattle.created_at.desc(), FashionBattle.id.desc())
    else:
        raise BadRequest("filter must be active, trending, closed or mine")
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = list((await session.execute(stmt.order_by(*order).limit(page.limit).offset(page.offset))).scalars())
    return Page[BattleOut](items=await battles_out(session, rows, viewer_id), total=total, limit=page.limit,
                           offset=page.offset)


async def user_history(session: AsyncSession, user_id: int, page: PaginationParams, viewer_id: int | None
                       ) -> Page[BattleOut]:
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise NotFound("User not found")
    if viewer_id is not None and viewer_id != user_id and await is_blocked_between(session, viewer_id, user_id):
        raise NotFound("User not found")
    stmt = select(FashionBattle).where(or_(FashionBattle.challenger_id == user_id, FashionBattle.opponent_id == user_id),
                                       FashionBattle.status.in_(("active", "closed")))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = list((await session.execute(stmt.order_by(FashionBattle.starts_at.desc(), FashionBattle.id.desc())
                                       .limit(page.limit).offset(page.offset))).scalars())
    return Page[BattleOut](items=await battles_out(session, rows, viewer_id), total=total, limit=page.limit,
                           offset=page.offset)
