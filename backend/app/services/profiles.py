"""Profiles (own + public views), profile views and analytics, preferences, onboarding, privacy settings
and user search."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import UploadFile
from redis.exceptions import RedisError
from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Conflict, NotFound
from app.core.logging import get_logger
from app.core.permissions import ACCOUNT_TYPE_ROLE
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.business import CreatorProfile
from app.db.models.follows import Follow
from app.db.models.identity import User, UserPreferences, UserPrivacySettings, UserProfile
from app.integrations import storage
from app.schemas.profiles import OnboardingIn, PreferencesIn, PrivacyIn, ProfileUpdate
from app.services import follows as follow_svc
from app.services.platform_settings import get_setting
from app.services.rbac import get_user_roles, grant_role

log = get_logger(__name__)

SELF_SERVICE_TYPES = ("user", "creator", "brand", "stylist", "agency")
ANALYTICS_DAYS = 30


# ---------------------------------------------------------------- loading helpers
async def _profile(session: AsyncSession, user_id: int, *, for_update: bool = False) -> UserProfile:
    stmt = select(UserProfile).where(UserProfile.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    prof = (await session.execute(stmt)).scalar_one_or_none()
    if prof is None:
        raise NotFound("Profile not found")
    return prof


async def _preferences(session: AsyncSession, user_id: int) -> UserPreferences:
    prefs = await session.get(UserPreferences, user_id)
    if prefs is None:
        prefs = UserPreferences(user_id=user_id, fashion_interests=[], categories=[], favorite_brands=[],
                                preferred_colors=[], style_preferences=[])
        session.add(prefs)
        await session.flush()
    return prefs


async def get_privacy(session: AsyncSession, user_id: int) -> UserPrivacySettings:
    priv = await session.get(UserPrivacySettings, user_id)
    if priv is None:
        priv = UserPrivacySettings(user_id=user_id, is_private=False, show_activity_status=True,
                                   allow_messages_from="everyone", allow_tagging=True, allow_mentions=True,
                                   personalized_recommendations=True, search_history_consent=False,
                                   marketing_emails=False)
        session.add(priv)
        await session.flush()
    return priv


async def get_user_by_username(session: AsyncSession, username: str) -> User:
    user = (
        await session.execute(
            select(User).where(func.lower(User.username) == username.lower(), follow_svc.visible_user_filter())
        )
    ).scalar_one_or_none()
    if user is None:
        raise NotFound("User not found")
    return user


# ---------------------------------------------------------------- own profile
async def my_profile(session: AsyncSession, user: User) -> dict[str, Any]:
    prof = await _profile(session, user.id)
    priv = await get_privacy(session, user.id)
    return {
        "user_id": user.id, "username": user.username, "display_name": prof.display_name, "bio": prof.bio,
        "avatar_url": prof.avatar_url, "cover_url": prof.cover_url, "website": prof.website, "gender": prof.gender,
        "city": prof.city, "region": prof.region, "country": prof.country, "account_type": user.account_type,
        "is_verified": user.is_verified, "is_private": priv.is_private, "followers_count": prof.followers_count,
        "following_count": prof.following_count, "posts_count": prof.posts_count,
        "profile_views": prof.profile_views, "created_at": user.created_at,
    }


async def update_profile(session: AsyncSession, user: User, data: ProfileUpdate) -> dict[str, Any]:
    prof = await _profile(session, user.id, for_update=True)
    changes = data.model_dump(exclude_unset=True)
    if "display_name" in changes and changes["display_name"] is None:
        changes.pop("display_name")  # display name is required; null means "leave unchanged"
    if "website" in changes and changes["website"] is not None:
        changes["website"] = str(changes["website"])
    for key, value in changes.items():
        setattr(prof, key, value)
    await session.flush()
    return await my_profile(session, user)


def _storage_key(url: str | None) -> str | None:
    """Map a stored public URL back to its storage key (only for files we stored)."""
    if not url:
        return None
    prefix = storage.public_url("")
    return url[len(prefix):] if url.startswith(prefix) and len(url) > len(prefix) else None


async def delete_stored_url(url: str | None) -> None:
    key = _storage_key(url)
    if key is None:
        return
    try:
        await storage.delete(key)
    except Exception:  # storage cleanup must never fail the user's request
        log.warning("storage_delete_failed", key=key)


async def set_image(session: AsyncSession, user: User, upload: UploadFile, *, kind: str) -> dict[str, Any]:
    """kind: 'avatar' or 'cover'. Replaces the previous image (old file is removed from storage)."""
    stored = await storage.save_image(upload, folder=f"{kind}s", owner_id=user.id)
    prof = await _profile(session, user.id, for_update=True)
    attr = "avatar_url" if kind == "avatar" else "cover_url"
    previous = getattr(prof, attr)
    setattr(prof, attr, stored.url)
    await session.flush()
    await delete_stored_url(previous)
    return await my_profile(session, user)


# ---------------------------------------------------------------- public profile
async def public_profile(session: AsyncSession, viewer_id: int | None, username: str) -> dict[str, Any]:
    user = await get_user_by_username(session, username)
    is_self = viewer_id == user.id
    if viewer_id is not None and not is_self and await follow_svc.is_blocked_either(session, viewer_id, user.id):
        raise NotFound("User not found")
    prof = await _profile(session, user.id)
    priv = await get_privacy(session, user.id)
    status = await follow_svc.follow_status(session, viewer_id, user.id) if viewer_id and not is_self else None
    follows_you = (
        bool(viewer_id and not is_self and await follow_svc.follow_status(session, user.id, viewer_id) == "accepted")
    )
    limited = priv.is_private and not is_self and status != "accepted"
    out: dict[str, Any] = {
        "user_id": user.id, "username": user.username, "display_name": prof.display_name,
        "avatar_url": prof.avatar_url, "account_type": user.account_type, "is_verified": user.is_verified,
        "is_private": priv.is_private, "is_limited": limited, "followers_count": prof.followers_count,
        "following_count": prof.following_count, "posts_count": prof.posts_count, "is_self": is_self,
        "is_following": status == "accepted", "follows_you": follows_you, "follow_status": status,
        "joined_at": user.created_at,
    }
    if not limited:
        out.update(bio=prof.bio, cover_url=prof.cover_url, website=prof.website, city=prof.city,
                   region=prof.region, country=prof.country)
        creator = await session.get(CreatorProfile, user.id)
        if creator is not None:
            out["creator"] = {
                "category": creator.category, "niches": list(creator.niches or []), "headline": creator.headline,
                "is_verified": creator.is_verified,
                "available_for_collaborations": creator.available_for_collaborations,
            }
    return out


async def record_view(session: AsyncSession, viewer_id: int | None, username: str, client_ip: str) -> bool:
    """Count a profile view, at most once per viewer (user, else IP) per dedupe window. Self-views,
    views across a block and views when the dedupe store is unavailable are not counted."""
    user = await get_user_by_username(session, username)
    if viewer_id == user.id:
        return False
    if viewer_id is not None and await follow_svc.is_blocked_either(session, viewer_id, user.id):
        raise NotFound("User not found")
    ident = f"u{viewer_id}" if viewer_id is not None else f"ip{client_ip}"
    window = int(await get_setting(session, "profile.view_dedupe_seconds"))
    try:
        first = await get_redis().set(f"pv:{user.id}:{ident}", "1", nx=True, ex=window)
    except RedisError:
        log.warning("profile_view_dedupe_unavailable", user_id=user.id)
        return False
    if not first:
        return False
    await session.execute(
        update(UserProfile).where(UserProfile.user_id == user.id)
        .values(profile_views=UserProfile.profile_views + 1)
    )
    await session.flush()
    return True


async def analytics(session: AsyncSession, user_id: int) -> dict[str, Any]:
    prof = await _profile(session, user_id)
    today = utcnow().date()
    start = today - timedelta(days=ANALYTICS_DAYS - 1)
    day = func.date(func.timezone("UTC", Follow.created_at))
    rows = (
        await session.execute(
            select(day, func.count())
            .where(Follow.followee_id == user_id, Follow.status == "accepted", day >= start)
            .group_by(day)
        )
    ).all()
    by_day = {d: n for d, n in rows}
    growth = [
        {"date": start + timedelta(days=i), "new_followers": by_day.get(start + timedelta(days=i), 0)}
        for i in range(ANALYTICS_DAYS)
    ]
    return {
        "profile_views": prof.profile_views, "followers_count": prof.followers_count,
        "following_count": prof.following_count, "new_followers_30d": sum(g["new_followers"] for g in growth),
        "follower_growth": growth,
    }


# ---------------------------------------------------------------- preferences
def _prefs_out(p: UserPreferences) -> dict[str, Any]:
    return {
        "fashion_interests": list(p.fashion_interests or []), "categories": list(p.categories or []),
        "favorite_brands": list(p.favorite_brands or []), "preferred_colors": list(p.preferred_colors or []),
        "style_preferences": list(p.style_preferences or []), "onboarding_completed_at": p.onboarding_completed_at,
    }


async def get_preferences(session: AsyncSession, user_id: int) -> dict[str, Any]:
    return _prefs_out(await _preferences(session, user_id))


async def update_preferences(session: AsyncSession, user_id: int, data: PreferencesIn) -> dict[str, Any]:
    prefs = await _preferences(session, user_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(prefs, key, value)
    await session.flush()
    return _prefs_out(prefs)


# ---------------------------------------------------------------- onboarding
async def _change_username(session: AsyncSession, user: User, username: str) -> None:
    if username == user.username.lower():
        return
    taken = (
        await session.execute(
            select(User.id).where(func.lower(User.username) == username, User.id != user.id)
        )
    ).first()
    if taken:
        raise Conflict("Username is already taken", code="username_taken")
    try:
        async with session.begin_nested():
            user.username = username
            await session.flush()
    except IntegrityError as exc:  # lost a race against another signup/rename
        raise Conflict("Username is already taken", code="username_taken") from exc


async def _apply_account_type(session: AsyncSession, user: User, account_type: str) -> None:
    """Self-service account type change: only ever adds a non-staff role; never downgrades or touches staff."""
    if account_type not in SELF_SERVICE_TYPES or account_type == "user" or user.account_type == account_type:
        return
    if user.account_type not in SELF_SERVICE_TYPES:
        return  # staff accounts keep their account type
    await grant_role(session, user.id, ACCOUNT_TYPE_ROLE[account_type])
    user.account_type = account_type
    if account_type == "creator" and await session.get(CreatorProfile, user.id) is None:
        session.add(CreatorProfile(user_id=user.id, niches=[]))
    await session.flush()


async def onboard(session: AsyncSession, user: User, data: OnboardingIn) -> dict[str, Any]:
    if data.username:
        await _change_username(session, user, data.username)
    prof = await _profile(session, user.id, for_update=True)
    prof.display_name = data.display_name
    if data.bio is not None:
        prof.bio = data.bio
    if data.gender is not None:
        prof.gender = data.gender
    if data.location is not None:
        prof.city, prof.region, prof.country = data.location.city, data.location.region, data.location.country
    prefs = await _preferences(session, user.id)
    prefs.fashion_interests = data.interests
    prefs.categories = data.categories
    prefs.favorite_brands = data.brands
    prefs.preferred_colors = data.colors
    prefs.style_preferences = data.style_preferences
    if prefs.onboarding_completed_at is None:
        prefs.onboarding_completed_at = utcnow()
    if data.account_type:
        await _apply_account_type(session, user, data.account_type)
    await session.flush()
    return {
        "profile": await my_profile(session, user),
        "preferences": _prefs_out(prefs),
        "roles": await get_user_roles(session, user.id),
    }


# ---------------------------------------------------------------- privacy settings
PRIVACY_FIELDS = ("is_private", "show_activity_status", "allow_messages_from", "allow_tagging", "allow_mentions",
                  "personalized_recommendations", "search_history_consent", "marketing_emails")


def privacy_out(p: UserPrivacySettings) -> dict[str, Any]:
    return {f: getattr(p, f) for f in PRIVACY_FIELDS}


async def update_privacy(session: AsyncSession, user_id: int, data: PrivacyIn) -> dict[str, Any]:
    priv = await get_privacy(session, user_id)
    was_private = priv.is_private
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(priv, key, value)
    await session.flush()
    if was_private and not priv.is_private:
        await follow_svc.accept_all_pending(session, user_id)
    return privacy_out(priv)


# ---------------------------------------------------------------- search
def _like_prefix(q: str) -> str:
    escaped = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


async def search_users(session: AsyncSession, viewer_id: int | None, q: str, limit: int) -> list[dict[str, Any]]:
    q = q.strip().lstrip("@")
    if not q:
        return []
    pattern = _like_prefix(q)
    username_match = func.lower(User.username).like(pattern, escape="\\")
    name_match = func.lower(UserProfile.display_name).like(pattern, escape="\\")
    rows = (
        await session.execute(
            select(User.id, User.username, UserProfile.display_name, UserProfile.avatar_url, User.is_verified,
                   User.account_type)
            .join(UserProfile, UserProfile.user_id == User.id)
            .where(username_match | name_match, follow_svc.visible_user_filter(),
                   follow_svc.not_blocked_with(viewer_id, User.id))
            .order_by(case((func.lower(User.username) == q.lower(), 0), else_=1), User.is_verified.desc(),
                      UserProfile.followers_count.desc(), User.id)
            .limit(limit)
        )
    ).all()
    return [
        {"id": r[0], "username": r[1], "display_name": r[2], "avatar_url": r[3], "is_verified": r[4],
         "account_type": r[5]}
        for r in rows
    ]
