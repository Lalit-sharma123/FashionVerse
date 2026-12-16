"""Default subscription plans, seeded at startup (insert-if-missing by code).

These are seed *data*: admins edit plans afterwards through /admin/plans, so existing rows are never
overwritten. Application logic must read prices/limits from the `subscription_plans` table (via
`app.services.entitlements`), never from this module.

Limit semantics (see entitlements): a missing key = not included, `None` = unlimited, 0/1 flags for
boolean capabilities (`analytics_export`, `ads_enabled`).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.subscriptions import SubscriptionPlan
from app.services.bootstrap import register_bootstrap_hook

KNOWN_LIMIT_KEYS = (
    "ai_requests_per_month", "visual_search_per_month", "try_on_per_month", "wardrobe_items",
    "active_campaigns", "creator_invites_per_month", "team_members", "analytics_export", "ads_enabled",
)
# Limits counted per calendar month in `usage_counters` (others are capacity limits or flags).
MONTHLY_LIMIT_KEYS = tuple(k for k in KNOWN_LIMIT_KEYS if k.endswith("_per_month"))
KNOWN_FEATURES = (
    "ad_free", "advanced_analytics", "priority_support", "verified_badge_eligible", "contact_sales",
    "dedicated_manager", "api_access", "custom_reports",
)

DEFAULT_PLANS: list[dict[str, Any]] = [
    {
        "code": "free", "name": "Free", "audience": "user", "is_default": True, "sort_order": 0,
        "description": "Everything you need to share your style.",
        "price_monthly_paise": 0, "price_yearly_paise": 0, "trial_days": 0,
        "limits": {"ai_requests_per_month": 20, "visual_search_per_month": 10, "try_on_per_month": 2,
                   "wardrobe_items": 100, "analytics_export": 0, "ads_enabled": 0},
        "features": [],
    },
    {
        "code": "premium", "name": "Premium", "audience": "user", "is_default": False, "sort_order": 10,
        "description": "More AI styling, try-ons and an ad-free feed.",
        "price_monthly_paise": 29_900, "price_yearly_paise": 299_000, "trial_days": 7,
        "limits": {"ai_requests_per_month": 300, "visual_search_per_month": 100, "try_on_per_month": 30,
                   "wardrobe_items": 1_000, "analytics_export": 1, "ads_enabled": 0},
        "features": ["ad_free", "advanced_analytics", "verified_badge_eligible"],
    },
    {
        "code": "pro", "name": "Pro", "audience": "user", "is_default": False, "sort_order": 20,
        "description": "Unlimited AI stylist for power creators.",
        "price_monthly_paise": 69_900, "price_yearly_paise": 699_000, "trial_days": 0,
        "limits": {"ai_requests_per_month": None, "visual_search_per_month": None, "try_on_per_month": 150,
                   "wardrobe_items": None, "analytics_export": 1, "ads_enabled": 0},
        "features": ["ad_free", "advanced_analytics", "priority_support", "verified_badge_eligible"],
    },
    {
        "code": "brand_free", "name": "Brand Free", "audience": "brand", "is_default": True, "sort_order": 100,
        "description": "Set up your brand and run your first campaign.",
        "price_monthly_paise": 0, "price_yearly_paise": 0, "trial_days": 0,
        "limits": {"ai_requests_per_month": 20, "visual_search_per_month": 10, "try_on_per_month": 0,
                   "wardrobe_items": 100, "active_campaigns": 1, "creator_invites_per_month": 5,
                   "team_members": 1, "analytics_export": 0, "ads_enabled": 0},
        "features": [],
    },
    {
        "code": "brand_starter", "name": "Brand Starter", "audience": "brand", "is_default": False,
        "sort_order": 110, "description": "Grow with creators and sponsored posts.",
        "price_monthly_paise": 199_900, "price_yearly_paise": 1_999_000, "trial_days": 14,
        "limits": {"ai_requests_per_month": 200, "visual_search_per_month": 100, "try_on_per_month": 20,
                   "wardrobe_items": 500, "active_campaigns": 5, "creator_invites_per_month": 50,
                   "team_members": 3, "analytics_export": 1, "ads_enabled": 1},
        "features": ["advanced_analytics", "verified_badge_eligible"],
    },
    {
        "code": "brand_growth", "name": "Brand Growth", "audience": "brand", "is_default": False,
        "sort_order": 120, "description": "Scale campaigns, team and advertising.",
        "price_monthly_paise": 699_900, "price_yearly_paise": 6_999_000, "trial_days": 0,
        "limits": {"ai_requests_per_month": 1_000, "visual_search_per_month": 500, "try_on_per_month": 100,
                   "wardrobe_items": 2_000, "active_campaigns": 25, "creator_invites_per_month": 300,
                   "team_members": 10, "analytics_export": 1, "ads_enabled": 1},
        "features": ["advanced_analytics", "priority_support", "verified_badge_eligible", "custom_reports"],
    },
    {
        "code": "brand_enterprise", "name": "Enterprise", "audience": "brand", "is_default": False,
        "sort_order": 130, "description": "Custom limits, dedicated manager and API access. Contact sales.",
        "price_monthly_paise": 0, "price_yearly_paise": 0, "trial_days": 0,
        "limits": {"ai_requests_per_month": None, "visual_search_per_month": None, "try_on_per_month": None,
                   "wardrobe_items": None, "active_campaigns": None, "creator_invites_per_month": None,
                   "team_members": None, "analytics_export": 1, "ads_enabled": 1},
        "features": ["advanced_analytics", "priority_support", "verified_badge_eligible", "custom_reports",
                     "dedicated_manager", "api_access", "contact_sales"],
    },
]


@register_bootstrap_hook
async def seed_plans(session: AsyncSession) -> None:
    """Insert any missing default plan. Existing rows (possibly admin-edited) are left untouched."""
    await session.execute(
        pg_insert(SubscriptionPlan).values(DEFAULT_PLANS).on_conflict_do_nothing(index_elements=["code"])
    )
    await session.flush()
