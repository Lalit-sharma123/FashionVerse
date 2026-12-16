"""Subscription plans, purchase and lifecycle; admin plan/coupon/subscription management."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, Pagination, Principal, require_permissions
from app.db.models.subscriptions import Coupon, Subscription, SubscriptionPlan
from app.schemas.common import Page
from app.schemas.subscriptions import (
    AdminSubscriptionOut,
    ChangePlanRequest,
    ChangePlanResponse,
    CheckoutRequest,
    CheckoutResponse,
    CouponCreate,
    CouponOut,
    CouponUpdate,
    ExtendRequest,
    GrantRequest,
    MySubscriptionOut,
    PlanCreate,
    PlanOut,
    PlanUpdate,
    SubscriptionOut,
)
from app.services import subscriptions as svc

router = APIRouter(tags=["subscriptions"])

Manage = Depends(require_permissions("subscriptions:manage"))
AdminSettings = Depends(require_permissions("admin:settings"))


@router.get("/subscriptions/plans", response_model=list[PlanOut])
async def plans(db: DbSession, audience: Literal["user", "brand"] | None = None) -> list[SubscriptionPlan]:
    return await svc.list_plans(db, audience)


@router.get("/subscriptions/me", response_model=MySubscriptionOut)
async def me(principal: Principal, db: DbSession) -> dict:
    return await svc.my_subscription(db, principal.user)


@router.post("/subscriptions/checkout", response_model=CheckoutResponse, status_code=status.HTTP_201_CREATED)
async def checkout(body: CheckoutRequest, db: DbSession, principal: CurrentUser = Manage) -> dict:
    return await svc.checkout(db, principal.user, plan_code=body.plan_code, billing_cycle=body.billing_cycle,
                              coupon_code=body.coupon_code)


@router.post("/subscriptions/change", response_model=ChangePlanResponse)
async def change(body: ChangePlanRequest, db: DbSession, principal: CurrentUser = Manage) -> dict:
    return await svc.change_plan(db, principal.user, plan_code=body.plan_code, billing_cycle=body.billing_cycle)


@router.post("/subscriptions/cancel", response_model=SubscriptionOut)
async def cancel(db: DbSession, principal: CurrentUser = Manage) -> Subscription:
    return await svc.cancel(db, principal.user)


@router.post("/subscriptions/resume", response_model=SubscriptionOut)
async def resume(db: DbSession, principal: CurrentUser = Manage) -> Subscription:
    return await svc.resume(db, principal.user)


@router.post("/subscriptions/renew", response_model=CheckoutResponse)
async def renew(db: DbSession, principal: CurrentUser = Manage) -> dict:
    """Pay the upcoming/overdue renewal now (also used to retry a failed renewal payment)."""
    return await svc.renew_now(db, principal.user)


# ---------------------------------------------------------------- admin
@router.get("/admin/plans", response_model=list[PlanOut])
async def admin_plans(db: DbSession, _: CurrentUser = AdminSettings) -> list[SubscriptionPlan]:
    return list((await db.execute(select(SubscriptionPlan).order_by(SubscriptionPlan.sort_order,
                                                                     SubscriptionPlan.id))).scalars())


@router.post("/admin/plans", response_model=PlanOut, status_code=status.HTTP_201_CREATED)
async def admin_create_plan(body: PlanCreate, db: DbSession, principal: CurrentUser = AdminSettings) -> SubscriptionPlan:
    return await svc.admin_create_plan(db, body.model_dump(), actor_id=principal.id)


@router.patch("/admin/plans/{plan_id}", response_model=PlanOut)
async def admin_update_plan(plan_id: int, body: PlanUpdate, db: DbSession,
                            principal: CurrentUser = AdminSettings) -> SubscriptionPlan:
    return await svc.admin_update_plan(db, plan_id, body.model_dump(exclude_unset=True), actor_id=principal.id)


@router.delete("/admin/plans/{plan_id}", response_model=PlanOut)
async def admin_deactivate_plan(plan_id: int, db: DbSession, principal: CurrentUser = AdminSettings) -> SubscriptionPlan:
    return await svc.admin_deactivate_plan(db, plan_id, actor_id=principal.id)


@router.get("/admin/coupons", response_model=Page[CouponOut])
async def admin_coupons(db: DbSession, page: Pagination, _: CurrentUser = AdminSettings) -> dict:
    total = (await db.execute(select(func.count()).select_from(Coupon))).scalar_one()
    items = (await db.execute(select(Coupon).order_by(Coupon.created_at.desc()).limit(page.limit)
                              .offset(page.offset))).scalars().all()
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/admin/coupons", response_model=CouponOut, status_code=status.HTTP_201_CREATED)
async def admin_create_coupon(body: CouponCreate, db: DbSession, principal: CurrentUser = AdminSettings) -> Coupon:
    return await svc.admin_create_coupon(db, body.model_dump(), actor_id=principal.id)


@router.patch("/admin/coupons/{coupon_id}", response_model=CouponOut)
async def admin_update_coupon(coupon_id: int, body: CouponUpdate, db: DbSession,
                              principal: CurrentUser = AdminSettings) -> Coupon:
    return await svc.admin_update_coupon(db, coupon_id, body.model_dump(exclude_unset=True), actor_id=principal.id)


@router.delete("/admin/coupons/{coupon_id}", response_model=CouponOut)
async def admin_deactivate_coupon(coupon_id: int, db: DbSession, principal: CurrentUser = AdminSettings) -> Coupon:
    return await svc.admin_update_coupon(db, coupon_id, {"is_active": False}, actor_id=principal.id)


@router.get("/admin/subscriptions", response_model=Page[AdminSubscriptionOut])
async def admin_subscriptions(
    db: DbSession, page: Pagination, _: CurrentUser = AdminSettings,
    status_: str | None = Query(default=None, alias="status"), plan_code: str | None = None, user_id: int | None = None,
) -> dict:
    items, total = await svc.admin_list_subscriptions(db, status=status_, plan_code=plan_code, user_id=user_id,
                                                      limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.post("/admin/subscriptions/{subscription_id}/extend", response_model=SubscriptionOut)
async def admin_extend(subscription_id: int, body: ExtendRequest, db: DbSession,
                       principal: CurrentUser = AdminSettings) -> Subscription:
    return await svc.admin_extend(db, subscription_id, days=body.days, reason=body.reason, actor_id=principal.id)


@router.post("/admin/subscriptions", response_model=SubscriptionOut, status_code=status.HTTP_201_CREATED)
async def admin_grant(body: GrantRequest, db: DbSession, principal: CurrentUser = AdminSettings) -> Subscription:
    """Complimentary or sales-arranged (Enterprise) subscription."""
    return await svc.admin_grant(db, user_id=body.user_id, plan_code=body.plan_code, billing_cycle=body.billing_cycle,
                                 days=body.days, reason=body.reason, actor_id=principal.id)
