"""Query helpers for posts and engagement: visibility predicates and batch loaders (no business rules)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, false, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models.business import BrandProfile
from app.db.models.follows import Follow
from app.db.models.identity import BlockedUser, MutedUser, User, UserPrivacySettings, UserProfile
from app.db.models.social import (
    Bookmark,
    Comment,
    CommentReaction,
    ContentFlag,
    Hashtag,
    Like,
    Mention,
    Post,
    PostBrandTag,
    PostHashtag,
    PostMedia,
    PostProductTag,
    PostReaction,
    PostUserTag,
    RecommendationEvent,
)
from app.repositories.base import BaseRepository


class PostRepository(BaseRepository[Post]):
    model = Post


class CommentRepository(BaseRepository[Comment]):
    model = Comment


# ---------------------------------------------------------------- predicates
def blocked_between(user_col: Any, viewer_id: int | None) -> ColumnElement[bool]:
    """True when `viewer_id` and the user in `user_col` have blocked each other in either direction."""
    if viewer_id is None:
        return false()
    return or_(
        exists().where(BlockedUser.blocker_id == viewer_id, BlockedUser.blocked_id == user_col),
        exists().where(BlockedUser.blocker_id == user_col, BlockedUser.blocked_id == viewer_id),
    )


def follows_accepted(viewer_id: int | None, author_col: Any) -> ColumnElement[bool]:
    if viewer_id is None:
        return false()
    return exists().where(
        Follow.follower_id == viewer_id, Follow.followee_id == author_col, Follow.status == "accepted"
    )


def author_is_private(author_col: Any) -> ColumnElement[bool]:
    return exists().where(UserPrivacySettings.user_id == author_col, UserPrivacySettings.is_private.is_(True))


def author_active(author_col: Any) -> ColumnElement[bool]:
    # Aliased so the subquery never auto-correlates away when the outer query already selects from users.
    author = aliased(User)
    return exists().where(author.id == author_col, author.status == "active", author.deleted_at.is_(None))


def post_visible_to(viewer_id: int | None) -> ColumnElement[bool]:
    """Published, live, not hidden, author active, no block either way, and audience rules satisfied:
    the author sees everything; otherwise 'private' posts are hidden, and followers-only posts or posts by
    private accounts require an accepted follow."""
    is_follower = follows_accepted(viewer_id, Post.author_id)
    audience = and_(
        Post.visibility != "private",
        or_(is_follower, and_(Post.visibility == "public", ~author_is_private(Post.author_id))),
    )
    if viewer_id is not None:
        audience = or_(Post.author_id == viewer_id, audience)
    return and_(
        Post.deleted_at.is_(None),
        Post.status == "published",
        Post.hidden_reason.is_(None),
        author_active(Post.author_id),
        ~blocked_between(Post.author_id, viewer_id),
        audience,
    )


def feed_exclusions(viewer_id: int | None) -> ColumnElement[bool]:
    """Extra feed-only exclusions: muted authors and posts the viewer hid / marked not interested."""
    if viewer_id is None:
        return true()
    return and_(
        ~exists().where(MutedUser.muter_id == viewer_id, MutedUser.muted_id == Post.author_id),
        ~exists().where(
            RecommendationEvent.user_id == viewer_id,
            RecommendationEvent.post_id == Post.id,
            RecommendationEvent.event.in_(("hide", "not_interested", "report")),
        ),
    )


def no_open_flags(target_type: str, id_col: Any) -> ColumnElement[bool]:
    return ~exists().where(
        ContentFlag.target_type == target_type, ContentFlag.target_id == id_col, ContentFlag.reviewed_at.is_(None)
    )


# ---------------------------------------------------------------- batch loaders
async def load_visible_posts(
    session: AsyncSession, ids: Sequence[int], viewer_id: int | None, *, feed: bool = False
) -> dict[int, Post]:
    if not ids:
        return {}
    cond = post_visible_to(viewer_id)
    if feed:
        cond = and_(cond, feed_exclusions(viewer_id))
    rows = (await session.execute(select(Post).where(Post.id.in_(list(ids)), cond))).scalars().all()
    return {p.id: p for p in rows}


async def load_user_briefs(session: AsyncSession, user_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    ids = list({i for i in user_ids if i is not None})
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(User.id, User.username, User.is_verified, UserProfile.display_name, UserProfile.avatar_url)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .where(User.id.in_(ids))
        )
    ).all()
    return {
        r.id: {"id": r.id, "username": r.username, "is_verified": r.is_verified,
               "display_name": r.display_name, "avatar_url": r.avatar_url}
        for r in rows
    }


async def load_media(session: AsyncSession, post_ids: Sequence[int]) -> dict[int, list[PostMedia]]:
    out: dict[int, list[PostMedia]] = defaultdict(list)
    if post_ids:
        rows = (
            await session.execute(
                select(PostMedia).where(PostMedia.post_id.in_(post_ids)).order_by(PostMedia.post_id, PostMedia.position)
            )
        ).scalars().all()
        for m in rows:
            out[m.post_id].append(m)
    return out


async def load_hashtags(session: AsyncSession, post_ids: Sequence[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = defaultdict(list)
    if post_ids:
        rows = (
            await session.execute(
                select(PostHashtag.post_id, Hashtag.name)
                .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
                .where(PostHashtag.post_id.in_(post_ids))
                .order_by(Hashtag.name)
            )
        ).all()
        for pid, name in rows:
            out[pid].append(name)
    return out


async def load_post_mentions(session: AsyncSession, post_ids: Sequence[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = defaultdict(list)
    if post_ids:
        rows = (
            await session.execute(
                select(Mention.post_id, User.username)
                .join(User, User.id == Mention.mentioned_user_id)
                .where(Mention.post_id.in_(post_ids))
                .order_by(Mention.id)
            )
        ).all()
        for pid, username in rows:
            out[pid].append(username)
    return out


async def load_user_tags(session: AsyncSession, post_ids: Sequence[int]) -> dict[int, list[PostUserTag]]:
    out: dict[int, list[PostUserTag]] = defaultdict(list)
    if post_ids:
        for t in (await session.execute(select(PostUserTag).where(PostUserTag.post_id.in_(post_ids)))).scalars():
            out[t.post_id].append(t)
    return out


async def load_product_tags(session: AsyncSession, post_ids: Sequence[int]) -> dict[int, list[PostProductTag]]:
    out: dict[int, list[PostProductTag]] = defaultdict(list)
    if post_ids:
        rows = await session.execute(
            select(PostProductTag).where(PostProductTag.post_id.in_(post_ids)).order_by(PostProductTag.id)
        )
        for t in rows.scalars():
            out[t.post_id].append(t)
    return out


async def load_brand_tags(session: AsyncSession, post_ids: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = defaultdict(list)
    if post_ids:
        rows = (
            await session.execute(
                select(PostBrandTag.post_id, BrandProfile.id, BrandProfile.name, BrandProfile.slug)
                .join(BrandProfile, BrandProfile.id == PostBrandTag.brand_id)
                .where(PostBrandTag.post_id.in_(post_ids), BrandProfile.deleted_at.is_(None))
            )
        ).all()
        for pid, bid, name, slug in rows:
            out[pid].append({"brand_id": bid, "name": name, "slug": slug})
    return out


async def load_viewer_flags(
    session: AsyncSession, post_ids: Sequence[int], viewer_id: int | None
) -> tuple[set[int], set[int], dict[int, str], set[int]]:
    """(liked ids, saved ids, reaction by post, reposted original ids) for the viewer."""
    if viewer_id is None or not post_ids:
        return set(), set(), {}, set()
    liked = set((await session.execute(
        select(Like.post_id).where(Like.user_id == viewer_id, Like.post_id.in_(post_ids)))).scalars())
    saved = set((await session.execute(
        select(Bookmark.post_id).where(Bookmark.user_id == viewer_id, Bookmark.post_id.in_(post_ids)))).scalars())
    reactions = dict((await session.execute(
        select(PostReaction.post_id, PostReaction.emoji)
        .where(PostReaction.user_id == viewer_id, PostReaction.post_id.in_(post_ids)))).all())
    reposted = set((await session.execute(
        select(Post.repost_of_id).where(Post.author_id == viewer_id, Post.repost_of_id.in_(post_ids),
                                        Post.deleted_at.is_(None)))).scalars())
    return liked, saved, reactions, reposted


async def load_comment_viewer_reactions(
    session: AsyncSession, comment_ids: Sequence[int], viewer_id: int | None
) -> dict[int, str]:
    if viewer_id is None or not comment_ids:
        return {}
    return dict((await session.execute(
        select(CommentReaction.comment_id, CommentReaction.emoji)
        .where(CommentReaction.user_id == viewer_id, CommentReaction.comment_id.in_(comment_ids)))).all())


async def is_blocked_either_way(session: AsyncSession, a: int | None, b: int) -> bool:
    if a is None or a == b:
        return False
    row = (await session.execute(
        select(BlockedUser.blocker_id).where(
            or_(and_(BlockedUser.blocker_id == a, BlockedUser.blocked_id == b),
                and_(BlockedUser.blocker_id == b, BlockedUser.blocked_id == a))
        ).limit(1)
    )).first()
    return row is not None


async def is_accepted_follower(session: AsyncSession, follower_id: int | None, followee_id: int) -> bool:
    if follower_id is None:
        return False
    row = (await session.execute(
        select(Follow.status).where(Follow.follower_id == follower_id, Follow.followee_id == followee_id)
    )).first()
    return row is not None and row[0] == "accepted"
