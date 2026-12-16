"""Celery application: worker + beat schedule.

Run:  celery -A app.tasks.celery_app worker -l info -Q default,ai,notifications
      celery -A app.tasks.celery_app beat -l info
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.core.config import settings
from app.core.logging import configure_logging

configure_logging(settings.LOG_LEVEL)

celery_app = Celery("fashionverse", broker=settings.celery_broker, backend=None,
                    include=["app.tasks.jobs"])
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="default",
    task_routes={"ai.*": {"queue": "ai"}, "notifications.*": {"queue": "notifications"},
                 "auth.*": {"queue": "notifications"}},
    task_time_limit=600,
    task_soft_time_limit=540,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
    beat_schedule={
        "publish-scheduled-posts": {"task": "social.publish_due_posts", "schedule": 60.0},
        "release-matured-earnings": {"task": "finance.release_matured_earnings", "schedule": crontab(minute=10)},
        "approve-affiliate-commissions": {"task": "finance.approve_affiliate_commissions",
                                          "schedule": crontab(minute=20)},
        "subscription-lifecycle": {"task": "billing.process_subscription_lifecycle", "schedule": crontab(minute=0)},
        "backfill-invoices": {"task": "billing.backfill_invoices", "schedule": crontab(minute="*/15")},
        "recognize-ad-spend": {"task": "ads.recognize_ad_spend", "schedule": crontab(minute=5)},
        "advance-challenges": {"task": "fashion.advance_challenges", "schedule": 60.0},
        "publish-scheduled-outfits": {"task": "fashion.publish_due_outfits", "schedule": 60.0},
        "close-battles": {"task": "fashion.close_due_battles", "schedule": 60.0},
        "planner-reminders": {"task": "fashion.send_planner_reminders", "schedule": 60.0},
        "booking-reminders": {"task": "bookings.send_reminders", "schedule": 300.0},
        "expire-booking-holds": {"task": "bookings.expire_pending", "schedule": 120.0},
        "auto-complete-bookings": {"task": "bookings.auto_complete", "schedule": crontab(minute=30)},
        "expire-try-on-results": {"task": "ai.expire_try_on_results", "schedule": crontab(minute=45, hour="*/6")},
        "process-account-deletions": {"task": "privacy.process_deletions", "schedule": crontab(minute=15, hour=2)},
        "refresh-creator-metrics": {"task": "analytics.refresh_creator_metrics", "schedule": crontab(minute=40)},
        "aggregate-daily-metrics": {"task": "analytics.aggregate_daily", "schedule": crontab(minute=5, hour=0)},
    },
)
