"""Training jobs: queueing, execution and status.

Every training request (admin "Train now", the periodic retraining check, or the CLI) becomes a row in
fit_training_runs. With FIT_TASK_BACKEND=celery (the default, used in Docker) the API only inserts that row and
sends a Celery task; a separate worker process does the CPU-heavy training, so prediction requests are never slowed
down by it. With FIT_TASK_BACKEND=thread (local development and tests) a background thread runs it instead.

The status shown by GET /v1/models comes from the table, so it is the same whichever API worker answers.
The Postgres advisory lock in runner.py still guarantees that only one training run executes at a time.
"""
from __future__ import annotations

import logging
import resource
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .. import db
from ..config import settings

log = logging.getLogger("fit_engine.jobs")

ACTIVE_STATUSES = ("queued", "running")


class QueueUnavailable(Exception):
    """The Celery broker could not be reached, so the job was not queued."""


class AlreadyRunning(Exception):
    pass


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"], "taskId": row["task_id"], "source": row["source"], "trigger": row["trigger"],
        "status": row["status"], "requestedSamples": row["requested_samples"], "version": row["version"],
        "message": row["message"], "trainThreads": row["train_threads"], "durationMs": row["duration_ms"],
        "peakMemoryMb": row["peak_memory_mb"], "createdAt": _iso(row["created_at"]),
        "startedAt": _iso(row["started_at"]), "finishedAt": _iso(row["finished_at"]),
    }


def _expire_stale() -> None:
    """A run stuck in queued/running past twice the time limit (worker killed, broker lost) is marked failed,
    so it does not block new runs forever."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=2 * settings.train_time_limit)
    db.execute(
        "update fit_training_runs set status = 'failed', finished_at = now(), "
        "message = 'Timed out: no worker finished this run.' "
        "where status = any(%s) and coalesce(started_at, created_at) < %s",
        (list(ACTIVE_STATUSES), cutoff),
    )


def active_run() -> Optional[dict[str, Any]]:
    _expire_stale()
    row = db.fetch_one(
        "select * from fit_training_runs where status = any(%s) order by created_at desc limit 1",
        (list(ACTIVE_STATUSES),),
    )
    return _public(row) if row else None


def status() -> dict[str, Any]:
    """Shape kept compatible with the original {running, lastRunAt, lastResult}, plus queue details."""
    from .runner import lock_held

    current = active_run()
    recent = [_public(r) for r in db.fetch_all("select * from fit_training_runs order by created_at desc limit 8")]
    finished = next((r for r in recent if r["status"] not in ACTIVE_STATUSES), None)
    return {
        "running": bool(current and current["status"] == "running") or lock_held(),
        "queued": bool(current and current["status"] == "queued"),
        "backend": settings.task_backend,
        "trainThreads": settings.train_threads,
        "lastRunAt": finished["finishedAt"] if finished else None,
        "lastResult": finished["message"] if finished else None,
        "currentRun": current,
        "recentRuns": recent,
    }


def create_run(source: str, trigger: str, samples: Optional[int]) -> int:
    row = db.fetch_one(
        "insert into fit_training_runs (source, trigger, status, requested_samples, train_threads) "
        "values (%s, %s, 'queued', %s, %s) returning id",
        (source, trigger, samples, settings.train_threads),
    )
    return int(row["id"])


def _finish(run_id: int, status_: str, message: str, version: Optional[str], started: float) -> None:
    # ru_maxrss is in KiB on Linux: the peak resident memory of this process (a Celery child runs one job).
    peak_mb = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    db.execute(
        "update fit_training_runs set status = %s, message = %s, version = %s, finished_at = now(), "
        "duration_ms = %s, peak_memory_mb = %s where id = %s",
        (status_, message[:1000], version, int((time.time() - started) * 1000), peak_mb, run_id),
    )


def execute(run_id: int, source: str, samples: Optional[int] = None) -> dict[str, Any]:
    """Run one queued job to completion (called by the Celery task or the thread backend)."""
    from .runner import run_locked
    from .train import TrainingError, train

    started = time.time()
    claimed = db.fetch_one(
        "update fit_training_runs set status = 'running', started_at = now() "
        "where id = %s and status = 'queued' returning id",
        (run_id,),
    )
    if not claimed:
        return {"status": "skipped", "message": "Run was not queued (already handled)."}
    try:
        result = run_locked(lambda: train(source, samples))
    except TrainingError as exc:
        _finish(run_id, "skipped", str(exc), None, started)
        return {"status": "skipped", "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - recorded on the run
        log.exception("training run %s failed", run_id)
        _finish(run_id, "failed", f"Failed: {exc}", None, started)
        return {"status": "failed", "message": str(exc)}
    if result is None:
        msg = "Another training run held the lock."
        _finish(run_id, "skipped", msg, None, started)
        return {"status": "skipped", "message": msg}
    f1 = result.get("metrics", {}).get("f1Macro")
    msg = f"Trained {result['version']} ({result['status']}): f1Macro {f1}"
    if result.get("notes"):
        msg += f". {result['notes']}"
    _finish(run_id, "succeeded", msg, result["version"], started)
    return {"status": "succeeded", "message": msg, "version": result["version"]}


def enqueue(source: str, samples: Optional[int] = None, trigger: str = "manual") -> dict[str, Any]:
    """Queue a training job. Raises AlreadyRunning or QueueUnavailable."""
    if active_run():
        raise AlreadyRunning("A training run is already queued or in progress.")
    run_id = create_run(source, trigger, samples)
    if settings.task_backend == "celery":
        from ..celery_app import train_task

        try:
            task = train_task.apply_async(args=[run_id, source, samples], retry=False)
        except Exception as exc:  # noqa: BLE001 - broker down
            db.execute("update fit_training_runs set status = 'failed', finished_at = now(), message = %s "
                       "where id = %s", (f"Could not queue the job: {exc}", run_id))
            raise QueueUnavailable("The training queue (Redis) is unavailable.") from exc
        db.execute("update fit_training_runs set task_id = %s where id = %s", (task.id, run_id))
    else:
        import threading

        threading.Thread(target=execute, args=(run_id, source, samples), name="fit-train", daemon=True).start()
    return {"started": True, "runId": run_id, "backend": settings.task_backend}


def retrain_check() -> str:
    """Periodic retraining tick: train on production data when enough validated new samples arrived."""
    from .dataset import readiness

    r = readiness()
    if r["labelledSamples"] < settings.min_train_samples:
        return f"skip: {r['labelledSamples']} labelled samples < {settings.min_train_samples}"
    if r["newSinceLastTraining"] < settings.retrain_min_new:
        return f"skip: {r['newSinceLastTraining']} new samples < {settings.retrain_min_new}"
    if active_run():
        return "skip: a training run is already queued or in progress"
    run_id = create_run("production", "scheduled", None)
    out = execute(run_id, "production")
    return f"{out['status']}: {out['message']}"
