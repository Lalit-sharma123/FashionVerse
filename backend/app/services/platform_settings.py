"""Runtime platform configuration. Values live in `platform_settings`; these are only defaults
used until an admin overrides them. Business logic must read fees/limits through `get_setting`,
never hardcode them."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest
from app.db.models.platform import PlatformSetting

# Rates are in basis points (1 bp = 0.01%). Money in paise.
DEFAULT_SETTINGS: dict[str, tuple[Any, str]] = {
    "campaign.service_fee_bps": (1000, "Platform fee charged to brands on collaboration value"),
    "campaign.creator_fee_bps": (0, "Platform fee deducted from creator collaboration payouts"),
    "campaign.max_revisions": (2, "Revision requests a brand may make per collaboration deliverable"),
    "campaign.invitation_expiry_days": (14, "Days before an unanswered campaign invitation expires"),
    "stylist.commission_bps": (1500, "Platform commission on completed stylist bookings"),
    "affiliate.default_creator_share_bps": (7000, "Creator share of affiliate commission when no rule matches"),
    "affiliate.click_dedupe_seconds": (1800, "Clicks from the same visitor on a link within this window count once"),
    "affiliate.max_clicks_per_ip_per_hour": (30, "Clicks above this per IP per hour are flagged as fraud"),
    "affiliate.return_window_days": (30, "Days after an order before a commission can be approved"),
    "products.trending_window_days": (7, "Look-back window (days) for trending products"),
    "payout.minimum_paise": (50_000, "Minimum payout amount (paise)"),
    "payout.hold_days": (7, "Days earnings stay pending before becoming withdrawable"),
    "booking.free_cancellation_hours": (24, "Cancellations at least this many hours before start get a full refund"),
    "booking.late_cancellation_refund_bps": (5000, "Refund share for late cancellations"),
    "booking.min_notice_hours": (12, "Minimum hours between booking time and session start"),
    "booking.max_advance_days": (90, "How far ahead customers can book a stylist"),
    "booking.hold_minutes": (15, "Minutes an unpaid booking holds its slot"),
    "booking.auto_complete_hours": (48, "Hours after a session ends before an unconfirmed booking auto-completes"),
    "booking.no_show_grace_minutes": (15, "Minutes after start before a stylist may mark a customer no-show"),
    "booking.dispute_window_days": (7, "Days after a session ends during which a booking can be disputed"),
    "messaging.messages_per_minute": (30, "Messages a user may send per minute"),
    "messaging.edit_window_minutes": (15, "Minutes after sending during which a message can be edited"),
    "messaging.max_group_members": (50, "Maximum members in a group conversation"),
    "ai.credit_price_paise": (500, "Price of one AI credit"),
    "ai.credit_costs": ({"chat": 1, "outfit_generate": 2, "outfit_analyze": 2, "visual_search": 1,
                        "try_on": 10, "classify": 0}, "AI credits charged per operation"),
    "ai.rate_limit_per_minute": (20, "AI requests allowed per user per minute"),
    "ai.cache_ttl_seconds": (3600, "Seconds deterministic AI results are cached (cache hits are free)"),
    "ai.try_on_retention_days": (30, "Days virtual try-on results are kept before deletion"),
    "ai.style_profile_ttl_hours": (24, "Hours a computed personal style profile is reused"),
    "ai.duplicate_threshold": (0.95, "Embedding cosine similarity at which wardrobe items are flagged duplicates"),
    "ads.min_daily_budget_paise": (50_000, "Minimum daily budget for ad campaigns"),
    "ads.cpm_paise": (15_000, "Default price per 1000 sponsored impressions"),
    "battles.max_votes_per_hour": (60, "Battle votes per user per hour"),
    "battles.max_duration_hours": (168, "Longest a style battle may run once accepted"),
    "battles.pending_expiry_hours": (72, "Unanswered battle invitations are cancelled after this many hours"),
    "challenges.max_votes_per_user": (3, "Votes one user may cast across entries of a single challenge"),
    "votes.min_account_age_hours": (24, "Accounts younger than this cast votes that are recorded but not counted"),
    "gamification.points": ({"post": 10, "comment": 2, "battle_win": 50, "challenge_entry": 15,
                             "daily_streak": 5, "battle_vote": 1, "challenge_winner": 30, "community_thread": 5,
                             "community_comment": 1}, "Points awarded per action (challenge_winner is multiplied "
                                                      "by 3/2/1 for places 1/2/3)"),
    "feed.weights": ({"follow": 3.0, "interest": 2.0, "engagement": 1.0, "freshness": 2.5,
                      "quality": 1.0, "new_creator_boost": 0.8}, "For-You feed scoring weights"),
    "feed.config": ({"snapshot_ttl_seconds": 600, "max_candidates": 500, "max_consecutive_per_author": 2,
                     "max_per_author_per_page": 3, "page_size": 20, "sponsored_first_slot": 4,
                     "sponsored_every": 8, "new_creator_days": 30, "new_creator_max_followers": 500,
                     "interest_half_life_days": 14, "seen_penalty": 0.5},
                    "For-You candidate generation, diversity, sponsored slot and interest-decay parameters"),
    "feed.trending": ({"window_hours": 72, "gravity": 1.5, "like": 1.0, "comment": 2.0, "save": 3.0,
                       "share": 4.0, "repost": 3.0}, "Trending score: weighted engagement / (hours+2)^gravity"),
    "social.limits": ({"max_media_per_post": 10, "max_hashtags_per_post": 30, "max_mentions_per_text": 20,
                       "max_user_tags": 20, "max_product_tags": 20, "posts_per_hour": 30,
                       "comments_per_minute": 20, "likes_per_minute": 120, "shares_per_minute": 60,
                       "uploads_per_hour": 120, "stat_events_per_minute": 600}, "Post content limits and engagement rate limits"),
    "announcement": (None, "Platform-wide announcement banner"),
    "moderation.auto_hide_threshold": (5, "Distinct open reports that auto-hide content pending review (0 = off)"),
    "featured.categories": (["Streetwear", "Ethnic Wear", "Minimalist", "Sustainable"], "Featured categories"),
    "auth.max_failed_logins": (5, "Failed logins before temporary lockout"),
    "auth.lockout_minutes": (15, "Lockout duration after too many failed logins"),
    "social.follows_per_hour": (200, "Follow actions a user may perform per hour"),
    "profile.view_dedupe_seconds": (1800, "Repeat profile views by the same viewer within this window count once"),
    "verification.max_documents": (10, "Maximum documents attached to one verification application"),
    "privacy.exports_per_day": (5, "Personal data exports a user may request per day"),
    # --- billing / subscriptions / ads (module H)
    "tax.gst_bps": (1800, "GST rate; platform prices are GST-inclusive and split into taxable value + tax"),
    "billing.seller": ({"legal_name": "FashionVerse", "gstin": "", "address": "", "state_code": "",
                        "sac_code": "998439"}, "Seller details printed on tax invoices"),
    "subscription.renewal_notice_days": (3, "Days before period end to raise the renewal payment and notify"),
    "subscription.grace_days": (5, "Days a past-due subscription keeps access before it expires"),
    "ai.credit_packs": ([{"code": "small", "credits": 50, "price_paise": 19900},
                        {"code": "medium", "credits": 150, "price_paise": 49900},
                        {"code": "large", "credits": 500, "price_paise": 149900}], "Purchasable AI credit packs"),
    "ads.impression_dedupe_seconds": (3600, "Repeat impressions/clicks of a creative by one viewer within this "
                                            "window are not billed"),
    "enterprise.inquiries_per_hour": (5, "Enterprise inquiries accepted per IP per hour"),
    # --- analytics & search
    "search.requests_per_minute": (60, "Global search requests allowed per user (or IP when signed out) per minute"),
    "analytics.cache_seconds": (120, "How long creator/brand/admin dashboard responses are cached"),
}


async def get_setting(session: AsyncSession, key: str) -> Any:
    row = (await session.execute(select(PlatformSetting.value).where(PlatformSetting.key == key))).first()
    if row is not None:
        return row[0]
    if key in DEFAULT_SETTINGS:
        return DEFAULT_SETTINGS[key][0]
    raise KeyError(key)


async def get_all_settings(session: AsyncSession) -> dict[str, Any]:
    values = {k: v for k, (v, _) in DEFAULT_SETTINGS.items()}
    for key, value in (await session.execute(select(PlatformSetting.key, PlatformSetting.value))).all():
        values[key] = value
    return values


async def set_setting(session: AsyncSession, key: str, value: Any, *, updated_by_id: int | None) -> Any:
    """Returns the previous value. Only known keys are accepted, and type must match the default."""
    if key not in DEFAULT_SETTINGS:
        raise BadRequest(f"Unknown setting '{key}'")
    default = DEFAULT_SETTINGS[key][0]
    if default is not None and value is not None and type(value) is not type(default):
        if not (isinstance(default, float) and isinstance(value, int)):
            raise BadRequest(f"Setting '{key}' must be of type {type(default).__name__}")
    if isinstance(value, int) and key.endswith("_bps") and not 0 <= value <= 10_000:
        raise BadRequest("Basis-point values must be between 0 and 10000")
    row = (await session.execute(select(PlatformSetting).where(PlatformSetting.key == key))).scalar_one_or_none()
    previous = row.value if row else default
    if row is None:
        session.add(PlatformSetting(key=key, value=value, description=DEFAULT_SETTINGS[key][1],
                                    updated_by_id=updated_by_id))
    else:
        row.value = value
        row.updated_by_id = updated_by_id
    await session.flush()
    return previous


def apply_bps(amount_paise: int, bps: int) -> int:
    """Integer-safe percentage (round half up)."""
    return (amount_paise * bps + 5_000) // 10_000
