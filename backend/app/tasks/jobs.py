"""Celery task definitions. Each task is a thin wrapper running an async service function in its own
DB transaction (see runner.run_in_session). Business logic lives in services, not here."""

from __future__ import annotations

import importlib
from typing import Any

from sqlalchemy import delete, select

from app.core.logging import get_logger
from app.core.security import utcnow
from app.integrations import messaging
from app.services import email_templates
from app.tasks.celery_app import celery_app
from app.tasks.runner import run_in_session

log = get_logger(__name__)

RETRY = {"autoretry_for": (Exception,), "retry_backoff": True, "retry_backoff_max": 600, "max_retries": 5}


def _call(module: str, func: str, *args: Any) -> Any:
    """Import lazily so the worker starts even if an optional module is absent, then run in a session."""
    fn = getattr(importlib.import_module(module), func)
    return run_in_session(lambda s: fn(s, *args))


async def _user_contact(session, user_id: int) -> tuple[str, str] | None:
    from app.db.models.identity import User, UserProfile

    row = (
        await session.execute(
            select(User.email, UserProfile.display_name).join(UserProfile, UserProfile.user_id == User.id)
            .where(User.id == user_id, User.deleted_at.is_(None))
        )
    ).first()
    return (row[0], row[1]) if row else None


# ---------------------------------------------------------------- auth emails / sms
def _email_user(user_id: int, builder, *args: Any) -> None:
    contact = run_in_session(lambda s: _user_contact(s, user_id))
    if contact is None:
        return
    email, name = contact
    subject, text, html = builder(name, *args)
    messaging.send_email(email, subject, text, html)


@celery_app.task(name="auth.send_email_verification", **RETRY)
def send_email_verification(user_id: int, token: str) -> None:
    _email_user(user_id, email_templates.verification_email, token)


@celery_app.task(name="auth.send_password_reset", **RETRY)
def send_password_reset(user_id: int, token: str) -> None:
    _email_user(user_id, email_templates.password_reset_email, token)


@celery_app.task(name="auth.send_email_otp", **RETRY)
def send_email_otp(user_id: int, code: str) -> None:
    _email_user(user_id, email_templates.otp_email, code)


@celery_app.task(name="auth.send_sms_otp", **RETRY)
def send_sms_otp(phone: str, code: str) -> None:
    messaging.send_sms(phone, f"{code} is your FashionVerse verification code. It expires in 10 minutes.")


@celery_app.task(name="auth.send_security_alert", **RETRY)
def send_security_alert(user_id: int, session_id: int) -> None:
    async def _device(s) -> str:
        from app.db.models.identity import UserSession

        sess = await s.get(UserSession, session_id)
        return (sess.device_name or sess.user_agent or "unknown device") if sess else "unknown device"

    _email_user(user_id, email_templates.security_alert_email, run_in_session(_device))


# ---------------------------------------------------------------- notifications
@celery_app.task(name="notifications.send_email", **RETRY)
def notification_email(user_id: int, title: str, body: str) -> None:
    _email_user(user_id, email_templates.notification_email, title, body)


@celery_app.task(name="notifications.send_push", **RETRY)
def notification_push(user_id: int, title: str, body: str, data: dict) -> None:
    from app.db.models.notifications import PushDevice

    async def _tokens(s) -> list[str]:
        return list((await s.execute(select(PushDevice.token).where(PushDevice.user_id == user_id))).scalars())

    tokens = run_in_session(_tokens)
    stale = messaging.send_expo_push(tokens, title, body, data)
    if stale:
        async def _prune(s) -> None:
            await s.execute(delete(PushDevice).where(PushDevice.token.in_(stale)))

        run_in_session(_prune)


# ---------------------------------------------------------------- scheduled business processes
def _scheduled(module: str, func: str) -> Any:
    result = _call(module, func, utcnow())
    log.info("scheduled_task_done", task=f"{module}.{func}", result=result)
    return result


@celery_app.task(name="social.publish_due_posts")
def publish_due_posts() -> Any:
    return _scheduled("app.services.posts", "publish_due_posts")


@celery_app.task(name="finance.release_matured_earnings")
def release_matured_earnings() -> Any:
    return _scheduled("app.services.earnings", "release_matured_earnings")


@celery_app.task(name="finance.approve_affiliate_commissions")
def approve_affiliate_commissions() -> Any:
    return _scheduled("app.services.affiliates", "approve_eligible_commissions")


@celery_app.task(name="billing.process_subscription_lifecycle")
def process_subscription_lifecycle() -> Any:
    return _scheduled("app.services.subscriptions", "process_subscription_lifecycle")


@celery_app.task(name="billing.backfill_invoices")
def backfill_invoices() -> Any:
    return _call("app.services.invoices", "backfill_invoices")


@celery_app.task(name="ads.recognize_ad_spend")
def recognize_ad_spend() -> Any:
    return _scheduled("app.services.ads", "recognize_ad_spend")


@celery_app.task(name="fashion.advance_challenges")
def advance_challenges() -> Any:
    return _scheduled("app.services.challenges", "advance_challenges")


@celery_app.task(name="fashion.publish_due_outfits")
def publish_due_outfits() -> Any:
    return _scheduled("app.services.outfits", "publish_due_outfits")


@celery_app.task(name="fashion.close_due_battles")
def close_due_battles() -> Any:
    return _scheduled("app.services.battles", "close_due_battles")


@celery_app.task(name="fashion.send_planner_reminders")
def send_planner_reminders() -> Any:
    return _scheduled("app.services.planner", "send_due_reminders")


@celery_app.task(name="bookings.send_reminders")
def booking_reminders() -> Any:
    return _scheduled("app.services.bookings", "send_booking_reminders")


@celery_app.task(name="bookings.expire_pending")
def expire_pending_bookings() -> Any:
    return _scheduled("app.services.bookings", "expire_pending_bookings")


@celery_app.task(name="bookings.auto_complete")
def auto_complete_bookings() -> Any:
    return _scheduled("app.services.bookings", "auto_complete_bookings")


@celery_app.task(name="privacy.process_deletions")
def process_deletions() -> Any:
    return _scheduled("app.services.privacy", "process_due_deletions")


@celery_app.task(name="analytics.refresh_creator_metrics")
def refresh_creator_metrics() -> Any:
    return _scheduled("app.services.analytics", "refresh_creator_metrics")


@celery_app.task(name="analytics.aggregate_daily")
def aggregate_daily() -> Any:
    return _scheduled("app.services.analytics", "aggregate_daily_metrics")


# ---------------------------------------------------------------- AI jobs
@celery_app.task(name="ai.classify_wardrobe_item", **RETRY)
def classify_wardrobe_item(item_id: int) -> Any:
    return _call("app.tasks.ai_jobs", "classify_wardrobe_item", item_id)


@celery_app.task(name="ai.run_try_on", acks_late=True, max_retries=2)
def run_try_on(job_id: int) -> Any:
    return _call("app.tasks.ai_jobs", "run_try_on_job", job_id)


@celery_app.task(name="ai.index_post_media", **RETRY)
def index_post_media(post_id: int) -> Any:
    return _call("app.tasks.ai_jobs", "index_post_media", post_id)


@celery_app.task(name="ai.index_product", **RETRY)
def index_product(product_id: int) -> Any:
    return _call("app.tasks.ai_jobs", "index_product", product_id)


@celery_app.task(name="ai.expire_try_on_results")
def expire_try_on_results() -> Any:
    return _scheduled("app.tasks.ai_jobs", "expire_try_on_results")
