"""Feeds and the recommendation engine.

* Chronological feeds (following / latest / videos) use keyset cursors over (published_at, id).
* Ranked feeds (for-you / trending) build a candidate list once, cache the ranked id snapshot in Redis
  (~10 min) and page through it with cursor = (snapshot id, offset). Every page is re-filtered against
  current visibility, blocks, mutes and hide feedback, so a snapshot can never leak content that became
  invisible after it was built.
* Interest profiles (`user_interest_scores`) are updated incrementally from interactions with exponential
  decay, and are only used when the user has `personalized_recommendations` enabled.
"""

from __future__ import annotations

import json
import math
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import and_, desc, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.exceptions import BadRequest
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.business import CreatorProfile
from app.db.models.follows import Follow
from app.db.models.identity import Role, User, UserPreferences, UserPrivacySettings, UserProfile, UserRole
from app.db.models.social import Hashtag, Post, PostHashtag, RecommendationEvent, UserInterestScore
from app.repositories import social as repo
from app.schemas.common import CursorPage, decode_cursor, encode_cursor
from app.schemas.social import CreatorSuggestion, FeedbackIn, PostOut, UserBrief
from app.services import posts as posts_svc
from app.services.platform_settings import get_setting
from app.services.registries import FEED_INJECTORS, FeedSlotRequest

log = get_logger(__name__)

# How strongly each interaction moves the interest profile (negative = less of this).
EVENT_WEIGHTS: dict[str, float] = {
    "impression": 0.0, "open": 0.5, "like": 1.0, "save": 2.0, "share": 2.0,
    "hide": -2.0, "not_interested": -3.0, "report": -5.0,
}
SCORE_BOUND = 50.0
INTEREST_KEYS_PER_KIND = 20

Entry = tuple[int, list[str]]  # (post id, reasons)


# ---------------------------------------------------------------- interest profile
async def _personalized(session: AsyncSession, user_id: int) -> bool:
    privacy = await session.get(UserPrivacySettings, user_id)
    return privacy is None or privacy.personalized_recommendations


async def _decay_lambda(session: AsyncSession) -> float:
    cfg = await get_setting(session, "feed.config")
    return math.log(2) / max(float(cfg.get("interest_half_life_days", 14)), 0.1)


async def record_interaction(
    session: AsyncSession, user_id: int, post: Post, event: str, source: str | None = None,
) -> None:
    """Log a recommendation event and fold it into the user's decayed interest profile."""
    session.add(RecommendationEvent(user_id=user_id, post_id=post.id, event=event, source=source))
    await session.flush()
    weight = EVENT_WEIGHTS.get(event, 0.0)
    if weight == 0.0 or post.author_id == user_id or not await _personalized(session, user_id):
        return
    tags = (await repo.load_hashtags(session, [post.id])).get(post.id, [])
    keys = [f"cat:{c}" for c in (post.categories or [])[:10]] + [f"tag:{t}" for t in tags[:10]]
    keys.append(f"author:{post.author_id}")
    lam = await _decay_lambda(session)
    stmt = pg_insert(UserInterestScore).values(
        [{"user_id": user_id, "key": k[:120], "score": weight} for k in dict.fromkeys(keys)]
    )
    age_days = func.extract("epoch", func.now() - UserInterestScore.updated_at) / 86400.0
    decayed = UserInterestScore.score * func.exp(-lam * age_days) + stmt.excluded.score
    stmt = stmt.on_conflict_do_update(
        index_elements=[UserInterestScore.user_id, UserInterestScore.key],
        set_={"score": func.greatest(func.least(decayed, SCORE_BOUND), -SCORE_BOUND), "updated_at": func.now()},
    )
    await session.execute(stmt)


async def interest_profile(session: AsyncSession, user_id: int) -> dict[str, float]:
    """Decay-adjusted scores, strongest first (bounded)."""
    lam = await _decay_lambda(session)
    age_days = func.extract("epoch", func.now() - UserInterestScore.updated_at) / 86400.0
    current = (UserInterestScore.score * func.exp(-lam * age_days)).label("s")
    rows = (await session.execute(
        select(UserInterestScore.key, current).where(UserInterestScore.user_id == user_id)
        .order_by(func.abs(current).desc()).limit(200)
    )).all()
    return {k: float(s) for k, s in rows if abs(s) >= 0.05}


async def record_feedback(session: AsyncSession, user: CurrentUser, body: FeedbackIn) -> None:
    lim = await posts_svc.limits(session)
    await hit(f"feedback:{user.id}", limit=int(lim["likes_per_minute"]), window_seconds=60)
    post = await posts_svc.get_visible_post(session, body.post_id, user)
    await record_interaction(session, user.id, post, body.event, body.source)


# ---------------------------------------------------------------- base queries
def _feed_base(viewer_id: int | None) -> Any:
    return select(Post).where(repo.post_visible_to(viewer_id), repo.feed_exclusions(viewer_id))


def _followed_ids(viewer_id: int) -> Any:
    return select(Follow.followee_id).where(Follow.follower_id == viewer_id, Follow.status == "accepted")


async def following_feed(session: AsyncSession, viewer: CurrentUser, limit: int, cursor: str | None
                         ) -> CursorPage[PostOut]:
    stmt = _feed_base(viewer.id).where(
        or_(Post.author_id == viewer.id, Post.author_id.in_(_followed_ids(viewer.id)))
    )
    page = await posts_svc.paginate_posts(session, stmt, viewer_id=viewer.id, limit=limit, cursor=cursor)
    page.items = await inject_sponsored(session, viewer.id, page.items)
    return page


async def latest_feed(session: AsyncSession, viewer: CurrentUser | None, limit: int, cursor: str | None
                      ) -> CursorPage[PostOut]:
    vid = viewer.id if viewer else None
    return await posts_svc.paginate_posts(session, _feed_base(vid), viewer_id=vid, limit=limit, cursor=cursor)


async def videos_feed(session: AsyncSession, viewer: CurrentUser | None, limit: int, cursor: str | None
                      ) -> CursorPage[PostOut]:
    vid = viewer.id if viewer else None
    stmt = _feed_base(vid).where(Post.post_type == "video")
    return await posts_svc.paginate_posts(session, stmt, viewer_id=vid, limit=limit, cursor=cursor)


# ---------------------------------------------------------------- trending
async def trending_score_expr(session: AsyncSession) -> tuple[Any, dict[str, Any]]:
    cfg = await get_setting(session, "feed.trending")
    hours = func.extract("epoch", func.now() - Post.published_at) / 3600.0
    engagement = (
        Post.like_count * float(cfg["like"]) + Post.comment_count * float(cfg["comment"])
        + Post.save_count * float(cfg["save"]) + Post.share_count * float(cfg["share"])
        + Post.repost_count * float(cfg["repost"])
    )
    return engagement / func.power(func.greatest(hours, 0) + 2.0, float(cfg["gravity"])), cfg


async def trending_post_ids(session: AsyncSession, viewer_id: int | None, cap: int) -> list[tuple[int, float]]:
    score, cfg = await trending_score_expr(session)
    since = utcnow() - timedelta(hours=float(cfg["window_hours"]))
    rows = (await session.execute(
        select(Post.id, score.label("s"))
        .where(repo.post_visible_to(viewer_id), repo.feed_exclusions(viewer_id),
               repo.no_open_flags("post", Post.id), Post.published_at >= since)
        .order_by(desc("s"), Post.id.desc()).limit(cap)
    )).all()
    return [(pid, float(s)) for pid, s in rows]


async def trending_feed(session: AsyncSession, viewer: CurrentUser | None, limit: int, cursor: str | None,
                        *, refresh: bool = False) -> CursorPage[PostOut]:
    vid = viewer.id if viewer else None

    async def build() -> list[Entry]:
        cfg = await get_setting(session, "feed.config")
        return [(pid, ["trending"]) for pid, _ in await trending_post_ids(session, vid, int(cfg["max_candidates"]))]

    return await _snapshot_page(session, "trending", vid, limit, cursor, build, refresh=refresh)


# ---------------------------------------------------------------- snapshot paging
def _snap_key(kind: str, owner: str, snap: str) -> str:
    return f"feed:{kind}:{owner}:{snap}"


async def _snapshot_page(
    session: AsyncSession, kind: str, viewer_id: int | None, limit: int, cursor: str | None,
    build: Callable[[], Awaitable[list[Entry]]], *, refresh: bool = False, inject: bool = False,
) -> CursorPage[PostOut]:
    owner = str(viewer_id) if viewer_id is not None else "anon"
    cfg = await get_setting(session, "feed.config")
    ttl = int(cfg["snapshot_ttl_seconds"])
    data = decode_cursor(cursor)
    snap: str | None = None
    offset = 0
    if data:
        snap, offset = data.get("s"), data.get("o")
        if not isinstance(snap, str) or not isinstance(offset, int) or offset < 0 or len(snap) > 40:
            raise BadRequest("Invalid cursor")
    entries: list[Entry] | None = None
    r = get_redis()
    try:
        if snap is None and not refresh:
            snap = await r.get(f"feed:{kind}:{owner}:current")
        if snap:
            raw = await r.get(_snap_key(kind, owner, snap))
            entries = [(int(i), list(rs)) for i, rs in json.loads(raw)] if raw else None
    except (RedisError, ValueError, TypeError):
        log.warning("feed_snapshot_read_failed", kind=kind)
        entries = None
    if entries is None:
        entries = await build()
        snap = uuid.uuid4().hex[:16]
        try:
            async with r.pipeline(transaction=True) as pipe:
                pipe.set(_snap_key(kind, owner, snap), json.dumps(entries), ex=ttl)
                pipe.set(f"feed:{kind}:{owner}:current", snap, ex=ttl)
                await pipe.execute()
        except RedisError:
            log.warning("feed_snapshot_write_failed", kind=kind)

    window = entries[offset: offset + limit]
    posts = await repo.load_visible_posts(session, [i for i, _ in window], viewer_id, feed=True)
    ordered = [posts[i] for i, _ in window if i in posts]
    reasons = {i: {"reasons": rs} for i, rs in window}
    items = await posts_svc.hydrate_posts(session, ordered, viewer_id, extras=reasons)
    if inject:
        items = await inject_sponsored(session, viewer_id, items)
    nxt = encode_cursor(s=snap, o=offset + limit) if offset + limit < len(entries) else None
    return CursorPage[PostOut](items=items, next_cursor=nxt)


# ---------------------------------------------------------------- for-you
def diversify(ranked: Sequence[tuple[int, int, list[str]]], *, max_consecutive: int, max_per_page: int,
              page_size: int) -> list[tuple[int, int, list[str]]]:
    """Greedy re-rank: at most `max_consecutive` adjacent posts and `max_per_page` posts per page window
    from one author. If too few distinct authors remain the constraint is relaxed rather than dropping content."""
    remaining = list(ranked)
    out: list[tuple[int, int, list[str]]] = []
    while remaining:
        block = out[(len(out) // page_size) * page_size:]
        counts = Counter(a for _, a, _ in block)
        tail = [a for _, a, _ in out[-max_consecutive:]] if max_consecutive > 0 else []
        pick = 0
        for idx, (_, author, _) in enumerate(remaining):
            if counts[author] >= max_per_page:
                continue
            if len(tail) == max_consecutive and all(a == author for a in tail):
                continue
            pick = idx
            break
        out.append(remaining.pop(pick))
    return out


async def _build_for_you(session: AsyncSession, user_id: int) -> list[Entry]:
    cfg = await get_setting(session, "feed.config")
    weights = await get_setting(session, "feed.weights")
    now = utcnow()
    cap = int(cfg["max_candidates"])
    personalized = await _personalized(session, user_id)

    pref_cats: set[str] = set()
    interests: dict[str, float] = {}
    if personalized:
        prefs = await session.get(UserPreferences, user_id)
        if prefs is not None:
            pref_cats = {c.strip().lower() for c in
                         [*prefs.categories, *prefs.fashion_interests, *prefs.style_preferences] if c.strip()}
        interests = await interest_profile(session, user_id)
    cat_scores = {k[4:]: v for k, v in interests.items() if k.startswith("cat:")}
    tag_scores = {k[4:]: v for k, v in interests.items() if k.startswith("tag:")}
    author_scores = {int(k[7:]): v for k, v in interests.items() if k.startswith("author:") and k[7:].isdigit()}
    def strongest(scores: dict[Any, float]) -> list[Any]:
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:INTEREST_KEYS_PER_KIND]
        return [k for k, v in ranked if v > 0]

    want_cats = pref_cats | set(strongest(cat_scores))
    want_tags = strongest(tag_scores)
    want_authors = strongest(author_scores)

    base = and_(repo.post_visible_to(user_id), repo.feed_exclusions(user_id), repo.no_open_flags("post", Post.id),
                Post.author_id != user_id)
    followed = set((await session.execute(_followed_ids(user_id))).scalars())
    sources: dict[int, set[str]] = {}

    def add(ids: Sequence[int], tag: str) -> None:
        for i in ids:
            sources.setdefault(i, set()).add(tag)

    if followed:
        add((await session.execute(
            select(Post.id).where(base, Post.author_id.in_(_followed_ids(user_id)),
                                  Post.published_at >= now - timedelta(days=14))
            .order_by(Post.published_at.desc()).limit(cap // 2))).scalars().all(), "follow")
    interest_conds = []
    if want_cats:
        interest_conds.append(Post.categories.overlap(sorted(want_cats)))
    if want_tags:
        interest_conds.append(exists().where(
            PostHashtag.post_id == Post.id, PostHashtag.hashtag_id == Hashtag.id, Hashtag.name.in_(want_tags)))
    if want_authors:
        interest_conds.append(Post.author_id.in_(want_authors))
    if interest_conds:
        add((await session.execute(
            select(Post.id).where(base, or_(*interest_conds), Post.published_at >= now - timedelta(days=30))
            .order_by(Post.published_at.desc()).limit(cap // 2))).scalars().all(), "interest")
    trending = await trending_post_ids(session, user_id, max(cap // 4, 1))
    add([pid for pid, _ in trending], "trending")
    new_cutoff = now - timedelta(days=int(cfg["new_creator_days"]))
    new_creator_cond = and_(User.created_at >= new_cutoff,
                            func.coalesce(UserProfile.followers_count, 0) < int(cfg["new_creator_max_followers"]))
    add((await session.execute(
        select(Post.id).join(User, User.id == Post.author_id).outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(base, new_creator_cond, Post.published_at >= now - timedelta(days=3))
        .order_by(Post.published_at.desc()).limit(max(cap // 5, 1)))).scalars().all(), "fresh")
    if not sources:
        # Cold start with nothing else: recent public posts.
        add((await session.execute(select(Post.id).where(base).order_by(Post.published_at.desc()).limit(cap)))
            .scalars().all(), "latest")

    ids = list(sources)[: cap * 2]
    rows = (await session.execute(
        select(Post.id, Post.author_id, Post.published_at, Post.categories, Post.quality_score, Post.like_count,
               Post.comment_count, Post.save_count, Post.share_count, Post.repost_count)
        .where(Post.id.in_(ids), Post.author_id != user_id)
    )).all()
    hashtags = await repo.load_hashtags(session, ids)
    authors = {r.author_id for r in rows}
    new_authors = set((await session.execute(
        select(User.id).outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(User.id.in_(authors), new_creator_cond))).scalars()) if authors else set()
    seen = set((await session.execute(
        select(RecommendationEvent.post_id).where(
            RecommendationEvent.user_id == user_id, RecommendationEvent.event == "impression",
            RecommendationEvent.post_id.in_(ids), RecommendationEvent.created_at >= now - timedelta(days=3))
    )).scalars()) if ids else set()

    w = {k: float(weights.get(k, 0.0)) for k in
         ("follow", "interest", "engagement", "freshness", "quality", "new_creator_boost")}
    scored: list[tuple[float, int, int, list[str]]] = []
    for r in rows:
        reasons: list[str] = []
        follow_f = 1.0 if r.author_id in followed else 0.0
        if follow_f:
            reasons.append("followed_author")
        raw_interest = 0.0
        cats = [c.lower() for c in (r.categories or [])]
        matched = [c for c in cats if c in pref_cats]
        raw_interest += 0.6 * len(matched)
        learned = sorted(((cat_scores[c], c) for c in cats if c in cat_scores), reverse=True)
        raw_interest += sum(math.tanh(s / 5.0) for s, _ in learned)
        for c in matched + [c for s, c in learned if s > 0 and c not in matched]:
            if len([x for x in reasons if x.startswith("matches:")]) < 2:
                reasons.append(f"matches:{c}")
        tag_hits = sorted(((tag_scores[t], t) for t in hashtags.get(r.id, []) if t in tag_scores), reverse=True)
        raw_interest += sum(math.tanh(s / 5.0) for s, _ in tag_hits)
        if tag_hits and tag_hits[0][0] > 0:
            reasons.append(f"tag:{tag_hits[0][1]}")
        a_score = author_scores.get(r.author_id, 0.0)
        raw_interest += math.tanh(a_score / 5.0)
        if a_score > 0 and not follow_f:
            reasons.append("engaged_with_author")
        interest_f = math.tanh(raw_interest)
        eng = (r.like_count + 2 * r.comment_count + 3 * r.save_count + 4 * r.share_count + 3 * r.repost_count)
        engagement_f = min(1.0, math.log1p(max(eng, 0)) / math.log1p(500))
        hours = max((now - r.published_at).total_seconds() / 3600.0, 0.0) if r.published_at else 999.0
        freshness_f = math.exp(-hours / 36.0)
        new_f = 1.0 if r.author_id in new_authors else 0.0
        if "trending" in sources.get(r.id, ()):
            reasons.append("trending")
        if new_f:
            reasons.append("new_creator")
        score = (w["follow"] * follow_f + w["interest"] * interest_f + w["engagement"] * engagement_f
                 + w["freshness"] * freshness_f + w["quality"] * float(r.quality_score or 0)
                 + w["new_creator_boost"] * new_f)
        if r.id in seen:
            score *= float(cfg.get("seen_penalty", 0.5))
        if not reasons:
            reasons.append("popular" if engagement_f > 0.3 else "recent")
        scored.append((score, r.id, r.author_id, reasons))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    ranked = diversify([(pid, aid, rs) for _, pid, aid, rs in scored[:cap]],
                       max_consecutive=int(cfg["max_consecutive_per_author"]),
                       max_per_page=int(cfg["max_per_author_per_page"]), page_size=int(cfg["page_size"]))
    return [(pid, rs) for pid, _, rs in ranked]


async def for_you_feed(session: AsyncSession, viewer: CurrentUser, limit: int, cursor: str | None,
                       *, refresh: bool = False) -> CursorPage[PostOut]:
    return await _snapshot_page(session, "fy", viewer.id, limit, cursor,
                                lambda: _build_for_you(session, viewer.id), refresh=refresh, inject=True)


# ---------------------------------------------------------------- sponsored injection
def _slot_indices(organic: int, first: int, every: int) -> list[int]:
    """Indices in the combined list where sponsored items go: position `first`, then every `every`th,
    only while at least one organic item precedes and follows the slot."""
    out: list[int] = []
    if first < 1 or every < 1:
        return out
    k = 0
    while True:
        before = (first - 1) + k * (every - 1)
        if before <= 0 or before >= organic:
            break
        out.append(before + k)
        k += 1
    return out


async def inject_sponsored(session: AsyncSession, viewer_id: int | None, items: list[PostOut],
                           placement: str = "feed") -> list[PostOut]:
    if not FEED_INJECTORS or not items:
        return items
    cfg = await get_setting(session, "feed.config")
    slots = _slot_indices(len(items), int(cfg["sponsored_first_slot"]), int(cfg["sponsored_every"]))
    if not slots:
        return items
    wanted: list[dict[str, Any]] = []
    for fn in list(FEED_INJECTORS):
        need = len(slots) - len(wanted)
        if need <= 0:
            break
        try:
            async with session.begin_nested():
                result = await fn(session, FeedSlotRequest(user_id=viewer_id, placement=placement, count=need))
        except Exception:
            log.warning("feed_injector_failed", injector=getattr(fn, "__name__", repr(fn)), exc_info=True)
            continue
        for entry in result or []:
            pid = entry.get("post_id") if isinstance(entry, dict) else None
            if isinstance(pid, int) and all(w["post_id"] != pid for w in wanted):
                wanted.append(entry)
    if not wanted:
        return items
    posts = await repo.load_visible_posts(session, [e["post_id"] for e in wanted], viewer_id, feed=True)
    extras = {
        e["post_id"]: {"sponsored": True, "reasons": ["sponsored"],
                       "sponsored_label": e.get("label") or posts[e["post_id"]].disclosure_label or "Sponsored",
                       "ad_creative_id": e.get("ad_creative_id")}
        for e in wanted if e["post_id"] in posts
    }
    ads = await posts_svc.hydrate_posts(session, [posts[e["post_id"]] for e in wanted if e["post_id"] in posts],
                                        viewer_id, extras=extras)
    # A paid placement takes precedence over an organic copy of the same post (shown once, with disclosure).
    # Only organic copies of ads that actually get a slot are removed, so no content silently disappears.
    while True:
        placed_ids = {a.id for a in ads}
        out = [i for i in items if i.id not in placed_ids]
        slots = _slot_indices(len(out), int(cfg["sponsored_first_slot"]), int(cfg["sponsored_every"]))
        if len(slots) >= len(ads):
            break
        ads = ads[: len(slots)]
    for idx, ad in zip(slots, ads, strict=False):
        out.insert(idx, ad)
    return out


# ---------------------------------------------------------------- creator recommendations
def _creator_condition() -> Any:
    return or_(
        User.account_type == "creator",
        exists().where(UserRole.user_id == User.id, UserRole.role_id == Role.id, Role.name == "creator"),
    )


async def recommended_creators(session: AsyncSession, viewer: CurrentUser | None, limit: int
                               ) -> list[CreatorSuggestion]:
    viewer_id = viewer.id if viewer else None
    cfg = await get_setting(session, "feed.config")
    weights = await get_setting(session, "feed.weights")
    now = utcnow()
    pref: set[str] = set()
    interests: dict[str, float] = {}
    if viewer_id is not None and await _personalized(session, viewer_id):
        prefs = await session.get(UserPreferences, viewer_id)
        if prefs is not None:
            pref = {c.strip().lower() for c in
                    [*prefs.categories, *prefs.fashion_interests, *prefs.style_preferences] if c.strip()}
        interests = await interest_profile(session, viewer_id)
    pref |= {k[4:] for k, v in interests.items() if k.startswith("cat:") and v > 0}

    conds = [User.status == "active", User.deleted_at.is_(None), _creator_condition()]
    if viewer_id is not None:
        conds += [User.id != viewer_id, ~repo.blocked_between(User.id, viewer_id),
                  ~exists().where(Follow.follower_id == viewer_id, Follow.followee_id == User.id)]
    cols = (User.id, User.created_at, func.coalesce(UserProfile.followers_count, 0).label("followers"),
            CreatorProfile.category, CreatorProfile.niches,
            func.coalesce(CreatorProfile.engagement_rate_bps, 0).label("eng_bps"))
    base = (select(*cols).outerjoin(UserProfile, UserProfile.user_id == User.id)
            .outerjoin(CreatorProfile, CreatorProfile.user_id == User.id).where(*conds))
    rows = {r.id: r for r in (await session.execute(
        base.order_by(desc("followers"), User.id.desc()).limit(200))).all()}
    new_cutoff = now - timedelta(days=int(cfg["new_creator_days"]))
    for r in (await session.execute(base.where(User.created_at >= new_cutoff)
                                    .order_by(User.created_at.desc()).limit(50))).all():
        rows.setdefault(r.id, r)
    if pref:
        lowered = sorted(pref)
        match = or_(func.lower(CreatorProfile.category).in_(lowered), CreatorProfile.niches.overlap(lowered))
        for r in (await session.execute(base.where(match).limit(100))).all():
            rows.setdefault(r.id, r)
    if not rows:
        return []
    briefs = await repo.load_user_briefs(session, rows.keys())
    boost = float(weights.get("new_creator_boost", 0.8))
    scored: list[tuple[float, CreatorSuggestion]] = []
    for r in rows.values():
        topics = {t.lower() for t in (r.niches or [])} | ({r.category.lower()} if r.category else set())
        overlap = sorted(topics & pref)
        a_score = interests.get(f"author:{r.id}", 0.0)
        interest_f = min(1.0, len(overlap) / 3.0) + math.tanh(a_score / 5.0)
        engagement_f = min(1.0, int(r.eng_bps) / 1000.0)
        followers_f = math.log1p(int(r.followers)) / math.log1p(1_000_000)
        is_new = r.created_at >= new_cutoff
        score = 2.0 * interest_f + engagement_f + followers_f + (boost if is_new else 0.0)
        reasons = [f"matches:{t}" for t in overlap[:2]]
        if engagement_f >= 0.5:
            reasons.append("high_engagement")
        if followers_f >= 0.5:
            reasons.append("popular")
        if is_new:
            reasons.append("new_creator")
        scored.append((score, CreatorSuggestion(
            user=UserBrief(**briefs[r.id]), followers_count=int(r.followers), category=r.category,
            niches=list(r.niches or []), reasons=reasons, score=round(score, 4))))
    scored.sort(key=lambda t: (-t[0], -t[1].user.id))
    return [s for _, s in scored[:limit]]

