"""Enqueue background work without importing Celery tasks at call sites.

Pass `session=` whenever the task reads rows written in the current transaction: the task is then sent only
after that transaction commits (and dropped if it rolls back), so a worker never races the commit.

When `settings.APP_ENV == "test"` tasks are recorded in SENT instead of sent, so tests can assert on them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

SENT: list[tuple[str, tuple, dict]] = []
_PENDING_KEY = "fv_pending_tasks"


def _send(task_name: str, args: tuple, kwargs: dict, countdown: int | None) -> None:
    if settings.APP_ENV == "test":
        SENT.append((task_name, args, kwargs))
        return
    try:
        from app.tasks.celery_app import celery_app

        celery_app.send_task(task_name, args=args, kwargs=kwargs, countdown=countdown)
    except Exception:  # broker down must not fail the user request
        log.exception("enqueue_failed", task=task_name)


def enqueue(task_name: str, *args: Any, countdown: int | None = None, session: AsyncSession | None = None,
            **kwargs: Any) -> None:
    if session is None:
        _send(task_name, args, kwargs, countdown)
        return
    session.sync_session.info.setdefault(_PENDING_KEY, []).append((task_name, args, kwargs, countdown))


@event.listens_for(Session, "after_commit")
def _flush_pending(sync_session: Session) -> None:
    for task_name, args, kwargs, countdown in sync_session.info.pop(_PENDING_KEY, []):
        _send(task_name, args, kwargs, countdown)


@event.listens_for(Session, "after_rollback")
def _drop_pending(sync_session: Session) -> None:
    sync_session.info.pop(_PENDING_KEY, None)
