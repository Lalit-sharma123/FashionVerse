"""Posts: media uploads, creation/editing/scheduling/publishing, reposts, hashtags, mentions, tags,
visibility checks, hydration into API shapes, counters and moderation hooks."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from fastapi import UploadFile
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.config import settings
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.security import utcnow
from app.db.models.business import BrandProfile
from app.db.models.identity import MutedUser, User, UserPrivacySettings, UserProfile
from app.db.models.social import (
    Collection,
    CollectionItem,
    ContentFlag,
    Hashtag,
    MediaUpload,
    Mention,
    Post,
    PostBrandTag,
    PostHashtag,
    PostMedia,
    PostProductTag,
    PostUserTag,
)
from app.integrations import storage
from app.repositories import social as repo
from app.schemas.common import CursorPage, Page, decode_cursor, encode_cursor
from app.schemas.social import (
    MediaRef,
    PostCreate,
    PostMediaOut,
    PostOut,
    PostUpdate,
    ProductTagIn,
    RepostCreate,
    UserBrief,
    UserTagIn,
    UserTagOut,
    ViewerState,
)
from app.services import references
from app.services.badges import check_and_award_badges
from app.services.gamification import award_points
from app.services.notifications import notify
from app.services.platform_settings import get_setting
from app.services.registries import ModerationTarget, register_moderation_target
from app.services.text_moderation import moderate_text
from app.tasks.queue import enqueue

log = get_logger(__name__)

HASHTAG_RE = re.compile(r"(?<![\w&])#(\w{1,100})", re.UNICODE)
MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9_.]{1,30})")
_TAG_NAME_RE = re.compile(r"^\w{1,100}$", re.UNICODE)
MAX_SCHEDULE_AHEAD = timedelta(days=180)


# ---------------------------------------------------------------- parsing
def parse_hashtags(text: str | None) -> list[str]:
    out: list[str] = []
    for m in HASHTAG_RE.finditer(text or ""):
        tag = m.group(1).lower()
        if not tag.isdigit() and tag not in out:
            out.append(tag)
    return out


def normalize_hashtags(values: Sequence[str]) -> list[str]:
    out: list[str] = []
    for raw in values:
        tag = raw.strip().lstrip("#").lower()
        if not tag:
            continue
        if not _TAG_NAME_RE.match(tag) or tag.isdigit():
            raise BadRequest(f"Invalid hashtag '{raw}'", code="invalid_hashtag")
        if tag not in out:
            out.append(tag)
    return out


def parse_mentions(text: str | None) -> list[str]:
    out: list[str] = []
    for m in MENTION_RE.finditer(text or ""):
        name = m.group(1).rstrip(".").lower()
        if name and name not in out:
            out.append(name)
    return out


# ---------------------------------------------------------------- shared helpers
async def limits(session: AsyncSession) -> dict[str, int]:
    return await get_setting(session, "social.limits")


async def notify_user(
    session: AsyncSession, *, recipient_id: int, actor_id: int, type: str, title: str,
    body: str | None = None, data: dict[str, Any] | None = None,
) -> None:
    """notify() already skips self and recipients who blocked the actor; also honour mutes."""
    if recipient_id == actor_id:
        return
    muted = (await session.execute(
        select(MutedUser.muter_id).where(MutedUser.muter_id == recipient_id, MutedUser.muted_id == actor_id)
    )).first()
    if muted:
        return
    await notify(session, user_id=recipient_id, type=type, title=title, body=body, data=data, actor_id=actor_id)


def check_text(text: str | None) -> list[str]:
    """Reject blocked text (400); return flag reasons (empty when clean)."""
    if not text:
        return []
    verdict = moderate_text(text)
    if not verdict.allowed:
        raise BadRequest("This content violates community guidelines", code="content_rejected",
                         details={"reasons": verdict.reasons})
    return verdict.reasons if verdict.action == "flag" else []


async def add_content_flag(session: AsyncSession, target_type: str, target_id: int, reasons: list[str]) -> None:
    if reasons:
        session.add(ContentFlag(target_type=target_type, target_id=target_id, reasons=reasons))
        await session.flush()


async def review_flags(session: AsyncSession, target_type: str, target_id: int) -> None:
    await session.execute(
        update(ContentFlag)
        .where(ContentFlag.target_type == target_type, ContentFlag.target_id == target_id,
               ContentFlag.reviewed_at.is_(None))
        .values(reviewed_at=func.now())
    )


async def has_open_flag(session: AsyncSession, target_type: str, target_id: int) -> bool:
    row = (await session.execute(
        select(ContentFlag.id).where(ContentFlag.target_type == target_type, ContentFlag.target_id == target_id,
                                     ContentFlag.reviewed_at.is_(None)).limit(1)
    )).first()
    return row is not None


async def resolve_mentions(session: AsyncSession, usernames: Sequence[str], actor_id: int) -> list[int]:
    """Usernames → ids of active users who allow mentions and have no block with the actor."""
    if not usernames:
        return []
    rows = (await session.execute(
        select(User.id)
        .outerjoin(UserPrivacySettings, UserPrivacySettings.user_id == User.id)
        .where(
            func.lower(User.username).in_(list(usernames)),
            User.status == "active", User.deleted_at.is_(None), User.id != actor_id,
            func.coalesce(UserPrivacySettings.allow_mentions, True).is_(True),
            ~repo.blocked_between(User.id, actor_id),
        )
    )).scalars().all()
    return list(rows)


def time_cursor_condition(cursor: str | None) -> Any:
    data = decode_cursor(cursor)
    if not data:
        return None
    ts, pid = data.get("t"), data.get("i")
    if not isinstance(ts, datetime) or not isinstance(pid, int):
        raise BadRequest("Invalid cursor")
    return or_(Post.published_at < ts, and_(Post.published_at == ts, Post.id < pid))


async def paginate_posts(
    session: AsyncSession, stmt: Any, *, viewer_id: int | None, limit: int, cursor: str | None
) -> CursorPage[PostOut]:
    """Keyset pagination over (published_at, id) DESC for a select(Post) statement."""
    cond = time_cursor_condition(cursor)
    if cond is not None:
        stmt = stmt.where(cond)
    stmt = stmt.order_by(Post.published_at.desc(), Post.id.desc()).limit(limit + 1)
    rows = list((await session.execute(stmt)).scalars().all())
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = encode_cursor(t=rows[-1].published_at, i=rows[-1].id)
    return CursorPage[PostOut](items=await hydrate_posts(session, rows, viewer_id), next_cursor=nxt)


# ---------------------------------------------------------------- hydration
async def hydrate_posts(
    session: AsyncSession, posts: Sequence[Post], viewer_id: int | None,
    *, extras: dict[int, dict[str, Any]] | None = None,
) -> list[PostOut]:
    """Batch-load everything a post card needs (constant number of queries for any page size)."""
    if not posts:
        return []
    own_ids = {p.id for p in posts}
    orig_ids = {p.repost_of_id for p in posts if p.repost_of_id}
    originals = await repo.load_visible_posts(session, list(orig_ids), viewer_id) if orig_ids else {}
    everything = list(posts) + [o for o in originals.values() if o.id not in own_ids]
    ids = [p.id for p in everything]

    media = await repo.load_media(session, ids)
    tags = await repo.load_hashtags(session, ids)
    mentions = await repo.load_post_mentions(session, ids)
    user_tags = await repo.load_user_tags(session, ids)
    product_tags = await repo.load_product_tags(session, ids)
    brand_tags = await repo.load_brand_tags(session, ids)
    liked, saved, reactions, reposted = await repo.load_viewer_flags(session, ids, viewer_id)
    user_ids = {p.author_id for p in everything} | {t.user_id for ts in user_tags.values() for t in ts}
    briefs = await repo.load_user_briefs(session, user_ids)

    def build(p: Post) -> PostOut:
        is_author = viewer_id is not None and viewer_id == p.author_id
        return PostOut(
            id=p.id, author=UserBrief(**briefs.get(p.author_id, {"id": p.author_id, "username": "unknown"})),
            post_type=p.post_type, caption=p.caption, description=p.description, visibility=p.visibility,
            status=p.status, scheduled_at=p.scheduled_at, published_at=p.published_at, created_at=p.created_at,
            updated_at=p.updated_at, location_name=p.location_name, categories=list(p.categories or []),
            colors=list(p.colors or []), occasion=p.occasion, season=p.season, outfit_details=p.outfit_details,
            outfit_id=p.outfit_id, community_id=p.community_id,
            media=[PostMediaOut.model_validate(m) for m in media.get(p.id, [])],
            hashtags=tags.get(p.id, []), mentions=mentions.get(p.id, []),
            user_tags=[UserTagOut(user=UserBrief(**briefs[t.user_id]), x_pct=t.x_pct, y_pct=t.y_pct)
                       for t in user_tags.get(p.id, []) if t.user_id in briefs],
            product_tags=[{"product_id": t.product_id, "x_pct": t.x_pct, "y_pct": t.y_pct, "label": t.label}
                          for t in product_tags.get(p.id, [])],
            brand_tags=brand_tags.get(p.id, []),
            is_sponsored=p.is_sponsored, sponsor_brand_id=p.sponsor_brand_id, disclosure_label=p.disclosure_label,
            like_count=p.like_count, comment_count=p.comment_count, share_count=p.share_count,
            save_count=p.save_count, repost_count=p.repost_count, view_count=p.view_count,
            hidden_reason=p.hidden_reason if is_author else None, repost_of_id=p.repost_of_id,
            viewer=ViewerState(liked=p.id in liked, saved=p.id in saved, reaction=reactions.get(p.id),
                               reposted=p.id in reposted, is_author=is_author),
        )

    out: list[PostOut] = []
    for p in posts:
        item = build(p)
        if p.repost_of_id:
            orig = originals.get(p.repost_of_id)
            item.repost_of = build(orig) if orig else None
            item.repost_unavailable = orig is None
        for k, v in ((extras or {}).get(p.id) or {}).items():
            setattr(item, k, v)
        out.append(item)
    return out


# ---------------------------------------------------------------- access
def _is_staff(viewer: CurrentUser | None) -> bool:
    return viewer is not None and viewer.has("moderation:review")


async def get_post_or_404(session: AsyncSession, post_id: int, *, for_update: bool = False) -> Post:
    stmt = select(Post).where(Post.id == post_id, Post.deleted_at.is_(None))
    if for_update:
        stmt = stmt.with_for_update()
    post = (await session.execute(stmt)).scalar_one_or_none()
    if post is None:
        raise NotFound("Post not found")
    return post


async def get_visible_post(session: AsyncSession, post_id: int, viewer: CurrentUser | None,
                           *, for_update: bool = False) -> Post:
    """The post if the viewer may see it (author and staff see their own drafts/removed posts), else 404."""
    post = await get_post_or_404(session, post_id, for_update=for_update)
    viewer_id = viewer.id if viewer else None
    if viewer_id == post.author_id or _is_staff(viewer):
        return post
    ok = (await session.execute(select(Post.id).where(Post.id == post_id, repo.post_visible_to(viewer_id)))).first()
    if ok is None:
        raise NotFound("Post not found")
    return post


async def get_post(session: AsyncSession, post_id: int, viewer: CurrentUser | None) -> PostOut:
    post = await get_visible_post(session, post_id, viewer)
    return (await hydrate_posts(session, [post], viewer.id if viewer else None))[0]


# ---------------------------------------------------------------- uploads
async def create_upload(session: AsyncSession, user_id: int, file: UploadFile) -> MediaUpload:
    lim = await limits(session)
    await hit(f"uploads:{user_id}", limit=int(lim["uploads_per_hour"]), window_seconds=3600)
    stored = await storage.save_upload(file, folder="posts", owner_id=user_id)
    up = MediaUpload(
        owner_id=user_id, key=stored.key, url=stored.url,
        media_type="video" if stored.content_type.startswith("video/") else "image",
        content_type=stored.content_type, width=stored.width, height=stored.height, size=stored.size,
    )
    session.add(up)
    await session.flush()
    return up


async def list_my_uploads(session: AsyncSession, user_id: int, limit: int) -> list[MediaUpload]:
    return list((await session.execute(
        select(MediaUpload).where(MediaUpload.owner_id == user_id, MediaUpload.attached_post_id.is_(None))
        .order_by(MediaUpload.created_at.desc()).limit(limit)
    )).scalars().all())


async def delete_upload(session: AsyncSession, user_id: int, upload_id: int) -> None:
    up = await session.get(MediaUpload, upload_id)
    if up is None or up.owner_id != user_id:
        raise NotFound("Upload not found")
    if up.attached_post_id is not None:
        raise Conflict("Upload is attached to a post", code="upload_attached")
    key = up.key
    await session.delete(up)
    await session.flush()
    try:
        await storage.delete(key)
    except Exception:  # orphaned object is harmless; DB row is the source of truth
        log.warning("upload_storage_delete_failed", key=key)


async def _claim_uploads(session: AsyncSession, user_id: int, refs: list[MediaRef], post: Post) -> list[MediaUpload]:
    ids = [r.upload_id for r in refs]
    if len(set(ids)) != len(ids):
        raise BadRequest("Duplicate media in post", code="duplicate_media")
    rows = (await session.execute(
        select(MediaUpload).where(MediaUpload.id.in_(ids)).with_for_update()
    )).scalars().all()
    by_id = {u.id: u for u in rows}
    for i in ids:
        up = by_id.get(i)
        if up is None or up.owner_id != user_id:
            raise BadRequest(f"Upload {i} not found", code="invalid_upload")
        if up.attached_post_id is not None and up.attached_post_id != post.id:
            raise BadRequest(f"Upload {i} is already used by another post", code="upload_attached")
    await session.execute(delete(PostMedia).where(PostMedia.post_id == post.id))
    await session.execute(
        update(MediaUpload).where(MediaUpload.attached_post_id == post.id, MediaUpload.id.not_in(ids))
        .values(attached_post_id=None)
    )
    ordered = [by_id[i] for i in ids]
    for pos, (ref, up) in enumerate(zip(refs, ordered, strict=True)):
        up.attached_post_id = post.id
        session.add(PostMedia(
            post_id=post.id, upload_id=up.id, url=up.url, media_type=up.media_type, width=up.width,
            height=up.height, position=pos, alt_text=ref.alt_text,
            thumbnail_url=up.url if up.media_type == "image" else None,
        ))
    await session.flush()
    return ordered


# ---------------------------------------------------------------- sync of derived rows
async def _sync_hashtags(session: AsyncSession, post: Post, names: list[str], *, counted: bool) -> None:
    lim = await limits(session)
    if len(names) > int(lim["max_hashtags_per_post"]):
        raise BadRequest(f"At most {lim['max_hashtags_per_post']} hashtags per post", code="too_many_hashtags")
    ids: dict[str, int] = {}
    if names:
        await session.execute(pg_insert(Hashtag).values([{"name": n} for n in names]).on_conflict_do_nothing())
        ids = dict((await session.execute(select(Hashtag.name, Hashtag.id).where(Hashtag.name.in_(names)))).all())
    existing = set((await session.execute(
        select(PostHashtag.hashtag_id).where(PostHashtag.post_id == post.id))).scalars())
    want = set(ids.values())
    added, removed = want - existing, existing - want
    if removed:
        await session.execute(delete(PostHashtag).where(PostHashtag.post_id == post.id,
                                                        PostHashtag.hashtag_id.in_(removed)))
    if added:
        await session.execute(pg_insert(PostHashtag).values(
            [{"post_id": post.id, "hashtag_id": h} for h in added]).on_conflict_do_nothing())
    if counted:
        if added:
            await session.execute(update(Hashtag).where(Hashtag.id.in_(added))
                                  .values(post_count=Hashtag.post_count + 1, last_used_at=func.now()))
        if removed:
            await session.execute(update(Hashtag).where(Hashtag.id.in_(removed))
                                  .values(post_count=func.greatest(Hashtag.post_count - 1, 0)))


async def _sync_post_mentions(session: AsyncSession, post: Post, actor_id: int) -> list[int]:
    """Re-derive mentions from the caption; returns newly-added mentioned user ids."""
    lim = await limits(session)
    names = parse_mentions(post.caption)[: int(lim["max_mentions_per_text"])]
    want = set(await resolve_mentions(session, names, actor_id))
    existing = set((await session.execute(
        select(Mention.mentioned_user_id).where(Mention.post_id == post.id))).scalars())
    if existing - want:
        await session.execute(delete(Mention).where(Mention.post_id == post.id,
                                                    Mention.mentioned_user_id.in_(existing - want)))
    added = want - existing
    for uid in added:
        session.add(Mention(post_id=post.id, mentioned_user_id=uid))
    await session.flush()
    return sorted(added)


async def _sync_user_tags(session: AsyncSession, post: Post, tags: list[UserTagIn], actor_id: int) -> list[int]:
    lim = await limits(session)
    if len(tags) > int(lim["max_user_tags"]):
        raise BadRequest(f"At most {lim['max_user_tags']} people can be tagged", code="too_many_tags")
    wanted = {t.user_id: t for t in tags}
    if wanted:
        allowed = set((await session.execute(
            select(User.id)
            .outerjoin(UserPrivacySettings, UserPrivacySettings.user_id == User.id)
            .where(User.id.in_(list(wanted)), User.status == "active", User.deleted_at.is_(None),
                   func.coalesce(UserPrivacySettings.allow_tagging, True).is_(True),
                   ~repo.blocked_between(User.id, actor_id))
        )).scalars())
        refused = [uid for uid in wanted if uid not in allowed]
        if refused:
            raise BadRequest("Some people cannot be tagged", code="tagging_not_allowed",
                             details={"user_ids": refused})
    existing = set((await session.execute(
        select(PostUserTag.user_id).where(PostUserTag.post_id == post.id))).scalars())
    await session.execute(delete(PostUserTag).where(PostUserTag.post_id == post.id))
    for uid, t in wanted.items():
        session.add(PostUserTag(post_id=post.id, user_id=uid, x_pct=t.x_pct, y_pct=t.y_pct))
    await session.flush()
    return sorted(set(wanted) - existing - {actor_id})


async def _sync_product_tags(session: AsyncSession, post: Post, tags: list[ProductTagIn]) -> None:
    lim = await limits(session)
    if len(tags) > int(lim["max_product_tags"]):
        raise BadRequest(f"At most {lim['max_product_tags']} products can be tagged", code="too_many_tags")
    await references.require_live_products(session, [t.product_id for t in tags])
    await session.execute(delete(PostProductTag).where(PostProductTag.post_id == post.id))
    for t in tags:
        session.add(PostProductTag(post_id=post.id, product_id=t.product_id, x_pct=t.x_pct, y_pct=t.y_pct,
                                   label=t.label))
    await session.flush()


async def _sync_brand_tags(session: AsyncSession, post: Post, brand_ids: list[int]) -> None:
    ids = sorted(set(brand_ids))
    if ids:
        found = set((await session.execute(
            select(BrandProfile.id).where(BrandProfile.id.in_(ids), BrandProfile.deleted_at.is_(None)))).scalars())
        missing = [b for b in ids if b not in found]
        if missing:
            raise BadRequest("Unknown brand", code="invalid_brand", details={"brand_ids": missing})
    await session.execute(delete(PostBrandTag).where(PostBrandTag.post_id == post.id))
    for b in ids:
        session.add(PostBrandTag(post_id=post.id, brand_id=b))
    await session.flush()


async def _apply_sponsorship(session: AsyncSession, post: Post, brand_id: int | None, label: str | None) -> None:
    brand = await session.get(BrandProfile, brand_id) if brand_id else None
    if brand is None or brand.deleted_at is not None:
        raise BadRequest("Sponsor brand not found", code="invalid_brand")
    post.is_sponsored = True
    post.sponsor_brand_id = brand.id
    post.disclosure_label = (label or "").strip() or f"Paid partnership with {brand.name}"


def _quality(post: Post, media_count: int, has_alt_text: bool, hashtag_count: int, flagged: bool) -> float:
    q = 0.4
    if post.caption and len(post.caption.strip()) >= 20:
        q += 0.15
    if media_count > 1:
        q += 0.1
    if post.categories:
        q += 0.1
    if post.outfit_details and post.outfit_details.get("pieces"):
        q += 0.1
    if has_alt_text:
        q += 0.05
    if post.description:
        q += 0.05
    if hashtag_count > 15:
        q -= 0.2
    if flagged:
        q -= 0.3
    return round(min(1.0, max(0.0, q)), 3)


# ---------------------------------------------------------------- counters & publish side-effects
async def adjust_published_counters(session: AsyncSession, post: Post, delta: int) -> None:
    """Keep denormalised counters in step with the set of live published posts."""
    if post.post_type != "repost":
        await session.execute(update(UserProfile).where(UserProfile.user_id == post.author_id)
                              .values(posts_count=func.greatest(UserProfile.posts_count + delta, 0)))
    tag_ids = select(PostHashtag.hashtag_id).where(PostHashtag.post_id == post.id).scalar_subquery()
    values: dict[str, Any] = {"post_count": func.greatest(Hashtag.post_count + delta, 0)}
    if delta > 0:
        values["last_used_at"] = func.now()
    await session.execute(update(Hashtag).where(Hashtag.id.in_(tag_ids)).values(**values))
    if post.repost_of_id:
        await session.execute(update(Post).where(Post.id == post.repost_of_id)
                              .values(repost_count=func.greatest(Post.repost_count + delta, 0)))


async def _can_see(session: AsyncSession, post_id: int, user_id: int) -> bool:
    return (await session.execute(
        select(Post.id).where(Post.id == post_id, repo.post_visible_to(user_id)))).first() is not None


async def _notify_people(session: AsyncSession, post: Post, actor_id: int, *, mentioned: Sequence[int],
                         tagged: Sequence[int]) -> None:
    done: set[int] = set()
    for uid, kind in [*((u, "tag") for u in tagged), *((u, "mention") for u in mentioned)]:
        if uid in done or uid == actor_id:
            continue
        done.add(uid)
        if not await _can_see(session, post.id, uid):
            continue
        title = "tagged you in a post" if kind == "tag" else "mentioned you in a post"
        await notify_user(session, recipient_id=uid, actor_id=actor_id, type="mention", title=title,
                          data={"post_id": post.id, "kind": kind})


async def _on_published(session: AsyncSession, post: Post) -> None:
    await session.flush()
    await adjust_published_counters(session, post, +1)
    mentioned = list((await session.execute(
        select(Mention.mentioned_user_id).where(Mention.post_id == post.id))).scalars())
    tagged = list((await session.execute(select(PostUserTag.user_id).where(PostUserTag.post_id == post.id))).scalars())
    await _notify_people(session, post, post.author_id, mentioned=mentioned, tagged=tagged)
    if post.repost_of_id:
        orig_author = (await session.execute(select(Post.author_id).where(Post.id == post.repost_of_id))).scalar()
        if orig_author is not None:
            await notify_user(session, recipient_id=orig_author, actor_id=post.author_id, type="repost",
                              title="reposted your post", data={"post_id": post.repost_of_id, "repost_id": post.id})
    else:
        await award_points(session, post.author_id, "post", community_id=post.community_id)
        await check_and_award_badges(session, post.author_id)  # e.g. first_post, granted right away


async def _publish(session: AsyncSession, post: Post, now: datetime) -> None:
    post.status = "published"
    post.published_at = now
    await _on_published(session, post)
    enqueue("ai.index_post_media", post.id, session=session)  # visual search index, after commit


def _check_schedule(when: datetime | None, now: datetime) -> None:
    if when is None:
        raise BadRequest("scheduled_at is required", code="invalid_schedule")
    if when <= now:
        raise BadRequest("scheduled_at must be in the future", code="invalid_schedule")
    if when > now + MAX_SCHEDULE_AHEAD:
        raise BadRequest("Posts can be scheduled at most 180 days ahead", code="invalid_schedule")


# ---------------------------------------------------------------- create / update / delete
async def create_post(session: AsyncSession, user: CurrentUser, body: PostCreate) -> PostOut:
    lim = await limits(session)
    await hit(f"posts:create:{user.id}", limit=int(lim["posts_per_hour"]), window_seconds=3600)
    now = utcnow()
    if len(body.media) > int(lim["max_media_per_post"]):
        raise BadRequest(f"At most {lim['max_media_per_post']} media per post", code="too_many_media")
    if body.status != "draft" and not body.media:
        raise BadRequest("A post needs at least one photo or video", code="media_required")
    if body.status == "scheduled":
        _check_schedule(body.scheduled_at, now)
    if body.outfit_id is not None:
        await references.require_own_outfit(session, user.id, body.outfit_id)
    if body.community_id is not None:
        await references.require_community_poster(session, user.id, body.community_id)
    flags = check_text(body.caption) + check_text(body.description)
    hashtags = list(dict.fromkeys(parse_hashtags(body.caption) + normalize_hashtags(body.hashtags)))

    post = Post(
        author_id=user.id, post_type=body.post_type or "image", caption=body.caption,
        description=body.description, visibility=body.visibility, status=body.status,
        scheduled_at=body.scheduled_at if body.status == "scheduled" else None,
        location_name=body.location_name, categories=body.categories, colors=body.colors,
        occasion=body.occasion, season=body.season,
        outfit_details=body.outfit_details.model_dump(exclude_none=True) if body.outfit_details else None,
        outfit_id=body.outfit_id, community_id=body.community_id,
    )
    if body.is_sponsored:
        await _apply_sponsorship(session, post, body.sponsor_brand_id, body.disclosure_label)
    session.add(post)
    await session.flush()

    uploads = await _claim_uploads(session, user.id, body.media, post) if body.media else []
    has_video = any(u.media_type == "video" for u in uploads)
    if body.post_type is None:
        post.post_type = "video" if has_video else ("outfit" if body.outfit_details or body.outfit_id else "image")
    elif body.post_type == "video" and not has_video and body.status != "draft":
        raise BadRequest("Video posts need a video", code="media_required")

    await _sync_hashtags(session, post, hashtags, counted=False)
    await _sync_post_mentions(session, post, user.id)
    await _sync_user_tags(session, post, body.user_tags, user.id)
    await _sync_product_tags(session, post, body.product_tags)
    brand_ids = list(body.brand_tags) + ([post.sponsor_brand_id] if post.sponsor_brand_id else [])
    await _sync_brand_tags(session, post, brand_ids)
    post.quality_score = _quality(post, len(body.media), any(m.alt_text for m in body.media), len(hashtags),
                                  bool(flags))
    await add_content_flag(session, "post", post.id, flags)
    if body.status == "published":
        await _publish(session, post, now)
    await session.flush()
    await session.refresh(post)
    return (await hydrate_posts(session, [post], user.id))[0]


async def _own_post(session: AsyncSession, user: CurrentUser, post_id: int) -> Post:
    post = await get_post_or_404(session, post_id, for_update=True)
    if post.author_id != user.id:
        if not await _can_see(session, post.id, user.id):
            raise NotFound("Post not found")
        raise Forbidden("Only the author can change this post")
    return post


async def update_post(session: AsyncSession, user: CurrentUser, post_id: int, body: PostUpdate) -> PostOut:
    post = await _own_post(session, user, post_id)
    if post.status == "removed":
        raise Forbidden("This post was removed by moderation", code="post_removed")
    fields = body.model_fields_set
    counted = post.status == "published"
    now = utcnow()
    flags: list[str] = []
    old_caption = post.caption

    if "caption" in fields:
        flags += check_text(body.caption)
        post.caption = body.caption
    if "description" in fields:
        flags += check_text(body.description)
        post.description = body.description
    for name in ("categories", "colors"):
        if name in fields:
            setattr(post, name, getattr(body, name) or [])
    for name in ("occasion", "season", "location_name"):
        if name in fields:
            setattr(post, name, getattr(body, name))
    if "visibility" in fields and body.visibility:
        post.visibility = body.visibility
    if "outfit_details" in fields:
        post.outfit_details = body.outfit_details.model_dump(exclude_none=True) if body.outfit_details else None

    if "scheduled_at" in fields:
        if post.status != "scheduled":
            raise BadRequest("Only scheduled posts can be rescheduled", code="invalid_schedule")
        _check_schedule(body.scheduled_at, now)
        post.scheduled_at = body.scheduled_at

    if "media" in fields and body.media is not None:
        if post.status not in ("draft", "scheduled"):
            raise BadRequest("Media can only be changed before publishing", code="media_locked")
        lim = await limits(session)
        if len(body.media) > int(lim["max_media_per_post"]):
            raise BadRequest(f"At most {lim['max_media_per_post']} media per post", code="too_many_media")
        if post.status == "scheduled" and not body.media:
            raise BadRequest("A post needs at least one photo or video", code="media_required")
        await _claim_uploads(session, user.id, body.media, post)

    if "is_sponsored" in fields or "sponsor_brand_id" in fields or "disclosure_label" in fields:
        want = body.is_sponsored if body.is_sponsored is not None else post.is_sponsored
        if not want:
            if post.is_sponsored and post.published_at is not None:
                raise BadRequest("Paid-partnership disclosure cannot be removed from a published post",
                                 code="disclosure_locked")
            post.is_sponsored, post.sponsor_brand_id, post.disclosure_label = False, None, None
        else:
            await _apply_sponsorship(session, post, body.sponsor_brand_id or post.sponsor_brand_id,
                                     body.disclosure_label if "disclosure_label" in fields else post.disclosure_label)

    if "caption" in fields or "hashtags" in fields:
        current = set((await repo.load_hashtags(session, [post.id])).get(post.id, []))
        if "hashtags" in fields and body.hashtags is not None:
            explicit = normalize_hashtags(body.hashtags)
        else:
            explicit = sorted(current - set(parse_hashtags(old_caption)))
        await _sync_hashtags(session, post, list(dict.fromkeys(parse_hashtags(post.caption) + explicit)),
                             counted=counted)
    new_mentions: list[int] = []
    if "caption" in fields:
        new_mentions = await _sync_post_mentions(session, post, user.id)
    new_tags: list[int] = []
    if "user_tags" in fields and body.user_tags is not None:
        new_tags = await _sync_user_tags(session, post, body.user_tags, user.id)
    if "product_tags" in fields and body.product_tags is not None:
        await _sync_product_tags(session, post, body.product_tags)
    if "brand_tags" in fields or "is_sponsored" in fields or "sponsor_brand_id" in fields:
        current_brands = list((await session.execute(
            select(PostBrandTag.brand_id).where(PostBrandTag.post_id == post.id))).scalars())
        brands = list(body.brand_tags) if body.brand_tags is not None else current_brands
        if post.sponsor_brand_id:
            brands.append(post.sponsor_brand_id)
        await _sync_brand_tags(session, post, brands)

    media_rows = (await repo.load_media(session, [post.id])).get(post.id, [])
    tag_count = len((await repo.load_hashtags(session, [post.id])).get(post.id, []))
    flagged = bool(flags) or await has_open_flag(session, "post", post.id)
    post.quality_score = _quality(post, len(media_rows), any(m.alt_text for m in media_rows), tag_count, flagged)
    await add_content_flag(session, "post", post.id, flags)
    if counted:
        await _notify_people(session, post, user.id, mentioned=new_mentions, tagged=new_tags)
    await session.flush()
    await session.refresh(post)
    return (await hydrate_posts(session, [post], user.id))[0]


async def delete_post(session: AsyncSession, user: CurrentUser, post_id: int) -> None:
    post = await _own_post(session, user, post_id)
    if post.status == "published":
        await adjust_published_counters(session, post, -1)
    post.deleted_at = utcnow()
    # Remove from everyone's collections so their item counts stay truthful.
    coll_ids = list((await session.execute(
        delete(CollectionItem).where(CollectionItem.post_id == post.id).returning(CollectionItem.collection_id)
    )).scalars())
    if coll_ids:
        for cid in coll_ids:
            await session.execute(update(Collection).where(Collection.id == cid)
                                  .values(items_count=func.greatest(Collection.items_count - 1, 0)))
    await session.flush()
    enqueue("ai.index_post_media", post.id, session=session)  # drops it from the visual index


async def publish_post(session: AsyncSession, user: CurrentUser, post_id: int) -> PostOut:
    post = await _own_post(session, user, post_id)
    if post.status not in ("draft", "scheduled"):
        raise Conflict("Post is already published", code="already_published")
    has_media = (await session.execute(select(PostMedia.id).where(PostMedia.post_id == post.id).limit(1))).first()
    if post.post_type != "repost" and not has_media:
        raise BadRequest("A post needs at least one photo or video", code="media_required")
    await _publish(session, post, utcnow())
    await session.flush()
    await session.refresh(post)
    return (await hydrate_posts(session, [post], user.id))[0]


async def publish_due_posts(session: AsyncSession, now: datetime) -> int:
    """Scheduler entry point: publish every scheduled post whose time has come. Safe to run concurrently."""
    rows = (await session.execute(
        select(Post).where(Post.status == "scheduled", Post.scheduled_at <= now, Post.deleted_at.is_(None))
        .order_by(Post.scheduled_at).limit(500).with_for_update(skip_locked=True)
    )).scalars().all()
    for post in rows:
        await _publish(session, post, now)
    await session.flush()
    return len(rows)


async def list_own_by_status(session: AsyncSession, user_id: int, status: str, limit: int, offset: int
                             ) -> Page[PostOut]:
    base = select(Post).where(Post.author_id == user_id, Post.status == status, Post.deleted_at.is_(None))
    total = int((await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
    order = Post.scheduled_at.asc() if status == "scheduled" else Post.updated_at.desc()
    rows = (await session.execute(base.order_by(order, Post.id.desc()).limit(limit).offset(offset))).scalars().all()
    return Page[PostOut](items=await hydrate_posts(session, rows, user_id), total=total, limit=limit, offset=offset)


async def list_user_posts(session: AsyncSession, user_id: int, viewer: CurrentUser | None, limit: int,
                          cursor: str | None, post_type: str | None = None) -> CursorPage[PostOut]:
    viewer_id = viewer.id if viewer else None
    author = await session.get(User, user_id)
    if author is None or not author.is_active or await repo.is_blocked_either_way(session, viewer_id, user_id):
        raise NotFound("User not found")
    if viewer_id != user_id:
        privacy = await session.get(UserPrivacySettings, user_id)
        if privacy and privacy.is_private and not await repo.is_accepted_follower(session, viewer_id, user_id):
            raise Forbidden("This account is private", code="private_account")
    stmt = select(Post).where(Post.author_id == user_id, repo.post_visible_to(viewer_id))
    if post_type:
        stmt = stmt.where(Post.post_type == post_type)
    return await paginate_posts(session, stmt, viewer_id=viewer_id, limit=limit, cursor=cursor)


async def repost(session: AsyncSession, user: CurrentUser, post_id: int, body: RepostCreate) -> PostOut:
    lim = await limits(session)
    await hit(f"posts:create:{user.id}", limit=int(lim["posts_per_hour"]), window_seconds=3600)
    target = await get_visible_post(session, post_id, user)
    if target.status != "published" or target.hidden_reason:
        raise NotFound("Post not found")
    root = target
    if target.post_type == "repost" and target.repost_of_id:
        root = await get_visible_post(session, target.repost_of_id, user)
    if root.author_id == user.id:
        raise BadRequest("You cannot repost your own post", code="cannot_repost")
    privacy = await session.get(UserPrivacySettings, root.author_id)
    if root.visibility != "public" or (privacy is not None and privacy.is_private):
        raise Forbidden("This post cannot be reposted", code="cannot_repost")
    flags = check_text(body.caption)
    post = Post(author_id=user.id, post_type="repost", repost_of_id=root.id, caption=body.caption,
                visibility=body.visibility, status="published", published_at=utcnow(),
                categories=list(root.categories or []), quality_score=root.quality_score)
    try:
        async with session.begin_nested():
            session.add(post)
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("You already reposted this", code="already_reposted") from exc
    await _sync_hashtags(session, post, parse_hashtags(body.caption), counted=False)
    await _sync_post_mentions(session, post, user.id)
    await add_content_flag(session, "post", post.id, flags)
    await _on_published(session, post)
    await session.flush()
    await session.refresh(post)
    return (await hydrate_posts(session, [post], user.id))[0]


def share_url(post_id: int) -> str:
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}/p/{post_id}"


# ---------------------------------------------------------------- moderation hooks
async def _post_owner(session: AsyncSession, post_id: int) -> int | None:
    return (await session.execute(select(Post.author_id).where(Post.id == post_id))).scalar_one_or_none()


async def _post_hide(session: AsyncSession, post_id: int, reason: str) -> None:
    post = (await session.execute(select(Post).where(Post.id == post_id).with_for_update())).scalar_one_or_none()
    if post is None:
        return
    if post.status == "published" and post.deleted_at is None:
        await adjust_published_counters(session, post, -1)
    post.status = "removed"
    post.hidden_reason = (reason or "Removed by moderation")[:255]
    await review_flags(session, "post", post_id)
    await session.flush()


async def _post_restore(session: AsyncSession, post_id: int) -> None:
    post = (await session.execute(select(Post).where(Post.id == post_id).with_for_update())).scalar_one_or_none()
    if post is None:
        return
    if post.status == "removed":
        if post.published_at is not None:
            post.status = "published"
        elif post.scheduled_at is not None:
            post.status = "scheduled"
        else:
            post.status = "draft"
        if post.status == "published" and post.deleted_at is None:
            await adjust_published_counters(session, post, +1)
    post.hidden_reason = None
    await review_flags(session, "post", post_id)
    await session.flush()


register_moderation_target("post", ModerationTarget(owner_of=_post_owner, hide=_post_hide, restore=_post_restore))
