"""Engagement: likes, reactions, comments (nested ≤3), comment likes, bookmarks, shares and
platform-measured post statistics. Counters are updated atomically in SQL and every toggle is idempotent:
only an actual insert/delete moves a counter."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta

from redis.exceptions import RedisError
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.identity import User, UserPrivacySettings
from app.db.models.social import (
    ALLOWED_REACTIONS,
    Bookmark,
    Collection,
    CollectionItem,
    Comment,
    CommentReaction,
    Like,
    Mention,
    Post,
    PostDailyStat,
    PostMedia,
    PostReaction,
    RecommendationEvent,
    Share,
)
from app.repositories import social as repo
from app.schemas.common import CursorPage, Page, decode_cursor, encode_cursor
from app.schemas.social import (
    BookmarkState,
    CollectionCreate,
    CollectionDetail,
    CollectionOut,
    CollectionUpdate,
    CommentCreate,
    CommentLikeState,
    CommentOut,
    LikerOut,
    LikeState,
    PostDailyStatOut,
    PostOut,
    ShareOut,
    StatEvent,
    UserBrief,
)
from app.services import posts as posts_svc
from app.services.feed import record_interaction
from app.services.gamification import award_points
from app.services.registries import ModerationTarget, register_moderation_target

log = get_logger(__name__)

MAX_COMMENT_DEPTH = 3
REPLY_PREVIEW = 2
COMMENT_LIKE_EMOJI = "❤️"


async def _rate(session: AsyncSession, scope: str, user_id: int, key: str, window: int = 60) -> None:
    lim = await posts_svc.limits(session)
    await hit(f"{scope}:{user_id}", limit=int(lim[key]), window_seconds=window)


async def _engageable_post(session: AsyncSession, post_id: int, user: CurrentUser) -> Post:
    post = await posts_svc.get_visible_post(session, post_id, user)
    if post.status != "published" or post.hidden_reason is not None:
        raise NotFound("Post not found")
    return post


async def _bump_stat(session: AsyncSession, post_id: int, column: str, n: int = 1, day: date | None = None) -> None:
    day = day or utcnow().date()
    stmt = pg_insert(PostDailyStat).values(post_id=post_id, day=day, **{column: n})
    stmt = stmt.on_conflict_do_update(index_elements=[PostDailyStat.post_id, PostDailyStat.day],
                                      set_={column: getattr(PostDailyStat, column) + n})
    await session.execute(stmt)


# ---------------------------------------------------------------- likes & reactions
async def like_post(session: AsyncSession, user: CurrentUser, post_id: int) -> LikeState:
    await _rate(session, "likes", user.id, "likes_per_minute")
    post = await _engageable_post(session, post_id, user)
    inserted = (await session.execute(
        pg_insert(Like).values(user_id=user.id, post_id=post.id).on_conflict_do_nothing().returning(Like.post_id)
    )).first()
    if inserted:
        await session.execute(update(Post).where(Post.id == post.id).values(like_count=Post.like_count + 1))
        await record_interaction(session, user.id, post, "like", "post")
        await posts_svc.notify_user(session, recipient_id=post.author_id, actor_id=user.id, type="like",
                                    title="liked your post", data={"post_id": post.id})
    count = (await session.execute(select(Post.like_count).where(Post.id == post.id))).scalar_one()
    return LikeState(liked=True, like_count=count)


async def unlike_post(session: AsyncSession, user: CurrentUser, post_id: int) -> LikeState:
    post = await posts_svc.get_post_or_404(session, post_id)
    removed = (await session.execute(
        delete(Like).where(Like.user_id == user.id, Like.post_id == post.id).returning(Like.post_id))).first()
    if removed:
        await session.execute(update(Post).where(Post.id == post.id)
                              .values(like_count=func.greatest(Post.like_count - 1, 0)))
    count = (await session.execute(select(Post.like_count).where(Post.id == post.id))).scalar_one()
    return LikeState(liked=False, like_count=count)


async def set_reaction(session: AsyncSession, user: CurrentUser, post_id: int, emoji: str) -> str:
    if emoji not in ALLOWED_REACTIONS:
        raise BadRequest("Unsupported reaction", code="invalid_reaction", details={"allowed": list(ALLOWED_REACTIONS)})
    await _rate(session, "likes", user.id, "likes_per_minute")
    post = await _engageable_post(session, post_id, user)
    stmt = pg_insert(PostReaction).values(user_id=user.id, post_id=post.id, emoji=emoji)
    await session.execute(stmt.on_conflict_do_update(
        index_elements=[PostReaction.user_id, PostReaction.post_id], set_={"emoji": emoji, "created_at": func.now()}))
    return emoji


async def clear_reaction(session: AsyncSession, user: CurrentUser, post_id: int) -> None:
    await session.execute(delete(PostReaction).where(PostReaction.user_id == user.id, PostReaction.post_id == post_id))


async def list_likers(session: AsyncSession, viewer: CurrentUser | None, post_id: int, limit: int,
                      cursor: str | None) -> CursorPage[LikerOut]:
    viewer_id = viewer.id if viewer else None
    post = await posts_svc.get_visible_post(session, post_id, viewer)
    stmt = select(Like.user_id, Like.created_at).where(
        Like.post_id == post.id, repo.author_active(Like.user_id), ~repo.blocked_between(Like.user_id, viewer_id))
    data = decode_cursor(cursor)
    if data:
        ts, uid = data.get("t"), data.get("u")
        if not isinstance(ts, datetime) or not isinstance(uid, int):
            raise BadRequest("Invalid cursor")
        stmt = stmt.where(or_(Like.created_at < ts, and_(Like.created_at == ts, Like.user_id < uid)))
    rows = (await session.execute(stmt.order_by(Like.created_at.desc(), Like.user_id.desc()).limit(limit + 1))).all()
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = encode_cursor(t=rows[-1].created_at, u=rows[-1].user_id)
    briefs = await repo.load_user_briefs(session, [r.user_id for r in rows])
    return CursorPage[LikerOut](items=[LikerOut(user=UserBrief(**briefs[r.user_id]), liked_at=r.created_at)
                                       for r in rows if r.user_id in briefs], next_cursor=nxt)


# ---------------------------------------------------------------- bookmarks
async def bookmark_post(session: AsyncSession, user: CurrentUser, post_id: int) -> BookmarkState:
    await _rate(session, "likes", user.id, "likes_per_minute")
    post = await _engageable_post(session, post_id, user)
    inserted = (await session.execute(
        pg_insert(Bookmark).values(user_id=user.id, post_id=post.id).on_conflict_do_nothing()
        .returning(Bookmark.post_id))).first()
    if inserted:
        await session.execute(update(Post).where(Post.id == post.id).values(save_count=Post.save_count + 1))
        await _bump_stat(session, post.id, "saves")
        await record_interaction(session, user.id, post, "save", "post")
    count = (await session.execute(select(Post.save_count).where(Post.id == post.id))).scalar_one()
    return BookmarkState(saved=True, save_count=count)


async def unbookmark_post(session: AsyncSession, user: CurrentUser, post_id: int) -> BookmarkState:
    post = await posts_svc.get_post_or_404(session, post_id)
    removed = (await session.execute(
        delete(Bookmark).where(Bookmark.user_id == user.id, Bookmark.post_id == post.id)
        .returning(Bookmark.post_id))).first()
    if removed:
        await session.execute(update(Post).where(Post.id == post.id)
                              .values(save_count=func.greatest(Post.save_count - 1, 0)))
    count = (await session.execute(select(Post.save_count).where(Post.id == post.id))).scalar_one()
    return BookmarkState(saved=False, save_count=count)


async def list_bookmarks(session: AsyncSession, user: CurrentUser, limit: int, cursor: str | None
                         ) -> CursorPage[PostOut]:
    stmt = (select(Post, Bookmark.created_at).join(Bookmark, Bookmark.post_id == Post.id)
            .where(Bookmark.user_id == user.id, repo.post_visible_to(user.id)))
    data = decode_cursor(cursor)
    if data:
        ts, pid = data.get("t"), data.get("i")
        if not isinstance(ts, datetime) or not isinstance(pid, int):
            raise BadRequest("Invalid cursor")
        stmt = stmt.where(or_(Bookmark.created_at < ts, and_(Bookmark.created_at == ts, Bookmark.post_id < pid)))
    rows = (await session.execute(
        stmt.order_by(Bookmark.created_at.desc(), Bookmark.post_id.desc()).limit(limit + 1))).all()
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = encode_cursor(t=rows[-1][1], i=rows[-1][0].id)
    return CursorPage[PostOut](items=await posts_svc.hydrate_posts(session, [r[0] for r in rows], user.id),
                               next_cursor=nxt)


# ---------------------------------------------------------------- shares
async def share_post(session: AsyncSession, user: CurrentUser, post_id: int, channel: str) -> ShareOut:
    await _rate(session, "shares", user.id, "shares_per_minute")
    post = await _engageable_post(session, post_id, user)
    session.add(Share(user_id=user.id, post_id=post.id, channel=channel))
    await session.execute(update(Post).where(Post.id == post.id).values(share_count=Post.share_count + 1))
    await _bump_stat(session, post.id, "shares")
    await record_interaction(session, user.id, post, "share", channel)
    count = (await session.execute(select(Post.share_count).where(Post.id == post.id))).scalar_one()
    return ShareOut(share_count=count, url=posts_svc.share_url(post.id))


# ---------------------------------------------------------------- statistics
_STAT_COLUMN = {"impression": "impressions", "profile_visit": "profile_visits", "product_click": "product_clicks"}


async def record_stat_events(session: AsyncSession, viewer: CurrentUser | None, anon_key: str,
                             events: Sequence[StatEvent]) -> int:
    """Count impressions/profile visits/product clicks. Unique viewers are deduplicated per post per day in
    Redis (viewer id, or hashed client key when signed out); only posts the viewer can see are counted."""
    viewer_id = viewer.id if viewer else None
    lim = await posts_svc.limits(session)
    await hit(f"stats:{viewer_id or anon_key}", limit=int(lim["stat_events_per_minute"]), window_seconds=60)
    ids = list({e.post_id for e in events})
    visible = await repo.load_visible_posts(session, ids, viewer_id)
    today = utcnow().date()
    who = f"u{viewer_id}" if viewer_id is not None else f"a{anon_key}"
    accepted = 0
    redis = get_redis()
    for e in events:
        post = visible.get(e.post_id)
        if post is None or post.author_id == viewer_id:
            continue
        accepted += 1
        await _bump_stat(session, post.id, _STAT_COLUMN[e.kind], day=today)
        if e.kind != "impression":
            continue
        try:
            key = f"pv:{today.isoformat()}:{post.id}"
            added = await redis.sadd(key, who)
            await redis.expire(key, 2 * 86_400)
        except RedisError:
            log.warning("unique_viewer_dedupe_unavailable")
            added = 0
        if added:
            await _bump_stat(session, post.id, "unique_viewers", day=today)
            await session.execute(update(Post).where(Post.id == post.id).values(view_count=Post.view_count + 1))
            if viewer_id is not None:
                session.add(RecommendationEvent(user_id=viewer_id, post_id=post.id, event="impression",
                                                source=e.source))
    await session.flush()
    return accepted


async def post_stats(session: AsyncSession, user: CurrentUser, post_id: int, days: int) -> list[PostDailyStatOut]:
    post = await posts_svc.get_post_or_404(session, post_id)
    if post.author_id != user.id and not user.has("admin:dashboard"):
        raise Forbidden("Only the author can view post statistics")
    since = utcnow().date() - timedelta(days=days - 1)
    rows = (await session.execute(
        select(PostDailyStat).where(PostDailyStat.post_id == post.id, PostDailyStat.day >= since)
        .order_by(PostDailyStat.day))).scalars().all()
    return [PostDailyStatOut.model_validate(r) for r in rows]


# ---------------------------------------------------------------- comments
def _comment_visible(viewer_id: int | None) -> object:
    return and_(Comment.hidden_reason.is_(None), repo.author_active(Comment.author_id),
                ~repo.blocked_between(Comment.author_id, viewer_id))


async def _hydrate_comments(session: AsyncSession, comments: Sequence[Comment], viewer_id: int | None,
                            replies: dict[int, list[Comment]] | None = None) -> list[CommentOut]:
    everything = list(comments) + [r for rs in (replies or {}).values() for r in rs]
    briefs = await repo.load_user_briefs(session, {c.author_id for c in everything})
    reactions = await repo.load_comment_viewer_reactions(session, [c.id for c in everything], viewer_id)

    def build(c: Comment) -> CommentOut:
        dead = c.deleted_at is not None
        return CommentOut(
            id=c.id, post_id=c.post_id, parent_id=c.parent_id, depth=c.depth,
            author=None if dead or c.author_id not in briefs else UserBrief(**briefs[c.author_id]),
            body=None if dead else c.body, is_deleted=dead, like_count=c.like_count, reply_count=c.reply_count,
            liked=c.id in reactions, my_reaction=reactions.get(c.id), created_at=c.created_at, updated_at=c.updated_at,
            replies=[build(r) for r in (replies or {}).get(c.id, [])],
        )

    return [build(c) for c in comments]


async def _visible_comment(session: AsyncSession, comment_id: int, viewer: CurrentUser | None) -> Comment:
    viewer_id = viewer.id if viewer else None
    c = (await session.execute(
        select(Comment).where(Comment.id == comment_id, Comment.deleted_at.is_(None), _comment_visible(viewer_id))
    )).scalar_one_or_none()
    if c is None:
        raise NotFound("Comment not found")
    await posts_svc.get_visible_post(session, c.post_id, viewer)
    return c


async def _sync_comment_mentions(session: AsyncSession, comment: Comment, actor_id: int) -> list[int]:
    lim = await posts_svc.limits(session)
    names = posts_svc.parse_mentions(comment.body)[: int(lim["max_mentions_per_text"])]
    want = set(await posts_svc.resolve_mentions(session, names, actor_id))
    existing = set((await session.execute(
        select(Mention.mentioned_user_id).where(Mention.comment_id == comment.id))).scalars())
    if existing - want:
        await session.execute(delete(Mention).where(Mention.comment_id == comment.id,
                                                    Mention.mentioned_user_id.in_(existing - want)))
    for uid in want - existing:
        session.add(Mention(comment_id=comment.id, mentioned_user_id=uid))
    await session.flush()
    return sorted(want - existing)


async def _notify_comment_mentions(session: AsyncSession, comment: Comment, post: Post, actor_id: int,
                                   user_ids: Sequence[int], skip: set[int]) -> None:
    for uid in user_ids:
        if uid in skip:
            continue
        ok = (await session.execute(select(Post.id).where(Post.id == post.id, repo.post_visible_to(uid)))).first()
        if ok:
            await posts_svc.notify_user(session, recipient_id=uid, actor_id=actor_id, type="mention",
                                        title="mentioned you in a comment",
                                        data={"post_id": post.id, "comment_id": comment.id})


async def create_comment(session: AsyncSession, user: CurrentUser, post_id: int, body: CommentCreate) -> CommentOut:
    await _rate(session, "comments", user.id, "comments_per_minute")
    post = await _engageable_post(session, post_id, user)
    parent: Comment | None = None
    if body.parent_id is not None:
        parent = (await session.execute(
            select(Comment).where(Comment.id == body.parent_id, Comment.deleted_at.is_(None),
                                  _comment_visible(user.id)).with_for_update()
        )).scalar_one_or_none()
        if parent is None or parent.post_id != post.id:
            raise NotFound("Parent comment not found")
        if parent.depth >= MAX_COMMENT_DEPTH:
            raise BadRequest(f"Replies can be nested at most {MAX_COMMENT_DEPTH} levels", code="max_depth")
    flags = posts_svc.check_text(body.body)
    comment = Comment(post_id=post.id, author_id=user.id, parent_id=parent.id if parent else None,
                      depth=parent.depth + 1 if parent else 1, body=body.body)
    session.add(comment)
    await session.flush()
    await session.execute(update(Post).where(Post.id == post.id).values(comment_count=Post.comment_count + 1))
    if parent is not None:
        await session.execute(update(Comment).where(Comment.id == parent.id)
                              .values(reply_count=Comment.reply_count + 1))
    await posts_svc.add_content_flag(session, "comment", comment.id, flags)
    mentioned = await _sync_comment_mentions(session, comment, user.id)

    notified: set[int] = {user.id}
    if parent is not None and parent.author_id not in notified:
        await posts_svc.notify_user(session, recipient_id=parent.author_id, actor_id=user.id, type="reply",
                                    title="replied to your comment",
                                    data={"post_id": post.id, "comment_id": comment.id, "parent_id": parent.id})
        notified.add(parent.author_id)
    if post.author_id not in notified:
        await posts_svc.notify_user(session, recipient_id=post.author_id, actor_id=user.id, type="comment",
                                    title="commented on your post", data={"post_id": post.id, "comment_id": comment.id})
        notified.add(post.author_id)
    await _notify_comment_mentions(session, comment, post, user.id, mentioned, notified)
    await award_points(session, user.id, "comment", community_id=post.community_id)
    await session.refresh(comment)
    return (await _hydrate_comments(session, [comment], user.id))[0]


def _comment_cursor(stmt: object, cursor: str | None) -> object:
    data = decode_cursor(cursor)
    if data:
        ts, cid = data.get("t"), data.get("i")
        if not isinstance(ts, datetime) or not isinstance(cid, int):
            raise BadRequest("Invalid cursor")
        stmt = stmt.where(or_(Comment.created_at > ts, and_(Comment.created_at == ts, Comment.id > cid)))
    return stmt.order_by(Comment.created_at.asc(), Comment.id.asc())


def _listable(viewer_id: int | None) -> object:
    # Deleted comments stay as tombstones only while they still carry replies.
    return and_(_comment_visible(viewer_id), or_(Comment.deleted_at.is_(None), Comment.reply_count > 0))


async def list_comments(session: AsyncSession, viewer: CurrentUser | None, post_id: int, limit: int,
                        cursor: str | None) -> CursorPage[CommentOut]:
    viewer_id = viewer.id if viewer else None
    post = await posts_svc.get_visible_post(session, post_id, viewer)
    stmt = select(Comment).where(Comment.post_id == post.id, Comment.parent_id.is_(None), _listable(viewer_id))
    rows = list((await session.execute(_comment_cursor(stmt, cursor).limit(limit + 1))).scalars().all())
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = encode_cursor(t=rows[-1].created_at, i=rows[-1].id)
    replies: dict[int, list[Comment]] = {}
    parent_ids = [c.id for c in rows if c.reply_count > 0]
    if parent_ids:
        rn = func.row_number().over(partition_by=Comment.parent_id,
                                    order_by=(Comment.created_at.asc(), Comment.id.asc())).label("rn")
        sub = (select(Comment.id, rn).where(Comment.parent_id.in_(parent_ids), _listable(viewer_id)).subquery())
        preview = (await session.execute(
            select(Comment).join(sub, sub.c.id == Comment.id).where(sub.c.rn <= REPLY_PREVIEW)
            .order_by(Comment.created_at.asc(), Comment.id.asc()))).scalars().all()
        for r in preview:
            replies.setdefault(r.parent_id, []).append(r)
    return CursorPage[CommentOut](items=await _hydrate_comments(session, rows, viewer_id, replies), next_cursor=nxt)


async def list_replies(session: AsyncSession, viewer: CurrentUser | None, comment_id: int, limit: int,
                       cursor: str | None) -> CursorPage[CommentOut]:
    viewer_id = viewer.id if viewer else None
    parent = (await session.execute(
        select(Comment).where(Comment.id == comment_id, _comment_visible(viewer_id)))).scalar_one_or_none()
    if parent is None:
        raise NotFound("Comment not found")
    await posts_svc.get_visible_post(session, parent.post_id, viewer)
    stmt = select(Comment).where(Comment.parent_id == parent.id, _listable(viewer_id))
    rows = list((await session.execute(_comment_cursor(stmt, cursor).limit(limit + 1))).scalars().all())
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = encode_cursor(t=rows[-1].created_at, i=rows[-1].id)
    return CursorPage[CommentOut](items=await _hydrate_comments(session, rows, viewer_id), next_cursor=nxt)


async def update_comment(session: AsyncSession, user: CurrentUser, comment_id: int, body: str) -> CommentOut:
    comment = await _visible_comment(session, comment_id, user)
    if comment.author_id != user.id:
        raise Forbidden("Only the author can edit this comment")
    flags = posts_svc.check_text(body)
    comment.body = body
    await session.flush()
    await posts_svc.add_content_flag(session, "comment", comment.id, flags)
    added = await _sync_comment_mentions(session, comment, user.id)
    post = await session.get(Post, comment.post_id)
    if post is not None:
        await _notify_comment_mentions(session, comment, post, user.id, added, {user.id})
    await session.refresh(comment)
    return (await _hydrate_comments(session, [comment], user.id))[0]


async def _decrement_for_comment(session: AsyncSession, comment: Comment) -> None:
    await session.execute(update(Post).where(Post.id == comment.post_id)
                          .values(comment_count=func.greatest(Post.comment_count - 1, 0)))
    if comment.parent_id is not None:
        await session.execute(update(Comment).where(Comment.id == comment.parent_id)
                              .values(reply_count=func.greatest(Comment.reply_count - 1, 0)))


async def delete_comment(session: AsyncSession, user: CurrentUser, comment_id: int) -> None:
    comment = (await session.execute(
        select(Comment).where(Comment.id == comment_id, Comment.deleted_at.is_(None)).with_for_update()
    )).scalar_one_or_none()
    if comment is None:
        raise NotFound("Comment not found")
    post_author = (await session.execute(select(Post.author_id).where(Post.id == comment.post_id))).scalar()
    if user.id not in (comment.author_id, post_author) and not user.has("moderation:act"):
        await _visible_comment(session, comment_id, user)  # 404 if the caller cannot even see it
        raise Forbidden("You cannot delete this comment")
    comment.deleted_at = utcnow()
    if comment.hidden_reason is None:
        await _decrement_for_comment(session, comment)
    await session.flush()


async def like_comment(session: AsyncSession, user: CurrentUser, comment_id: int, emoji: str | None
                       ) -> CommentLikeState:
    emoji = emoji or COMMENT_LIKE_EMOJI
    if emoji not in ALLOWED_REACTIONS:
        raise BadRequest("Unsupported reaction", code="invalid_reaction", details={"allowed": list(ALLOWED_REACTIONS)})
    await _rate(session, "likes", user.id, "likes_per_minute")
    comment = await _visible_comment(session, comment_id, user)
    stmt = pg_insert(CommentReaction).values(user_id=user.id, comment_id=comment.id, emoji=emoji)
    inserted = (await session.execute(stmt.on_conflict_do_nothing().returning(CommentReaction.comment_id))).first()
    if inserted:
        await session.execute(update(Comment).where(Comment.id == comment.id)
                              .values(like_count=Comment.like_count + 1))
    else:
        await session.execute(update(CommentReaction).where(CommentReaction.user_id == user.id,
                                                            CommentReaction.comment_id == comment.id)
                              .values(emoji=emoji))
    count = (await session.execute(select(Comment.like_count).where(Comment.id == comment.id))).scalar_one()
    return CommentLikeState(liked=True, like_count=count)


async def unlike_comment(session: AsyncSession, user: CurrentUser, comment_id: int) -> CommentLikeState:
    removed = (await session.execute(
        delete(CommentReaction).where(CommentReaction.user_id == user.id, CommentReaction.comment_id == comment_id)
        .returning(CommentReaction.comment_id))).first()
    if removed:
        await session.execute(update(Comment).where(Comment.id == comment_id)
                              .values(like_count=func.greatest(Comment.like_count - 1, 0)))
    count = (await session.execute(select(Comment.like_count).where(Comment.id == comment_id))).scalar()
    if count is None:
        raise NotFound("Comment not found")
    return CommentLikeState(liked=False, like_count=count)


# ---------------------------------------------------------------- moderation hooks
async def _comment_owner(session: AsyncSession, comment_id: int) -> int | None:
    return (await session.execute(select(Comment.author_id).where(Comment.id == comment_id))).scalar_one_or_none()


async def _comment_hide(session: AsyncSession, comment_id: int, reason: str) -> None:
    c = (await session.execute(select(Comment).where(Comment.id == comment_id).with_for_update())).scalar_one_or_none()
    if c is None:
        return
    if c.hidden_reason is None and c.deleted_at is None:
        await _decrement_for_comment(session, c)
    c.hidden_reason = (reason or "Removed by moderation")[:255]
    await posts_svc.review_flags(session, "comment", comment_id)
    await session.flush()


async def _comment_restore(session: AsyncSession, comment_id: int) -> None:
    c = (await session.execute(select(Comment).where(Comment.id == comment_id).with_for_update())).scalar_one_or_none()
    if c is None:
        return
    if c.hidden_reason is not None and c.deleted_at is None:
        await session.execute(update(Post).where(Post.id == c.post_id).values(comment_count=Post.comment_count + 1))
        if c.parent_id is not None:
            await session.execute(update(Comment).where(Comment.id == c.parent_id)
                                  .values(reply_count=Comment.reply_count + 1))
    c.hidden_reason = None
    await posts_svc.review_flags(session, "comment", comment_id)
    await session.flush()


register_moderation_target("comment", ModerationTarget(owner_of=_comment_owner, hide=_comment_hide,
                                                       restore=_comment_restore))


# ---------------------------------------------------------------- collections
async def _collection_for(session: AsyncSession, collection_id: int, viewer: CurrentUser | None,
                          *, owner_only: bool = False, for_update: bool = False) -> Collection:
    stmt = select(Collection).where(Collection.id == collection_id)
    if for_update:
        stmt = stmt.with_for_update()
    coll = (await session.execute(stmt)).scalar_one_or_none()
    viewer_id = viewer.id if viewer else None
    if coll is None:
        raise NotFound("Collection not found")
    if coll.owner_id == viewer_id:
        return coll
    if owner_only:
        if coll.is_private or await repo.is_blocked_either_way(session, viewer_id, coll.owner_id):
            raise NotFound("Collection not found")
        raise Forbidden("Only the owner can change this collection")
    owner = await session.get(User, coll.owner_id)
    if (coll.is_private or owner is None or not owner.is_active
            or await repo.is_blocked_either_way(session, viewer_id, coll.owner_id)):
        raise NotFound("Collection not found")
    privacy = await session.get(UserPrivacySettings, coll.owner_id)
    if privacy and privacy.is_private and not await repo.is_accepted_follower(session, viewer_id, coll.owner_id):
        raise NotFound("Collection not found")
    return coll


async def create_collection(session: AsyncSession, user: CurrentUser, body: CollectionCreate) -> Collection:
    coll = Collection(owner_id=user.id, name=body.name, description=body.description, is_private=body.is_private)
    try:
        async with session.begin_nested():
            session.add(coll)
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("You already have a collection with this name", code="collection_exists") from exc
    await session.refresh(coll)
    return coll


async def update_collection(session: AsyncSession, user: CurrentUser, collection_id: int, body: CollectionUpdate
                            ) -> Collection:
    coll = await _collection_for(session, collection_id, user, owner_only=True, for_update=True)
    for name in body.model_fields_set:
        value = getattr(body, name)
        if name in ("name", "is_private") and value is None:
            continue
        setattr(coll, name, value)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("You already have a collection with this name", code="collection_exists") from exc
    await session.refresh(coll)
    return coll


async def delete_collection(session: AsyncSession, user: CurrentUser, collection_id: int) -> None:
    coll = await _collection_for(session, collection_id, user, owner_only=True, for_update=True)
    await session.delete(coll)
    await session.flush()


async def add_collection_item(session: AsyncSession, user: CurrentUser, collection_id: int, post_id: int
                              ) -> Collection:
    coll = await _collection_for(session, collection_id, user, owner_only=True, for_update=True)
    post = await _engageable_post(session, post_id, user)
    inserted = (await session.execute(
        pg_insert(CollectionItem).values(collection_id=coll.id, post_id=post.id).on_conflict_do_nothing()
        .returning(CollectionItem.post_id))).first()
    if inserted:
        coll.items_count += 1
        if coll.cover_url is None:
            coll.cover_url = (await session.execute(
                select(func.coalesce(PostMedia.thumbnail_url, PostMedia.url)).where(PostMedia.post_id == post.id)
                .order_by(PostMedia.position).limit(1))).scalars().first()
        await session.flush()
    await session.refresh(coll)
    return coll


async def remove_collection_item(session: AsyncSession, user: CurrentUser, collection_id: int, post_id: int
                                 ) -> Collection:
    coll = await _collection_for(session, collection_id, user, owner_only=True, for_update=True)
    removed = (await session.execute(
        delete(CollectionItem).where(CollectionItem.collection_id == coll.id, CollectionItem.post_id == post_id)
        .returning(CollectionItem.post_id))).first()
    if removed:
        coll.items_count = max(coll.items_count - 1, 0)
        await session.flush()
    await session.refresh(coll)
    return coll


async def get_collection(session: AsyncSession, viewer: CurrentUser | None, collection_id: int, limit: int,
                         cursor: str | None) -> CollectionDetail:
    coll = await _collection_for(session, collection_id, viewer)
    viewer_id = viewer.id if viewer else None
    stmt = (select(Post, CollectionItem.added_at).join(CollectionItem, CollectionItem.post_id == Post.id)
            .where(CollectionItem.collection_id == coll.id, repo.post_visible_to(viewer_id)))
    data = decode_cursor(cursor)
    if data:
        ts, pid = data.get("t"), data.get("i")
        if not isinstance(ts, datetime) or not isinstance(pid, int):
            raise BadRequest("Invalid cursor")
        stmt = stmt.where(or_(CollectionItem.added_at < ts,
                              and_(CollectionItem.added_at == ts, CollectionItem.post_id < pid)))
    rows = (await session.execute(
        stmt.order_by(CollectionItem.added_at.desc(), CollectionItem.post_id.desc()).limit(limit + 1))).all()
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = encode_cursor(t=rows[-1][1], i=rows[-1][0].id)
    items = await posts_svc.hydrate_posts(session, [r[0] for r in rows], viewer_id)
    return CollectionDetail(**CollectionOut.model_validate(coll).model_dump(), items=items, next_cursor=nxt)


async def list_collections(session: AsyncSession, viewer: CurrentUser | None, owner_id: int, limit: int,
                           offset: int) -> Page[CollectionOut]:
    viewer_id = viewer.id if viewer else None
    conds = [Collection.owner_id == owner_id]
    if viewer_id != owner_id:
        owner = await session.get(User, owner_id)
        if owner is None or not owner.is_active or await repo.is_blocked_either_way(session, viewer_id, owner_id):
            raise NotFound("User not found")
        privacy = await session.get(UserPrivacySettings, owner_id)
        if privacy and privacy.is_private and not await repo.is_accepted_follower(session, viewer_id, owner_id):
            raise Forbidden("This account is private", code="private_account")
        conds.append(Collection.is_private.is_(False))
    total = int((await session.execute(select(func.count()).select_from(Collection).where(*conds))).scalar_one())
    rows = (await session.execute(select(Collection).where(*conds).order_by(Collection.created_at.desc(),
                                                                           Collection.id.desc())
                                  .limit(limit).offset(offset))).scalars().all()
    return Page[CollectionOut](items=[CollectionOut.model_validate(c) for c in rows], total=total, limit=limit,
                               offset=offset)
