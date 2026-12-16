"""Fashion challenges: creation (global by admins, community by its moderators, optionally brand-sponsored),
time-driven lifecycle upcoming → open → voting → closed, entries, anti-abuse voting and results.

Vote integrity: each user votes at most once per entry and at most `challenges.max_votes_per_user` times
per challenge; votes on own entries are refused; votes from accounts that are unverified, younger than
`votes.min_account_age_hours`, or blocked by the entrant are stored with counted=false and never tallied.
There is no paid voting.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.business import BrandProfile
from app.db.models.challenges import CHALLENGE_STATUSES, ChallengeEntry, ChallengeVote, FashionChallenge
from app.db.models.communities import Community
from app.db.models.identity import BlockedUser, User
from app.db.models.outfits import Outfit
from app.schemas.challenges import (
    ChallengeCreate,
    ChallengeLeaderboardRow,
    ChallengeOut,
    ChallengeVoteOut,
    EntryCreate,
    EntryOut,
    EntrySource,
    MyChallengeEntry,
    SponsorOut,
)
from app.schemas.common import Page, PaginationParams
from app.services import badges, communities, gamification, tenancy
from app.services.audit import audit
from app.services.leaderboards import load_user_summaries
from app.services.notifications import notify
from app.services.outfits import require_own_media_url
from app.services.platform_settings import get_setting

log = get_logger(__name__)

ADMIN_PERMISSION = "admin:settings"
WINNER_PLACES = 3


# ------------------------------------------------------------------ shared: entries & vote eligibility
async def resolve_entry_source(session: AsyncSession, user_id: int, src: EntrySource) -> tuple[int | None, int | None,
                                                                                                str | None]:
    """Validate that what is entered belongs to the user. Returns (post_id, outfit_id, image_url)."""
    image_url = src.image_url
    if image_url:
        require_own_media_url(image_url, user_id)
    if src.outfit_id is not None:
        outfit = (await session.execute(select(Outfit).where(Outfit.id == src.outfit_id, Outfit.owner_id == user_id,
                                                             Outfit.deleted_at.is_(None)))).scalar_one_or_none()
        if outfit is None:
            raise NotFound("Outfit not found")
        image_url = image_url or outfit.cover_url
        if not image_url:
            raise BadRequest("Add a cover image to the outfit before entering it", code="outfit_without_cover")
    if src.post_id is not None:
        await communities.require_own_post(session, user_id, src.post_id)
    return src.post_id, src.outfit_id, image_url


async def vote_eligibility(session: AsyncSession, voter: User, owner_ids: list[int]) -> tuple[bool, str | None]:
    """Whether a vote should count. Ineligible votes are still recorded (counted=false)."""
    if voter.email_verified_at is None:
        return False, "email_unverified"
    min_age = int(await get_setting(session, "votes.min_account_age_hours"))
    if voter.created_at > utcnow() - timedelta(hours=min_age):
        return False, "account_too_new"
    blocked = (await session.execute(select(BlockedUser.blocker_id).where(
        BlockedUser.blocker_id.in_(owner_ids), BlockedUser.blocked_id == voter.id).limit(1))).first()
    if blocked is not None:
        return False, "blocked"
    return True, None


async def _advisory_lock(session: AsyncSession, key: str) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))


# ------------------------------------------------------------------ serialisation
async def challenges_out(session: AsyncSession, rows: list[FashionChallenge], viewer_id: int | None
                         ) -> list[ChallengeOut]:
    brand_ids = {c.sponsor_brand_id for c in rows if c.sponsor_brand_id}
    brands = {b.id: b for b in (await session.execute(select(BrandProfile).where(BrandProfile.id.in_(brand_ids))))
              .scalars()} if brand_ids else {}
    mine: dict[int, int] = {}
    used: dict[int, int] = {}
    max_votes = int(await get_setting(session, "challenges.max_votes_per_user"))
    if viewer_id is not None and rows:
        ids = [c.id for c in rows]
        mine = dict((await session.execute(select(ChallengeEntry.challenge_id, ChallengeEntry.id).where(
            ChallengeEntry.challenge_id.in_(ids), ChallengeEntry.user_id == viewer_id))).all())
        used = dict((await session.execute(select(ChallengeVote.challenge_id, func.count()).where(
            ChallengeVote.challenge_id.in_(ids), ChallengeVote.user_id == viewer_id)
            .group_by(ChallengeVote.challenge_id))).all())
    out = []
    for c in rows:
        brand = brands.get(c.sponsor_brand_id) if c.sponsor_brand_id else None
        sponsor = SponsorOut(id=brand.id, name=brand.name, slug=brand.slug, logo_url=brand.logo_url) if brand else None
        out.append(ChallengeOut(
            id=c.id, title=c.title, description=c.description, theme=c.theme, cadence=c.cadence,
            community_id=c.community_id, is_sponsored=sponsor is not None, sponsor=sponsor,
            sponsor_label=f"Sponsored by {sponsor.name}" if sponsor else None, prize_description=c.prize_description,
            cover_url=c.cover_url, starts_at=c.starts_at, ends_at=c.ends_at, voting_ends_at=c.voting_ends_at,
            status=c.status, entries_count=c.entries_count, created_by=c.created_by, created_at=c.created_at,
            my_entry_id=mine.get(c.id), my_votes_used=used.get(c.id, 0) if viewer_id is not None else None,
            max_votes_per_user=max_votes,
        ))
    return out


async def challenge_out(session: AsyncSession, c: FashionChallenge, viewer_id: int | None) -> ChallengeOut:
    return (await challenges_out(session, [c], viewer_id))[0]


async def entries_out(session: AsyncSession, entries: list[ChallengeEntry], viewer_id: int | None) -> list[EntryOut]:
    users = await load_user_summaries(session, [e.user_id for e in entries])
    voted: set[int] = set()
    if viewer_id is not None and entries:
        voted = set((await session.execute(select(ChallengeVote.entry_id).where(
            ChallengeVote.user_id == viewer_id, ChallengeVote.entry_id.in_([e.id for e in entries])))).scalars())
    return [EntryOut(id=e.id, challenge_id=e.challenge_id, user=users[e.user_id], post_id=e.post_id,
                     outfit_id=e.outfit_id, image_url=e.image_url, caption=e.caption, votes_count=e.votes_count,
                     rank=e.rank, created_at=e.created_at,
                     voted_by_me=(e.id in voted) if viewer_id is not None else None)
            for e in entries if e.user_id in users]


# ------------------------------------------------------------------ lifecycle
def status_at(c: FashionChallenge, now: datetime) -> str:
    if now < c.starts_at:
        return "upcoming"
    if now < c.ends_at:
        return "open"
    if now < c.voting_ends_at:
        return "voting"
    return "closed"


async def _close(session: AsyncSession, c: FashionChallenge, now: datetime) -> None:
    entries = (await session.execute(select(ChallengeEntry).where(ChallengeEntry.challenge_id == c.id)
                                     .order_by(ChallengeEntry.votes_count.desc(), ChallengeEntry.created_at,
                                               ChallengeEntry.id).with_for_update())).scalars().all()
    rank = 0
    prev_votes = None
    for idx, e in enumerate(entries, start=1):
        # Ties on votes share a rank (standard competition ranking: 1, 2, 2, 4); earlier entries list first.
        if e.votes_count != prev_votes:
            rank = idx
            prev_votes = e.votes_count
        e.rank = rank
    c.status, c.closed_at = "closed", now
    await session.flush()
    for e in entries:
        place = e.rank if e.rank is not None and e.rank <= WINNER_PLACES and e.votes_count > 0 else None
        if place is not None:
            await gamification.award_points(session, e.user_id, "challenge_winner",
                                            multiplier=WINNER_PLACES + 1 - place, community_id=c.community_id)
            title = (f"You won '{c.title}'!" if place == 1 else f"You placed #{place} in '{c.title}'")
        else:
            title = f"Results are in for '{c.title}'"
        await notify(session, user_id=e.user_id, type="challenge", title=title,
                     body=f"Your entry finished #{e.rank} with {e.votes_count} votes.",
                     data={"challenge_id": c.id, "entry_id": e.id, "rank": e.rank})
        if place == 1:
            await badges.check_and_award_badges(session, e.user_id)


async def sync_challenge(session: AsyncSession, c: FashionChallenge, now: datetime | None = None) -> FashionChallenge:
    """Bring a (row-locked) challenge's status in line with the clock, closing it if voting has ended."""
    now = now or utcnow()
    target = status_at(c, now)
    # Never move backwards (e.g. an admin-run advance with a later clock than this request's).
    if CHALLENGE_STATUSES.index(target) <= CHALLENGE_STATUSES.index(c.status):
        return c
    if target == "closed":
        await _close(session, c, now)
    else:
        c.status = target
        await session.flush()
    return c


async def advance_challenges(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Scheduler: move due challenges along their lifecycle. Returns counts of challenges per new status."""
    now = now or utcnow()
    due = (await session.execute(select(FashionChallenge).where(or_(
        (FashionChallenge.status == "upcoming") & (FashionChallenge.starts_at <= now),
        (FashionChallenge.status == "open") & (FashionChallenge.ends_at <= now),
        (FashionChallenge.status == "voting") & (FashionChallenge.voting_ends_at <= now),
    )).order_by(FashionChallenge.id).with_for_update(skip_locked=True))).scalars().all()
    counts: dict[str, int] = {}
    for c in due:
        await sync_challenge(session, c, now)
        counts[c.status] = counts.get(c.status, 0) + 1
    return counts


async def _locked_challenge(session: AsyncSession, challenge_id: int) -> FashionChallenge:
    c = (await session.execute(select(FashionChallenge).where(FashionChallenge.id == challenge_id)
                               .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if c is None:
        raise NotFound("Challenge not found")
    return await sync_challenge(session, c)


async def _visible(session: AsyncSession, c: FashionChallenge, viewer_id: int | None) -> None:
    if c.community_id is not None:
        community = await communities.get_community(session, c.community_id)
        await communities.require_read(session, community, viewer_id)


# ------------------------------------------------------------------ CRUD
async def create_challenge(session: AsyncSession, user_id: int, perms: set[str], body: ChallengeCreate
                           ) -> FashionChallenge:
    is_admin = ADMIN_PERMISSION in perms
    if body.community_id is not None:
        community = await communities.get_community(session, body.community_id)
        if not is_admin:
            await communities.require_moderator(session, community, user_id)
    elif not is_admin:
        raise Forbidden("Only administrators can create platform-wide challenges", code="not_admin")
    if body.sponsor_brand_id is not None:
        if is_admin:
            await tenancy.get_brand_or_404(session, body.sponsor_brand_id)
        else:
            await tenancy.require_brand_access(session, user_id, body.sponsor_brand_id, min_role="manager")
    communities.check_text(body.title, body.description, body.theme, body.prize_description)
    if body.cover_url:
        require_own_media_url(body.cover_url, user_id)
    now = utcnow()
    if body.voting_ends_at <= now:
        raise BadRequest("The challenge would already be over")
    c = FashionChallenge(**body.model_dump(), created_by=user_id, status="upcoming")
    c.status = status_at(c, now)
    session.add(c)
    await session.flush()
    await session.refresh(c)
    if is_admin:
        await audit(session, actor_id=user_id, action="challenge.create", entity_type="fashion_challenge",
                    entity_id=c.id, after={"title": c.title, "sponsor_brand_id": c.sponsor_brand_id,
                                           "community_id": c.community_id})
    return c


async def list_challenges(session: AsyncSession, page: PaginationParams, *, status: str | None = None,
                          community_id: int | None = None, sponsored: bool | None = None,
                          viewer_id: int | None = None) -> Page[ChallengeOut]:
    stmt = select(FashionChallenge)
    if status:
        stmt = stmt.where(FashionChallenge.status == status)
    if community_id is not None:
        community = await communities.get_community(session, community_id)
        await communities.require_read(session, community, viewer_id)
        stmt = stmt.where(FashionChallenge.community_id == community_id)
    else:
        # Global listing: platform challenges plus those of public communities.
        public = select(Community.id).where(Community.visibility == "public", Community.deleted_at.is_(None))
        stmt = stmt.where(or_(FashionChallenge.community_id.is_(None), FashionChallenge.community_id.in_(public)))
    if sponsored is not None:
        stmt = stmt.where(FashionChallenge.sponsor_brand_id.is_not(None) if sponsored
                          else FashionChallenge.sponsor_brand_id.is_(None))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = list((await session.execute(stmt.order_by(FashionChallenge.starts_at.desc(), FashionChallenge.id.desc())
                                       .limit(page.limit).offset(page.offset))).scalars())
    return Page[ChallengeOut](items=await challenges_out(session, rows, viewer_id), total=total, limit=page.limit,
                              offset=page.offset)


async def get_challenge(session: AsyncSession, challenge_id: int, viewer_id: int | None) -> FashionChallenge:
    c = await _locked_challenge(session, challenge_id)
    await _visible(session, c, viewer_id)
    return c


# ------------------------------------------------------------------ entries
async def enter(session: AsyncSession, user_id: int, challenge_id: int, body: EntryCreate) -> ChallengeEntry:
    c = await _locked_challenge(session, challenge_id)
    await _visible(session, c, user_id)
    if c.status != "open":
        raise Conflict(f"This challenge is {c.status}; entries are closed", code="challenge_not_open")
    if c.community_id is not None:
        await communities.require_active_member(session, await communities.get_community(session, c.community_id),
                                                user_id)
    existing = (await session.execute(select(ChallengeEntry.id).where(
        ChallengeEntry.challenge_id == c.id, ChallengeEntry.user_id == user_id))).first()
    if existing:
        raise Conflict("You have already entered this challenge", code="already_entered")
    communities.check_text(body.caption)
    post_id, outfit_id, image_url = await resolve_entry_source(session, user_id, body)
    entry = ChallengeEntry(challenge_id=c.id, user_id=user_id, post_id=post_id, outfit_id=outfit_id,
                           image_url=image_url, caption=body.caption)
    session.add(entry)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise Conflict("You have already entered this challenge", code="already_entered") from exc
    c.entries_count += 1
    await session.flush()
    await session.refresh(entry)
    await gamification.award_points(session, user_id, "challenge_entry", community_id=c.community_id)
    return entry


async def list_entries(session: AsyncSession, challenge_id: int, viewer_id: int | None, page: PaginationParams
                       ) -> Page[EntryOut]:
    c = await get_challenge(session, challenge_id, viewer_id)
    stmt = select(ChallengeEntry).where(ChallengeEntry.challenge_id == c.id)
    if c.status == "closed":
        order = (ChallengeEntry.rank.asc().nulls_last(), ChallengeEntry.id)
    elif c.status == "voting":
        # Stable per-viewer shuffle: every voter sees a different but consistent order (no position bias).
        seed = f":{c.id}:{viewer_id or 0}"
        order = (func.md5(func.concat(ChallengeEntry.id, seed)), ChallengeEntry.id)
    else:
        order = (ChallengeEntry.created_at.desc(), ChallengeEntry.id.desc())
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = list((await session.execute(stmt.order_by(*order).limit(page.limit).offset(page.offset))).scalars())
    return Page[EntryOut](items=await entries_out(session, rows, viewer_id), total=total, limit=page.limit,
                          offset=page.offset)


async def _entry_for_vote(session: AsyncSession, entry_id: int) -> tuple[ChallengeEntry, FashionChallenge]:
    entry = await session.get(ChallengeEntry, entry_id)
    if entry is None:
        raise NotFound("Entry not found")
    c = await _locked_challenge(session, entry.challenge_id)
    entry = (await session.execute(select(ChallengeEntry).where(ChallengeEntry.id == entry_id)
                                   .with_for_update().execution_options(populate_existing=True))).scalar_one()
    return entry, c


async def vote(session: AsyncSession, voter: User, entry_id: int) -> ChallengeVoteOut:
    entry, c = await _entry_for_vote(session, entry_id)
    await _visible(session, c, voter.id)
    if c.status != "voting":
        raise Conflict("Voting is not open for this challenge", code="voting_closed")
    if entry.user_id == voter.id:
        raise Forbidden("You cannot vote for your own entry", code="own_entry")
    await _advisory_lock(session, f"challenge-vote:{c.id}:{voter.id}")
    if await session.get(ChallengeVote, (entry.id, voter.id)) is not None:
        raise Conflict("You already voted for this entry", code="already_voted")
    max_votes = int(await get_setting(session, "challenges.max_votes_per_user"))
    used = (await session.execute(select(func.count()).select_from(ChallengeVote).where(
        ChallengeVote.challenge_id == c.id, ChallengeVote.user_id == voter.id))).scalar_one()
    if used >= max_votes:
        raise Conflict(f"You can vote for at most {max_votes} entries in this challenge", code="vote_limit_reached")
    counted, reason = await vote_eligibility(session, voter, [entry.user_id])
    session.add(ChallengeVote(entry_id=entry.id, user_id=voter.id, challenge_id=c.id, counted=counted))
    if counted:
        entry.votes_count += 1
    else:
        log.info("challenge_vote_not_counted", entry_id=entry.id, voter_id=voter.id, reason=reason)
    await session.flush()
    if counted:
        await badges.check_and_award_badges(session, voter.id)
    return ChallengeVoteOut(entry_id=entry.id, counted=counted, votes_count=entry.votes_count,
                            votes_remaining=max_votes - used - 1)


async def unvote(session: AsyncSession, voter_id: int, entry_id: int) -> None:
    entry, c = await _entry_for_vote(session, entry_id)
    if c.status != "voting":
        raise Conflict("Voting is not open for this challenge", code="voting_closed")
    existing = await session.get(ChallengeVote, (entry.id, voter_id))
    if existing is None:
        raise NotFound("You have not voted for this entry")
    if existing.counted:
        entry.votes_count = max(0, entry.votes_count - 1)
    await session.delete(existing)
    await session.flush()


async def leaderboard(session: AsyncSession, challenge_id: int, viewer_id: int | None, *, limit: int = 20
                      ) -> list[ChallengeLeaderboardRow]:
    c = await get_challenge(session, challenge_id, viewer_id)
    rows = (await session.execute(select(ChallengeEntry).where(ChallengeEntry.challenge_id == c.id)
                                  .order_by(ChallengeEntry.votes_count.desc(), ChallengeEntry.created_at,
                                            ChallengeEntry.id).limit(limit))).scalars().all()
    users = await load_user_summaries(session, [e.user_id for e in rows])
    out = []
    rank, prev = 0, None
    for idx, e in enumerate(rows, start=1):
        if e.votes_count != prev:
            rank, prev = idx, e.votes_count
        out.append(ChallengeLeaderboardRow(rank=e.rank if e.rank is not None else rank, entry_id=e.id,
                                           user=users[e.user_id], image_url=e.image_url, votes_count=e.votes_count))
    return out


async def my_history(session: AsyncSession, user_id: int, page: PaginationParams) -> Page[MyChallengeEntry]:
    stmt = select(ChallengeEntry).where(ChallengeEntry.user_id == user_id)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    entries = list((await session.execute(stmt.order_by(ChallengeEntry.created_at.desc(), ChallengeEntry.id.desc())
                                          .limit(page.limit).offset(page.offset))).scalars())
    chals = {c.id: c for c in (await session.execute(select(FashionChallenge).where(
        FashionChallenge.id.in_({e.challenge_id for e in entries})))).scalars()} if entries else {}
    c_out = {c.id: c for c in await challenges_out(session, list(chals.values()), user_id)}
    e_out = await entries_out(session, entries, user_id)
    return Page[MyChallengeEntry](items=[MyChallengeEntry(entry=eo, challenge=c_out[eo.challenge_id]) for eo in e_out],
                                  total=total, limit=page.limit, offset=page.offset)
