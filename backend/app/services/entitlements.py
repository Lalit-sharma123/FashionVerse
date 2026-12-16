"""Backend-enforced plan entitlements, monthly quotas and AI credits.

    limit = await get_limit(db, user_id, "ai_requests_per_month")   # None = unlimited
    await consume(db, user_id, "ai_requests_per_month", credit_operation="chat")

`consume` uses the plan quota first; once exhausted it spends prepaid AI credits for
`credit_operation` (cost from the `ai.credit_costs` setting); otherwise raises 402.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PaymentRequired
from app.core.security import utcnow
from app.db.models.identity import User
from app.db.models.subscriptions import LIVE_SUBSCRIPTION_STATUSES, Subscription, SubscriptionPlan, UsageCounter
from app.services import ledger
from app.services.platform_settings import get_setting

CREDITS = "CRD"


def current_period() -> str:
    return utcnow().strftime("%Y-%m")


async def get_live_subscription(session: AsyncSession, user_id: int) -> Subscription | None:
    sub = (
        await session.execute(
            select(Subscription).where(Subscription.user_id == user_id,
                                       Subscription.status.in_(LIVE_SUBSCRIPTION_STATUSES))
        )
    ).scalar_one_or_none()
    if sub is not None and sub.current_period_end is not None and sub.current_period_end < utcnow() \
            and sub.status != "past_due":
        return None  # lapsed; the expiry task will mark it
    return sub


async def get_plan(session: AsyncSession, user_id: int) -> SubscriptionPlan | None:
    sub = await get_live_subscription(session, user_id)
    if sub is not None:
        return await session.get(SubscriptionPlan, sub.plan_id)
    user = await session.get(User, user_id)
    audience = "brand" if user is not None and user.account_type in ("brand", "agency") else "user"
    return (
        await session.execute(
            select(SubscriptionPlan).where(SubscriptionPlan.audience == audience,
                                           SubscriptionPlan.is_default.is_(True),
                                           SubscriptionPlan.is_active.is_(True)).limit(1)
        )
    ).scalar_one_or_none()


_MISSING = object()


async def get_limit(session: AsyncSession, user_id: int, key: str) -> int | None:
    """None = unlimited; 0 = not included."""
    plan = await get_plan(session, user_id)
    if plan is None:
        return 0
    value: Any = plan.limits.get(key, _MISSING)
    if value is _MISSING:
        return 0
    return None if value is None else int(value)


async def has_feature(session: AsyncSession, user_id: int, feature: str) -> bool:
    plan = await get_plan(session, user_id)
    return plan is not None and feature in plan.features


async def usage(session: AsyncSession, user_id: int, feature: str) -> int:
    row = await session.get(UsageCounter, (user_id, feature, current_period()))
    return row.count if row else 0


async def ai_credit_balance(session: AsyncSession, user_id: int) -> int:
    return await ledger.user_balance(session, user_id, "ai_credits", currency=CREDITS)


async def grant_ai_credits(session: AsyncSession, user_id: int, credits: int, *, idempotency_key: str,
                           reason: str, reference_type: str | None = None, reference_id: Any = None) -> None:
    issued = await ledger.get_account(session, "ai_credits_issued", currency=CREDITS)
    wallet = await ledger.get_account(session, "ai_credits", owner_user_id=user_id, currency=CREDITS)
    await ledger.transfer(session, kind="ai_credits_grant", idempotency_key=idempotency_key, debit=issued,
                          credit=wallet, amount=credits, description=reason, reference_type=reference_type,
                          reference_id=reference_id)


async def spend_ai_credits(session: AsyncSession, user_id: int, credits: int, *, idempotency_key: str,
                           operation: str) -> None:
    wallet = await ledger.get_account(session, "ai_credits", owner_user_id=user_id, currency=CREDITS, lock=True)
    if await ledger.balance(session, wallet) < credits:
        raise PaymentRequired("Not enough AI credits. Upgrade your plan or buy credits.", code="insufficient_credits")
    issued = await ledger.get_account(session, "ai_credits_issued", currency=CREDITS)
    await ledger.transfer(session, kind="ai_credits_spend", idempotency_key=idempotency_key, debit=wallet,
                          credit=issued, amount=credits, description=f"AI: {operation}")


async def check_quota(session: AsyncSession, user_id: int, key: str) -> bool:
    limit = await get_limit(session, user_id, key)
    return limit is None or await usage(session, user_id, key) < limit


async def consume(
    session: AsyncSession, user_id: int, key: str, *, amount: int = 1, credit_operation: str | None = None,
    idempotency_key: str | None = None,
) -> str:
    """Consume quota (returns "quota") or credits (returns "credits"); raise 402 if neither available."""
    limit = await get_limit(session, user_id, key)
    period = current_period()
    if limit is None:
        await _increment(session, user_id, key, period, amount)
        return "quota"
    # Lock the counter row so concurrent requests cannot both pass the check.
    await session.execute(
        pg_insert(UsageCounter).values(user_id=user_id, feature=key, period=period, count=0).on_conflict_do_nothing()
    )
    row = (
        await session.execute(
            select(UsageCounter).where(UsageCounter.user_id == user_id, UsageCounter.feature == key,
                                       UsageCounter.period == period).with_for_update()
        )
    ).scalar_one()
    if row.count + amount <= limit:
        row.count += amount
        await session.flush()
        return "quota"
    if credit_operation is not None:
        costs = await get_setting(session, "ai.credit_costs")
        cost = int(costs.get(credit_operation, 1)) * amount
        if cost == 0:
            row.count += amount
            await session.flush()
            return "quota"
        key_ = idempotency_key or f"ai:{user_id}:{credit_operation}:{utcnow().timestamp()}"
        await spend_ai_credits(session, user_id, cost, idempotency_key=key_, operation=credit_operation)
        return "credits"
    raise PaymentRequired(f"Your plan limit for {key.replace('_', ' ')} has been reached. Upgrade to continue.",
                          code="plan_limit_reached", details={"limit": limit, "feature": key})


async def _increment(session: AsyncSession, user_id: int, key: str, period: str, amount: int) -> None:
    stmt = pg_insert(UsageCounter).values(user_id=user_id, feature=key, period=period, count=amount)
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["user_id", "feature", "period"], set_={"count": UsageCounter.count + amount}))
