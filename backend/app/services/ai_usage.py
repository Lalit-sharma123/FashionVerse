"""Metering for every AI operation: rate limits, plan quota / credit charging, refunds, result caching and
the `ai_requests` log.

    result = await metered(db, user_id=..., operation="outfit_generate", payload=..., compute=_compute)

Flow: cache lookup (hit => no charge, logged as charged_via='free') -> charge via
`entitlements.consume` (quota first, then credits, else 402) -> compute -> log -> cache.
If anything fails the request transaction rolls back (so the charge is undone) and the failure is
logged in a separate transaction.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import table_exists
from app.core.exceptions import AppError, PaymentRequired
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.ai import AIRequest
from app.db.models.identity import UserPreferences
from app.db.models.subscriptions import UsageCounter
from app.db.session import SessionLocal
from app.services import entitlements
from app.services.platform_settings import get_setting

log = get_logger(__name__)

LIMIT_KEYS: dict[str, str] = {
    "chat": "ai_requests_per_month",
    "outfit_generate": "ai_requests_per_month",
    "outfit_analyze": "ai_requests_per_month",
    "classify": "ai_requests_per_month",
    "visual_search": "visual_search_per_month",
    "try_on": "try_on_per_month",
}
USAGE_KEYS = ("ai_requests_per_month", "visual_search_per_month", "try_on_per_month")


@dataclass
class Charge:
    charged_via: str  # quota | credits | free
    credits: int = 0
    period: str | None = None


@dataclass
class Outcome:
    result: dict[str, Any]
    provider: str
    model: str | None
    fallback_used: bool


# ---------------------------------------------------------------- rate limiting
async def enforce_rate_limit(session: AsyncSession, user_id: int) -> None:
    limit = int(await get_setting(session, "ai.rate_limit_per_minute"))
    await hit(f"ai:u{user_id}", limit=limit, window_seconds=60)


# ---------------------------------------------------------------- charging
async def charge(session: AsyncSession, user_id: int, operation: str, *, idempotency_key: str | None = None) -> Charge:
    via = await entitlements.consume(session, user_id, LIMIT_KEYS[operation], credit_operation=operation,
                                     idempotency_key=idempotency_key)
    credits = 0
    if via == "credits":
        costs = await get_setting(session, "ai.credit_costs")
        credits = int(costs.get(operation, 1))
    return Charge(via, credits, entitlements.current_period())


async def refund(session: AsyncSession, user_id: int, operation: str, charged: Charge, *, idempotency_key: str) -> None:
    """Undo a charge: credits are granted back (idempotent); quota usage is decremented."""
    if charged.charged_via == "credits" and charged.credits > 0:
        await entitlements.grant_ai_credits(session, user_id, charged.credits, idempotency_key=idempotency_key,
                                            reason=f"Refund: AI {operation} could not be completed")
    elif charged.charged_via == "quota" and charged.period:
        await session.execute(
            update(UsageCounter)
            .where(UsageCounter.user_id == user_id, UsageCounter.feature == LIMIT_KEYS[operation],
                   UsageCounter.period == charged.period, UsageCounter.count > 0)
            .values(count=UsageCounter.count - 1)
        )


# ---------------------------------------------------------------- logging
async def record(session: AsyncSession, *, user_id: int | None, operation: str, provider: str, model: str | None,
                 fallback_used: bool, input_hash: str | None, latency_ms: int, charged: Charge, status: str = "ok",
                 error: str | None = None) -> AIRequest:
    row = AIRequest(user_id=user_id, operation=operation, provider=provider, model=(model or None) and model[:120],
                    fallback_used=fallback_used, input_hash=input_hash, latency_ms=max(0, latency_ms),
                    credits_charged=charged.credits, charged_via=charged.charged_via, status=status,
                    error=(error or None) and error[:1000])
    session.add(row)
    await session.flush()
    return row


async def record_detached(**kwargs: Any) -> None:
    """Log a failed/rejected request in its own transaction (the request's one is rolled back)."""
    try:
        async with SessionLocal() as s:
            await record(s, **kwargs)
            await s.commit()
    except Exception:
        log.exception("ai_request_log_failed", operation=kwargs.get("operation"))


# ---------------------------------------------------------------- caching
def stable_hash(*parts: Any) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


async def context_version(session: AsyncSession, user_id: int) -> str:
    """Changes whenever inputs that personalise results change (preferences, wardrobe)."""
    prefs_at = (await session.execute(
        select(UserPreferences.updated_at).where(UserPreferences.user_id == user_id))).scalar_one_or_none()
    wardrobe: Any = None
    if await table_exists(session, "wardrobe_items"):
        wardrobe = tuple((await session.execute(text(
            "SELECT count(*), max(id), max(updated_at) FROM wardrobe_items WHERE owner_id = :u AND deleted_at IS NULL"
        ), {"u": user_id})).one())
    return stable_hash(prefs_at, wardrobe)


async def cache_get(key: str) -> dict[str, Any] | None:
    try:
        raw = await get_redis().get(key)
    except RedisError:
        return None
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


async def cache_set(key: str, value: dict[str, Any], ttl: int) -> None:
    try:
        await get_redis().set(key, json.dumps(value, default=str), ex=max(1, ttl))
    except RedisError:
        pass


async def metered(
    session: AsyncSession, *, user_id: int, operation: str, payload: Any, compute: Callable[[], Awaitable[Outcome]],
    cache: bool = True, context: str | None = None,
) -> dict[str, Any]:
    input_hash = stable_hash(operation, payload)
    key = f"ai:cache:{stable_hash(operation, user_id, payload, context)}"
    if cache:
        cached = await cache_get(key)
        if cached is not None:
            await record(session, user_id=user_id, operation=operation, provider=cached.get("provider", "rules"),
                         model=cached.get("_model"), fallback_used=bool(cached.get("fallback_used")),
                         input_hash=input_hash, latency_ms=0, charged=Charge("free"))
            cached.pop("_model", None)
            return {**cached, "cached": True}
    try:
        charged = await charge(session, user_id, operation)
    except PaymentRequired as exc:
        await record_detached(user_id=user_id, operation=operation, provider="rules", model=None, fallback_used=False,
                              input_hash=input_hash, latency_ms=0, charged=Charge("free"), status="rejected",
                              error=exc.message)
        raise
    started = time.perf_counter()
    try:
        outcome = await compute()
    except Exception as exc:
        await record_detached(user_id=user_id, operation=operation, provider="rules", model=None, fallback_used=False,
                              input_hash=input_hash, latency_ms=int((time.perf_counter() - started) * 1000),
                              charged=Charge("free"), status="error",
                              error=exc.message if isinstance(exc, AppError) else type(exc).__name__)
        raise
    latency = int((time.perf_counter() - started) * 1000)
    await record(session, user_id=user_id, operation=operation, provider=outcome.provider, model=outcome.model,
                 fallback_used=outcome.fallback_used, input_hash=input_hash, latency_ms=latency, charged=charged)
    result = {**outcome.result, "provider": outcome.provider, "fallback_used": outcome.fallback_used}
    if cache:
        ttl = int(await get_setting(session, "ai.cache_ttl_seconds"))
        await cache_set(key, {**result, "_model": outcome.model}, ttl)
    return {**result, "cached": False}


# ---------------------------------------------------------------- usage summary
async def usage_summary(session: AsyncSession, user_id: int) -> dict[str, Any]:
    features = []
    for key in USAGE_KEYS:
        features.append({"key": key, "used": await entitlements.usage(session, user_id, key),
                         "limit": await entitlements.get_limit(session, user_id, key)})
    now = utcnow()
    month_start = datetime(now.year, now.month, 1, tzinfo=now.tzinfo)
    rows = (await session.execute(
        select(AIRequest.operation, func.count(), func.coalesce(func.sum(AIRequest.credits_charged), 0))
        .where(AIRequest.user_id == user_id, AIRequest.created_at >= month_start, AIRequest.status == "ok")
        .group_by(AIRequest.operation)
    )).all()
    recent = (await session.execute(
        select(AIRequest).where(AIRequest.user_id == user_id).order_by(AIRequest.created_at.desc(), AIRequest.id.desc())
        .limit(20)
    )).scalars().all()
    costs = await get_setting(session, "ai.credit_costs")
    return {
        "period": entitlements.current_period(),
        "features": features,
        "operations": {op: {"requests": int(n), "credits": int(c)} for op, n, c in rows},
        "credit_balance": await entitlements.ai_credit_balance(session, user_id),
        "credit_costs": {k: int(v) for k, v in costs.items()},
        "recent": recent,
    }
