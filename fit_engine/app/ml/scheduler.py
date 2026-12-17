"""Periodic retraining on validated new feedback, for FIT_TASK_BACKEND=thread (local development).
With the default Celery backend the same check runs as the beat task fit.retrain_check in the worker.

Every FIT_RETRAIN_INTERVAL_HOURS (first check a minute after start-up) the scheduler counts usable labelled
production samples. It trains when there are at least FIT_MIN_TRAIN_SAMPLES in total and at least
FIT_RETRAIN_MIN_NEW new ones since the last production model. The promotion gate then decides whether the new
model goes live. The Postgres advisory lock in runner.py ensures only one worker/container trains at a time.
Disable with FIT_RETRAIN_ENABLED=false.
"""
from __future__ import annotations

import logging
import threading
from typing import Optional

from ..config import settings

log = logging.getLogger("fit_engine.scheduler")

FIRST_CHECK_SECONDS = 60.0
_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def check_and_train() -> str:
    """One scheduler tick (thread backend only; with Celery, beat runs fit.retrain_check in the worker)."""
    from .jobs import retrain_check

    return retrain_check()


def _loop() -> None:
    wait = FIRST_CHECK_SECONDS
    while not _stop.wait(wait):
        try:
            log.info("retraining check: %s", check_and_train())
        except Exception as exc:  # noqa: BLE001 - keep the scheduler alive
            log.error("retraining check failed: %s", exc)
        wait = max(60.0, settings.retrain_interval_hours * 3600)


def start() -> None:
    global _thread
    if not settings.retrain_enabled or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="fit-retrain", daemon=True)
    _thread.start()
    log.info("periodic retraining every %sh (min new samples %s)", settings.retrain_interval_hours,
             settings.retrain_min_new)


def stop() -> None:
    _stop.set()
