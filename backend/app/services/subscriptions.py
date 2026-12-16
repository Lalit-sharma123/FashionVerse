"""Subscription purchase and lifecycle: checkout (with trials and coupons), upgrades with proration,
scheduled downgrades, cancel/resume, renewals, dunning (past_due -> expired) and admin management.

State machine (`subscriptions.status`):
    pending --capture--> active
    (checkout with trial) -> trialing --renewal captured--> active
    active/trialing --period end, cancel_at_period_end--> cancelled
    active --period end unpaid--> past_due --grace elapsed--> expired
    trialing --trial end unpaid--> expired

Payments (purpose "subscription", reference subscription id) carry `meta.kind`:
  * "new"      first charge for a pending subscription (key `subscription:{sub.id}`)
  * "renewal"  next period (key `sub-renewal:{sub.id}:{period_end_ts}[:attempt]`)
  * "upgrade"  prorated immediate plan change (key `sub-upgrade:{sub.id}:{n}`)
Prices are GST-inclusive; see `app.services.invoices`.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, NotFound, PaymentRequired
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.identity import User
from app.db.models.payments import Payment, Refund
from app.db.models.subscriptions import LIVE_SUBSCRIPTION_STATUSES, Coupon, Subscription, SubscriptionPlan
from app.services import entitlements, invoices, payments
from app.services.audit import audit
from app.services.notifications import notify
from app.services.plans_seed import KNOWN_FEATURES, KNOWN_LIMIT_KEYS, MONTHLY_LIMIT_KEYS
from app.services.platform_settings import apply_bps, get_setting

log = get_logger(__name__)

PURPOSE = "subscription"
OPEN_PAYMENT_STATUSES = ("created", "authorized")


# ---------------------------------------------------------------- helpers
def add_months(moment: datetime, months: int) -> datetime:
    y, m = divmod(moment.month - 1 + months, 12)
    year, month = moment.year + y, m + 1
    return moment.replace(year=year, month=month, day=min(moment.day, monthrange(year, month)[1]))


def period_end(start: datetime, cycle: str) -> datetime:
    return add_months(start, 1 if cycle == "monthly" else 12)


def plan_price(plan: SubscriptionPlan, cycle: str) -> int:
    return plan.price_monthly_paise if cycle == "monthly" else plan.price_yearly_paise


def audience_for(user: User) -> str:
    return "brand" if user.account_type in ("brand", "agency") else "user"


def prorated_credit(price_paise: int, start: datetime, end: datetime, now: datetime) -> int:
    """Unused fraction of the current period's price, integer paise (rounded down)."""
    total = int((end - start).total_seconds())
    remaining = int((end - now).total_seconds())
    if total <= 0 or remaining <= 0 or price_paise <= 0:
        return 0
    return price_paise * min(remaining, total) // total


def validate_limits(limits: dict[str, Any]) -> dict[str, int | None]:
    clean: dict[str, int | None] = {}
    for key, value in limits.items():
        if key not in KNOWN_LIMIT_KEYS:
            raise BadRequest(f"Unknown limit key '{key}'", details={"allowed": list(KNOWN_LIMIT_KEYS)})
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise BadRequest(f"Limit '{key}' must be a non-negative integer or null (unlimited)")
        clean[key] = value
    return clean


def validate_features(features: list[str]) -> list[str]:
    unknown = [f for f in features if f not in KNOWN_FEATURES]
    if unknown:
        raise BadRequest(f"Unknown features: {', '.join(unknown)}", details={"allowed": list(KNOWN_FEATURES)})
    return list(dict.fromkeys(features))


async def get_plan_by_code(session: AsyncSession, code: str, *, active_only: bool = True) -> SubscriptionPlan:
    stmt = select(SubscriptionPlan).where(SubscriptionPlan.code == code)
    if active_only:
        stmt = stmt.where(SubscriptionPlan.is_active.is_(True))
    plan = (await session.execute(stmt)).scalar_one_or_none()
    if plan is None:
        raise NotFound("Plan not found")
    return plan


async def list_plans(session: AsyncSession, audience: str | None) -> list[SubscriptionPlan]:
    stmt = select(SubscriptionPlan).where(SubscriptionPlan.is_active.is_(True))
    if audience:
        stmt = stmt.where(SubscriptionPlan.audience == audience)
    return list((await session.execute(stmt.order_by(SubscriptionPlan.sort_order, SubscriptionPlan.id))).scalars())


async def _live_subscription_row(session: AsyncSession, user_id: int, *, lock: bool = False) -> Subscription | None:
    """The row occupying the one-live-subscription slot (regardless of lapse)."""
    stmt = select(Subscription).where(Subscription.user_id == user_id,
                                      Subscription.status.in_(LIVE_SUBSCRIPTION_STATUSES))
    if lock:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def _lock_user(session: AsyncSession, user_id: int) -> User:
    return (await session.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()


async def _subscription_payments(session: AsyncSession, sub_id: int) -> list[Payment]:
    return list(
        (await session.execute(
            select(Payment).where(Payment.purpose == PURPOSE, Payment.reference_type == "subscription",
                                  Payment.reference_id == str(sub_id)).order_by(Payment.id)
        )).scalars()
    )


# ---------------------------------------------------------------- coupons
async def validate_coupon(session: AsyncSession, code: str, plan: SubscriptionPlan, price_paise: int,
                          now: datetime | None = None) -> tuple[Coupon, int]:
    """Return (coupon, discount_paise). Discount never exceeds the price."""
    now = now or utcnow()
    coupon = (
        await session.execute(select(Coupon).where(func.lower(Coupon.code) == code.strip().lower()))
    ).scalar_one_or_none()
    if coupon is None or not coupon.is_active:
        raise BadRequest("This coupon is not valid", code="invalid_coupon")
    if coupon.valid_from is not None and now < coupon.valid_from:
        raise BadRequest("This coupon is not active yet", code="invalid_coupon")
    if coupon.valid_until is not None and now >= coupon.valid_until:
        raise BadRequest("This coupon has expired", code="coupon_expired")
    if coupon.max_redemptions is not None and coupon.redemptions >= coupon.max_redemptions:
        raise BadRequest("This coupon has been fully redeemed", code="coupon_exhausted")
    if coupon.applies_to_plan_codes and plan.code not in coupon.applies_to_plan_codes:
        raise BadRequest("This coupon does not apply to the selected plan", code="coupon_not_applicable")
    return coupon, coupon_discount(coupon, price_paise)


def coupon_discount(coupon: Coupon, price_paise: int) -> int:
    raw = apply_bps(price_paise, coupon.discount_value) if coupon.discount_type == "percent" else coupon.discount_value
    return max(0, min(raw, price_paise))


async def _redeem_coupon(session: AsyncSession, coupon_id: int) -> None:
    coupon = (await session.execute(select(Coupon).where(Coupon.id == coupon_id).with_for_update())).scalar_one_or_none()
    if coupon is None:
        return
    coupon.redemptions += 1
    if coupon.max_redemptions is not None and coupon.redemptions > coupon.max_redemptions:
        # Validated at checkout; a race between checkouts can overshoot by the in-flight count.
        log.warning("coupon_over_redeemed", coupon_id=coupon.id, redemptions=coupon.redemptions)
    await session.flush()


# ---------------------------------------------------------------- checkout
async def _create_subscription_payment(
    session: AsyncSession, sub: Subscription, plan: SubscriptionPlan, *, kind: str, cycle: str, amount: int,
    key: str, extra: dict[str, Any] | None = None,
) -> Payment:
    tax, bps = await invoices.tax_for(session, amount)
    label = {"new": "", "renewal": " renewal", "upgrade": " upgrade"}[kind]
    meta = {
        "kind": kind, "subscription_id": sub.id, "plan_id": plan.id, "plan_code": plan.code,
        "billing_cycle": cycle, "tax_bps": bps,
        "description": f"FashionVerse {plan.name} ({cycle}){label}",
        **(extra or {}),
    }
    return await payments.create_payment(
        session, user_id=sub.user_id, purpose=PURPOSE, reference_type="subscription", reference_id=sub.id,
        amount_paise=amount, idempotency_key=key, tax_paise=tax, meta=meta,
    )


async def checkout(session: AsyncSession, user: User, *, plan_code: str, billing_cycle: str,
                   coupon_code: str | None) -> dict[str, Any]:
    plan = await get_plan_by_code(session, plan_code)
    if plan.audience != audience_for(user):
        raise BadRequest("This plan is not available for your account type", code="plan_audience_mismatch")
    if "contact_sales" in plan.features:
        raise BadRequest("This plan is arranged with our sales team", code="contact_sales")
    price = plan_price(plan, billing_cycle)
    if price <= 0:
        raise BadRequest("Free plans do not need a checkout", code="free_plan")

    await _lock_user(session, user.id)  # serialise concurrent checkouts per user
    now = utcnow()
    live = await _live_subscription_row(session, user.id, lock=True)
    if live is not None:
        if live.status != "past_due" and live.current_period_end is not None and live.current_period_end <= now:
            live.status = "expired"  # lapsed but not yet swept by the lifecycle task
            await session.flush()
        else:
            raise Conflict("You already have a subscription. Use change plan instead.", code="already_subscribed")

    coupon, discount = (None, 0)
    if coupon_code:
        coupon, discount = await validate_coupon(session, coupon_code, plan, price, now)

    had_plan_before = (
        await session.execute(
            select(Subscription.id).where(Subscription.user_id == user.id, Subscription.plan_id == plan.id,
                                          Subscription.status != "pending").limit(1)
        )
    ).first()
    if plan.trial_days > 0 and had_plan_before is None:
        trial_end = now + timedelta(days=plan.trial_days)
        sub = Subscription(user_id=user.id, plan_id=plan.id, status="trialing", billing_cycle=billing_cycle,
                           price_paise=price - discount, current_period_start=now, current_period_end=trial_end,
                           trial_end=trial_end, coupon_id=coupon.id if coupon else None)
        session.add(sub)
        await session.flush()
        await notify(session, user_id=user.id, type="subscription", title=f"Your {plan.name} trial has started",
                     body=f"Enjoy {plan.name} free for {plan.trial_days} days.",
                     data={"subscription_id": sub.id, "trial_end": trial_end.isoformat()})
        return {"subscription": sub, "checkout": None}

    sub = (
        await session.execute(
            select(Subscription).where(
                Subscription.user_id == user.id, Subscription.status == "pending", Subscription.plan_id == plan.id,
                Subscription.billing_cycle == billing_cycle,
                Subscription.coupon_id.is_(None) if coupon is None else Subscription.coupon_id == coupon.id,
                Subscription.price_paise == price - discount,
            ).order_by(Subscription.id.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if sub is None:
        sub = Subscription(user_id=user.id, plan_id=plan.id, status="pending", billing_cycle=billing_cycle,
                           price_paise=price - discount, coupon_id=coupon.id if coupon else None)
        session.add(sub)
        await session.flush()

    amount = price - discount
    if amount <= 0:  # fully discounted: activate without a charge
        await _activate(session, sub, plan, billing_cycle, now, now, value=0)
        if coupon is not None:
            await _redeem_coupon(session, coupon.id)
        return {"subscription": sub, "checkout": None}

    payment = await _create_subscription_payment(
        session, sub, plan, kind="new", cycle=billing_cycle, amount=amount, key=f"subscription:{sub.id}",
        extra={"coupon_id": coupon.id if coupon else None, "discount_paise": discount, "list_price_paise": price,
               "period_value_paise": amount},
    )
    return {"subscription": sub, "checkout": payments.checkout_payload(payment)}


async def _activate(session: AsyncSession, sub: Subscription, plan: SubscriptionPlan, cycle: str, start: datetime,
                    now: datetime, *, value: int) -> None:
    sub.plan_id = plan.id
    sub.billing_cycle = cycle
    sub.status = "active"
    sub.current_period_start = start
    sub.current_period_end = period_end(start, cycle)
    sub.price_paise = value
    sub.cancel_at_period_end = False
    sub.cancelled_at = None
    if sub.scheduled_plan_id == plan.id:
        sub.scheduled_plan_id = None
        sub.scheduled_billing_cycle = None
    await session.flush()


# ---------------------------------------------------------------- payment handlers
async def _on_captured(session: AsyncSession, payment: Payment) -> None:
    meta = payment.meta or {}
    sub = (
        await session.execute(select(Subscription).where(Subscription.id == int(payment.reference_id))
                              .with_for_update())
    ).scalar_one()
    plan = await session.get(SubscriptionPlan, int(meta.get("plan_id") or sub.plan_id))
    assert plan is not None
    await invoices.record_captured_sale(session, payment, _revenue_source(plan))
    await invoices.ensure_invoice_for_payment(session, payment)

    now = utcnow()
    kind = meta.get("kind", "new")
    cycle = meta.get("billing_cycle") or sub.billing_cycle
    value = int(meta.get("period_value_paise") or payment.amount_paise)

    if sub.status not in LIVE_SUBSCRIPTION_STATUSES:
        other = await _live_subscription_row(session, sub.user_id, lock=True)
        if other is not None and other.id != sub.id:
            # The account already holds a live subscription (e.g. two checkouts paid): refund this one.
            if sub.status == "pending":
                sub.status = "expired"
            await session.flush()
            await payments.refund_payment(session, payment_id=payment.id, amount_paise=None,
                                          reason="Duplicate subscription purchase", actor_id=None)
            await notify(session, user_id=sub.user_id, type="subscription", title="Duplicate purchase refunded",
                         body="You already have an active subscription, so this payment is being refunded.",
                         data={"subscription_id": sub.id, "payment_id": payment.id})
            return
        await _activate(session, sub, plan, cycle, now, now, value=value)
    elif kind == "upgrade":
        await _activate(session, sub, plan, cycle, now, now, value=value)
        sub.scheduled_plan_id = None
        sub.scheduled_billing_cycle = None
    else:
        start = max(now, sub.current_period_end or now)
        await _activate(session, sub, plan, cycle, start, now, value=value)
        if sub.scheduled_plan_id == plan.id:  # the renewal paid for the scheduled change
            sub.scheduled_plan_id = None
            sub.scheduled_billing_cycle = None

    if meta.get("coupon_id"):
        await _redeem_coupon(session, int(meta["coupon_id"]))
    await session.flush()
    await notify(
        session, user_id=sub.user_id, type="subscription",
        title=f"{plan.name} is active" if kind != "renewal" else f"{plan.name} renewed",
        body=f"Your plan is active until {sub.current_period_end:%d %b %Y}.",
        data={"subscription_id": sub.id, "payment_id": payment.id, "plan_code": plan.code},
    )
    log.info("subscription_payment_applied", subscription_id=sub.id, kind=kind, payment_id=payment.id)


async def _on_failed(session: AsyncSession, payment: Payment) -> None:
    meta = payment.meta or {}
    sub = (
        await session.execute(select(Subscription).where(Subscription.id == int(payment.reference_id))
                              .with_for_update())
    ).scalar_one_or_none()
    if sub is None:
        return
    if meta.get("kind") == "renewal" and sub.status == "active":
        sub.status = "past_due"
        await session.flush()
        await notify(session, user_id=sub.user_id, type="subscription", title="Renewal payment failed",
                     body="Update your payment to keep your plan benefits.", data={"subscription_id": sub.id})
    # A failed first payment leaves the subscription pending; the user can retry checkout.


async def _on_refunded(session: AsyncSession, payment: Payment, refund: Refund) -> None:
    meta = payment.meta or {}
    plan = await session.get(SubscriptionPlan, int(meta["plan_id"])) if meta.get("plan_id") else None
    await invoices.reverse_sale(session, payment, refund, _revenue_source(plan), actor_id=refund.requested_by_id)
    if payment.refunded_paise < payment.amount_paise:
        return
    sub = (
        await session.execute(select(Subscription).where(Subscription.id == int(payment.reference_id))
                              .with_for_update())
    ).scalar_one_or_none()
    if sub is None or sub.status not in LIVE_SUBSCRIPTION_STATUSES:
        return
    captured = [p for p in await _subscription_payments(session, sub.id)
                if p.status in invoices.CAPTURED_STATUSES]
    if captured and captured[-1].id == payment.id:
        # The payment funding the current period was fully refunded: end the subscription now.
        sub.status = "cancelled"
        sub.cancelled_at = utcnow()
        await session.flush()
        await notify(session, user_id=sub.user_id, type="subscription", title="Subscription cancelled",
                     body="Your payment was refunded and the subscription has ended.",
                     data={"subscription_id": sub.id})


def _revenue_source(plan: SubscriptionPlan | None) -> str:
    return "brand_subscriptions" if plan is not None and plan.audience == "brand" else "subscriptions"


payments.register_payment_handler(PURPOSE, on_captured=_on_captured, on_refunded=_on_refunded, on_failed=_on_failed)


# ---------------------------------------------------------------- renewals
async def ensure_renewal_payment(session: AsyncSession, sub: Subscription) -> tuple[Payment | None, bool]:
    """Open (or reuse) the payment for the period after `current_period_end`. Returns (payment, created)."""
    if sub.status not in LIVE_SUBSCRIPTION_STATUSES or sub.cancel_at_period_end or sub.current_period_end is None:
        return None, False
    target = await session.get(SubscriptionPlan, sub.scheduled_plan_id or sub.plan_id)
    assert target is not None
    cycle = (sub.scheduled_billing_cycle if sub.scheduled_plan_id else None) or sub.billing_cycle
    price = plan_price(target, cycle)
    if price <= 0:
        return None, False
    prefix = f"sub-renewal:{sub.id}:{int(sub.current_period_end.timestamp())}"
    existing = list(
        (await session.execute(
            select(Payment).where(Payment.user_id == sub.user_id, Payment.purpose == PURPOSE,
                                  (Payment.idempotency_key == prefix) | Payment.idempotency_key.like(f"{prefix}:%"))
            .order_by(Payment.id)
        )).scalars()
    )
    for p in existing:
        if p.status in invoices.CAPTURED_STATUSES or p.status in OPEN_PAYMENT_STATUSES:
            return p, False

    discount, coupon_id = 0, None
    paid_before = any(p.status in invoices.CAPTURED_STATUSES for p in await _subscription_payments(session, sub.id))
    if sub.coupon_id is not None and not paid_before:
        coupon = await session.get(Coupon, sub.coupon_id)
        if coupon is not None:
            try:
                _, discount = await validate_coupon(session, coupon.code, target, price)
                coupon_id = coupon.id
            except BadRequest:
                discount = 0  # coupon lapsed during the trial: charge the full price
    amount = price - discount
    if amount <= 0:
        return None, False
    key = prefix if not existing else f"{prefix}:{len(existing)}"
    payment = await _create_subscription_payment(
        session, sub, target, kind="renewal", cycle=cycle, amount=amount, key=key,
        extra={"period_end": sub.current_period_end.isoformat(), "coupon_id": coupon_id,
               "discount_paise": discount, "list_price_paise": price, "period_value_paise": amount},
    )
    return payment, True


async def renew_now(session: AsyncSession, user: User) -> dict[str, Any]:
    """Explicit renewal / retry after a failed renewal payment."""
    sub = await _live_subscription_row(session, user.id, lock=True)
    if sub is None:
        raise NotFound("No active subscription")
    if sub.cancel_at_period_end:
        raise BadRequest("Resume the subscription before renewing", code="cancel_scheduled")
    payment, _ = await ensure_renewal_payment(session, sub)
    if payment is None:
        raise BadRequest("Nothing to pay for this subscription", code="nothing_due")
    if payment.status in invoices.CAPTURED_STATUSES:
        raise Conflict("The next period is already paid", code="already_paid")
    return {"subscription": sub, "checkout": payments.checkout_payload(payment)}


async def process_subscription_lifecycle(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Scheduler entrypoint: renewal notices/payments, period-end transitions and dunning."""
    now = now or utcnow()
    notice_days = int(await get_setting(session, "subscription.renewal_notice_days"))
    grace_days = int(await get_setting(session, "subscription.grace_days"))
    stats = {"renewal_payments": 0, "cancelled": 0, "downgraded": 0, "past_due": 0, "expired": 0}

    # 1. Renewal payment + notice N days before the period ends.
    upcoming = (
        await session.execute(
            select(Subscription).where(
                Subscription.status.in_(("trialing", "active")), Subscription.cancel_at_period_end.is_(False),
                Subscription.current_period_end > now,
                Subscription.current_period_end <= now + timedelta(days=notice_days),
            ).with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for sub in upcoming:
        payment, created = await ensure_renewal_payment(session, sub)
        if created and payment is not None:
            stats["renewal_payments"] += 1
            await notify(
                session, user_id=sub.user_id, type="subscription", title="Your plan renews soon",
                body=f"Pay ₹{payment.amount_paise / 100:,.2f} before {sub.current_period_end:%d %b %Y} "
                     "to keep your benefits.",
                data={"subscription_id": sub.id, "checkout": payments.checkout_payload(payment)},
            )

    # 2. Period end.
    ended = (
        await session.execute(
            select(Subscription).where(Subscription.status.in_(("trialing", "active")),
                                       Subscription.current_period_end <= now)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for sub in ended:
        if sub.cancel_at_period_end:
            sub.status, sub.cancelled_at = "cancelled", now
            stats["cancelled"] += 1
            await session.flush()
            await notify(session, user_id=sub.user_id, type="subscription", title="Subscription ended",
                         body="Your subscription has ended. You can resubscribe at any time.",
                         data={"subscription_id": sub.id})
            continue
        if sub.scheduled_plan_id is not None:
            new_plan = await session.get(SubscriptionPlan, sub.scheduled_plan_id)
            assert new_plan is not None
            sub.billing_cycle = sub.scheduled_billing_cycle or sub.billing_cycle
            sub.plan_id, sub.scheduled_plan_id, sub.scheduled_billing_cycle = new_plan.id, None, None
            sub.price_paise = plan_price(new_plan, sub.billing_cycle)
            stats["downgraded"] += 1
            if sub.price_paise <= 0:
                sub.status, sub.cancelled_at = "cancelled", now
                stats["cancelled"] += 1
                await session.flush()
                await notify(session, user_id=sub.user_id, type="subscription", title=f"Moved to {new_plan.name}",
                             body="Your plan change has taken effect.", data={"subscription_id": sub.id})
                continue
        if sub.status == "trialing":
            sub.status = "expired"
            stats["expired"] += 1
            await session.flush()
            await notify(session, user_id=sub.user_id, type="subscription", title="Your trial has ended",
                         body="Subscribe to keep your premium benefits.", data={"subscription_id": sub.id})
            continue
        sub.status = "past_due"
        stats["past_due"] += 1
        await session.flush()
        payment, created = await ensure_renewal_payment(session, sub)
        stats["renewal_payments"] += int(created)
        await notify(
            session, user_id=sub.user_id, type="subscription", title="Payment overdue",
            body=f"Your renewal is overdue. Pay within {grace_days} days to keep your plan.",
            data={"subscription_id": sub.id,
                  "checkout": payments.checkout_payload(payment) if payment is not None else None},
        )

    # 3. Grace period elapsed.
    overdue = (
        await session.execute(
            select(Subscription).where(Subscription.status == "past_due",
                                       Subscription.current_period_end <= now - timedelta(days=grace_days))
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    for sub in overdue:
        sub.status = "expired"
        stats["expired"] += 1
        await session.flush()
        await notify(session, user_id=sub.user_id, type="subscription", title="Subscription expired",
                     body="We could not collect your renewal payment, so your plan has expired.",
                     data={"subscription_id": sub.id})
    log.info("subscription_lifecycle_processed", **stats)
    return stats


# ---------------------------------------------------------------- plan changes
async def change_plan(session: AsyncSession, user: User, *, plan_code: str, billing_cycle: str) -> dict[str, Any]:
    await _lock_user(session, user.id)
    sub = await _live_subscription_row(session, user.id, lock=True)
    if sub is None:
        raise NotFound("No active subscription. Use checkout to subscribe.")
    if sub.status == "past_due":
        raise PaymentRequired("Settle your overdue renewal before changing plans", code="past_due")
    now = utcnow()
    if sub.current_period_end is None or sub.current_period_end <= now:
        raise Conflict("Your current period has ended", code="period_ended")
    plan = await get_plan_by_code(session, plan_code)
    current = await session.get(SubscriptionPlan, sub.plan_id)
    assert current is not None
    if plan.audience != audience_for(user):
        raise BadRequest("This plan is not available for your account type", code="plan_audience_mismatch")
    if "contact_sales" in plan.features:
        raise BadRequest("This plan is arranged with our sales team", code="contact_sales")
    if plan.id == current.id and billing_cycle == sub.billing_cycle:
        raise BadRequest("You are already on this plan", code="same_plan")

    new_price = plan_price(plan, billing_cycle)
    same_plan = plan.id == current.id
    is_upgrade = (plan.price_monthly_paise > current.price_monthly_paise
                  or (same_plan and billing_cycle == "yearly" and sub.billing_cycle == "monthly"))
    if not is_upgrade:
        # Downgrades and yearly->monthly switches take effect at the end of the paid period.
        sub.scheduled_plan_id = plan.id
        sub.scheduled_billing_cycle = billing_cycle
        sub.cancel_at_period_end = False
        await session.flush()
        await notify(session, user_id=user.id, type="subscription", title="Plan change scheduled",
                     body=f"You will move to {plan.name} on {sub.current_period_end:%d %b %Y}.",
                     data={"subscription_id": sub.id})
        return {"subscription": sub, "checkout": None, "effective_at": sub.current_period_end, "charge_paise": 0,
                "credit_paise": 0}

    if new_price <= 0:
        raise BadRequest("This plan cannot be purchased", code="free_plan")
    credit = 0 if sub.status == "trialing" else prorated_credit(sub.price_paise, sub.current_period_start or now,
                                                                sub.current_period_end, now)
    charge = max(0, new_price - credit)
    if charge == 0:
        await _activate(session, sub, plan, billing_cycle, now, now, value=new_price)
        sub.scheduled_plan_id = None
        sub.scheduled_billing_cycle = None
        await session.flush()
        return {"subscription": sub, "checkout": None, "effective_at": now, "charge_paise": 0, "credit_paise": credit}

    previous = [p for p in await _subscription_payments(session, sub.id) if (p.meta or {}).get("kind") == "upgrade"]
    for p in reversed(previous):
        if (p.status in OPEN_PAYMENT_STATUSES and p.amount_paise == charge and p.meta.get("plan_id") == plan.id
                and p.meta.get("billing_cycle") == billing_cycle):
            return {"subscription": sub, "checkout": payments.checkout_payload(p), "effective_at": None,
                    "charge_paise": charge, "credit_paise": credit}
    payment = await _create_subscription_payment(
        session, sub, plan, kind="upgrade", cycle=billing_cycle, amount=charge,
        key=f"sub-upgrade:{sub.id}:{len(previous)}",
        extra={"credit_paise": credit, "list_price_paise": new_price, "period_value_paise": new_price,
               "from_plan_id": current.id},
    )
    return {"subscription": sub, "checkout": payments.checkout_payload(payment), "effective_at": None,
            "charge_paise": charge, "credit_paise": credit}


async def cancel(session: AsyncSession, user: User) -> Subscription:
    sub = await _live_subscription_row(session, user.id, lock=True)
    if sub is None:
        raise NotFound("No active subscription")
    now = utcnow()
    if sub.status == "past_due":
        sub.status, sub.cancelled_at = "cancelled", now  # nothing paid for the overdue period
    else:
        sub.cancel_at_period_end = True
        sub.scheduled_plan_id = None
        sub.scheduled_billing_cycle = None
    await session.flush()
    await notify(session, user_id=user.id, type="subscription", title="Subscription cancelled",
                 body=("Your access ends now." if sub.status == "cancelled"
                       else f"You keep access until {sub.current_period_end:%d %b %Y}."),
                 data={"subscription_id": sub.id})
    return sub


async def resume(session: AsyncSession, user: User) -> Subscription:
    sub = await _live_subscription_row(session, user.id, lock=True)
    if sub is None or not sub.cancel_at_period_end:
        raise BadRequest("There is no scheduled cancellation to undo", code="not_cancelling")
    if sub.current_period_end is not None and sub.current_period_end <= utcnow():
        raise Conflict("The subscription period has already ended", code="period_ended")
    sub.cancel_at_period_end = False
    await session.flush()
    return sub


async def my_subscription(session: AsyncSession, user: User) -> dict[str, Any]:
    sub = await entitlements.get_live_subscription(session, user.id)
    plan = await entitlements.get_plan(session, user.id)
    scheduled = await session.get(SubscriptionPlan, sub.scheduled_plan_id) if sub and sub.scheduled_plan_id else None
    usage = []
    keys = list(dict.fromkeys([*KNOWN_LIMIT_KEYS, *((plan.limits or {}).keys() if plan else [])]))
    for key in keys:
        if plan is None or key not in (plan.limits or {}):
            continue
        limit = await entitlements.get_limit(session, user.id, key)
        used = await entitlements.usage(session, user.id, key) if key in MONTHLY_LIMIT_KEYS else None
        usage.append({"key": key, "limit": limit, "used": used, "period": entitlements.current_period()
                      if key in MONTHLY_LIMIT_KEYS else None})
    open_renewal = None
    if sub is not None and not sub.cancel_at_period_end and sub.current_period_end is not None:
        prefix = f"sub-renewal:{sub.id}:{int(sub.current_period_end.timestamp())}"
        p = (
            await session.execute(
                select(Payment).where(Payment.user_id == user.id, Payment.status.in_(OPEN_PAYMENT_STATUSES),
                                      (Payment.idempotency_key == prefix) | Payment.idempotency_key.like(f"{prefix}:%"))
                .order_by(Payment.id.desc()).limit(1)
            )
        ).scalar_one_or_none()
        open_renewal = payments.checkout_payload(p) if p else None
    return {
        "plan": plan, "subscription": sub, "scheduled_plan": scheduled, "usage": usage,
        "ai_credit_balance": await entitlements.ai_credit_balance(session, user.id),
        "renewal_checkout": open_renewal,
    }


# ---------------------------------------------------------------- admin
def _plan_snapshot(plan: SubscriptionPlan) -> dict[str, Any]:
    return {"code": plan.code, "name": plan.name, "audience": plan.audience,
            "price_monthly_paise": plan.price_monthly_paise, "price_yearly_paise": plan.price_yearly_paise,
            "trial_days": plan.trial_days, "limits": plan.limits, "features": list(plan.features),
            "is_default": plan.is_default, "is_active": plan.is_active}


async def _ensure_single_default(session: AsyncSession, plan: SubscriptionPlan) -> None:
    if plan.is_default:
        await session.execute(
            update(SubscriptionPlan).where(SubscriptionPlan.audience == plan.audience, SubscriptionPlan.id != plan.id)
            .values(is_default=False)
        )


async def admin_create_plan(session: AsyncSession, data: dict[str, Any], *, actor_id: int) -> SubscriptionPlan:
    if (await session.execute(select(SubscriptionPlan.id).where(SubscriptionPlan.code == data["code"]))).first():
        raise Conflict("A plan with this code already exists", code="plan_exists")
    data["limits"] = validate_limits(data.get("limits") or {})
    data["features"] = validate_features(data.get("features") or [])
    plan = SubscriptionPlan(**data)
    session.add(plan)
    await session.flush()
    await _ensure_single_default(session, plan)
    await audit(session, actor_id=actor_id, action="plan.create", entity_type="subscription_plan",
                entity_id=plan.id, after=_plan_snapshot(plan))
    return plan


async def admin_update_plan(session: AsyncSession, plan_id: int, changes: dict[str, Any], *, actor_id: int
                            ) -> SubscriptionPlan:
    plan = (await session.execute(select(SubscriptionPlan).where(SubscriptionPlan.id == plan_id)
                                  .with_for_update())).scalar_one_or_none()
    if plan is None:
        raise NotFound("Plan not found")
    before = _plan_snapshot(plan)
    if "limits" in changes:
        changes["limits"] = validate_limits(changes["limits"] or {})
    if "features" in changes:
        changes["features"] = validate_features(changes["features"] or [])
    for key, value in changes.items():
        setattr(plan, key, value)
    await session.flush()
    await _ensure_single_default(session, plan)
    await audit(session, actor_id=actor_id, action="plan.update", entity_type="subscription_plan",
                entity_id=plan.id, before=before, after=_plan_snapshot(plan))
    return plan


async def admin_deactivate_plan(session: AsyncSession, plan_id: int, *, actor_id: int) -> SubscriptionPlan:
    """Plans are never hard-deleted (subscriptions and invoices reference them); they stop being sold."""
    plan = await session.get(SubscriptionPlan, plan_id)
    if plan is None:
        raise NotFound("Plan not found")
    if plan.is_default:
        raise BadRequest("Make another plan the default before retiring this one", code="default_plan")
    plan.is_active = False
    await session.flush()
    await audit(session, actor_id=actor_id, action="plan.deactivate", entity_type="subscription_plan",
                entity_id=plan.id)
    return plan


def _coupon_snapshot(c: Coupon) -> dict[str, Any]:
    return {"code": c.code, "discount_type": c.discount_type, "discount_value": c.discount_value,
            "applies_to_plan_codes": list(c.applies_to_plan_codes), "max_redemptions": c.max_redemptions,
            "valid_from": c.valid_from.isoformat() if c.valid_from else None,
            "valid_until": c.valid_until.isoformat() if c.valid_until else None, "is_active": c.is_active}


def _validate_coupon_values(discount_type: str, value: int) -> None:
    if discount_type == "percent" and not 0 < value <= 10_000:
        raise BadRequest("Percent discounts are basis points between 1 and 10000")
    if value <= 0:
        raise BadRequest("Discount must be positive")


async def admin_create_coupon(session: AsyncSession, data: dict[str, Any], *, actor_id: int) -> Coupon:
    _validate_coupon_values(data["discount_type"], data["discount_value"])
    if (await session.execute(select(Coupon.id).where(func.lower(Coupon.code) == data["code"].lower()))).first():
        raise Conflict("A coupon with this code already exists", code="coupon_exists")
    coupon = Coupon(**data)
    session.add(coupon)
    await session.flush()
    await audit(session, actor_id=actor_id, action="coupon.create", entity_type="coupon", entity_id=coupon.id,
                after=_coupon_snapshot(coupon))
    return coupon


async def admin_update_coupon(session: AsyncSession, coupon_id: int, changes: dict[str, Any], *, actor_id: int
                              ) -> Coupon:
    coupon = await session.get(Coupon, coupon_id)
    if coupon is None:
        raise NotFound("Coupon not found")
    before = _coupon_snapshot(coupon)
    for key, value in changes.items():
        setattr(coupon, key, value)
    _validate_coupon_values(coupon.discount_type, coupon.discount_value)
    await session.flush()
    await audit(session, actor_id=actor_id, action="coupon.update", entity_type="coupon", entity_id=coupon.id,
                before=before, after=_coupon_snapshot(coupon))
    return coupon


async def admin_list_subscriptions(session: AsyncSession, *, status: str | None, plan_code: str | None,
                                   user_id: int | None, limit: int, offset: int) -> tuple[list[dict], int]:
    stmt = select(Subscription, SubscriptionPlan.code, User.username).join(
        SubscriptionPlan, SubscriptionPlan.id == Subscription.plan_id).join(User, User.id == Subscription.user_id)
    if status:
        stmt = stmt.where(Subscription.status == status)
    if plan_code:
        stmt = stmt.where(SubscriptionPlan.code == plan_code)
    if user_id:
        stmt = stmt.where(Subscription.user_id == user_id)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Subscription.created_at.desc()).limit(limit).offset(offset))).all()
    return [{"subscription": s, "plan_code": code, "username": username} for s, code, username in rows], total


async def admin_extend(session: AsyncSession, sub_id: int, *, days: int, reason: str, actor_id: int) -> Subscription:
    sub = (await session.execute(select(Subscription).where(Subscription.id == sub_id).with_for_update())
           ).scalar_one_or_none()
    if sub is None:
        raise NotFound("Subscription not found")
    if sub.status not in LIVE_SUBSCRIPTION_STATUSES:
        raise BadRequest("Only live subscriptions can be extended", code="not_live")
    before = {"status": sub.status, "current_period_end": sub.current_period_end.isoformat()
              if sub.current_period_end else None}
    now = utcnow()
    base = now if sub.status == "past_due" or sub.current_period_end is None else sub.current_period_end
    sub.current_period_end = max(base, now) + timedelta(days=days)
    if sub.status == "past_due":
        sub.status = "active"
    if sub.status == "trialing" and sub.trial_end is not None:
        sub.trial_end = sub.current_period_end
    await session.flush()
    await audit(session, actor_id=actor_id, action="subscription.extend", entity_type="subscription",
                entity_id=sub.id, before=before,
                after={"status": sub.status, "current_period_end": sub.current_period_end.isoformat()}, reason=reason)
    await notify(session, user_id=sub.user_id, type="subscription", title="Your plan was extended",
                 body=f"Complimentary {days} days added. Now active until {sub.current_period_end:%d %b %Y}.",
                 data={"subscription_id": sub.id})
    return sub


async def admin_grant(session: AsyncSession, *, user_id: int, plan_code: str, billing_cycle: str, days: int,
                      reason: str, actor_id: int) -> Subscription:
    """Complimentary / sales-arranged subscription (e.g. Enterprise). No charge, no invoice."""
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    plan = await get_plan_by_code(session, plan_code, active_only=False)
    if plan.audience != audience_for(user):
        raise BadRequest("Plan audience does not match the account type", code="plan_audience_mismatch")
    await _lock_user(session, user_id)
    if await _live_subscription_row(session, user_id, lock=True) is not None:
        raise Conflict("The user already has a live subscription", code="already_subscribed")
    now = utcnow()
    sub = Subscription(user_id=user_id, plan_id=plan.id, status="active", billing_cycle=billing_cycle,
                       price_paise=0, current_period_start=now, current_period_end=now + timedelta(days=days),
                       cancel_at_period_end=True)
    session.add(sub)
    await session.flush()
    await audit(session, actor_id=actor_id, action="subscription.grant", entity_type="subscription",
                entity_id=sub.id, after={"user_id": user_id, "plan": plan.code, "days": days}, reason=reason)
    await notify(session, user_id=user_id, type="subscription", title=f"You now have {plan.name}",
                 body=f"Active until {sub.current_period_end:%d %b %Y}.", data={"subscription_id": sub.id})
    return sub
