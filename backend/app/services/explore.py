"""Hashtags (trending velocity, autocomplete, tag pages) and Explore (sections, filtered full-text search,
categories)."""

from __future__ import annotations

import json
from datetime import timedelta

from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.exceptions import BadRequest, NotFound
from app.core.logging import get_logger
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.social import Hashtag, Post, PostHashtag
from app.repositories import social as repo
from app.schemas.common import CursorPage
from app.schemas.social import CategoryOut, ExploreOut, HashtagOut, PostOut, TrendingHashtagOut
from app.services import feed as feed_svc
from app.services import posts as posts_svc
from app.services.platform_settings import get_setting

log = get_logger(__name__)

TRENDING_WINDOW = timedelta(hours=48)
CACHE_TTL = 300


async def _cached(key: str) -> list | None:
    try:
        raw = await get_redis().get(key)
        return json.loads(raw) if raw else None
    except (RedisError, ValueError):
        return None


async def _store(key: str, value: list) -> None:
    try:
        await get_redis().set(key, json.dumps(value), ex=CACHE_TTL)
    except RedisError:
        log.warning("explore_cache_write_failed", key=key)


# ---------------------------------------------------------------- hashtags
def _public_live() -> object:
    """Hashtag statistics only count publicly visible, live posts so private content can't leak via counts."""
    return repo.post_visible_to(None)


async def trending_hashtags(session: AsyncSession, limit: int) -> list[TrendingHashtagOut]:
    """Velocity = uses in the last 48h vs the previous 48h: score = recent * (recent + 1) / (previous + 1)."""
    key = f"explore:trending_hashtags:{limit}"
    cached = await _cached(key)
    if cached is not None:
        return [TrendingHashtagOut(**c) for c in cached]
    now = utcnow()
    recent_start, prev_start = now - TRENDING_WINDOW, now - 2 * TRENDING_WINDOW
    recent = func.count().filter(Post.published_at >= recent_start)
    previous = func.count().filter(Post.published_at < recent_start)
    rows = (await session.execute(
        select(Hashtag.name, Hashtag.post_count, recent.label("recent"), previous.label("previous"))
        .join(PostHashtag, PostHashtag.hashtag_id == Hashtag.id)
        .join(Post, Post.id == PostHashtag.post_id)
        .where(Post.published_at >= prev_start, _public_live())
        .group_by(Hashtag.id)
        .having(recent > 0)
    )).all()
    items = [
        TrendingHashtagOut(name=r.name, post_count=r.post_count, recent_count=r.recent, previous_count=r.previous,
                           score=round(r.recent * (r.recent + 1) / (r.previous + 1), 4))
        for r in rows
    ]
    items.sort(key=lambda h: (-h.score, -h.recent_count, h.name))
    items = items[:limit]
    await _store(key, [i.model_dump() for i in items])
    return items


async def search_hashtags(session: AsyncSession, q: str, limit: int) -> list[HashtagOut]:
    prefix = q.strip().lstrip("#").lower()
    if not prefix:
        return []
    escaped = prefix.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    rows = (await session.execute(
        select(Hashtag).where(Hashtag.name.like(f"{escaped}%", escape="\\"), Hashtag.post_count > 0)
        .order_by(Hashtag.post_count.desc(), Hashtag.name).limit(limit)
    )).scalars().all()
    return [HashtagOut.model_validate(h) for h in rows]


async def get_hashtag(session: AsyncSession, name: str) -> Hashtag:
    tag = (await session.execute(select(Hashtag).where(Hashtag.name == name.strip().lstrip("#").lower())
                                 )).scalar_one_or_none()
    if tag is None:
        raise NotFound("Hashtag not found")
    return tag


async def hashtag_posts(session: AsyncSession, viewer: CurrentUser | None, name: str, limit: int,
                        cursor: str | None) -> CursorPage[PostOut]:
    tag = await get_hashtag(session, name)
    vid = viewer.id if viewer else None
    stmt = (select(Post).join(PostHashtag, PostHashtag.post_id == Post.id)
            .where(PostHashtag.hashtag_id == tag.id, repo.post_visible_to(vid), repo.feed_exclusions(vid)))
    return await posts_svc.paginate_posts(session, stmt, viewer_id=vid, limit=limit, cursor=cursor)


# ---------------------------------------------------------------- explore
async def categories(session: AsyncSession, limit: int = 50) -> list[CategoryOut]:
    key = f"explore:categories:{limit}"
    featured = [c.strip() for c in (await get_setting(session, "featured.categories") or [])]
    featured_lower = {c.lower() for c in featured}
    cached = await _cached(key)
    if cached is None:
        since = utcnow() - timedelta(days=30)
        cat = func.unnest(Post.categories).label("cat")
        sub = select(cat).where(Post.published_at >= since, _public_live()).subquery()
        rows = (await session.execute(
            select(sub.c.cat, func.count().label("n")).group_by(sub.c.cat)
            .order_by(func.count().desc(), sub.c.cat).limit(limit))).all()
        cached = [[r.cat, int(r.n)] for r in rows]
        await _store(key, cached)
    counts = {c: n for c, n in cached}
    out = [CategoryOut(name=c, post_count=n, featured=c in featured_lower) for c, n in cached]
    for f in featured:
        if f.lower() not in counts:
            out.append(CategoryOut(name=f.lower(), post_count=0, featured=True))
    return out


async def featured_categories(session: AsyncSession) -> list[CategoryOut]:
    all_cats = {c.name: c for c in await categories(session)}
    featured = [c.strip().lower() for c in (await get_setting(session, "featured.categories") or [])]
    return [CategoryOut(name=f, post_count=all_cats[f].post_count if f in all_cats else 0, featured=True)
            for f in featured]


async def search_posts(
    session: AsyncSession, viewer: CurrentUser | None, *, limit: int, cursor: str | None, category: str | None = None,
    color: str | None = None, occasion: str | None = None, season: str | None = None, q: str | None = None,
) -> CursorPage[PostOut]:
    vid = viewer.id if viewer else None
    stmt = select(Post).where(repo.post_visible_to(vid), repo.feed_exclusions(vid), repo.no_open_flags("post", Post.id))
    if category:
        stmt = stmt.where(Post.categories.any(category.strip().lower()))
    if color:
        stmt = stmt.where(Post.colors.any(color.strip().lower()))
    if occasion:
        stmt = stmt.where(Post.occasion == occasion.strip().lower())
    if season:
        stmt = stmt.where(Post.season == season.strip().lower())
    if q:
        q = q.strip()
        if len(q) > 200:
            raise BadRequest("Query too long")
        if q.startswith("#") and len(q) > 1:
            stmt = stmt.where(Post.id.in_(
                select(PostHashtag.post_id).join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
                .where(Hashtag.name == q[1:].lower())))
        elif q:
            stmt = stmt.where(Post.search_vector.op("@@")(func.plainto_tsquery("simple", q)))
    return await posts_svc.paginate_posts(session, stmt, viewer_id=vid, limit=limit, cursor=cursor)


async def explore(session: AsyncSession, viewer: CurrentUser | None) -> ExploreOut:
    vid = viewer.id if viewer else None
    ids = [pid for pid, _ in await feed_svc.trending_post_ids(session, vid, 12)]
    loaded = await repo.load_visible_posts(session, ids, vid, feed=True)
    trending_posts = await posts_svc.hydrate_posts(session, [loaded[i] for i in ids if i in loaded], vid,
                                                   extras={i: {"reasons": ["trending"]} for i in ids})
    return ExploreOut(
        trending_posts=trending_posts,
        trending_hashtags=await trending_hashtags(session, 10),
        recommended_creators=await feed_svc.recommended_creators(session, viewer, 10),
        featured_categories=await featured_categories(session),
    )
