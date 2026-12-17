"""PostgreSQL access (psycopg 3). The schema belongs to the web app (Drizzle); this module only reads and
writes rows, it never creates or alters tables."""
from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from typing import Any, Iterator, Optional

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import settings

log = logging.getLogger("fit_engine.db")

_pool: Optional[ConnectionPool] = None
_lock = threading.Lock()


def pool() -> ConnectionPool:
    global _pool
    with _lock:
        if _pool is None:
            _pool = ConnectionPool(
                settings.database_url,
                min_size=1,
                max_size=max(1, settings.db_pool_max),
                kwargs={"row_factory": dict_row, "autocommit": True},
                open=True,
                timeout=10,
            )
        return _pool


def close_pool() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None


@contextmanager
def conn() -> Iterator[psycopg.Connection]:
    with pool().connection() as c:
        yield c


def fetch_all(sql: str, params: Any = None) -> list[dict]:
    with conn() as c:
        return list(c.execute(sql, params).fetchall())


def fetch_one(sql: str, params: Any = None) -> Optional[dict]:
    with conn() as c:
        return c.execute(sql, params).fetchone()


def execute(sql: str, params: Any = None) -> None:
    with conn() as c:
        c.execute(sql, params)


def ping() -> bool:
    try:
        fetch_one("select 1 as ok")
        return True
    except Exception as exc:  # noqa: BLE001 - health check reports, never raises
        log.warning("database ping failed: %s", exc)
        return False


def dedicated_connection() -> psycopg.Connection:
    """A connection outside the pool, for long-held session state such as advisory locks."""
    return psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=True)
