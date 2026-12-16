"""Fashion communities.

Access model:
  * Public communities: anyone can read; posting (threads, comments, votes, ratings, RSVPs) needs active
    membership. Private communities: only active members (and platform moderators) can read; joining
    goes through a join request approved by the owner or a moderator.
  * Owner: edits everything, promotes/demotes moderators, cannot leave (delete instead).
    Moderators: approve requests, ban/unban members (not other moderators), manage rules/events,
    pin/lock/remove threads and comments. Platform staff with `moderation:act` act as moderators.
  * Banned users cannot rejoin until unbanned. Blocked users' content is hidden from each other.
"""

from __future__ import annotations

import re
import unicodedata

from fastapi import UploadFile
from sqlalchemy import and_, case, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.communities import (
    Community,
    CommunityComment,
    CommunityEvent,
    CommunityEventRsvp,
    CommunityJoinRequest,
    CommunityMember,
    CommunityPoll,
    CommunityPollOption,
    CommunityPollVote,
    CommunityRule,
    CommunityThread,
    CommunityThreadRating,
)
from app.db.models.identity import BlockedUser, UserPreferences
from app.integrations import storage
from app.schemas.common import Page, PaginationParams
from app.schemas.communities import (
    CommentCreate,
    CommentOut,
    CommunityCreate,
    CommunityDetail,
    CommunityOut,
    CommunityUpdate,
    EventCreate,
    EventOut,
    EventUpdate,
    JoinRequestOut,
    JoinResult,
    MediaOut,
    MemberOut,
    MembershipOut,
    PollOptionOut,
    PollOut,
    RatingOut,
    RuleIn,
    RuleOut,
    RuleUpdate,
    ThreadCreate,
    ThreadOut,
    ThreadUpdate,
)
from app.services import badges, gamification, registries
from app.services.leaderboards import load_user_summaries
from app.services.notifications import notify
from app.services.outfits import require_own_media_url
from app.services.text_moderation import moderate_text

log = get_logger(__name__)

MOD_ROLES = ("owner", "moderator")
STAFF_PERMISSION = "moderation:act"


# ------------------------------------------------------------------ shared checks
def check_text(*texts: str | None) -> None:
    for t in texts:
        if not t:
            continue
        verdict = moderate_text(t)
        if not verdict.allowed:
            raise BadRequest("This content violates community guidelines", code="content_blocked",
                             details={"reasons": verdict.reasons})
        if verdict.action == "flag":
            log.info("community_text_flagged", reasons=verdict.reasons)


async def require_own_post(session: AsyncSession, user_id: int, post_id: int) -> None:
    """Ownership of a feed post, via the social module's registered moderation target."""
    target = registries.MODERATION_TARGETS.get("post")
    if target is None:
        raise BadRequest("Posts cannot be referenced yet", code="posts_unavailable")
    owner = await target.owner_of(session, post_id)
    if owner is None:
        raise NotFound("Post not found")
    if owner != user_id:
        raise Forbidden("You can only use your own posts", code="post_not_owned")


async def get_community(session: AsyncSession, community_id: int, *, lock: bool = False) -> Community:
    stmt = select(Community).where(Community.id == community_id, Community.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    community = (await session.execute(stmt)).scalar_one_or_none()
    if community is None:
        raise NotFound("Community not found")
    return community


async def get_member(session: AsyncSession, community_id: int, user_id: int | None) -> CommunityMember | None:
    if user_id is None:
        return None
    return await session.get(CommunityMember, (community_id, user_id))


async def is_moderator(session: AsyncSession, community_id: int, user_id: int, *, staff: bool = False) -> bool:
    if staff:
        return True
    m = await get_member(session, community_id, user_id)
    return m is not None and m.status == "active" and m.role in MOD_ROLES


async def require_moderator(session: AsyncSession, community: Community, user_id: int, *, staff: bool = False) -> None:
    if not await is_moderator(session, community.id, user_id, staff=staff):
        raise Forbidden("Only community moderators can do this", code="not_moderator")


async def require_owner(community: Community, user_id: int) -> None:
    if community.owner_id != user_id:
        raise Forbidden("Only the community owner can do this", code="not_owner")


async def require_active_member(session: AsyncSession, community: Community, user_id: int) -> CommunityMember:
    m = await get_member(session, community.id, user_id)
    if m is None:
        raise Forbidden("Join this community to participate", code="not_member")
    if m.status == "banned":
        raise Forbidden("You are banned from this community", code="banned")
    return m


async def can_read(session: AsyncSession, community: Community, user_id: int | None, *, staff: bool = False) -> bool:
    if community.visibility == "public" or staff:
        if user_id is not None and community.visibility == "public":
            m = await get_member(session, community.id, user_id)
            return m is None or m.status != "banned"
        return True
    m = await get_member(session, community.id, user_id)
    return m is not None and m.status == "active"


async def require_read(session: AsyncSession, community: Community, user_id: int | None, *,
                       staff: bool = False) -> None:
    if not await can_read(session, community, user_id, staff=staff):
        raise Forbidden("This community is private. Join to see its content.", code="private_community")


def _blocked_ids_subquery(viewer_id: int):
    return select(BlockedUser.blocked_id).where(BlockedUser.blocker_id == viewer_id).union(
        select(BlockedUser.blocker_id).where(BlockedUser.blocked_id == viewer_id))


# ------------------------------------------------------------------ communities
def slugify(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return (text or "community")[:50].strip("-")


async def _slug_taken(session: AsyncSession, slug: str) -> bool:
    return (await session.execute(select(Community.id).where(Community.slug == slug))).first() is not None


async def _membership_out(session: AsyncSession, community_id: int, user_id: int | None) -> MembershipOut | None:
    if user_id is None:
        return None
    m = await get_member(session, community_id, user_id)
    if m is not None:
        return MembershipOut(status="member" if m.status == "active" else "banned", role=m.role)
    pending = (await session.execute(select(CommunityJoinRequest.id).where(
        CommunityJoinRequest.community_id == community_id, CommunityJoinRequest.user_id == user_id,
        CommunityJoinRequest.status == "pending"))).first()
    return MembershipOut(status="requested" if pending else "none")


async def community_out(session: AsyncSession, c: Community, viewer_id: int | None) -> CommunityOut:
    return CommunityOut(id=c.id, slug=c.slug, name=c.name, description=c.description, category=c.category,
                        cover_url=c.cover_url, visibility=c.visibility, owner_id=c.owner_id,
                        members_count=c.members_count, posts_count=c.posts_count, created_at=c.created_at,
                        membership=await _membership_out(session, c.id, viewer_id))


async def community_detail(session: AsyncSession, c: Community, viewer_id: int | None) -> CommunityDetail:
    base = await community_out(session, c, viewer_id)
    rules = await list_rules(session, c)
    owner = (await load_user_summaries(session, [c.owner_id])).get(c.owner_id)
    return CommunityDetail(**base.model_dump(), rules_text=c.rules_text, rules=rules, owner=owner)


async def create_community(session: AsyncSession, user_id: int, body: CommunityCreate) -> Community:
    check_text(body.name, body.description, body.rules_text)
    if body.cover_url:
        require_own_media_url(body.cover_url, user_id)
    if body.slug:
        if await _slug_taken(session, body.slug):
            raise Conflict("This community URL is taken", code="slug_taken")
        slug = body.slug
    else:
        base = slugify(body.name)
        slug, n = base, 1
        while await _slug_taken(session, slug):
            n += 1
            slug = f"{base}-{n}"
    community = Community(slug=slug, name=body.name, description=body.description, category=body.category,
                          cover_url=body.cover_url, visibility=body.visibility, owner_id=user_id, members_count=1,
                          posts_count=0, rules_text=body.rules_text)
    session.add(community)
    await session.flush()
    session.add(CommunityMember(community_id=community.id, user_id=user_id, role="owner", status="active"))
    await session.flush()
    await session.refresh(community)
    return community


async def update_community(session: AsyncSession, user_id: int, community_id: int, body: CommunityUpdate, *,
                           staff: bool = False) -> Community:
    community = await get_community(session, community_id, lock=True)
    changes = body.model_dump(exclude_unset=True)
    owner_only = {"name", "visibility"} & set(changes)
    if owner_only and community.owner_id != user_id and not staff:
        raise Forbidden("Only the owner can rename the community or change its visibility", code="not_owner")
    await require_moderator(session, community, user_id, staff=staff)
    for key in ("name", "visibility"):
        if key in changes and changes[key] is None:
            raise BadRequest(f"'{key}' cannot be null")
    check_text(changes.get("name"), changes.get("description"), changes.get("rules_text"))
    if changes.get("cover_url"):
        require_own_media_url(changes["cover_url"], user_id)
    for k, v in changes.items():
        setattr(community, k, v)
    await session.flush()
    await session.refresh(community)
    return community


async def delete_community(session: AsyncSession, user_id: int, community_id: int, *, staff: bool = False) -> None:
    community = await get_community(session, community_id, lock=True)
    if community.owner_id != user_id and not staff:
        raise Forbidden("Only the owner can delete the community", code="not_owner")
    community.deleted_at = utcnow()
    await session.flush()


async def get_by_slug(session: AsyncSession, slug: str) -> Community:
    community = (await session.execute(select(Community).where(Community.slug == slug.lower(),
                                                               Community.deleted_at.is_(None)))).scalar_one_or_none()
    if community is None:
        raise NotFound("Community not found")
    return community


async def discover(session: AsyncSession, page: PaginationParams, *, q: str | None = None, category: str | None = None,
                   sort: str = "popular", viewer_id: int | None = None) -> Page[CommunityOut]:
    stmt = select(Community).where(Community.deleted_at.is_(None))
    if q:
        pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(Community.name.ilike(pattern, escape="\\"),
                              Community.description.ilike(pattern, escape="\\"),
                              Community.category.ilike(pattern, escape="\\")))
    if category:
        stmt = stmt.where(func.lower(Community.category) == category.strip().lower())
    if sort == "new":
        order = (Community.created_at.desc(), Community.id.desc())
    elif sort == "popular":
        order = (Community.members_count.desc(), Community.posts_count.desc(), Community.id.desc())
    else:
        raise BadRequest("sort must be popular or new")
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(*order).limit(page.limit).offset(page.offset))).scalars().all()
    return Page[CommunityOut](items=[await community_out(session, c, viewer_id) for c in rows], total=total,
                              limit=page.limit, offset=page.offset)


async def recommended(session: AsyncSession, user_id: int, *, limit: int = 10) -> list[CommunityOut]:
    prefs = await session.get(UserPreferences, user_id)
    interests = set()
    if prefs is not None:
        for values in (prefs.fashion_interests, prefs.categories, prefs.style_preferences):
            interests.update(v.strip().lower() for v in values or [] if v.strip())
    joined = select(CommunityMember.community_id).where(CommunityMember.user_id == user_id)
    stmt = select(Community).where(Community.deleted_at.is_(None), Community.id.not_in(joined))
    if interests:
        match = case((func.lower(Community.category).in_(sorted(interests)), 2), else_=0)
        name_match = or_(*[Community.name.ilike(f"%{i}%") for i in sorted(interests)[:20]])
        score = match + case((name_match, 1), else_=0)
        stmt = stmt.order_by(score.desc(), Community.members_count.desc(), Community.id.desc())
    else:
        stmt = stmt.order_by(Community.members_count.desc(), Community.id.desc())
    rows = (await session.execute(stmt.limit(limit))).scalars().all()
    return [await community_out(session, c, user_id) for c in rows]


async def upload_media(user_id: int, upload: UploadFile) -> MediaOut:
    stored = await storage.save_image(upload, folder="community", owner_id=user_id)
    return MediaOut(url=stored.url, width=stored.width, height=stored.height)


# ------------------------------------------------------------------ membership
async def _notify_mods(session: AsyncSession, community: Community, *, title: str, data: dict, actor_id: int) -> None:
    mods = (await session.execute(select(CommunityMember.user_id).where(
        CommunityMember.community_id == community.id, CommunityMember.status == "active",
        CommunityMember.role.in_(MOD_ROLES)))).scalars().all()
    for uid in mods:
        await notify(session, user_id=uid, type="community", title=title, data=data, actor_id=actor_id)


async def _add_member(session: AsyncSession, community: Community, user_id: int) -> None:
    session.add(CommunityMember(community_id=community.id, user_id=user_id, role="member", status="active"))
    await session.execute(update(Community).where(Community.id == community.id)
                          .values(members_count=Community.members_count + 1))
    await session.flush()
    await session.refresh(community)
    await badges.check_and_award_badges(session, community.owner_id)


async def join(session: AsyncSession, user_id: int, community_id: int, message: str | None) -> JoinResult:
    community = await get_community(session, community_id, lock=True)
    m = await get_member(session, community.id, user_id)
    if m is not None:
        if m.status == "banned":
            raise Forbidden("You are banned from this community", code="banned")
        raise Conflict("You are already a member", code="already_member")
    if community.visibility == "public":
        await _add_member(session, community, user_id)
        return JoinResult(status="joined", membership=MembershipOut(status="member", role="member"))
    check_text(message)
    req = (await session.execute(select(CommunityJoinRequest).where(
        CommunityJoinRequest.community_id == community.id, CommunityJoinRequest.user_id == user_id
    ).with_for_update())).scalar_one_or_none()
    if req is not None and req.status == "pending":
        raise Conflict("Your request is already pending", code="request_pending")
    if req is None:
        req = CommunityJoinRequest(community_id=community.id, user_id=user_id, status="pending", message=message)
        session.add(req)
    else:
        req.status, req.message, req.decided_at, req.decided_by_id = "pending", message, None, None
    await session.flush()
    await _notify_mods(session, community, title=f"New request to join {community.name}",
                       data={"community_id": community.id, "request_id": req.id}, actor_id=user_id)
    return JoinResult(status="requested", membership=MembershipOut(status="requested"))


async def leave(session: AsyncSession, user_id: int, community_id: int) -> None:
    community = await get_community(session, community_id, lock=True)
    m = await get_member(session, community.id, user_id)
    if m is None:
        # Withdraw a pending request if there is one.
        res = await session.execute(delete(CommunityJoinRequest).where(
            CommunityJoinRequest.community_id == community.id, CommunityJoinRequest.user_id == user_id,
            CommunityJoinRequest.status == "pending"))
        if res.rowcount == 0:
            raise NotFound("You are not a member of this community")
        return
    if m.role == "owner":
        raise Conflict("The owner cannot leave; delete the community instead", code="owner_cannot_leave")
    if m.status == "banned":
        raise Forbidden("You are banned from this community", code="banned")
    await session.delete(m)
    await session.execute(update(Community).where(Community.id == community.id)
                          .values(members_count=func.greatest(Community.members_count - 1, 0)))
    await session.flush()


async def list_join_requests(session: AsyncSession, user_id: int, community_id: int, *, staff: bool = False
                             ) -> list[JoinRequestOut]:
    community = await get_community(session, community_id)
    await require_moderator(session, community, user_id, staff=staff)
    reqs = (await session.execute(select(CommunityJoinRequest).where(
        CommunityJoinRequest.community_id == community.id, CommunityJoinRequest.status == "pending"
    ).order_by(CommunityJoinRequest.created_at))).scalars().all()
    users = await load_user_summaries(session, [r.user_id for r in reqs])
    return [JoinRequestOut(id=r.id, user=users[r.user_id], status=r.status, message=r.message, created_at=r.created_at)
            for r in reqs if r.user_id in users]


async def decide_join_request(session: AsyncSession, user_id: int, community_id: int, request_id: int, *,
                              approve: bool, staff: bool = False) -> JoinRequestOut:
    community = await get_community(session, community_id, lock=True)
    await require_moderator(session, community, user_id, staff=staff)
    req = (await session.execute(select(CommunityJoinRequest).where(
        CommunityJoinRequest.id == request_id, CommunityJoinRequest.community_id == community.id
    ).with_for_update())).scalar_one_or_none()
    if req is None:
        raise NotFound("Join request not found")
    if req.status != "pending":
        raise Conflict(f"This request was already {req.status}", code="request_decided")
    req.status = "approved" if approve else "rejected"
    req.decided_by_id, req.decided_at = user_id, utcnow()
    if approve:
        existing = await get_member(session, community.id, req.user_id)
        if existing is None:
            await _add_member(session, community, req.user_id)
        elif existing.status == "banned":
            raise Conflict("This user is banned; unban them first", code="user_banned")
    await session.flush()
    await notify(session, user_id=req.user_id, type="community", actor_id=user_id,
                 title=(f"You're in! Welcome to {community.name}" if approve
                        else f"Your request to join {community.name} was declined"),
                 data={"community_id": community.id, "slug": community.slug})
    users = await load_user_summaries(session, [req.user_id])
    return JoinRequestOut(id=req.id, user=users[req.user_id], status=req.status, message=req.message,
                          created_at=req.created_at)


async def list_members(session: AsyncSession, viewer_id: int | None, community_id: int, page: PaginationParams, *,
                       role: str | None = None, include_banned: bool = False, staff: bool = False) -> Page[MemberOut]:
    community = await get_community(session, community_id)
    await require_read(session, community, viewer_id, staff=staff)
    stmt = select(CommunityMember).where(CommunityMember.community_id == community.id)
    if include_banned:
        if viewer_id is None or not await is_moderator(session, community.id, viewer_id, staff=staff):
            raise Forbidden("Only moderators can see banned members", code="not_moderator")
        stmt = stmt.where(CommunityMember.status == "banned")
    else:
        stmt = stmt.where(CommunityMember.status == "active")
    if role:
        stmt = stmt.where(CommunityMember.role == role)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    role_rank = case((CommunityMember.role == "owner", 0), (CommunityMember.role == "moderator", 1), else_=2)
    rows = (await session.execute(stmt.order_by(role_rank, CommunityMember.joined_at, CommunityMember.user_id)
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    users = await load_user_summaries(session, [m.user_id for m in rows])
    return Page[MemberOut](items=[MemberOut(user=users[m.user_id], role=m.role, status=m.status, joined_at=m.joined_at)
                                  for m in rows if m.user_id in users], total=total, limit=page.limit,
                           offset=page.offset)


async def set_member_role(session: AsyncSession, user_id: int, community_id: int, target_id: int, role: str) -> MemberOut:
    community = await get_community(session, community_id, lock=True)
    await require_owner(community, user_id)
    m = await get_member(session, community.id, target_id)
    if m is None or m.status != "active":
        raise NotFound("Member not found")
    if m.role == "owner":
        raise BadRequest("The owner's role cannot be changed")
    m.role = role
    await session.flush()
    if role == "moderator":
        await notify(session, user_id=target_id, type="community", actor_id=user_id,
                     title=f"You are now a moderator of {community.name}", data={"community_id": community.id})
    users = await load_user_summaries(session, [target_id])
    return MemberOut(user=users[target_id], role=m.role, status=m.status, joined_at=m.joined_at)


async def ban_member(session: AsyncSession, user_id: int, community_id: int, target_id: int, reason: str | None, *,
                     staff: bool = False) -> None:
    community = await get_community(session, community_id, lock=True)
    await require_moderator(session, community, user_id, staff=staff)
    if target_id == community.owner_id:
        raise Forbidden("The owner cannot be banned")
    if target_id == user_id:
        raise BadRequest("You cannot ban yourself")
    m = await get_member(session, community.id, target_id)
    if m is not None and m.role == "moderator" and community.owner_id != user_id and not staff:
        raise Forbidden("Only the owner can ban a moderator", code="not_owner")
    if m is not None and m.status == "banned":
        raise Conflict("Already banned", code="already_banned")
    if m is None:
        # Pre-emptive ban (e.g. a spammer who left): keeps them out.
        session.add(CommunityMember(community_id=community.id, user_id=target_id, role="member", status="banned",
                                    banned_reason=reason))
    else:
        m.status, m.role, m.banned_reason = "banned", "member", reason
        await session.execute(update(Community).where(Community.id == community.id)
                              .values(members_count=func.greatest(Community.members_count - 1, 0)))
    await session.execute(update(CommunityJoinRequest).where(
        CommunityJoinRequest.community_id == community.id, CommunityJoinRequest.user_id == target_id,
        CommunityJoinRequest.status == "pending").values(status="rejected", decided_by_id=user_id,
                                                         decided_at=utcnow()))
    await session.flush()


async def unban_member(session: AsyncSession, user_id: int, community_id: int, target_id: int, *,
                       staff: bool = False) -> None:
    community = await get_community(session, community_id, lock=True)
    await require_moderator(session, community, user_id, staff=staff)
    m = await get_member(session, community.id, target_id)
    if m is None or m.status != "banned":
        raise NotFound("This user is not banned")
    # Unbanning removes the ban record; the user may join again.
    await session.delete(m)
    await session.flush()


# ------------------------------------------------------------------ rules
async def list_rules(session: AsyncSession, community: Community) -> list[RuleOut]:
    rules = (await session.execute(select(CommunityRule).where(CommunityRule.community_id == community.id)
                                   .order_by(CommunityRule.position, CommunityRule.id))).scalars().all()
    return [RuleOut.model_validate(r) for r in rules]


async def create_rule(session: AsyncSession, user_id: int, community_id: int, body: RuleIn, *,
                      staff: bool = False) -> RuleOut:
    community = await get_community(session, community_id)
    await require_moderator(session, community, user_id, staff=staff)
    check_text(body.title, body.body)
    position = body.position
    if position is None:
        position = (await session.execute(select(func.coalesce(func.max(CommunityRule.position), -1) + 1)
                                          .where(CommunityRule.community_id == community.id))).scalar_one()
    rule = CommunityRule(community_id=community.id, position=position, title=body.title, body=body.body)
    session.add(rule)
    await session.flush()
    return RuleOut.model_validate(rule)


async def _get_rule(session: AsyncSession, community_id: int, rule_id: int) -> CommunityRule:
    rule = await session.get(CommunityRule, rule_id)
    if rule is None or rule.community_id != community_id:
        raise NotFound("Rule not found")
    return rule


async def update_rule(session: AsyncSession, user_id: int, community_id: int, rule_id: int, body: RuleUpdate, *,
                      staff: bool = False) -> RuleOut:
    community = await get_community(session, community_id)
    await require_moderator(session, community, user_id, staff=staff)
    rule = await _get_rule(session, community.id, rule_id)
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and not changes["title"]:
        raise BadRequest("'title' cannot be empty")
    if "position" in changes and changes["position"] is None:
        changes.pop("position")
    check_text(changes.get("title"), changes.get("body"))
    for k, v in changes.items():
        setattr(rule, k, v)
    await session.flush()
    return RuleOut.model_validate(rule)


async def delete_rule(session: AsyncSession, user_id: int, community_id: int, rule_id: int, *,
                      staff: bool = False) -> None:
    community = await get_community(session, community_id)
    await require_moderator(session, community, user_id, staff=staff)
    await session.delete(await _get_rule(session, community.id, rule_id))
    await session.flush()


# ------------------------------------------------------------------ threads
async def _get_thread(session: AsyncSession, thread_id: int, *, lock: bool = False) -> CommunityThread:
    stmt = select(CommunityThread).where(CommunityThread.id == thread_id, CommunityThread.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    thread = (await session.execute(stmt)).scalar_one_or_none()
    if thread is None:
        raise NotFound("Thread not found")
    return thread


async def get_readable_thread(session: AsyncSession, thread_id: int, viewer_id: int | None, *, staff: bool = False,
                              lock: bool = False) -> tuple[CommunityThread, Community]:
    thread = await _get_thread(session, thread_id, lock=lock)
    community = await get_community(session, thread.community_id)
    await require_read(session, community, viewer_id, staff=staff)
    if thread.hidden_reason is not None and not (
            viewer_id is not None and await is_moderator(session, community.id, viewer_id, staff=staff)):
        raise NotFound("Thread not found")
    if viewer_id is not None and viewer_id != thread.author_id and (await session.execute(
            select(BlockedUser.blocker_id).where(or_(
                and_(BlockedUser.blocker_id == viewer_id, BlockedUser.blocked_id == thread.author_id),
                and_(BlockedUser.blocker_id == thread.author_id, BlockedUser.blocked_id == viewer_id))))).first():
        raise NotFound("Thread not found")
    return thread, community


async def _poll_out(session: AsyncSession, thread_id: int, viewer_id: int | None) -> PollOut | None:
    poll = await session.get(CommunityPoll, thread_id)
    if poll is None:
        return None
    options = (await session.execute(select(CommunityPollOption).where(CommunityPollOption.thread_id == thread_id)
                                     .order_by(CommunityPollOption.position, CommunityPollOption.id)
                                     .execution_options(populate_existing=True))).scalars().all()
    total = sum(o.votes_count for o in options)
    mine: list[int] = []
    if viewer_id is not None:
        mine = list((await session.execute(select(CommunityPollVote.option_id).where(
            CommunityPollVote.thread_id == thread_id, CommunityPollVote.user_id == viewer_id))).scalars())
    return PollOut(closes_at=poll.closes_at, multi_choice=poll.multi_choice,
                   is_closed=poll.closes_at is not None and poll.closes_at <= utcnow(), voters_count=poll.voters_count,
                   options=[PollOptionOut(id=o.id, label=o.label, color_hex=o.color_hex, votes_count=o.votes_count,
                                          percent=round(100 * o.votes_count / total, 1) if total else 0.0)
                            for o in options], my_option_ids=sorted(mine))


async def threads_out(session: AsyncSession, threads: list[CommunityThread], viewer_id: int | None) -> list[ThreadOut]:
    users = await load_user_summaries(session, [t.author_id for t in threads])
    my_ratings: dict[int, int] = {}
    if viewer_id is not None and threads:
        my_ratings = dict((await session.execute(select(CommunityThreadRating.thread_id, CommunityThreadRating.rating)
                                                 .where(CommunityThreadRating.user_id == viewer_id,
                                                        CommunityThreadRating.thread_id.in_([t.id for t in threads]))
                                                 )).all())
    out = []
    for t in threads:
        out.append(ThreadOut(
            id=t.id, community_id=t.community_id, author=users[t.author_id], thread_type=t.thread_type, title=t.title,
            body=t.body, image_urls=t.image_urls, option_a_image_url=t.option_a_image_url,
            option_b_image_url=t.option_b_image_url, post_id=t.post_id, comment_count=t.comment_count,
            vote_count=t.vote_count, rating_count=t.rating_count,
            rating_average=round(t.rating_sum / t.rating_count, 2) if t.rating_count else None,
            my_rating=my_ratings.get(t.id), pinned=t.pinned, locked=t.locked, created_at=t.created_at,
            poll=await _poll_out(session, t.id, viewer_id) if t.thread_type in ("poll", "color_vote", "this_or_that")
            else None,
        ))
    return out


async def create_thread(session: AsyncSession, user_id: int, community_id: int, body: ThreadCreate) -> CommunityThread:
    community = await get_community(session, community_id, lock=True)
    await require_active_member(session, community, user_id)
    check_text(body.title, body.body, *(o.label for o in body.options or []))
    for url in [*body.image_urls, body.option_a_image_url, body.option_b_image_url]:
        if url:
            require_own_media_url(url, user_id)
    if body.post_id is not None:
        await require_own_post(session, user_id, body.post_id)
    if body.closes_at is not None and body.closes_at <= utcnow():
        raise BadRequest("closes_at must be in the future")
    thread = CommunityThread(community_id=community.id, author_id=user_id, thread_type=body.thread_type,
                             title=body.title, body=body.body, image_urls=list(body.image_urls),
                             option_a_image_url=body.option_a_image_url, option_b_image_url=body.option_b_image_url,
                             post_id=body.post_id)
    session.add(thread)
    await session.flush()
    options: list[tuple[str, str | None]] = []
    if body.thread_type in ("poll", "color_vote"):
        options = [(o.label, o.color_hex.lower() if o.color_hex else None) for o in body.options or []]
    elif body.thread_type == "this_or_that":
        options = [("A", None), ("B", None)]
    if options:
        session.add(CommunityPoll(thread_id=thread.id, closes_at=body.closes_at,
                                  multi_choice=body.multi_choice and body.thread_type == "poll"))
        await session.flush()
        for pos, (label, hex_) in enumerate(options):
            session.add(CommunityPollOption(thread_id=thread.id, label=label, color_hex=hex_, position=pos))
    community.posts_count += 1
    await session.flush()
    await session.refresh(thread)
    await gamification.award_points(session, user_id, "community_thread", community_id=community.id)
    return thread


async def list_threads(session: AsyncSession, viewer_id: int | None, community_id: int, page: PaginationParams, *,
                       thread_type: str | None = None, sort: str = "new", staff: bool = False) -> Page[ThreadOut]:
    community = await get_community(session, community_id)
    await require_read(session, community, viewer_id, staff=staff)
    stmt = select(CommunityThread).where(CommunityThread.community_id == community.id,
                                         CommunityThread.deleted_at.is_(None), CommunityThread.hidden_reason.is_(None))
    if thread_type:
        stmt = stmt.where(CommunityThread.thread_type == thread_type)
    if viewer_id is not None:
        stmt = stmt.where(CommunityThread.author_id.not_in(_blocked_ids_subquery(viewer_id)))
    if sort == "new":
        order = (CommunityThread.pinned.desc(), CommunityThread.created_at.desc(), CommunityThread.id.desc())
    elif sort == "top":
        order = (CommunityThread.pinned.desc(),
                 (CommunityThread.vote_count + CommunityThread.comment_count + CommunityThread.rating_count).desc(),
                 CommunityThread.id.desc())
    else:
        raise BadRequest("sort must be new or top")
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = list((await session.execute(stmt.order_by(*order).limit(page.limit).offset(page.offset))).scalars())
    return Page[ThreadOut](items=await threads_out(session, rows, viewer_id), total=total, limit=page.limit,
                           offset=page.offset)


async def update_thread(session: AsyncSession, user_id: int, thread_id: int, body: ThreadUpdate) -> CommunityThread:
    thread = await _get_thread(session, thread_id, lock=True)
    if thread.author_id != user_id:
        raise Forbidden("Only the author can edit this thread")
    if thread.locked:
        raise Forbidden("This thread is locked", code="thread_locked")
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and not changes["title"]:
        raise BadRequest("'title' cannot be empty")
    check_text(changes.get("title"), changes.get("body"))
    for k, v in changes.items():
        setattr(thread, k, v)
    await session.flush()
    await session.refresh(thread)
    return thread


async def delete_thread(session: AsyncSession, user_id: int, thread_id: int, *, staff: bool = False) -> None:
    thread = await _get_thread(session, thread_id, lock=True)
    if thread.author_id != user_id and not await is_moderator(session, thread.community_id, user_id, staff=staff):
        raise Forbidden("You cannot delete this thread")
    thread.deleted_at = utcnow()
    if thread.hidden_reason is None:
        await session.execute(update(Community).where(Community.id == thread.community_id)
                              .values(posts_count=func.greatest(Community.posts_count - 1, 0)))
    await session.flush()


async def set_thread_flag(session: AsyncSession, user_id: int, thread_id: int, flag: str, value: bool, *,
                          staff: bool = False) -> CommunityThread:
    thread = await _get_thread(session, thread_id, lock=True)
    community = await get_community(session, thread.community_id)
    await require_moderator(session, community, user_id, staff=staff)
    setattr(thread, flag, value)
    await session.flush()
    await session.refresh(thread)
    return thread


async def _hide_thread(session: AsyncSession, thread_id: int, reason: str) -> None:
    thread = (await session.execute(select(CommunityThread).where(CommunityThread.id == thread_id)
                                    .with_for_update())).scalar_one_or_none()
    if thread is None or thread.hidden_reason is not None:
        return
    thread.hidden_reason = reason
    if thread.deleted_at is None:
        await session.execute(update(Community).where(Community.id == thread.community_id)
                              .values(posts_count=func.greatest(Community.posts_count - 1, 0)))
    await session.flush()


async def _restore_thread(session: AsyncSession, thread_id: int) -> None:
    thread = (await session.execute(select(CommunityThread).where(CommunityThread.id == thread_id)
                                    .with_for_update())).scalar_one_or_none()
    if thread is None or thread.hidden_reason is None:
        return
    thread.hidden_reason = None
    if thread.deleted_at is None:
        await session.execute(update(Community).where(Community.id == thread.community_id)
                              .values(posts_count=Community.posts_count + 1))
    await session.flush()


async def remove_thread(session: AsyncSession, user_id: int, thread_id: int, reason: str, *, staff: bool = False) -> None:
    thread = await _get_thread(session, thread_id)
    community = await get_community(session, thread.community_id)
    await require_moderator(session, community, user_id, staff=staff)
    await _hide_thread(session, thread.id, reason)
    await notify(session, user_id=thread.author_id, type="moderation", actor_id=user_id,
                 title=f"Your thread in {community.name} was removed by a moderator", body=reason,
                 data={"thread_id": thread.id, "community_id": community.id})


# ------------------------------------------------------------------ comments
async def list_comments(session: AsyncSession, viewer_id: int | None, thread_id: int, page: PaginationParams, *,
                        staff: bool = False) -> Page[CommentOut]:
    thread, _ = await get_readable_thread(session, thread_id, viewer_id, staff=staff)
    stmt = select(CommunityComment).where(CommunityComment.thread_id == thread.id,
                                          CommunityComment.deleted_at.is_(None), CommunityComment.hidden_reason.is_(None))
    if viewer_id is not None:
        stmt = stmt.where(CommunityComment.author_id.not_in(_blocked_ids_subquery(viewer_id)))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(CommunityComment.created_at, CommunityComment.id)
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    users = await load_user_summaries(session, [c.author_id for c in rows])
    return Page[CommentOut](items=[CommentOut(id=c.id, thread_id=c.thread_id, author=users[c.author_id],
                                              parent_id=c.parent_id, body=c.body, created_at=c.created_at)
                                   for c in rows], total=total, limit=page.limit, offset=page.offset)


async def create_comment(session: AsyncSession, user_id: int, thread_id: int, body: CommentCreate) -> CommentOut:
    thread, community = await get_readable_thread(session, thread_id, user_id, lock=True)
    await require_active_member(session, community, user_id)
    if thread.locked:
        raise Forbidden("This thread is locked", code="thread_locked")
    check_text(body.body)
    if body.parent_id is not None:
        parent = await session.get(CommunityComment, body.parent_id)
        if parent is None or parent.thread_id != thread.id or parent.deleted_at is not None:
            raise NotFound("Parent comment not found")
    comment = CommunityComment(thread_id=thread.id, author_id=user_id, parent_id=body.parent_id, body=body.body)
    session.add(comment)
    thread.comment_count += 1
    await session.flush()
    await session.refresh(comment)
    await gamification.award_points(session, user_id, "community_comment", community_id=community.id)
    await notify(session, user_id=thread.author_id, type="comment", actor_id=user_id,
                 title=f"New reply on '{thread.title[:80]}'", body=body.body[:200],
                 data={"thread_id": thread.id, "comment_id": comment.id, "community_id": community.id})
    users = await load_user_summaries(session, [user_id])
    return CommentOut(id=comment.id, thread_id=thread.id, author=users[user_id], parent_id=comment.parent_id,
                      body=comment.body, created_at=comment.created_at)


async def _get_comment(session: AsyncSession, comment_id: int) -> CommunityComment:
    comment = await session.get(CommunityComment, comment_id)
    if comment is None or comment.deleted_at is not None:
        raise NotFound("Comment not found")
    return comment


async def _drop_comment_count(session: AsyncSession, thread_id: int) -> None:
    await session.execute(update(CommunityThread).where(CommunityThread.id == thread_id)
                          .values(comment_count=func.greatest(CommunityThread.comment_count - 1, 0)))


async def delete_comment(session: AsyncSession, user_id: int, comment_id: int, *, staff: bool = False) -> None:
    comment = await _get_comment(session, comment_id)
    thread = await _get_thread(session, comment.thread_id)
    if comment.author_id != user_id and not await is_moderator(session, thread.community_id, user_id, staff=staff):
        raise Forbidden("You cannot delete this comment")
    comment.deleted_at = utcnow()
    if comment.hidden_reason is None:
        await _drop_comment_count(session, thread.id)
    await session.flush()


async def _hide_comment(session: AsyncSession, comment_id: int, reason: str) -> None:
    comment = await session.get(CommunityComment, comment_id, with_for_update=True)
    if comment is None or comment.hidden_reason is not None:
        return
    comment.hidden_reason = reason
    if comment.deleted_at is None:
        await _drop_comment_count(session, comment.thread_id)
    await session.flush()


async def _restore_comment(session: AsyncSession, comment_id: int) -> None:
    comment = await session.get(CommunityComment, comment_id, with_for_update=True)
    if comment is None or comment.hidden_reason is None:
        return
    comment.hidden_reason = None
    if comment.deleted_at is None:
        await session.execute(update(CommunityThread).where(CommunityThread.id == comment.thread_id)
                              .values(comment_count=CommunityThread.comment_count + 1))
    await session.flush()


async def remove_comment(session: AsyncSession, user_id: int, comment_id: int, reason: str, *,
                         staff: bool = False) -> None:
    comment = await _get_comment(session, comment_id)
    thread = await _get_thread(session, comment.thread_id)
    community = await get_community(session, thread.community_id)
    await require_moderator(session, community, user_id, staff=staff)
    await _hide_comment(session, comment.id, reason)


# ------------------------------------------------------------------ polls & ratings
async def vote_poll(session: AsyncSession, user_id: int, thread_id: int, option_ids: list[int]) -> PollOut:
    thread, community = await get_readable_thread(session, thread_id, user_id)
    await require_active_member(session, community, user_id)
    poll = await session.get(CommunityPoll, thread.id, with_for_update=True)
    if poll is None:
        raise BadRequest("This thread has no poll", code="not_a_poll")
    if thread.locked or (poll.closes_at is not None and poll.closes_at <= utcnow()):
        raise Forbidden("Voting is closed", code="poll_closed")
    ids = list(dict.fromkeys(option_ids))
    if len(ids) > 1 and not poll.multi_choice:
        raise BadRequest("Pick exactly one option")
    valid = set((await session.execute(select(CommunityPollOption.id).where(
        CommunityPollOption.thread_id == thread.id, CommunityPollOption.id.in_(ids)))).scalars())
    if valid != set(ids):
        raise BadRequest("Unknown poll option", code="invalid_option")
    already = (await session.execute(select(exists().where(CommunityPollVote.thread_id == thread.id,
                                                           CommunityPollVote.user_id == user_id)))).scalar()
    if already:
        raise Conflict("You have already voted in this poll", code="already_voted")
    for oid in ids:
        session.add(CommunityPollVote(thread_id=thread.id, option_id=oid, user_id=user_id))
    await session.execute(update(CommunityPollOption).where(CommunityPollOption.id.in_(ids))
                          .values(votes_count=CommunityPollOption.votes_count + 1))
    poll.voters_count += 1
    await session.execute(update(CommunityThread).where(CommunityThread.id == thread.id)
                          .values(vote_count=CommunityThread.vote_count + 1))
    await session.flush()
    return await _poll_out(session, thread.id, user_id)


async def poll_results(session: AsyncSession, viewer_id: int | None, thread_id: int, *, staff: bool = False) -> PollOut:
    thread, _ = await get_readable_thread(session, thread_id, viewer_id, staff=staff)
    poll = await _poll_out(session, thread.id, viewer_id)
    if poll is None:
        raise BadRequest("This thread has no poll", code="not_a_poll")
    return poll


async def rate_thread(session: AsyncSession, user_id: int, thread_id: int, rating: int) -> RatingOut:
    thread, community = await get_readable_thread(session, thread_id, user_id, lock=True)
    await require_active_member(session, community, user_id)
    if thread.thread_type != "rate_my_outfit":
        raise BadRequest("Only Rate My Outfit threads can be rated", code="not_rateable")
    if thread.author_id == user_id:
        raise Forbidden("You cannot rate your own outfit", code="own_thread")
    if thread.locked:
        raise Forbidden("This thread is locked", code="thread_locked")
    existing = await session.get(CommunityThreadRating, (thread.id, user_id), with_for_update=True)
    if existing is None:
        session.add(CommunityThreadRating(thread_id=thread.id, user_id=user_id, rating=rating))
        thread.rating_sum += rating
        thread.rating_count += 1
    else:
        thread.rating_sum += rating - existing.rating
        existing.rating = rating
    await session.flush()
    return RatingOut(thread_id=thread.id, average=round(thread.rating_sum / thread.rating_count, 2),
                     count=thread.rating_count, my_rating=rating)


# ------------------------------------------------------------------ events
async def _events_out(session: AsyncSession, events: list[CommunityEvent], viewer_id: int | None) -> list[EventOut]:
    ids = [e.id for e in events]
    counts: dict[int, dict[str, int]] = {i: {"going": 0, "interested": 0, "not_going": 0} for i in ids}
    mine: dict[int, str] = {}
    if ids:
        for eid, st, n in (await session.execute(select(CommunityEventRsvp.event_id, CommunityEventRsvp.status,
                                                        func.count()).where(CommunityEventRsvp.event_id.in_(ids))
                                                 .group_by(CommunityEventRsvp.event_id, CommunityEventRsvp.status))):
            counts[eid][st] = n
        if viewer_id is not None:
            mine = dict((await session.execute(select(CommunityEventRsvp.event_id, CommunityEventRsvp.status).where(
                CommunityEventRsvp.event_id.in_(ids), CommunityEventRsvp.user_id == viewer_id))).all())
    return [EventOut(id=e.id, community_id=e.community_id, title=e.title, description=e.description,
                     starts_at=e.starts_at, ends_at=e.ends_at, location=e.location, online_url=e.online_url,
                     created_by=e.created_by, cancelled=e.cancelled_at is not None, rsvp_counts=counts[e.id],
                     my_rsvp=mine.get(e.id)) for e in events]


async def list_events(session: AsyncSession, viewer_id: int | None, community_id: int, *, include_past: bool = False,
                      staff: bool = False) -> list[EventOut]:
    community = await get_community(session, community_id)
    await require_read(session, community, viewer_id, staff=staff)
    stmt = select(CommunityEvent).where(CommunityEvent.community_id == community.id,
                                        CommunityEvent.cancelled_at.is_(None))
    if not include_past:
        now = utcnow()
        stmt = stmt.where(or_(CommunityEvent.ends_at >= now,
                              and_(CommunityEvent.ends_at.is_(None), CommunityEvent.starts_at >= now)))
    events = list((await session.execute(stmt.order_by(CommunityEvent.starts_at, CommunityEvent.id).limit(100))).scalars())
    return await _events_out(session, events, viewer_id)


async def create_event(session: AsyncSession, user_id: int, community_id: int, body: EventCreate, *,
                       staff: bool = False) -> EventOut:
    community = await get_community(session, community_id)
    await require_moderator(session, community, user_id, staff=staff)
    check_text(body.title, body.description)
    if body.starts_at <= utcnow():
        raise BadRequest("Events must start in the future")
    event = CommunityEvent(community_id=community.id, created_by=user_id, **body.model_dump())
    session.add(event)
    await session.flush()
    return (await _events_out(session, [event], user_id))[0]


async def _get_event(session: AsyncSession, event_id: int) -> CommunityEvent:
    event = await session.get(CommunityEvent, event_id)
    if event is None or event.cancelled_at is not None:
        raise NotFound("Event not found")
    return event


async def update_event(session: AsyncSession, user_id: int, event_id: int, body: EventUpdate, *,
                       staff: bool = False) -> EventOut:
    event = await _get_event(session, event_id)
    community = await get_community(session, event.community_id)
    await require_moderator(session, community, user_id, staff=staff)
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and not changes["title"]:
        raise BadRequest("'title' cannot be empty")
    if "starts_at" in changes and changes["starts_at"] is None:
        raise BadRequest("'starts_at' cannot be null")
    check_text(changes.get("title"), changes.get("description"))
    starts = changes.get("starts_at", event.starts_at)
    ends = changes.get("ends_at", event.ends_at)
    if ends is not None and ends <= starts:
        raise BadRequest("ends_at must be after starts_at")
    if changes.get("online_url") and not changes["online_url"].startswith(("https://", "http://")):
        raise BadRequest("online_url must be an http(s) URL")
    for k, v in changes.items():
        setattr(event, k, v)
    await session.flush()
    return (await _events_out(session, [event], user_id))[0]


async def cancel_event(session: AsyncSession, user_id: int, event_id: int, *, staff: bool = False) -> None:
    event = await _get_event(session, event_id)
    community = await get_community(session, event.community_id)
    await require_moderator(session, community, user_id, staff=staff)
    event.cancelled_at = utcnow()
    going = (await session.execute(select(CommunityEventRsvp.user_id).where(
        CommunityEventRsvp.event_id == event.id, CommunityEventRsvp.status.in_(("going", "interested"))))).scalars()
    for uid in list(going):
        await notify(session, user_id=uid, type="community", actor_id=user_id,
                     title=f"Event cancelled: {event.title}", data={"event_id": event.id, "community_id": community.id})
    await session.flush()


async def rsvp(session: AsyncSession, user_id: int, event_id: int, status: str) -> EventOut:
    event = await _get_event(session, event_id)
    community = await get_community(session, event.community_id)
    await require_active_member(session, community, user_id)
    if (event.ends_at or event.starts_at) < utcnow():
        raise BadRequest("This event is over", code="event_over")
    stmt = pg_insert(CommunityEventRsvp).values(event_id=event.id, user_id=user_id, status=status)
    await session.execute(stmt.on_conflict_do_update(index_elements=["event_id", "user_id"],
                                                     set_={"status": stmt.excluded.status}))
    await session.flush()
    return (await _events_out(session, [event], user_id))[0]


# ------------------------------------------------------------------ moderation registry
async def _thread_owner(session: AsyncSession, thread_id: int) -> int | None:
    return (await session.execute(select(CommunityThread.author_id).where(
        CommunityThread.id == thread_id, CommunityThread.deleted_at.is_(None)))).scalar_one_or_none()


async def _comment_owner(session: AsyncSession, comment_id: int) -> int | None:
    return (await session.execute(select(CommunityComment.author_id).where(
        CommunityComment.id == comment_id, CommunityComment.deleted_at.is_(None)))).scalar_one_or_none()


registries.register_moderation_target("community_thread", registries.ModerationTarget(
    owner_of=_thread_owner, hide=_hide_thread, restore=_restore_thread))
registries.register_moderation_target("community_comment", registries.ModerationTarget(
    owner_of=_comment_owner, hide=_hide_comment, restore=_restore_comment))

