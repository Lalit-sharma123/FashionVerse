"""Runs training at most once at a time across all workers and containers (Postgres advisory lock),
and keeps the in-process status shown by GET /v1/models."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from .. import db

log = logging.getLogger("fit_engine.runner")

LOCK_KEY = 0x46495431  # "FIT1"

_state_lock = threading.Lock()
state: dict[str, Any] = {"running": False, "lastRunAt": None, "lastResult": None}


def lock_held() -> bool:
    """True when any session (this or another worker / container) holds the training lock."""
    try:
        row = db.fetch_one("select count(*)::int as n from pg_locks where locktype = 'advisory' and classid = 0 "
                           "and objid = %s::oid and objsubid = 1 and granted", (LOCK_KEY,))
        return bool(row and row["n"])
    except Exception:  # noqa: BLE001
        return False


def status() -> dict[str, Any]:
    with _state_lock:
        out = dict(state)
    if not out["running"] and lock_held():
        out["running"] = True
    return out


def _acquire():
    conn = db.dedicated_connection()
    row = conn.execute("select pg_try_advisory_lock(%s) as ok", (LOCK_KEY,)).fetchone()
    if not row or not row["ok"]:
        conn.close()
        return None
    return conn


def _release(conn) -> None:
    try:
        conn.execute("select pg_advisory_unlock(%s)", (LOCK_KEY,))
    finally:
        conn.close()


def run_locked(fn: Callable[[], Any]) -> Optional[Any]:
    """Run fn while holding the training lock (synchronously). Returns None if the lock is taken."""
    conn = _acquire()
    if conn is None:
        return None
    try:
        return _run(fn)
    finally:
        _release(conn)


def _run(fn: Callable[[], Any]) -> Any:
    with _state_lock:
        state["running"] = True
    try:
        result = fn()
        with _state_lock:
            state["lastResult"] = (f"Trained {result['version']} ({result['status']}): "
                                   f"f1Macro {result['metrics'].get('f1Macro')}" if isinstance(result, dict) else "done")
        return result
    except Exception as exc:
        with _state_lock:
            state["lastResult"] = f"Failed: {exc}"
        raise
    finally:
        with _state_lock:
            state["running"] = False
            state["lastRunAt"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def start_background(fn: Callable[[], Any]) -> bool:
    """Start fn in a thread holding the lock. False when a run is already in progress (here or elsewhere)."""
    with _state_lock:
        if state["running"]:
            return False
    conn = _acquire()
    if conn is None:
        return False
    with _state_lock:
        state["running"] = True  # visible immediately, before the thread starts

    def work() -> None:
        try:
            _run(fn)
        except Exception as exc:  # noqa: BLE001 - recorded in state
            log.error("training failed: %s", exc)
        finally:
            _release(conn)

    threading.Thread(target=work, name="fit-train", daemon=True).start()
    return True
