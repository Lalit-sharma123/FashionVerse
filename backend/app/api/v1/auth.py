"""Authentication & account security endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, Principal, get_current_user_allow_inactive
from app.core.exceptions import BadRequest
from app.core.rate_limit import client_ip
from app.db.models.identity import LoginHistory, UserPreferences, UserSession
from app.schemas.auth import (
    ChangePasswordRequest,
    CodeRequest,
    ForgotPasswordRequest,
    GoogleLoginRequest,
    LoginHistoryOut,
    LoginRequest,
    LoginResponse,
    MeOut,
    OtpLoginRequest,
    OtpRequest,
    PasswordConfirm,
    PhoneRequest,
    PhoneVerifyRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SessionOut,
    TokenPair,
    TokenRequest,
    TwoFactorLoginRequest,
    TwoFactorSetupResponse,
)
from app.schemas.common import Message
from app.services import auth as svc
from app.services.rbac import get_user_roles

router = APIRouter(prefix="/auth", tags=["auth"])

from typing import Annotated  # noqa: E402

from fastapi import Depends  # noqa: E402

InactiveOk = Annotated[CurrentUser, Depends(get_current_user_allow_inactive)]


def _client(request: Request, device_name: str | None = None) -> svc.ClientInfo:
    return svc.ClientInfo(client_ip(request), request.headers.get("user-agent"), device_name)


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, db: DbSession) -> TokenPair:
    return await svc.register(db, body, _client(request))


@router.post("/login", response_model=LoginResponse)
async def login(body: LoginRequest, request: Request, db: DbSession) -> dict:
    return await svc.login(db, body.identifier, body.password, _client(request, body.device_name))


@router.post("/login/2fa", response_model=TokenPair)
async def login_2fa(body: TwoFactorLoginRequest, request: Request, db: DbSession) -> TokenPair:
    return await svc.login_second_factor(db, body.challenge_token, body.code, _client(request))


@router.post("/otp/request", response_model=Message, status_code=status.HTTP_202_ACCEPTED)
async def otp_request(body: OtpRequest, request: Request, db: DbSession) -> Message:
    await svc.request_login_otp(db, body.identifier, _client(request))
    return Message(message="If the account exists, a code has been sent.")


@router.post("/otp/login", response_model=LoginResponse)
async def otp_login(body: OtpLoginRequest, request: Request, db: DbSession) -> dict:
    return await svc.login_with_otp(db, body.identifier, body.code, _client(request, body.device_name))


@router.post("/google", response_model=LoginResponse)
async def google_login(body: GoogleLoginRequest, request: Request, db: DbSession) -> dict:
    """Sign in with a Google ID token (from Google Identity Services on web or the native SDK on mobile)."""
    return await svc.login_with_google(db, body.id_token, body.account_type, _client(request, body.device_name))


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshRequest, db: DbSession) -> TokenPair:
    return await svc.refresh(db, body.refresh_token)


@router.post("/logout", response_model=Message)
async def logout(principal: InactiveOk, db: DbSession) -> Message:
    await svc.revoke_session(db, principal.id, principal.session_id)
    return Message(message="Signed out")


@router.post("/logout-all", response_model=Message)
async def logout_all(principal: Principal, db: DbSession) -> Message:
    await svc.revoke_all_sessions(db, principal.user)
    return Message(message="Signed out of all devices")


@router.get("/me", response_model=MeOut)
async def me(principal: InactiveOk, db: DbSession) -> MeOut:
    u = principal.user
    prefs = await db.get(UserPreferences, u.id)
    return MeOut(
        id=u.id, email=u.email, email_verified=u.email_verified_at is not None, phone=u.phone,
        phone_verified=u.phone_verified_at is not None, username=u.username, account_type=u.account_type,
        status=u.status, is_verified=u.is_verified, two_factor_enabled=u.two_factor_enabled,
        roles=await get_user_roles(db, u.id), permissions=sorted(principal.permissions),
        onboarding_completed=bool(prefs and prefs.onboarding_completed_at), created_at=u.created_at,
    )


@router.post("/verify-email/request", response_model=Message, status_code=status.HTTP_202_ACCEPTED)
async def verify_email_request(principal: Principal, db: DbSession) -> Message:
    await svc.request_email_verification(db, principal.user)
    return Message(message="Verification email sent")


@router.post("/verify-email", response_model=Message)
async def verify_email(body: TokenRequest, db: DbSession) -> Message:
    await svc.verify_email(db, body.token)
    return Message(message="Email verified")


@router.post("/phone/request", response_model=Message, status_code=status.HTTP_202_ACCEPTED)
async def phone_request(body: PhoneRequest, principal: Principal, db: DbSession) -> Message:
    await svc.request_phone_verification(db, principal.user, body.phone)
    return Message(message="Verification code sent")


@router.post("/phone/verify", response_model=Message)
async def phone_verify(body: PhoneVerifyRequest, principal: Principal, db: DbSession) -> Message:
    await svc.verify_phone(db, principal.user, body.phone, body.code)
    return Message(message="Phone verified")


@router.post("/forgot-password", response_model=Message, status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(body: ForgotPasswordRequest, request: Request, db: DbSession) -> Message:
    await svc.forgot_password(db, body.email, _client(request))
    return Message(message="If the account exists, a reset link has been sent.")


@router.post("/reset-password", response_model=Message)
async def reset_password(body: ResetPasswordRequest, db: DbSession) -> Message:
    await svc.reset_password(db, body.token, body.new_password)
    return Message(message="Password updated. Sign in with your new password.")


@router.post("/change-password", response_model=Message)
async def change_password(body: ChangePasswordRequest, principal: Principal, db: DbSession) -> Message:
    await svc.change_password(db, principal.user, body.current_password, body.new_password, principal.session_id)
    return Message(message="Password changed. Other devices were signed out.")


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(principal: Principal, db: DbSession) -> list[SessionOut]:
    rows = (
        await db.execute(
            select(UserSession).where(UserSession.user_id == principal.id, UserSession.revoked_at.is_(None))
            .order_by(UserSession.last_seen_at.desc())
        )
    ).scalars().all()
    return [
        SessionOut(id=s.id, device_name=s.device_name, user_agent=s.user_agent,
                   ip_address=str(s.ip_address) if s.ip_address else None, created_at=s.created_at,
                   last_seen_at=s.last_seen_at, revoked_at=s.revoked_at, current=s.id == principal.session_id)
        for s in rows
    ]


@router.delete("/sessions/{session_id}", response_model=Message)
async def revoke_session(session_id: int, principal: Principal, db: DbSession) -> Message:
    await svc.revoke_session(db, principal.id, session_id, reason="revoked_by_user")
    return Message(message="Session revoked")


@router.get("/login-history", response_model=list[LoginHistoryOut])
async def login_history(principal: Principal, db: DbSession) -> list[LoginHistoryOut]:
    rows = (
        await db.execute(
            select(LoginHistory).where(LoginHistory.user_id == principal.id)
            .order_by(LoginHistory.created_at.desc()).limit(50)
        )
    ).scalars().all()
    return [
        LoginHistoryOut(id=r.id, method=r.method, success=r.success, failure_reason=r.failure_reason,
                        ip_address=str(r.ip_address) if r.ip_address else None, user_agent=r.user_agent,
                        is_suspicious=r.is_suspicious, created_at=r.created_at)
        for r in rows
    ]


@router.post("/2fa/setup", response_model=TwoFactorSetupResponse)
async def two_factor_setup(principal: Principal, db: DbSession) -> dict:
    return await svc.setup_two_factor(db, principal.user)


@router.post("/2fa/enable", response_model=Message)
async def two_factor_enable(body: CodeRequest, principal: Principal, db: DbSession) -> Message:
    await svc.enable_two_factor(db, principal.user, body.code)
    return Message(message="Two-factor authentication enabled")


@router.post("/2fa/disable", response_model=Message)
async def two_factor_disable(body: PasswordConfirm, principal: Principal, db: DbSession) -> Message:
    if not body.code:
        raise BadRequest("Two-factor code required")
    await svc.disable_two_factor(db, principal.user, body.password, body.code)
    return Message(message="Two-factor authentication disabled")


@router.post("/deactivate", response_model=Message)
async def deactivate(body: PasswordConfirm, principal: Principal, db: DbSession) -> Message:
    await svc.confirm_identity(principal.user, body.password, body.code)
    await svc.deactivate(db, principal.user)
    return Message(message="Account deactivated. Sign in again to reactivate.")


@router.post("/reactivate", response_model=Message)
async def reactivate(principal: InactiveOk, db: DbSession) -> Message:
    await svc.reactivate(db, principal.user)
    return Message(message="Welcome back! Your account is active.")


@router.post("/delete-account", response_model=Message, status_code=status.HTTP_202_ACCEPTED)
async def delete_account(body: PasswordConfirm, principal: Principal, db: DbSession) -> Message:
    await svc.confirm_identity(principal.user, body.password, body.code)
    await svc.request_deletion(db, principal.user)
    return Message(message="Account scheduled for deletion in 30 days. Sign in and reactivate to cancel.")
