"""Creator marketplace profile: creator profile upsert, portfolio, rate card, public profile and
brand-side discovery.

Metrics shown to brands are labelled with their provenance: follower counts, engagement, ratings and
completed collaborations are platform-measured; portfolio brand names, rates and contact details are
self-reported.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from sqlalchemy import Select, and_, exists, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, NotFound
from app.db.models.business import CreatorProfile
from app.db.models.follows import Follow
from app.db.models.identity import BlockedUser, User, UserPrivacySettings, UserProfile
from app.db.models.marketplace import CollaborationReview, CreatorPortfolioItem, CreatorRate
from app.schemas.common import PaginationParams
from app.schemas.marketplace import (
    CreatorProfileIn,
    PortfolioItemIn,
    PortfolioItemUpdate,
    RateIn,
    RateUpdate,
)

PLATFORM = "platform_measured"
SELF = "self_reported"
MAX_PORTFOLIO_ITEMS = 100
MAX_RATES = 30


# ---------------------------------------------------------------- shared helpers
async def table_exists(session: AsyncSession, name: str) -> bool:
    """True if `public.<name>` exists. Guards optional integrations with tables owned by other modules."""
    return (await session.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": f"public.{name}"})).scalar_one()


async def is_blocked_between(session: AsyncSession, a: int, b: int) -> bool:
    row = (
        await session.execute(
            select(BlockedUser.blocker_id).where(
                or_(and_(BlockedUser.blocker_id == a, BlockedUser.blocked_id == b),
                    and_(BlockedUser.blocker_id == b, BlockedUser.blocked_id == a))
            ).limit(1)
        )
    ).first()
    return row is not None


async def get_active_creator(session: AsyncSession, user_id: int) -> tuple[User, CreatorProfile]:
    row = (
        await session.execute(
            select(User, CreatorProfile).join(CreatorProfile, CreatorProfile.user_id == User.id)
            .where(User.id == user_id, User.deleted_at.is_(None), User.status == "active")
        )
    ).first()
    if row is None:
        raise NotFound("Creator not found")
    return row[0], row[1]


def creator_card_query() -> Select:
    min_rate = (
        select(func.min(CreatorRate.price_paise))
        .where(CreatorRate.creator_id == CreatorProfile.user_id, CreatorRate.is_public.is_(True))
        .correlate(CreatorProfile).scalar_subquery()
    )
    return (
        select(CreatorProfile, User.username, UserProfile.display_name, UserProfile.avatar_url,
               UserProfile.followers_count, min_rate.label("min_rate"))
        .join(User, User.id == CreatorProfile.user_id)
        .join(UserProfile, UserProfile.user_id == CreatorProfile.user_id)
        .where(User.deleted_at.is_(None), User.status == "active")
    )


def card_from_row(row: Any) -> dict[str, Any]:
    cp: CreatorProfile = row[0]
    return {
        "user_id": cp.user_id, "username": row[1], "display_name": row[2], "avatar_url": row[3],
        "category": cp.category, "niches": list(cp.niches or []), "city": cp.city, "country": cp.country,
        "is_verified": cp.is_verified, "available_for_collaborations": cp.available_for_collaborations,
        "followers_count": row[4], "engagement_rate_bps": cp.engagement_rate_bps,
        "avg_campaign_rating": float(cp.avg_campaign_rating) if cp.avg_campaign_rating is not None else None,
        "completed_collaborations": cp.completed_collaborations, "min_budget_paise": cp.min_budget_paise,
        "min_rate_paise": row[5],
    }


async def creator_cards(session: AsyncSession, user_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    if not user_ids:
        return {}
    rows = (await session.execute(creator_card_query().where(CreatorProfile.user_id.in_(list(user_ids))))).all()
    return {r[0].user_id: card_from_row(r) for r in rows}


# ---------------------------------------------------------------- own profile
async def get_my_profile(session: AsyncSession, user_id: int) -> CreatorProfile:
    profile = await session.get(CreatorProfile, user_id)
    if profile is None:
        raise NotFound("Creator profile not set up yet", code="creator_profile_missing")
    return profile


async def upsert_profile(session: AsyncSession, user_id: int, data: CreatorProfileIn) -> CreatorProfile:
    profile = (
        await session.execute(select(CreatorProfile).where(CreatorProfile.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    values = data.model_dump()
    if profile is None:
        profile = CreatorProfile(user_id=user_id, **values)
        session.add(profile)
    else:
        for key, value in values.items():
            setattr(profile, key, value)
    await session.flush()
    return profile


# ---------------------------------------------------------------- portfolio
async def list_portfolio(session: AsyncSession, creator_id: int) -> Sequence[CreatorPortfolioItem]:
    return (
        await session.execute(
            select(CreatorPortfolioItem).where(CreatorPortfolioItem.creator_id == creator_id)
            .order_by(CreatorPortfolioItem.position, CreatorPortfolioItem.id)
        )
    ).scalars().all()


async def _verify_own_post(session: AsyncSession, post_id: int, user_id: int) -> None:
    if not await table_exists(session, "posts"):
        raise BadRequest("Linking posts is not available", code="posts_unavailable")
    owner = (
        await session.execute(text("SELECT author_id FROM posts WHERE id = :p"), {"p": post_id})
    ).scalar_one_or_none()
    if owner is None or owner != user_id:
        raise BadRequest("Post not found or not yours", code="invalid_post")


async def add_portfolio_item(session: AsyncSession, user_id: int, data: PortfolioItemIn) -> CreatorPortfolioItem:
    await get_my_profile(session, user_id)
    count = (
        await session.execute(select(func.count()).where(CreatorPortfolioItem.creator_id == user_id))
    ).scalar_one()
    if count >= MAX_PORTFOLIO_ITEMS:
        raise BadRequest(f"A portfolio can hold at most {MAX_PORTFOLIO_ITEMS} items")
    if data.post_id is not None:
        await _verify_own_post(session, data.post_id, user_id)
    if data.post_id is None and not data.media_url:
        raise BadRequest("Provide a media_url or link one of your posts")
    item = CreatorPortfolioItem(creator_id=user_id, **data.model_dump())
    session.add(item)
    await session.flush()
    return item


async def _own_item(session: AsyncSession, user_id: int, item_id: int) -> CreatorPortfolioItem:
    item = await session.get(CreatorPortfolioItem, item_id)
    if item is None or item.creator_id != user_id:
        raise NotFound("Portfolio item not found")
    return item


async def update_portfolio_item(
    session: AsyncSession, user_id: int, item_id: int, data: PortfolioItemUpdate
) -> CreatorPortfolioItem:
    item = await _own_item(session, user_id, item_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("post_id") is not None and changes["post_id"] != item.post_id:
        await _verify_own_post(session, changes["post_id"], user_id)
    for key, value in changes.items():
        if key == "title" and value is None:
            continue
        setattr(item, key, value)
    if item.post_id is None and not item.media_url:
        raise BadRequest("A portfolio item needs a media_url or a linked post")
    await session.flush()
    return item


async def delete_portfolio_item(session: AsyncSession, user_id: int, item_id: int) -> None:
    item = await _own_item(session, user_id, item_id)
    await session.delete(item)
    await session.flush()


# ---------------------------------------------------------------- rates
async def list_rates(session: AsyncSession, creator_id: int, *, public_only: bool) -> Sequence[CreatorRate]:
    stmt = select(CreatorRate).where(CreatorRate.creator_id == creator_id)
    if public_only:
        stmt = stmt.where(CreatorRate.is_public.is_(True))
    return (await session.execute(stmt.order_by(CreatorRate.price_paise, CreatorRate.id))).scalars().all()


async def add_rate(session: AsyncSession, user_id: int, data: RateIn) -> CreatorRate:
    await get_my_profile(session, user_id)
    count = (await session.execute(select(func.count()).where(CreatorRate.creator_id == user_id))).scalar_one()
    if count >= MAX_RATES:
        raise BadRequest(f"A rate card can hold at most {MAX_RATES} entries")
    rate = CreatorRate(creator_id=user_id, **data.model_dump())
    session.add(rate)
    await session.flush()
    return rate


async def _own_rate(session: AsyncSession, user_id: int, rate_id: int) -> CreatorRate:
    rate = await session.get(CreatorRate, rate_id)
    if rate is None or rate.creator_id != user_id:
        raise NotFound("Rate not found")
    return rate


async def update_rate(session: AsyncSession, user_id: int, rate_id: int, data: RateUpdate) -> CreatorRate:
    rate = await _own_rate(session, user_id, rate_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is None and key in ("deliverable_type", "price_paise", "is_public"):
            continue
        setattr(rate, key, value)
    await session.flush()
    return rate


async def delete_rate(session: AsyncSession, user_id: int, rate_id: int) -> None:
    rate = await _own_rate(session, user_id, rate_id)
    await session.delete(rate)
    await session.flush()


# ---------------------------------------------------------------- public profile
def metrics_for(profile: CreatorProfile, followers: int) -> dict[str, dict[str, Any]]:
    return {
        "followers": {"value": followers, "source": PLATFORM},
        "engagement_rate_bps": {"value": profile.engagement_rate_bps, "source": PLATFORM},
        "avg_campaign_rating": {
            "value": float(profile.avg_campaign_rating) if profile.avg_campaign_rating is not None else None,
            "source": PLATFORM,
        },
        "completed_collaborations": {"value": profile.completed_collaborations, "source": PLATFORM},
        "quality_score": {"value": profile.quality_score, "source": PLATFORM},
        "min_budget_paise": {"value": profile.min_budget_paise, "source": SELF},
    }


async def _can_see_content(session: AsyncSession, owner_id: int, viewer_id: int | None) -> bool:
    if viewer_id == owner_id:
        return True
    private = (
        await session.execute(select(UserPrivacySettings.is_private).where(UserPrivacySettings.user_id == owner_id))
    ).scalar_one_or_none()
    if not private:
        return True
    if viewer_id is None:
        return False
    follows = (
        await session.execute(
            select(Follow.status).where(Follow.follower_id == viewer_id, Follow.followee_id == owner_id)
        )
    ).scalar_one_or_none()
    return follows == "accepted"


async def public_profile(session: AsyncSession, creator_id: int, viewer_id: int | None) -> dict[str, Any]:
    user, profile = await get_active_creator(session, creator_id)
    if viewer_id is not None and viewer_id != creator_id and await is_blocked_between(session, viewer_id, creator_id):
        raise NotFound("Creator not found")
    up = await session.get(UserProfile, creator_id)
    is_self = viewer_id == creator_id
    can_see = await _can_see_content(session, creator_id, viewer_id)
    portfolio = list(await list_portfolio(session, creator_id)) if can_see else []
    rates = await list_rates(session, creator_id, public_only=not is_self)
    profile_out = {c.key: getattr(profile, c.key) for c in CreatorProfile.__table__.columns}
    profile_out["avg_campaign_rating"] = (
        float(profile.avg_campaign_rating) if profile.avg_campaign_rating is not None else None
    )
    if not is_self and profile.contact_preference != "email":
        profile_out["contact_email"] = None
    return {
        "user_id": user.id, "username": user.username,
        "display_name": up.display_name if up else user.username,
        "avatar_url": up.avatar_url if up else None, "bio": up.bio if up else None,
        "profile": profile_out, "verified": profile.is_verified or user.is_verified,
        "metrics": metrics_for(profile, up.followers_count if up else 0),
        "portfolio": portfolio, "portfolio_hidden": not can_see, "rates": rates,
    }


async def reviews_for_creator(session: AsyncSession, creator_id: int, page: PaginationParams) -> dict[str, Any]:
    where = and_(CollaborationReview.reviewee_id == creator_id, CollaborationReview.reviewer_side == "brand")
    total = (await session.execute(select(func.count()).select_from(CollaborationReview).where(where))).scalar_one()
    items = (
        await session.execute(
            select(CollaborationReview).where(where).order_by(CollaborationReview.created_at.desc())
            .limit(page.limit).offset(page.offset)
        )
    ).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


# ---------------------------------------------------------------- discovery
DiscoverSort = Literal["relevance", "followers", "engagement", "rating"]


async def discover(
    session: AsyncSession,
    *,
    viewer_id: int,
    page: PaginationParams,
    q: str | None = None,
    min_followers: int | None = None,
    max_followers: int | None = None,
    min_engagement_bps: int | None = None,
    category: str | None = None,
    niche: str | None = None,
    city: str | None = None,
    country: str | None = None,
    available: bool | None = None,
    budget_min_paise: int | None = None,
    budget_max_paise: int | None = None,
    min_rating: float | None = None,
    min_completed: int | None = None,
    verified: bool | None = None,
    sort: DiscoverSort = "relevance",
) -> dict[str, Any]:
    stmt = creator_card_query()
    blocked = exists().where(
        or_(and_(BlockedUser.blocker_id == viewer_id, BlockedUser.blocked_id == CreatorProfile.user_id),
            and_(BlockedUser.blocker_id == CreatorProfile.user_id, BlockedUser.blocked_id == viewer_id))
    )
    filters: list[Any] = [~blocked, CreatorProfile.user_id != viewer_id]
    if q:
        like = f"%{q.lower()}%"
        filters.append(or_(func.lower(User.username).like(like), func.lower(UserProfile.display_name).like(like),
                           func.lower(func.coalesce(CreatorProfile.headline, "")).like(like)))
    if min_followers is not None:
        filters.append(UserProfile.followers_count >= min_followers)
    if max_followers is not None:
        filters.append(UserProfile.followers_count <= max_followers)
    if min_engagement_bps is not None:
        filters.append(CreatorProfile.engagement_rate_bps >= min_engagement_bps)
    if category:
        filters.append(func.lower(CreatorProfile.category) == category.lower())
    if niche:
        filters.append(CreatorProfile.niches.any(niche.lower()))
    if city:
        filters.append(func.lower(CreatorProfile.city) == city.lower())
    if country:
        filters.append(CreatorProfile.country == country.upper())
    if available is not None:
        filters.append(CreatorProfile.available_for_collaborations.is_(available))
    if budget_max_paise is not None:
        # The creator's minimum budget fits, and (if they publish rates) at least one rate fits.
        has_rates = exists().where(CreatorRate.creator_id == CreatorProfile.user_id, CreatorRate.is_public.is_(True))
        fitting_rate = exists().where(CreatorRate.creator_id == CreatorProfile.user_id,
                                      CreatorRate.is_public.is_(True), CreatorRate.price_paise <= budget_max_paise)
        filters.append(or_(CreatorProfile.min_budget_paise.is_(None),
                           CreatorProfile.min_budget_paise <= budget_max_paise))
        filters.append(or_(~has_rates, fitting_rate))
    if budget_min_paise is not None:
        # Creators whose price point reaches the brand's planned spend.
        reaching_rate = exists().where(CreatorRate.creator_id == CreatorProfile.user_id,
                                       CreatorRate.is_public.is_(True), CreatorRate.price_paise >= budget_min_paise)
        filters.append(or_(reaching_rate, CreatorProfile.min_budget_paise >= budget_min_paise))
    if min_rating is not None:
        filters.append(CreatorProfile.avg_campaign_rating >= min_rating)
    if min_completed is not None:
        filters.append(CreatorProfile.completed_collaborations >= min_completed)
    if verified is not None:
        filters.append(CreatorProfile.is_verified.is_(verified))
    stmt = stmt.where(*filters)

    order = {
        "followers": [UserProfile.followers_count.desc()],
        "engagement": [CreatorProfile.engagement_rate_bps.desc()],
        "rating": [CreatorProfile.avg_campaign_rating.desc().nulls_last(),
                   CreatorProfile.completed_collaborations.desc()],
        "relevance": [CreatorProfile.is_verified.desc(), CreatorProfile.quality_score.desc(),
                      CreatorProfile.engagement_rate_bps.desc(), UserProfile.followers_count.desc()],
    }[sort]
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await session.execute(stmt.order_by(*order, CreatorProfile.user_id).limit(page.limit).offset(page.offset))
    ).all()
    return {"items": [card_from_row(r) for r in rows], "total": total, "limit": page.limit, "offset": page.offset}
