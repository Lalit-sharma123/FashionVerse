"""Authentication flows. All tokens/codes are stored hashed; refresh tokens rotate on every use and
reuse of a rotated token revokes the whole session (token-theft detection)."""

from __future__ import annotations

import ipaddress
from datetime import timedelta
from typing import Any

import jwt
import pyotp
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound, RateLimited, Unauthorized
from app.core.logging import get_logger
from app.core.permissions import ACCOUNT_TYPE_ROLE, DEFAULT_ROLE
from app.core.rate_limit import hit
from app.core.security import (
    create_access_token,
    decrypt_field,
    encrypt_field,
    generate_numeric_otp,
    generate_token,
    hash_password,
    hash_token,
    password_needs_rehash,
    utcnow,
    verify_password,
)
from app.db.models.identity import (
    LoginHistory,
    OAuthAccount,
    RefreshToken,
    User,
    UserPreferences,
    UserPrivacySettings,
    UserProfile,
    UserSession,
    UserVerification,
)
from app.db.session import SessionLocal
from app.schemas.auth import PHONE_RE, RegisterRequest, TokenPair
from app.services.notifications import notify
from app.services.platform_settings import get_setting
from app.services.rbac import grant_role
from app.tasks.queue import enqueue

log = get_logger(__name__)

EMAIL_VERIFY_TTL = timedelta(hours=24)
PASSWORD_RESET_TTL = timedelta(minutes=30)
OTP_TTL = timedelta(minutes=10)
TWO_FA_CHALLENGE_TTL = timedelta(minutes=5)
OTP_MAX_ATTEMPTS = 5


class ClientInfo:
    def __init__(self, ip: str | None, user_agent: str | None, device_name: str | None = None) -> None:
        try:
            self.ip = str(ipaddress.ip_address(ip)) if ip else None
        except ValueError:
            self.ip = None
        self.user_agent = (user_agent or "")[:512] or None
        self.device_name = device_name


# ---------------------------------------------------------------- lookup helpers
async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    return (
        await session.execute(select(User).where(func.lower(User.email) == email.lower(), User.deleted_at.is_(None)))
    ).scalar_one_or_none()


async def get_user_by_identifier(session: AsyncSession, identifier: str) -> User | None:
    ident = identifier.strip()
    if "@" in ident:
        return await get_user_by_email(session, ident)
    if PHONE_RE.match(ident):
        return (
            await session.execute(select(User).where(User.phone == ident, User.deleted_at.is_(None)))
        ).scalar_one_or_none()
    return (
        await session.execute(
            select(User).where(func.lower(User.username) == ident.lower(), User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()


# ---------------------------------------------------------------- independent writes
async def _bump_attempts(session: AsyncSession, verification_id: int) -> None:
    """Count a failed code attempt in its own transaction so the request's rollback cannot undo it.
    The request transaction is rolled back first (the caller raises next) to release its row locks."""
    await session.rollback()
    async with SessionLocal() as s:
        await s.execute(update(UserVerification).where(UserVerification.id == verification_id)
                        .values(attempts=UserVerification.attempts + 1))
        await s.commit()


async def _record_failure(
    session: AsyncSession, *, user_id: int | None, identifier: str, method: str, client: ClientInfo, reason: str
) -> None:
    await session.rollback()
    async with SessionLocal() as s:
        s.add(LoginHistory(user_id=user_id, identifier=identifier[:320], method=method, success=False,
                           failure_reason=reason, ip_address=client.ip, user_agent=client.user_agent))
        await s.commit()


# ---------------------------------------------------------------- one-time codes
async def _issue_code(
    session: AsyncSession, *, purpose: str, target: str, user_id: int | None, ttl: timedelta, numeric: bool
) -> str:
    # Invalidate earlier unconsumed codes for the same purpose/target.
    await session.execute(
        update(UserVerification)
        .where(UserVerification.purpose == purpose, UserVerification.target == target,
               UserVerification.consumed_at.is_(None))
        .values(consumed_at=utcnow())
    )
    code = generate_numeric_otp() if numeric else generate_token()
    session.add(UserVerification(user_id=user_id, purpose=purpose, target=target, code_hash=hash_token(code),
                                 expires_at=utcnow() + ttl))
    await session.flush()
    return code


async def _consume_code(session: AsyncSession, *, purpose: str, target: str | None, code: str) -> UserVerification:
    stmt = select(UserVerification).where(
        UserVerification.purpose == purpose, UserVerification.consumed_at.is_(None)
    ).with_for_update()
    if target is not None:
        stmt = stmt.where(UserVerification.target == target).order_by(UserVerification.created_at.desc()).limit(1)
        record = (await session.execute(stmt)).scalar_one_or_none()
        if record is None or record.expires_at < utcnow():
            raise BadRequest("Code is invalid or expired", code="invalid_code")
        if record.attempts >= OTP_MAX_ATTEMPTS:
            raise BadRequest("Too many attempts, request a new code", code="too_many_attempts")
        if record.code_hash != hash_token(code):
            await _bump_attempts(session, record.id)
            raise BadRequest("Code is invalid or expired", code="invalid_code")
    else:
        record = (
            await session.execute(stmt.where(UserVerification.code_hash == hash_token(code)))
        ).scalar_one_or_none()
        if record is None or record.expires_at < utcnow():
            raise BadRequest("Link is invalid or expired", code="invalid_token")
    record.consumed_at = utcnow()
    await session.flush()
    return record


# ---------------------------------------------------------------- sessions & tokens
async def _issue_tokens(session: AsyncSession, user: User, sess: UserSession) -> TokenPair:
    access, expires_in = create_access_token(user_id=user.id, session_id=sess.id, token_version=user.token_version)
    refresh = generate_token(48)
    session.add(RefreshToken(session_id=sess.id, user_id=user.id, token_hash=hash_token(refresh),
                             expires_at=utcnow() + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)))
    await session.flush()
    return TokenPair(access_token=access, refresh_token=refresh, expires_in=expires_in, user_id=user.id)


async def _is_suspicious(session: AsyncSession, user: User, client: ClientInfo) -> bool:
    """A login is suspicious when neither its IP nor user agent appeared in recent successful logins."""
    recent = (
        await session.execute(
            select(LoginHistory.ip_address, LoginHistory.user_agent)
            .where(LoginHistory.user_id == user.id, LoginHistory.success.is_(True),
                   LoginHistory.created_at > utcnow() - timedelta(days=90))
            .limit(50)
        )
    ).all()
    if not recent:
        return False
    known_ips = {str(r[0]) for r in recent if r[0] is not None}
    known_agents = {r[1] for r in recent if r[1]}
    return (client.ip not in known_ips) and (client.user_agent not in known_agents)


async def _record_login(
    session: AsyncSession, *, user: User | None, identifier: str, method: str, success: bool,
    client: ClientInfo, reason: str | None = None, suspicious: bool = False,
) -> None:
    session.add(LoginHistory(user_id=user.id if user else None, identifier=identifier[:320], method=method,
                             success=success, failure_reason=reason, ip_address=client.ip,
                             user_agent=client.user_agent, is_suspicious=suspicious))
    await session.flush()


async def _check_lockout(session: AsyncSession, identifier: str) -> None:
    max_failed = int(await get_setting(session, "auth.max_failed_logins"))
    minutes = int(await get_setting(session, "auth.lockout_minutes"))
    failures = (
        await session.execute(
            select(func.count()).select_from(LoginHistory).where(
                func.lower(LoginHistory.identifier) == identifier.lower(), LoginHistory.success.is_(False),
                LoginHistory.created_at > utcnow() - timedelta(minutes=minutes),
            )
        )
    ).scalar_one()
    if failures >= max_failed:
        raise RateLimited(f"Too many failed attempts. Try again in {minutes} minutes.", code="account_locked")


def _ensure_can_login(user: User) -> None:
    if user.status in ("banned", "deleted") or user.deleted_at is not None:
        raise Forbidden("This account is not available", code="account_disabled")
    if user.status == "suspended" and (user.suspended_until is None or user.suspended_until > utcnow()):
        raise Forbidden("This account is suspended", code="account_suspended")


async def _complete_login(
    session: AsyncSession, user: User, client: ClientInfo, *, method: str, identifier: str, two_factor_passed: bool
) -> TokenPair:
    if user.status == "suspended" and user.suspended_until and user.suspended_until <= utcnow():
        user.status, user.suspended_until = "active", None
    suspicious = await _is_suspicious(session, user, client)
    sess = UserSession(user_id=user.id, device_name=client.device_name, user_agent=client.user_agent,
                       ip_address=client.ip, two_factor_passed=two_factor_passed)
    session.add(sess)
    user.last_login_at = utcnow()
    await session.flush()
    await _record_login(session, user=user, identifier=identifier, method=method, success=True, client=client,
                        suspicious=suspicious)
    if suspicious:
        await notify(session, user_id=user.id, type="system", title="New sign-in to your account",
                     body=f"A sign-in from a new device ({client.user_agent or 'unknown device'}) was detected. "
                          "If this wasn't you, change your password and sign out other sessions.",
                     data={"session_id": sess.id})
        enqueue("auth.send_security_alert", user.id, sess.id, session=session)
        log.warning("suspicious_login", user_id=user.id, session_id=sess.id)
    log.info("login_success", user_id=user.id, method=method)
    return await _issue_tokens(session, user, sess)


# ---------------------------------------------------------------- registration
async def create_user(
    session: AsyncSession, *, email: str, username: str, display_name: str, password: str | None,
    account_type: str, email_verified: bool = False,
) -> User:
    if await get_user_by_email(session, email):
        raise Conflict("An account with this email already exists", code="email_taken")
    taken = (
        await session.execute(select(User.id).where(func.lower(User.username) == username.lower()))
    ).first()
    if taken:
        raise Conflict("Username is already taken", code="username_taken")
    user = User(
        email=email.lower(), username=username.lower(),
        password_hash=hash_password(password) if password else None,
        account_type=account_type, email_verified_at=utcnow() if email_verified else None,
    )
    session.add(user)
    await session.flush()
    session.add_all([
        UserProfile(user_id=user.id, display_name=display_name),
        UserPreferences(user_id=user.id),
        UserPrivacySettings(user_id=user.id),
    ])
    await grant_role(session, user.id, DEFAULT_ROLE)
    if account_type != "user":
        await grant_role(session, user.id, ACCOUNT_TYPE_ROLE[account_type])
    if settings.BOOTSTRAP_ADMIN_EMAIL and email.lower() == settings.BOOTSTRAP_ADMIN_EMAIL.lower() and email_verified:
        await grant_role(session, user.id, "admin")
    await session.flush()
    return user


async def register(session: AsyncSession, data: RegisterRequest, client: ClientInfo) -> TokenPair:
    if client.ip:
        await hit(f"register:ip:{client.ip}", limit=10, window_seconds=3600)
    user = await create_user(session, email=data.email, username=data.username, display_name=data.display_name,
                             password=data.password, account_type=data.account_type)
    await request_email_verification(session, user)
    client.device_name = data.device_name
    log.info("user_registered", user_id=user.id, account_type=user.account_type)
    return await _complete_login(session, user, client, method="password", identifier=user.email,
                                 two_factor_passed=False)


# ---------------------------------------------------------------- email & phone verification
async def request_email_verification(session: AsyncSession, user: User) -> None:
    if user.email_verified_at:
        raise BadRequest("Email already verified")
    await hit(f"verify-email:{user.id}", limit=5, window_seconds=3600)
    token = await _issue_code(session, purpose="email_verify", target=user.email, user_id=user.id,
                              ttl=EMAIL_VERIFY_TTL, numeric=False)
    enqueue("auth.send_email_verification", user.id, token, session=session)


async def verify_email(session: AsyncSession, token: str) -> User:
    record = await _consume_code(session, purpose="email_verify", target=None, code=token)
    user = await session.get(User, record.user_id)
    if user is None or user.email.lower() != record.target.lower():
        raise BadRequest("Link is invalid or expired", code="invalid_token")
    user.email_verified_at = utcnow()
    if settings.BOOTSTRAP_ADMIN_EMAIL and user.email.lower() == settings.BOOTSTRAP_ADMIN_EMAIL.lower():
        await grant_role(session, user.id, "admin")
    await session.flush()
    return user


async def request_phone_verification(session: AsyncSession, user: User, phone: str) -> None:
    await hit(f"phone-otp:{user.id}", limit=5, window_seconds=3600)
    owner = (await session.execute(select(User.id).where(User.phone == phone, User.id != user.id))).first()
    if owner:
        raise Conflict("Phone number is already in use", code="phone_taken")
    code = await _issue_code(session, purpose="phone_verify", target=phone, user_id=user.id, ttl=OTP_TTL, numeric=True)
    enqueue("auth.send_sms_otp", phone, code)


async def verify_phone(session: AsyncSession, user: User, phone: str, code: str) -> None:
    record = await _consume_code(session, purpose="phone_verify", target=phone, code=code)
    if record.user_id != user.id:
        raise BadRequest("Code is invalid or expired", code="invalid_code")
    owner = (await session.execute(select(User.id).where(User.phone == phone, User.id != user.id))).first()
    if owner:
        raise Conflict("Phone number is already in use", code="phone_taken")
    user.phone, user.phone_verified_at = phone, utcnow()
    await session.flush()


# ---------------------------------------------------------------- password login + 2FA
async def login(session: AsyncSession, identifier: str, password: str, client: ClientInfo) -> dict[str, Any]:
    await hit(f"login:ip:{client.ip}", limit=settings.RATE_LIMIT_AUTH_PER_MINUTE, window_seconds=60)
    await _check_lockout(session, identifier)
    user = await get_user_by_identifier(session, identifier)
    if user is None or not verify_password(password, user.password_hash):
        await _record_failure(session, user_id=user.id if user else None, identifier=identifier, method="password",
                              client=client, reason="bad_credentials")
        raise Unauthorized("Incorrect email/username or password", code="bad_credentials")
    _ensure_can_login(user)
    if password_needs_rehash(user.password_hash or ""):
        user.password_hash = hash_password(password)
    if user.two_factor_enabled:
        challenge = await _issue_code(session, purpose="2fa_challenge", target=str(user.id), user_id=user.id,
                                      ttl=TWO_FA_CHALLENGE_TTL, numeric=False)
        return {"two_factor_required": True, "challenge_token": challenge}
    tokens = await _complete_login(session, user, client, method="password", identifier=identifier,
                                   two_factor_passed=False)
    return {"tokens": tokens}


def _verify_totp(user: User, code: str) -> bool:
    if not user.totp_secret_encrypted:
        return False
    return pyotp.TOTP(decrypt_field(user.totp_secret_encrypted)).verify(code, valid_window=1)


async def login_second_factor(session: AsyncSession, challenge_token: str, code: str, client: ClientInfo) -> TokenPair:
    record = (
        await session.execute(
            select(UserVerification).where(
                UserVerification.purpose == "2fa_challenge", UserVerification.code_hash == hash_token(challenge_token),
                UserVerification.consumed_at.is_(None),
            ).with_for_update()
        )
    ).scalar_one_or_none()
    if record is None or record.expires_at < utcnow() or record.attempts >= OTP_MAX_ATTEMPTS:
        raise Unauthorized("Two-factor challenge expired, sign in again", code="challenge_expired")
    user = await session.get(User, record.user_id)
    if user is None or not _verify_totp(user, code):
        await _bump_attempts(session, record.id)
        raise Unauthorized("Invalid two-factor code", code="invalid_code")
    record.consumed_at = utcnow()
    _ensure_can_login(user)
    return await _complete_login(session, user, client, method="password+2fa", identifier=user.email,
                                 two_factor_passed=True)


# ---------------------------------------------------------------- OTP login
async def request_login_otp(session: AsyncSession, identifier: str, client: ClientInfo) -> None:
    await hit(f"otp:ip:{client.ip}", limit=10, window_seconds=3600)
    await hit(f"otp:id:{identifier.lower()}", limit=5, window_seconds=3600)
    user = await get_user_by_identifier(session, identifier)
    if user is None:
        return  # do not reveal whether an account exists
    if "@" in identifier:
        target, channel = user.email, "email"
    else:
        if not user.phone_verified_at:
            return
        target, channel = user.phone or "", "sms"
    code = await _issue_code(session, purpose="login_otp", target=target.lower(), user_id=user.id, ttl=OTP_TTL,
                             numeric=True)
    if channel == "email":
        enqueue("auth.send_email_otp", user.id, code)
    else:
        enqueue("auth.send_sms_otp", target, code)


async def login_with_otp(session: AsyncSession, identifier: str, code: str, client: ClientInfo) -> dict[str, Any]:
    await _check_lockout(session, identifier)
    user = await get_user_by_identifier(session, identifier)
    target = (user.email if "@" in identifier else user.phone) if user else identifier
    uid = user.id if user else None
    try:
        record = await _consume_code(session, purpose="login_otp", target=(target or "").lower(), code=code)
    except BadRequest:
        await _record_failure(session, user_id=uid, identifier=identifier, method="otp",
                              client=client, reason="bad_otp")
        raise
    if user is None or record.user_id != user.id:
        raise BadRequest("Code is invalid or expired", code="invalid_code")
    _ensure_can_login(user)
    if "@" in identifier and not user.email_verified_at:
        user.email_verified_at = utcnow()  # possession of the inbox proves the address
    if user.two_factor_enabled:
        challenge = await _issue_code(session, purpose="2fa_challenge", target=str(user.id), user_id=user.id,
                                      ttl=TWO_FA_CHALLENGE_TTL, numeric=False)
        return {"two_factor_required": True, "challenge_token": challenge}
    return {"tokens": await _complete_login(session, user, client, method="otp", identifier=identifier,
                                            two_factor_passed=False)}


# ---------------------------------------------------------------- Google
_google_jwks: jwt.PyJWKClient | None = None


def _verify_google_id_token(id_token: str) -> dict[str, Any]:
    global _google_jwks
    if not settings.GOOGLE_CLIENT_ID:
        raise BadRequest("Google sign-in is not configured", code="oauth_not_configured")
    if _google_jwks is None:
        _google_jwks = jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", cache_keys=True)
    try:
        key = _google_jwks.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(id_token, key.key, algorithms=["RS256"], audience=settings.GOOGLE_CLIENT_ID,
                            issuer=["https://accounts.google.com", "accounts.google.com"])
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid Google token", code="invalid_oauth_token") from exc
    if not claims.get("email_verified"):
        raise Unauthorized("Google account email is not verified", code="email_unverified")
    return claims


async def login_with_google(
    session: AsyncSession, id_token: str, account_type: str, client: ClientInfo, *, claims: dict[str, Any] | None = None
) -> dict[str, Any]:
    claims = claims or _verify_google_id_token(id_token)
    sub, email = claims["sub"], claims["email"].lower()
    link = (
        await session.execute(
            select(OAuthAccount).where(OAuthAccount.provider == "google", OAuthAccount.provider_user_id == sub)
        )
    ).scalar_one_or_none()
    user = await session.get(User, link.user_id) if link else await get_user_by_email(session, email)
    if user is None:
        base = "".join(ch for ch in email.split("@")[0].lower() if ch.isalnum() or ch in "_.")[:20] or "member"
        username = base
        for _ in range(20):
            if not (await session.execute(select(User.id).where(func.lower(User.username) == username))).first():
                break
            username = f"{base}{generate_numeric_otp(4)}"
        user = await create_user(session, email=email, username=username,
                                 display_name=claims.get("name") or username, password=None,
                                 account_type=account_type, email_verified=True)
        profile = await session.get(UserProfile, user.id)
        if profile and claims.get("picture"):
            profile.avatar_url = claims["picture"]
    elif not user.email_verified_at:
        user.email_verified_at = utcnow()
    if link is None:
        session.add(OAuthAccount(user_id=user.id, provider="google", provider_user_id=sub, email=email))
        await session.flush()
    _ensure_can_login(user)
    if user.two_factor_enabled:
        challenge = await _issue_code(session, purpose="2fa_challenge", target=str(user.id), user_id=user.id,
                                      ttl=TWO_FA_CHALLENGE_TTL, numeric=False)
        return {"two_factor_required": True, "challenge_token": challenge}
    return {"tokens": await _complete_login(session, user, client, method="google", identifier=email,
                                            two_factor_passed=False)}


# ---------------------------------------------------------------- refresh / logout
async def refresh(session: AsyncSession, refresh_token: str) -> TokenPair:
    record = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token)).with_for_update()
        )
    ).scalar_one_or_none()
    if record is None:
        raise Unauthorized("Invalid refresh token", code="invalid_token")
    sess = await session.get(UserSession, record.session_id, with_for_update=True)
    if record.rotated_at is not None or record.revoked_at is not None:
        # Reuse of an already-rotated token: assume theft and kill the session (own transaction, so the
        # error response cannot roll the revocation back).
        if sess and sess.revoked_at is None:
            sess_id, owner_id = sess.id, record.user_id
            await session.rollback()  # release our row locks before the independent write
            async with SessionLocal() as s:
                await s.execute(update(UserSession).where(UserSession.id == sess_id)
                                .values(revoked_at=utcnow(), revoke_reason="refresh_reuse"))
                await s.execute(update(RefreshToken).where(RefreshToken.session_id == sess_id,
                                                           RefreshToken.revoked_at.is_(None))
                                .values(revoked_at=utcnow()))
                await s.commit()
            log.warning("refresh_token_reuse", user_id=owner_id, session_id=sess_id)
        raise Unauthorized("Refresh token has already been used", code="token_reused")
    if record.expires_at < utcnow() or sess is None or sess.revoked_at is not None:
        raise Unauthorized("Session expired, sign in again", code="session_expired")
    user = await session.get(User, record.user_id)
    if user is None:
        raise Unauthorized("Invalid refresh token", code="invalid_token")
    _ensure_can_login(user)
    record.rotated_at = utcnow()
    sess.last_seen_at = utcnow()
    return await _issue_tokens(session, user, sess)


async def revoke_session(session: AsyncSession, user_id: int, session_id: int, reason: str = "logout") -> None:
    sess = await session.get(UserSession, session_id)
    if sess is None or sess.user_id != user_id:
        raise NotFound("Session not found")
    if sess.revoked_at is None:
        sess.revoked_at, sess.revoke_reason = utcnow(), reason
    await session.execute(
        update(RefreshToken).where(RefreshToken.session_id == session_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    await session.flush()


async def revoke_all_sessions(session: AsyncSession, user: User, *, except_session_id: int | None = None,
                              reason: str = "logout_all") -> None:
    stmt = update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
    if except_session_id is not None:
        stmt = stmt.where(UserSession.id != except_session_id)
    await session.execute(stmt.values(revoked_at=utcnow(), revoke_reason=reason))
    rt = update(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
    if except_session_id is not None:
        rt = rt.where(RefreshToken.session_id != except_session_id)
    await session.execute(rt.values(revoked_at=utcnow()))
    if except_session_id is None:
        user.token_version += 1
    await session.flush()


# ---------------------------------------------------------------- passwords
async def forgot_password(session: AsyncSession, email: str, client: ClientInfo) -> None:
    await hit(f"forgot:ip:{client.ip}", limit=10, window_seconds=3600)
    user = await get_user_by_email(session, email)
    if user is None:
        return
    token = await _issue_code(session, purpose="password_reset", target=user.email, user_id=user.id,
                              ttl=PASSWORD_RESET_TTL, numeric=False)
    enqueue("auth.send_password_reset", user.id, token)


async def reset_password(session: AsyncSession, token: str, new_password: str) -> None:
    record = await _consume_code(session, purpose="password_reset", target=None, code=token)
    user = await session.get(User, record.user_id)
    if user is None:
        raise BadRequest("Link is invalid or expired", code="invalid_token")
    user.password_hash = hash_password(new_password)
    await revoke_all_sessions(session, user, reason="password_reset")
    log.info("password_reset", user_id=user.id)


async def change_password(session: AsyncSession, user: User, current: str | None, new: str, session_id: int) -> None:
    if user.password_hash and not verify_password(current or "", user.password_hash):
        raise BadRequest("Current password is incorrect", code="bad_credentials")
    user.password_hash = hash_password(new)
    await revoke_all_sessions(session, user, except_session_id=session_id, reason="password_change")
    await notify(session, user_id=user.id, type="system", title="Your password was changed")


async def confirm_identity(user: User, password: str | None, code: str | None) -> None:
    """Re-authentication for sensitive actions: password (if the account has one) and, when 2FA is
    enabled, a valid TOTP code."""
    if user.password_hash and not verify_password(password or "", user.password_hash):
        raise BadRequest("Password is incorrect", code="bad_credentials")
    if user.two_factor_enabled and not _verify_totp(user, code or ""):
        raise BadRequest("Invalid two-factor code", code="invalid_code")


# ---------------------------------------------------------------- 2FA management
async def setup_two_factor(session: AsyncSession, user: User) -> dict[str, str]:
    if user.two_factor_enabled:
        raise Conflict("Two-factor authentication is already enabled")
    secret = pyotp.random_base32()
    user.totp_secret_encrypted = encrypt_field(secret)
    await session.flush()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=settings.APP_NAME)
    return {"secret": secret, "otpauth_uri": uri}


async def enable_two_factor(session: AsyncSession, user: User, code: str) -> None:
    if user.two_factor_enabled:
        raise Conflict("Two-factor authentication is already enabled")
    if not _verify_totp(user, code):
        raise BadRequest("Invalid code", code="invalid_code")
    user.two_factor_enabled = True
    await session.flush()


async def disable_two_factor(session: AsyncSession, user: User, password: str | None, code: str) -> None:
    if not user.two_factor_enabled:
        raise Conflict("Two-factor authentication is not enabled")
    if user.password_hash and not verify_password(password or "", user.password_hash):
        raise BadRequest("Password is incorrect", code="bad_credentials")
    if not _verify_totp(user, code):
        raise BadRequest("Invalid code", code="invalid_code")
    user.two_factor_enabled, user.totp_secret_encrypted = False, None
    await session.flush()


# ---------------------------------------------------------------- lifecycle
async def deactivate(session: AsyncSession, user: User) -> None:
    user.status = "deactivated"
    await revoke_all_sessions(session, user, reason="deactivated")


async def reactivate(session: AsyncSession, user: User) -> None:
    if user.status not in ("deactivated", "pending_deletion"):
        raise BadRequest("Account is not deactivated")
    user.status, user.deletion_requested_at = "active", None
    await session.flush()


ACCOUNT_DELETION_GRACE = timedelta(days=30)


async def request_deletion(session: AsyncSession, user: User) -> None:
    user.status, user.deletion_requested_at = "pending_deletion", utcnow()
    await revoke_all_sessions(session, user, reason="deletion_requested")
    # The periodic `privacy.process_deletions` task erases accounts once the grace period has passed.
