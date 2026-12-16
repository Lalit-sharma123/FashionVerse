"""Creator media kits: a shareable, point-in-time snapshot of a creator's profile, audience metrics,
top posts, rates, past collaborations and ratings. Every metric is labelled with its provenance
(`platform_measured` vs `self_reported`) so brands know what FashionVerse vouches for."""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFound
from app.core.security import utcnow
from app.db.models.business import BrandProfile
from app.db.models.identity import UserProfile
from app.db.models.marketplace import Campaign, Collaboration, CollaborationReview, CreatorMediaKit
from app.services import creators as creator_svc

PLATFORM = creator_svc.PLATFORM
SELF = creator_svc.SELF
TOP_POSTS = 6


def _metric(value: Any, source: str) -> dict[str, Any]:
    return {"value": value, "source": source}


async def _top_posts(session: AsyncSession, creator_id: int) -> list[dict[str, Any]]:
    if not await creator_svc.table_exists(session, "posts"):
        return []
    rows = (await session.execute(text(
        "SELECT id, like_count, comment_count, save_count, share_count, published_at, is_sponsored FROM posts "
        "WHERE author_id = :u AND status = 'published' AND visibility = 'public' AND deleted_at IS NULL "
        "ORDER BY (like_count + 2 * comment_count + 2 * save_count + 3 * share_count) DESC, id DESC LIMIT :n"),
        {"u": creator_id, "n": TOP_POSTS})).all()
    return [
        {"post_id": r[0], "likes": _metric(r[1], PLATFORM), "comments": _metric(r[2], PLATFORM),
         "saves": _metric(r[3], PLATFORM), "shares": _metric(r[4], PLATFORM),
         "published_at": r[5].isoformat() if r[5] else None, "sponsored": bool(r[6])}
        for r in rows
    ]


async def build_snapshot(session: AsyncSession, creator_id: int) -> dict[str, Any]:
    user, profile = await creator_svc.get_active_creator(session, creator_id)
    up = await session.get(UserProfile, creator_id)
    rates = await creator_svc.list_rates(session, creator_id, public_only=True)
    portfolio = await creator_svc.list_portfolio(session, creator_id)
    past = (await session.execute(
        select(Collaboration.id, BrandProfile.name, Campaign.title, Collaboration.completed_at)
        .join(BrandProfile, BrandProfile.id == Collaboration.brand_id)
        .join(Campaign, Campaign.id == Collaboration.campaign_id)
        .where(Collaboration.creator_id == creator_id, Collaboration.status == "completed")
        .order_by(Collaboration.completed_at.desc()).limit(20))).all()
    rating_count, rating_avg = (await session.execute(
        select(func.count(), func.avg(CollaborationReview.rating)).where(
            CollaborationReview.reviewee_id == creator_id, CollaborationReview.reviewer_side == "brand"))).one()
    return {
        "creator": {
            "user_id": user.id, "username": user.username,
            "display_name": up.display_name if up else user.username,
            "avatar_url": up.avatar_url if up else None, "bio": up.bio if up else None,
            "headline": profile.headline, "category": profile.category, "niches": list(profile.niches or []),
            "city": profile.city, "country": profile.country,
            "verified": _metric(profile.is_verified or user.is_verified, PLATFORM),
            "contact_email": _metric(profile.contact_email, SELF) if profile.contact_preference == "email" else None,
        },
        "metrics": {
            "followers": _metric(up.followers_count if up else 0, PLATFORM),
            "posts": _metric(up.posts_count if up else 0, PLATFORM),
            "engagement_rate_bps": _metric(profile.engagement_rate_bps, PLATFORM),
            "completed_collaborations": _metric(profile.completed_collaborations, PLATFORM),
            "avg_campaign_rating": _metric(round(float(rating_avg), 2) if rating_avg is not None else None, PLATFORM),
            "reviews": _metric(int(rating_count), PLATFORM),
            "quality_score": _metric(profile.quality_score, PLATFORM),
        },
        "top_posts": await _top_posts(session, creator_id),
        "rates": [
            {"deliverable_type": r.deliverable_type, "price_paise": _metric(r.price_paise, SELF),
             "description": r.description} for r in rates
        ],
        "min_budget_paise": _metric(profile.min_budget_paise, SELF),
        "past_collaborations": [
            {"brand": name, "campaign": title, "completed_at": done.isoformat() if done else None,
             "source": PLATFORM} for _, name, title, done in past
        ],
        "portfolio": [
            {"title": p.title, "media_url": p.media_url, "post_id": p.post_id,
             "brand_name": _metric(p.brand_name, SELF) if p.brand_name else None} for p in portfolio[:12]
        ],
        "generated_at": utcnow().isoformat(),
    }


async def generate(session: AsyncSession, creator_id: int, *, rotate_token: bool = False) -> CreatorMediaKit:
    snapshot = await build_snapshot(session, creator_id)
    kit = (await session.execute(select(CreatorMediaKit).where(CreatorMediaKit.creator_id == creator_id)
                                 .with_for_update())).scalar_one_or_none()
    if kit is None:
        kit = CreatorMediaKit(creator_id=creator_id, share_token=secrets.token_urlsafe(24), snapshot=snapshot)
        session.add(kit)
    else:
        kit.snapshot = snapshot
        if rotate_token:
            kit.share_token = secrets.token_urlsafe(24)
    kit.generated_at = utcnow()
    await session.flush()
    return kit


async def get_mine(session: AsyncSession, creator_id: int) -> CreatorMediaKit:
    kit = (await session.execute(select(CreatorMediaKit).where(CreatorMediaKit.creator_id == creator_id))
           ).scalar_one_or_none()
    if kit is None:
        raise NotFound("No media kit generated yet")
    return kit


async def get_shared(session: AsyncSession, share_token: str) -> CreatorMediaKit:
    kit = (await session.execute(select(CreatorMediaKit).where(CreatorMediaKit.share_token == share_token))
           ).scalar_one_or_none()
    if kit is None:
        raise NotFound("Media kit not found")
    # A kit stops being shareable when the creator is no longer active.
    await creator_svc.get_active_creator(session, kit.creator_id)
    return kit
