"""Celery app for CPU-bound background jobs: model training and periodic retraining.

Run a worker (one training job at a time, each in a fresh child process so its memory is returned afterwards):
    celery -A app.celery_app worker -Q fit_training --concurrency 1 --loglevel INFO
Run the scheduler for periodic retraining:
    celery -A app.celery_app beat --loglevel INFO --schedule /tmp/fit-celerybeat-schedule

Job status lives in PostgreSQL (fit_training_runs), so no Celery result backend is needed.
"""
from __future__ import annotations

import logging
from typing import Optional

from celery import Celery

from .config import settings

log = logging.getLogger("fit_engine.celery")

QUEUE = "fit_training"

celery = Celery("fit_engine", broker=settings.broker_url)
celery.conf.update(
    task_default_queue=QUEUE,
    task_ignore_result=True,
    task_acks_late=True,  # a job lost with its worker is redelivered...
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # ...and a worker never hoards jobs it cannot start yet
    worker_max_tasks_per_child=1,  # fresh process per training job: memory goes back to the OS afterwards
    task_time_limit=settings.train_time_limit,
    task_soft_time_limit=max(30, settings.train_time_limit - 30),
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=3,
    broker_transport_options={"max_retries": 1, "interval_start": 0, "interval_step": 0.5, "interval_max": 1},
    timezone="UTC",
)

if settings.retrain_enabled:
    celery.conf.beat_schedule = {
        "fit-retrain-check": {
            "task": "fit.retrain_check",
            "schedule": max(60.0, settings.retrain_interval_hours * 3600),
            "options": {"queue": QUEUE, "expires": max(60.0, settings.retrain_interval_hours * 3600)},
        }
    }


@celery.task(name="fit.train")
def train_task(run_id: int, source: str, samples: Optional[int] = None) -> dict:
    from .ml.jobs import execute

    out = execute(run_id, source, samples)
    log.info("training run %s: %s", run_id, out)
    return out


@celery.task(name="fit.retrain_check")
def retrain_check_task() -> str:
    from .ml.jobs import retrain_check

    out = retrain_check()
    log.info("retraining check: %s", out)
    return out
