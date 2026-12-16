"""Checks for ids that one module stores and another module owns (posts → outfits, ads → posts, ...).

Each referencing column has a real foreign key, so a dangling id would fail at flush time with a 500; these helpers
turn it into a clear 4xx first and also enforce *who* may reference the object. They only import models, so any
service can use them without import cycles.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Forbidden, NotFound
from app.db.models.business import BrandMember
from app.db.models.commerce import Product
from app.db.models.communities import Community, CommunityMember
from app.db.models.marketplace import CampaignProduct, Collaboration
from app.db.models.outfits import Outfit
from app.db.models.social import Post

LIVE_COLLAB_STATUSES = ("active", "in_review", "completed")


async def require_live_products(session: AsyncSession, product_ids: Iterable[int], *, brand_id: int | None = None) -> None:
    """Every id must be an active, non-deleted product (of `brand_id`, when given)."""
    ids = sorted(set(product_ids))
    if not ids:
        return
    stmt = select(Product.id).where(Product.id.in_(ids), Product.deleted_at.is_(None), Product.is_active.is_(True))
    if brand_id is not None:
        stmt = stmt.where(Product.brand_id == brand_id)
    found = set((await session.execute(stmt)).scalars())
    missing = [i for i in ids if i not in found]
    if missing:
        raise BadRequest("Some products are unavailable", code="invalid_products", details={"product_ids": missing})


async def require_own_outfit(session: AsyncSession, user_id: int, outfit_id: int) -> None:
    owner = (await session.execute(
        select(Outfit.owner_id).where(Outfit.id == outfit_id, Outfit.deleted_at.is_(None)))).scalar_one_or_none()
    if owner is None:
        raise NotFound("Outfit not found")
    if owner != user_id:
        raise Forbidden("You can only attach your own outfits", code="outfit_not_owned")


async def require_community_poster(session: AsyncSession, user_id: int, community_id: int) -> None:
    """Posting into a community needs an active (non-banned) membership of a live community."""
    exists = (await session.execute(
        select(Community.id).where(Community.id == community_id, Community.deleted_at.is_(None)))).first()
    if exists is None:
        raise NotFound("Community not found")
    status = (await session.execute(select(CommunityMember.status).where(
        CommunityMember.community_id == community_id, CommunityMember.user_id == user_id))).scalar_one_or_none()
    if status is None:
        raise Forbidden("Join this community to post in it", code="not_member")
    if status != "active":
        raise Forbidden("You cannot post in this community", code="banned" if status == "banned" else "not_member")


async def _live_post(session: AsyncSession, post_id: int) -> Post:
    post = (await session.execute(
        select(Post).where(Post.id == post_id, Post.deleted_at.is_(None), Post.status != "removed"))).scalar_one_or_none()
    if post is None:
        raise NotFound("Post not found")
    return post


async def require_brand_promotable_post(session: AsyncSession, brand_id: int, post_id: int) -> None:
    """An ad may promote a published public post by the brand's team, or one sponsored for that brand."""
    post = await _live_post(session, post_id)
    if post.status != "published" or post.visibility != "public":
        raise BadRequest("Only published public posts can be promoted", code="post_not_promotable")
    if post.sponsor_brand_id == brand_id:
        return
    team = (await session.execute(select(BrandMember.user_id).where(
        BrandMember.brand_id == brand_id, BrandMember.user_id == post.author_id))).first()
    if team is None:
        raise Forbidden("This post is not the brand's own or sponsored for it", code="post_not_owned")


# ---------------------------------------------------------------- affiliate link contexts
async def affiliate_post_context(session: AsyncSession, creator_id: int, post_id: int, product_id: int) -> None:
    post = await _live_post(session, post_id)
    if post.author_id != creator_id:
        raise Forbidden("You can only link your own posts", code="post_not_owned")


async def affiliate_campaign_context(session: AsyncSession, creator_id: int, campaign_id: int, product_id: int) -> None:
    collab = (await session.execute(select(Collaboration.id).where(
        Collaboration.campaign_id == campaign_id, Collaboration.creator_id == creator_id,
        Collaboration.status.in_(LIVE_COLLAB_STATUSES)).limit(1))).first()
    if collab is None:
        raise Forbidden("You have no active collaboration in this campaign", code="not_collaborating")
    listed = set((await session.execute(
        select(CampaignProduct.product_id).where(CampaignProduct.campaign_id == campaign_id))).scalars())
    if listed and product_id not in listed:
        raise BadRequest("This product is not part of the campaign", code="product_not_in_campaign")
