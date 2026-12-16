"""Global search across users, creators, brands, posts, products, communities and hashtags.

Reuses each module's own search and visibility rules:
* users/creators: prefix match on `lower(username)` / `lower(display_name)` (the `text_pattern_ops` prefix
  indexes), visible accounts only, no block in either direction; signed-out callers never see private accounts.
* posts: `explore.search_posts` (full-text `search_vector`, `#tag` queries, `post_visible_to`, feed exclusions).
* products: `catalog_search.search_products` (websearch tsquery + name match, `visible_conditions`).
* hashtags: `explore.search_hashtags` (prefix). Brands: live (`deleted_at IS NULL`) brands by name/slug.
* communities: live communities by name/category; signed-out callers only see public ones, signed-in callers
  see the same listing as community discovery (private communities are discoverable, their content is not).

User-typed text is LIKE-escaped everywhere. `type=all` returns a few of each; a single type is paginated with
`next_cursor` (an offset cursor, or the post feed cursor for posts).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.exceptions import BadRequest
from app.db.models.business import BrandProfile, CreatorProfile
from app.db.models.communities import Community
from app.db.models.identity import User, UserProfile
from app.repositories.social import author_is_private
from app.schemas.common import PaginationParams, decode_cursor, encode_cursor
from app.services import catalog_search, communities, explore
from app.services import creators as creators_svc
from app.services.follows import not_blocked_with, visible_user_filter
from app.services.products import product_cards

SEARCH_TYPES = ("all", "users", "creators", "brands", "posts", "products", "communities", "hashtags")
ALL_PER_TYPE = 5
MAX_QUERY = 100
MAX_OFFSET = 1_000


def like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _people_filters(viewer_id: int | None, q: str) -> list[Any]:
    prefix = f"{like_escape(q.lstrip('@').lower())}%"
    filters = [
        or_(func.lower(User.username).like(prefix, escape="\\"), func.lower(UserProfile.display_name).like(prefix, escape="\\")),
        visible_user_filter(),
        not_blocked_with(viewer_id, User.id),
    ]
    if viewer_id is None:
        filters.append(~author_is_private(User.id))
    return filters


def _exact_first(q: str) -> Any:
    return case((func.lower(User.username) == q.lstrip("@").lower(), 0), else_=1)


async def search_users(session: AsyncSession, viewer_id: int | None, q: str, limit: int, offset: int
                       ) -> tuple[list[dict[str, Any]], bool]:
    rows = (await session.execute(
        select(User.id, User.username, UserProfile.display_name, UserProfile.avatar_url, User.is_verified,
               User.account_type)
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(*_people_filters(viewer_id, q))
        .order_by(_exact_first(q), User.is_verified.desc(), UserProfile.followers_count.desc(), User.id)
        .limit(limit + 1).offset(offset)
    )).all()
    return [r._asdict() for r in rows[:limit]], len(rows) > limit


async def search_creators(session: AsyncSession, viewer_id: int | None, q: str, limit: int, offset: int
                          ) -> tuple[list[dict[str, Any]], bool]:
    rows = (await session.execute(
        creators_svc.creator_card_query().where(*_people_filters(viewer_id, q))
        .order_by(_exact_first(q), CreatorProfile.is_verified.desc(), UserProfile.followers_count.desc(),
                  CreatorProfile.user_id)
        .limit(limit + 1).offset(offset)
    )).all()
    return [creators_svc.card_from_row(r) for r in rows[:limit]], len(rows) > limit


async def search_brands(session: AsyncSession, q: str, limit: int, offset: int) -> tuple[list[BrandProfile], bool]:
    escaped = like_escape(q.lower())
    rows = (await session.execute(
        select(BrandProfile)
        .where(BrandProfile.deleted_at.is_(None),
               or_(func.lower(BrandProfile.name).like(f"%{escaped}%", escape="\\"),
                   BrandProfile.slug.like(f"{escaped}%", escape="\\")))
        .order_by(case((func.lower(BrandProfile.name).like(f"{escaped}%", escape="\\"), 0), else_=1),
                  BrandProfile.is_verified.desc(), BrandProfile.followers_count.desc(), BrandProfile.id)
        .limit(limit + 1).offset(offset)
    )).scalars().all()
    return list(rows[:limit]), len(rows) > limit


async def search_communities(session: AsyncSession, viewer_id: int | None, q: str, limit: int, offset: int
                             ) -> tuple[list[Any], bool]:
    escaped = like_escape(q.lower())
    filters: list[Any] = [
        Community.deleted_at.is_(None),
        or_(func.lower(Community.name).like(f"%{escaped}%", escape="\\"),
            func.lower(func.coalesce(Community.category, "")).like(f"{escaped}%", escape="\\")),
        not_blocked_with(viewer_id, Community.owner_id),
    ]
    if viewer_id is None:
        filters.append(Community.visibility == "public")
    rows = (await session.execute(
        select(Community).where(*filters)
        .order_by(Community.members_count.desc(), Community.posts_count.desc(), Community.id.desc())
        .limit(limit + 1).offset(offset)
    )).scalars().all()
    return [await communities.community_out(session, c, viewer_id) for c in rows[:limit]], len(rows) > limit


async def search_products(session: AsyncSession, q: str, limit: int, offset: int) -> tuple[list[dict[str, Any]], bool]:
    items, total = await catalog_search.search_products(
        session, catalog_search.SearchFilters(q=q), PaginationParams(limit=limit, offset=offset))
    return await product_cards(session, items), offset + len(items) < total


async def search_hashtags(session: AsyncSession, q: str, limit: int, offset: int) -> tuple[list[Any], bool]:
    rows = await explore.search_hashtags(session, q, offset + limit + 1)
    return rows[offset:offset + limit], len(rows) > offset + limit


async def search(session: AsyncSession, viewer: CurrentUser | None, *, q: str, type_: str, limit: int,
                 cursor: str | None) -> dict[str, Any]:
    q = q.strip()
    if not q:
        raise BadRequest("Search query is empty", code="empty_query")
    if len(q) > MAX_QUERY:
        raise BadRequest("Search query is too long", code="query_too_long")
    if type_ not in SEARCH_TYPES:
        raise BadRequest("Unknown search type", details={"types": list(SEARCH_TYPES)})
    vid = viewer.id if viewer else None
    out: dict[str, Any] = {"q": q, "type": type_}

    if type_ == "all":
        n = min(limit, ALL_PER_TYPE)
        out["users"] = (await search_users(session, vid, q, n, 0))[0]
        out["creators"] = (await search_creators(session, vid, q, n, 0))[0]
        out["brands"] = (await search_brands(session, q, n, 0))[0]
        out["posts"] = (await explore.search_posts(session, viewer, limit=n, cursor=None, q=q)).items
        out["products"] = (await search_products(session, q, n, 0))[0]
        out["communities"] = (await search_communities(session, vid, q, n, 0))[0]
        out["hashtags"] = (await search_hashtags(session, q, n, 0))[0]
        return out

    if type_ == "posts":
        page = await explore.search_posts(session, viewer, limit=limit, cursor=cursor, q=q)
        out["posts"], out["next_cursor"] = page.items, page.next_cursor
        return out

    offset = int((decode_cursor(cursor) or {}).get("o", 0))
    if not 0 <= offset <= MAX_OFFSET:
        raise BadRequest("Invalid cursor")
    if type_ == "users":
        items, more = await search_users(session, vid, q, limit, offset)
    elif type_ == "creators":
        items, more = await search_creators(session, vid, q, limit, offset)
    elif type_ == "brands":
        items, more = await search_brands(session, q, limit, offset)
    elif type_ == "products":
        items, more = await search_products(session, q, limit, offset)
    elif type_ == "communities":
        items, more = await search_communities(session, vid, q, limit, offset)
    else:
        items, more = await search_hashtags(session, q, limit, offset)
    out[type_] = items
    out["next_cursor"] = encode_cursor(o=offset + limit) if more and offset + limit <= MAX_OFFSET else None
    return out
