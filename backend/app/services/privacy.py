"""Data-subject rights (India DPDP Act): personal data export and erasure.

Erasure anonymises the account in place instead of deleting the row, so financial records (payments,
ledger, invoices) and the audit trail stay intact and referentially valid while no longer identifying
the person.
"""

from __future__ import annotations

import ipaddress
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, inspect, null, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFound
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.security import utcnow
from app.db.models.business import BrandMember, CreatorProfile
from app.db.models.follows import Follow
from app.db.models.identity import (
    BlockedUser,
    LoginHistory,
    MutedUser,
    OAuthAccount,
    RefreshToken,
    User,
    UserPreferences,
    UserPrivacySettings,
    UserProfile,
    UserRole,
    UserSession,
    UserVerification,
    VerificationApplication,
)
from app.db.models.notifications import Notification, NotificationPreference, PushDevice
from app.db.models.payments import Payment, Refund
from app.db.models.subscriptions import Subscription
from app.integrations import storage
from app.services import follows as follow_svc
from app.services.audit import audit
from app.services.auth import ACCOUNT_DELETION_GRACE
from app.services.platform_settings import get_setting
from app.services.profiles import delete_stored_url
from app.services.rbac import get_user_roles

log = get_logger(__name__)

# Columns never included in an export (secrets and internal security state).
_SECRET_COLUMNS = {"password_hash", "totp_secret_encrypted", "token_version", "token_hash", "code_hash"}


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, ipaddress.IPv4Address | ipaddress.IPv6Address):
        return str(value)
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def _row(obj: Any, *, exclude: set[str] = frozenset()) -> dict[str, Any]:
    out = {}
    for attr in inspect(obj).mapper.column_attrs:
        if attr.key in _SECRET_COLUMNS or attr.key in exclude:
            continue
        out[attr.key] = _jsonable(getattr(obj, attr.key))
    return out


async def _all(session: AsyncSession, stmt: Any, **kw: Any) -> list[dict[str, Any]]:
    return [_row(o, **kw) for o in (await session.execute(stmt)).scalars()]


async def _edges(session: AsyncSession, stmt: Any) -> list[dict[str, Any]]:
    return [
        {"user_id": r[0], "username": r[1], "status": r[2], "since": _jsonable(r[3])}
        for r in (await session.execute(stmt)).all()
    ]


# ---------------------------------------------------------------- export
async def export_user_data(session: AsyncSession, user: User) -> dict[str, Any]:
    """Everything we hold about the user that is *their* personal data (excluding secrets and other people's
    personal data beyond usernames of accounts they interact with)."""
    limit = int(await get_setting(session, "privacy.exports_per_day"))
    await hit(f"export:u{user.id}", limit=limit, window_seconds=86_400)
    uid = user.id
    account = _row(user, exclude={"deleted_at"})
    account["two_factor_enabled"] = user.two_factor_enabled

    profile = await session.get(UserProfile, uid)
    prefs = await session.get(UserPreferences, uid)
    privacy = await session.get(UserPrivacySettings, uid)
    creator = await session.get(CreatorProfile, uid)

    payments = await _all(session, select(Payment).where(Payment.user_id == uid).order_by(Payment.id))
    payment_ids = [p["id"] for p in payments]
    refunds = (
        await _all(session, select(Refund).where(Refund.payment_id.in_(payment_ids)).order_by(Refund.id))
        if payment_ids else []
    )
    verifications = await _all(
        session, select(VerificationApplication).where(VerificationApplication.user_id == uid)
        .order_by(VerificationApplication.id), exclude={"document_urls", "reviewed_by_id"},
    )

    return {
        "exported_at": utcnow().isoformat(),
        "account": account,
        "roles": await get_user_roles(session, uid),
        "profile": _row(profile) if profile else None,
        "preferences": _row(prefs) if prefs else None,
        "privacy_settings": _row(privacy) if privacy else None,
        "creator_profile": _row(creator) if creator else None,
        "brand_memberships": await _all(session, select(BrandMember).where(BrandMember.user_id == uid)),
        "oauth_accounts": await _all(session, select(OAuthAccount).where(OAuthAccount.user_id == uid)),
        "sessions": await _all(session, select(UserSession).where(UserSession.user_id == uid)
                               .order_by(UserSession.created_at.desc())),
        "login_history": await _all(session, select(LoginHistory).where(LoginHistory.user_id == uid)
                                    .order_by(LoginHistory.created_at.desc())),
        "following": await _edges(
            session, select(User.id, User.username, Follow.status, Follow.created_at)
            .join(Follow, Follow.followee_id == User.id).where(Follow.follower_id == uid)
            .order_by(Follow.created_at.desc()),
        ),
        "followers": await _edges(
            session, select(User.id, User.username, Follow.status, Follow.created_at)
            .join(Follow, Follow.follower_id == User.id).where(Follow.followee_id == uid)
            .order_by(Follow.created_at.desc()),
        ),
        "blocked_users": await _edges(
            session, select(User.id, User.username, null(), BlockedUser.created_at)
            .join(BlockedUser, BlockedUser.blocked_id == User.id).where(BlockedUser.blocker_id == uid),
        ),
        "muted_users": await _edges(
            session, select(User.id, User.username, null(), MutedUser.created_at)
            .join(MutedUser, MutedUser.muted_id == User.id).where(MutedUser.muter_id == uid),
        ),
        "notifications": await _all(session, select(Notification).where(Notification.user_id == uid)
                                    .order_by(Notification.created_at.desc())),
        "notification_preferences": await _all(
            session, select(NotificationPreference).where(NotificationPreference.user_id == uid)),
        "push_devices": await _all(session, select(PushDevice).where(PushDevice.user_id == uid), exclude={"token"}),
        "payments": payments,
        "refunds": refunds,
        "subscriptions": await _all(session, select(Subscription).where(Subscription.user_id == uid)
                                    .order_by(Subscription.id)),
        "verification_applications": verifications,
    }


# ---------------------------------------------------------------- erasure
async def erase_user(session: AsyncSession, user_id: int) -> None:
    """Irreversibly anonymise an account. Idempotent. Financial and audit rows are retained."""
    user = (await session.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if user is None:
        raise NotFound("User not found")
    if user.status == "deleted" and user.email == f"deleted+{user_id}@invalid":
        return
    now = utcnow()
    old_identifiers = [i.lower() for i in (user.email, user.username, user.phone) if i]
    media: list[str | None] = []

    # Account row: no contact details, no credentials, no 2FA; all outstanding tokens invalidated.
    user.email = f"deleted+{user_id}@invalid"
    user.username = f"deleted_{user_id}"
    user.phone = None
    user.phone_verified_at = None
    user.email_verified_at = None
    user.password_hash = None
    user.totp_secret_encrypted = None
    user.two_factor_enabled = False
    user.is_verified = False
    user.status = "deleted"
    user.status_reason = None
    user.deleted_at = now
    user.last_active_at = None
    user.token_version += 1

    profile = await session.get(UserProfile, user_id)
    if profile is not None:
        media += [profile.avatar_url, profile.cover_url]
        profile.display_name = "Deleted user"
        for attr in ("bio", "avatar_url", "cover_url", "website", "gender", "city", "region", "country"):
            setattr(profile, attr, None)
    prefs = await session.get(UserPreferences, user_id)
    if prefs is not None:
        prefs.fashion_interests, prefs.categories, prefs.favorite_brands = [], [], []
        prefs.preferred_colors, prefs.style_preferences = [], []
    privacy = await session.get(UserPrivacySettings, user_id)
    if privacy is not None:
        privacy.is_private, privacy.marketing_emails, privacy.search_history_consent = True, False, False
        privacy.personalized_recommendations = False
    creator = await session.get(CreatorProfile, user_id)
    if creator is not None:
        creator.headline = creator.contact_email = creator.city = creator.country = None
        creator.available_for_collaborations = False
        creator.is_verified = False

    # Sessions & credentials.
    await session.execute(
        update(UserSession).where(UserSession.user_id == user_id)
        .values(revoked_at=func.coalesce(UserSession.revoked_at, now), revoke_reason="account_erased",
                ip_address=None, user_agent=None, device_name=None)
    )
    await session.execute(
        update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.execute(delete(OAuthAccount).where(OAuthAccount.user_id == user_id))
    await session.execute(delete(UserVerification).where(UserVerification.user_id == user_id))
    await session.execute(delete(PushDevice).where(PushDevice.user_id == user_id))
    await session.execute(delete(NotificationPreference).where(NotificationPreference.user_id == user_id))
    await session.execute(delete(Notification).where(Notification.user_id == user_id))
    await session.execute(delete(UserRole).where(UserRole.user_id == user_id))
    # Login history: keep the security events but drop identifying fields (including failed attempts that
    # were recorded against the old email/username without a user id).
    await session.execute(
        update(LoginHistory)
        .where(or_(LoginHistory.user_id == user_id, func.lower(LoginHistory.identifier).in_(old_identifiers)))
        .values(identifier=user.email, ip_address=None, user_agent=None)
    )

    # Social graph.
    await follow_svc.remove_all_edges(session, user_id)
    await session.execute(
        delete(BlockedUser).where(or_(BlockedUser.blocker_id == user_id, BlockedUser.blocked_id == user_id))
    )
    await session.execute(delete(MutedUser).where(or_(MutedUser.muter_id == user_id, MutedUser.muted_id == user_id)))

    # Verification applications: pending ones are withdrawn; personal documents are destroyed. Brand/agency
    # applications describe a business entity and are retained; individual applications lose their details.
    apps = (
        await session.execute(select(VerificationApplication).where(VerificationApplication.user_id == user_id))
    ).scalars().all()
    doc_keys: list[str] = []
    for app in apps:
        doc_keys += list(app.document_urls or [])
        app.document_urls = []
        if app.status == "pending":
            app.status = "withdrawn"
        if app.kind in ("creator", "stylist"):
            app.details = {}

    await session.flush()
    await audit(session, actor_id=None, action="user.erased", entity_type="user", entity_id=user_id,
                after={"status": "deleted"}, reason="data_erasure")

    for url in media:
        await delete_stored_url(url)
    for key in doc_keys:
        try:
            await storage.delete(key)
        except Exception:
            log.warning("verification_doc_delete_failed", key=key)
    log.info("user_erased", user_id=user_id)


async def process_due_deletions(session: AsyncSession, now: datetime) -> int:
    """Erase every account whose deletion grace period has elapsed. Returns the number erased."""
    cutoff = now - ACCOUNT_DELETION_GRACE
    ids = (
        await session.execute(
            select(User.id).where(User.status == "pending_deletion", User.deletion_requested_at.is_not(None),
                                  User.deletion_requested_at <= cutoff)
            .order_by(User.id).with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for uid in ids:
        await erase_user(session, uid)
    return len(ids)
