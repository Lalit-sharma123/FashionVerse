"""Run async service functions from (sync) Celery tasks with a fresh DB session per task."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)
T = TypeVar("T")


def run_in_session(fn: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Execute `fn(session)` in its own event loop and transaction (commit on success)."""

    async def _main() -> T:
        # NullPool: connections must not outlive this event loop.
        engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                try:
                    result = await fn(session)
                    await session.commit()
                    return result
                except BaseException:
                    await session.rollback()
                    raise
        finally:
            await engine.dispose()
            from app.core.redis import close_redis

            await close_redis()

    return asyncio.run(_main())


def run(coro_factory: Callable[[], Awaitable[Any]]) -> Any:
    async def _main() -> Any:
        try:
            return await coro_factory()
        finally:
            from app.core.redis import close_redis

            await close_redis()

    return asyncio.run(_main())
