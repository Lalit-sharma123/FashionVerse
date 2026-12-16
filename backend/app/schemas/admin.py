from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.db.models.moderation import REPORT_REASONS
from app.schemas.common import Schema

ReportReason = Literal[REPORT_REASONS]  # type: ignore[valid-type]


class ReportCreate(Schema):
    target_type: str = Field(min_length=2, max_length=30)
    target_id: int = Field(gt=0)
    reason: ReportReason
    details: str | None = Field(None, max_length=2000)


class ReportOut(Schema):
    id: int
    reporter_id: int
    target_type: str
    target_id: int
    target_owner_id: int | None
    reason: str
    details: str | None
    status: str
    assigned_to_id: int | None
    resolved_by_id: int | None
    resolved_at: datetime | None
    resolution_note: str | None
    created_at: datetime


ModerationActionType = Literal["dismiss", "remove_content", "restore_content", "warn_user", "suspend_user",
                               "ban_user", "restore_user"]


class ReportResolve(Schema):
    action: ModerationActionType
    reason: str = Field(min_length=3, max_length=1000)
    suspend_days: int | None = Field(None, ge=1, le=365)


class ModerationActionCreate(Schema):
    target_type: str
    target_id: int = Field(gt=0)
    action: ModerationActionType
    reason: str = Field(min_length=3, max_length=1000)
    suspend_days: int | None = Field(None, ge=1, le=365)


class ModerationActionOut(Schema):
    id: int
    moderator_id: int | None
    target_type: str
    target_id: int
    action: str
    reason: str | None
    report_id: int | None
    expires_at: datetime | None
    created_at: datetime


class AdminUserOut(Schema):
    id: int
    email: str
    username: str
    display_name: str | None = None
    account_type: str
    status: str
    status_reason: str | None
    suspended_until: datetime | None
    is_verified: bool
    email_verified: bool
    phone_verified: bool
    two_factor_enabled: bool
    roles: list[str] = []
    followers_count: int = 0
    posts_count: int = 0
    open_reports: int = 0
    last_login_at: datetime | None
    created_at: datetime


class AdminUserDetail(AdminUserOut):
    recent_logins: list[dict[str, Any]] = []
    moderation_history: list[ModerationActionOut] = []
    reports_against: list[ReportOut] = []


class UserStatusChange(Schema):
    reason: str = Field(min_length=3, max_length=1000)
    days: int | None = Field(None, ge=1, le=365)


class RoleOut(Schema):
    id: int
    name: str
    description: str | None
    is_system: bool
    permissions: list[str]


class RoleCreate(Schema):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,49}$")
    description: str | None = Field(None, max_length=255)
    permissions: list[str] = []


class RolePermissionsUpdate(Schema):
    permissions: list[str]


class SettingOut(Schema):
    key: str
    value: Any
    description: str | None


class SettingUpdate(Schema):
    value: Any
    reason: str | None = Field(None, max_length=500)


class AuditLogOut(Schema):
    id: int
    actor_id: int | None
    action: str
    entity_type: str
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None
    ip_address: Any = None
    request_id: str | None
    created_at: datetime


class TicketCreate(Schema):
    subject: str = Field(min_length=3, max_length=200)
    category: Literal["account", "payments", "payouts", "campaigns", "bookings", "technical", "safety", "other"]
    message: str = Field(min_length=3, max_length=5000)


class TicketMessageCreate(Schema):
    body: str = Field(min_length=1, max_length=5000)
    is_internal: bool = False


class TicketUpdate(Schema):
    status: Literal["open", "pending", "resolved", "closed"] | None = None
    priority: Literal["low", "normal", "high", "urgent"] | None = None
    assigned_to_id: int | None = None


class TicketMessageOut(Schema):
    id: int
    author_id: int | None
    body: str
    is_internal: bool
    created_at: datetime


class TicketOut(Schema):
    id: int
    user_id: int
    subject: str
    category: str
    status: str
    priority: str
    assigned_to_id: int | None
    created_at: datetime
    updated_at: datetime


class TicketDetail(TicketOut):
    messages: list[TicketMessageOut]


class DisputeOut(Schema):
    id: int
    subject_type: str
    subject_id: int
    opened_by_id: int
    against_user_id: int | None
    reason: str
    description: str
    status: str
    resolution: str | None
    resolution_amount_paise: int | None
    resolution_note: str | None
    resolved_by_id: int | None
    resolved_at: datetime | None
    created_at: datetime


class DisputeMessageOut(Schema):
    id: int
    author_id: int | None
    body: str
    attachment_urls: list[str]
    created_at: datetime


class DisputeDetail(DisputeOut):
    messages: list[DisputeMessageOut]


class DisputeMessageCreate(Schema):
    body: str = Field(min_length=1, max_length=5000)


class DisputeResolve(Schema):
    resolution: Literal["refund_full", "refund_partial", "release_payment", "no_action"]
    amount_paise: int | None = Field(None, gt=0)
    note: str = Field(min_length=3, max_length=2000)
