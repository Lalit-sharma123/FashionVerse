from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field, field_validator

from app.schemas.common import Schema

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.]{3,30}$")
PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")
SELF_SERVICE_ACCOUNT_TYPES = Literal["user", "creator", "brand", "stylist", "agency"]


def _validate_password(v: str) -> str:
    if len(v) < 10:
        raise ValueError("Password must be at least 10 characters")
    if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
        raise ValueError("Password must contain letters and numbers")
    return v


class RegisterRequest(Schema):
    email: EmailStr
    username: str = Field(min_length=3, max_length=30)
    password: str = Field(max_length=128)
    display_name: str = Field(min_length=1, max_length=80)
    account_type: SELF_SERVICE_ACCOUNT_TYPES = "user"
    device_name: str | None = Field(None, max_length=120)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        if not USERNAME_RE.match(v):
            raise ValueError("Username may contain letters, numbers, '_' and '.' only")
        return v.lower()

    _pw = field_validator("password")(_validate_password)


class LoginRequest(Schema):
    identifier: str = Field(min_length=3, max_length=320, description="Email or username")
    password: str = Field(max_length=128)
    device_name: str | None = Field(None, max_length=120)


class TwoFactorLoginRequest(Schema):
    challenge_token: str
    code: str = Field(min_length=6, max_length=8)


class OtpRequest(Schema):
    identifier: str = Field(description="Email address or E.164 phone number")


class OtpLoginRequest(Schema):
    identifier: str
    code: str = Field(min_length=6, max_length=6)
    device_name: str | None = Field(None, max_length=120)


class GoogleLoginRequest(Schema):
    id_token: str
    account_type: SELF_SERVICE_ACCOUNT_TYPES = "user"
    device_name: str | None = Field(None, max_length=120)


class RefreshRequest(Schema):
    refresh_token: str


class TokenPair(Schema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: int


class LoginResponse(Schema):
    tokens: TokenPair | None = None
    two_factor_required: bool = False
    challenge_token: str | None = None


class TokenRequest(Schema):
    token: str


class PhoneRequest(Schema):
    phone: str

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        if not PHONE_RE.match(v):
            raise ValueError("Phone must be in E.164 format, e.g. +919876543210")
        return v


class PhoneVerifyRequest(PhoneRequest):
    code: str = Field(min_length=6, max_length=6)


class ForgotPasswordRequest(Schema):
    email: EmailStr


class ResetPasswordRequest(Schema):
    token: str
    new_password: str = Field(max_length=128)
    _pw = field_validator("new_password")(_validate_password)


class ChangePasswordRequest(Schema):
    current_password: str | None = None
    new_password: str = Field(max_length=128)
    _pw = field_validator("new_password")(_validate_password)


class PasswordConfirm(Schema):
    password: str | None = None
    code: str | None = None


class TwoFactorSetupResponse(Schema):
    secret: str
    otpauth_uri: str


class CodeRequest(Schema):
    code: str = Field(min_length=6, max_length=8)


class SessionOut(Schema):
    id: int
    device_name: str | None
    user_agent: str | None
    ip_address: str | None
    created_at: datetime
    last_seen_at: datetime
    revoked_at: datetime | None
    current: bool = False


class LoginHistoryOut(Schema):
    id: int
    method: str
    success: bool
    failure_reason: str | None
    ip_address: str | None
    user_agent: str | None
    is_suspicious: bool
    created_at: datetime


class MeOut(Schema):
    id: int
    email: str
    email_verified: bool
    phone: str | None
    phone_verified: bool
    username: str
    account_type: str
    status: str
    is_verified: bool
    two_factor_enabled: bool
    roles: list[str]
    permissions: list[str]
    onboarding_completed: bool
    created_at: datetime
