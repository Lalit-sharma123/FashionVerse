"""Reporting and moderation: report intake, auto-hide threshold, moderator actions, account sanctions."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.security import utcnow
from app.db.models.identity import User
from app.db.models.moderation import ModerationAction, Report
from app.services.audit import audit
from app.services.notifications import notify
from app.services.platform_settings import get_setting
from app.services.registries import MODERATION_TARGETS

log = get_logger(__name__)

USER_ACTIONS = {"warn_user", "suspend_user", "ban_user", "restore_user"}
CONTENT_ACTIONS = {"remove_content", "restore_content"}
ACTION_PERMISSIONS = {
    "dismiss": "moderation:review",
    "remove_content": "moderation:act",
    "restore_content": "moderation:act",
    "warn_user": "moderation:act",
    "suspend_user": "moderation:suspend",
    "ban_user": "moderation:suspend",
    "restore_user": "moderation:suspend",
}


async def _target_owner(session: AsyncSession, target_type: str, target_id: int) -> int | None:
    if target_type == "user":
        user = await session.get(User, target_id)
        return user.id if user and user.deleted_at is None else None
    target = MODERATION_TARGETS.get(target_type)
    if target is None:
        raise BadRequest(f"Content type '{target_type}' cannot be reported")
    return await target.owner_of(session, target_id)


async def create_report(
    session: AsyncSession, *, reporter_id: int, target_type: str, target_id: int, reason: str, details: str | None
) -> Report:
    await hit(f"reports:{reporter_id}", limit=20, window_seconds=3600)
    owner_id = await _target_owner(session, target_type, target_id)
    if owner_id is None:
        raise NotFound("Reported content not found")
    if target_type == "user" and target_id == reporter_id:
        raise BadRequest("You cannot report yourself")
    report = Report(reporter_id=reporter_id, target_type=target_type, target_id=target_id,
                    target_owner_id=owner_id, reason=reason, details=details)
    try:
        async with session.begin_nested():
            session.add(report)
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("You have already reported this", code="already_reported") from exc

    threshold = int(await get_setting(session, "moderation.auto_hide_threshold"))
    distinct_reporters = (
        await session.execute(
            select(func.count(func.distinct(Report.reporter_id))).where(
                Report.target_type == target_type, Report.target_id == target_id,
                Report.status.in_(("open", "reviewing")),
            )
        )
    ).scalar_one()
    if target_type != "user" and threshold > 0 and distinct_reporters >= threshold:
        await MODERATION_TARGETS[target_type].hide(session, target_id, "auto_hidden_pending_review")
        session.add(ModerationAction(moderator_id=None, target_type=target_type, target_id=target_id,
                                     action="auto_hide", reason=f"{distinct_reporters} reports"))
        log.warning("content_auto_hidden", target_type=target_type, target_id=target_id)
    await session.flush()
    return report


async def _sanction_user(
    session: AsyncSession, *, actor_id: int, user_id: int, action: str, reason: str, days: int | None
) -> None:
    user = (await session.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if user is None:
        raise NotFound("User not found")
    if user.id == actor_id:
        raise BadRequest("You cannot sanction your own account")
    from app.services.rbac import get_user_roles

    if "admin" in await get_user_roles(session, user.id) and action != "warn_user":
        actor_roles = await get_user_roles(session, actor_id)
        if "admin" not in actor_roles:
            raise Forbidden("Only admins can sanction admin accounts")
    before = {"status": user.status, "suspended_until": user.suspended_until.isoformat() if user.suspended_until
              else None}
    if action == "suspend_user":
        user.status = "suspended"
        user.suspended_until = utcnow() + timedelta(days=days or 7)
    elif action == "ban_user":
        user.status, user.suspended_until = "banned", None
    elif action == "restore_user":
        if user.status not in ("suspended", "banned"):
            raise BadRequest("Account is not suspended or banned")
        user.status, user.suspended_until = "active", None
    user.status_reason = reason if action != "restore_user" else None
    if action in ("suspend_user", "ban_user"):
        user.token_version += 1  # invalidate access tokens immediately
        from app.db.models.identity import RefreshToken, UserSession

        await session.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                              .values(revoked_at=utcnow(), revoke_reason=action))
        await session.execute(update(RefreshToken).where(RefreshToken.user_id == user.id,
                                                         RefreshToken.revoked_at.is_(None)).values(revoked_at=utcnow()))
    await audit(session, actor_id=actor_id, action=f"moderation.{action}", entity_type="user", entity_id=user.id,
                before=before, after={"status": user.status}, reason=reason)
    titles = {"warn_user": "You received a community guidelines warning",
              "suspend_user": "Your account has been suspended",
              "ban_user": "Your account has been banned",
              "restore_user": "Your account has been restored"}
    await notify(session, user_id=user.id, type="moderation", title=titles[action], body=reason)


async def apply_action(
    session: AsyncSession, *, actor_id: int, actor_permissions: set[str], target_type: str, target_id: int,
    action: str, reason: str, suspend_days: int | None = None, report_id: int | None = None,
) -> ModerationAction:
    required = ACTION_PERMISSIONS[action]
    if required not in actor_permissions:
        raise Forbidden("You do not have permission for this moderation action", details={"missing": [required]})

    owner_id = await _target_owner(session, target_type, target_id) if action != "dismiss" else None
    if action in CONTENT_ACTIONS:
        if target_type == "user":
            raise BadRequest("Use a user action for accounts")
        handler = MODERATION_TARGETS[target_type]
        if owner_id is None and action == "remove_content":
            raise NotFound("Content not found")
        if action == "remove_content":
            await handler.hide(session, target_id, reason[:200])
            if owner_id:
                await notify(session, user_id=owner_id, type="moderation",
                             title="Your content was removed for violating community guidelines", body=reason,
                             data={"target_type": target_type, "target_id": target_id})
        else:
            await handler.restore(session, target_id)
    elif action in USER_ACTIONS:
        user_id = target_id if target_type == "user" else owner_id
        if user_id is None:
            raise NotFound("Account not found")
        await _sanction_user(session, actor_id=actor_id, user_id=user_id, action=action, reason=reason,
                             days=suspend_days)

    record = ModerationAction(
        moderator_id=actor_id, target_type=target_type, target_id=target_id, action=action, reason=reason,
        report_id=report_id,
        expires_at=utcnow() + timedelta(days=suspend_days or 7) if action == "suspend_user" else None,
    )
    session.add(record)
    await session.flush()
    await audit(session, actor_id=actor_id, action=f"moderation.action.{action}", entity_type=target_type,
                entity_id=target_id, reason=reason, after={"moderation_action_id": record.id})
    log.info("moderation_action", action=action, target_type=target_type, target_id=target_id, actor=actor_id)
    return record


async def resolve_report(
    session: AsyncSession, *, report_id: int, actor_id: int, actor_permissions: set[str], action: str, reason: str,
    suspend_days: int | None,
) -> Report:
    report = (await session.execute(select(Report).where(Report.id == report_id).with_for_update())).scalar_one_or_none()
    if report is None:
        raise NotFound("Report not found")
    if report.status in ("actioned", "dismissed"):
        raise Conflict("Report already resolved")
    if report.reporter_id == actor_id:
        raise Forbidden("You cannot resolve your own report")
    if action != "dismiss":
        await apply_action(session, actor_id=actor_id, actor_permissions=actor_permissions,
                           target_type=report.target_type, target_id=report.target_id, action=action, reason=reason,
                           suspend_days=suspend_days, report_id=report.id)
    elif report.target_type in MODERATION_TARGETS:
        # Dismissal restores content that was auto-hidden only because of reports.
        auto_hidden = (
            await session.execute(
                select(ModerationAction.id).where(ModerationAction.target_type == report.target_type,
                                                  ModerationAction.target_id == report.target_id,
                                                  ModerationAction.action == "auto_hide")
            )
        ).first()
        if auto_hidden:
            await MODERATION_TARGETS[report.target_type].restore(session, report.target_id)
    new_status = "dismissed" if action == "dismiss" else "actioned"
    now = utcnow()
    # Close every open report on the same target with the same outcome.
    others = (
        await session.execute(
            select(Report).where(Report.target_type == report.target_type, Report.target_id == report.target_id,
                                 Report.status.in_(("open", "reviewing"))).with_for_update()
        )
    ).scalars().all()
    reporters = set()
    for r in {report, *others}:
        r.status, r.resolved_by_id, r.resolved_at, r.resolution_note = new_status, actor_id, now, reason
        reporters.add(r.reporter_id)
    for reporter in reporters:
        await notify(session, user_id=reporter, type="moderation", title="Update on your report",
                     body="Thanks — we reviewed your report and took action." if new_status == "actioned"
                     else "Thanks — we reviewed your report and found no violation.")
    await session.flush()
    return report


async def assign_report(session: AsyncSession, report_id: int, moderator_id: int) -> Report:
    report = await session.get(Report, report_id)
    if report is None:
        raise NotFound("Report not found")
    if report.status not in ("open", "reviewing"):
        raise Conflict("Report already resolved")
    report.assigned_to_id, report.status = moderator_id, "reviewing"
    await session.flush()
    return report
