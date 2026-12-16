"""Redis-backed fixed-window rate limiting, usable as a FastAPI dependency or directly."""

from __future__ import annotations

import time

from fastapi import Request
from redis.exceptions import RedisError

from app.core.exceptions import RateLimited
from app.core.logging import get_logger
from app.core.redis import get_redis

log = get_logger(__name__)


async def hit(key: str, *, limit: int, window_seconds: int) -> int:
    """Count one hit for `key`; raise RateLimited once the window allows no more.

    Fails open if Redis is unavailable so an outage does not take the API down, but logs loudly.
    """
    bucket = int(time.time() // window_seconds)
    redis_key = f"rl:{key}:{bucket}"
    try:
        r = get_redis()
        async with r.pipeline(transaction=True) as pipe:
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_seconds + 1)
            count, _ = await pipe.execute()
    except RedisError:
        log.warning("rate_limit_redis_unavailable", key=key)
        return 0
    if int(count) > limit:
        retry_after = window_seconds - int(time.time() % window_seconds)
        raise RateLimited("Too many requests, slow down", details={"retry_after": retry_after})
    return int(count)


def client_ip(request: Request) -> str:
    # Behind the reverse proxy, uvicorn's --proxy-headers populates request.client from X-Forwarded-For.
    return request.client.host if request.client else "unknown"


def rate_limit(scope: str, *, limit: int, window_seconds: int = 60, per: str = "user_or_ip"):
    """Dependency factory: `Depends(rate_limit("ai", limit=10))`."""

    async def _dep(request: Request) -> None:
        user = getattr(request.state, "user", None)
        ident = f"u{user.id}" if (per == "user_or_ip" and user is not None) else f"ip{client_ip(request)}"
        await hit(f"{scope}:{ident}", limit=limit, window_seconds=window_seconds)

    return _dep
