"""Analytics: denormalised creator scores, platform daily rollups, creator/brand/admin dashboards and CSV export.

Scheduled jobs (see `app/tasks/jobs.py`), both idempotent and safe to rerun:

* `refresh_creator_metrics(session, now)` — one set-based UPDATE of `creator_profiles`:

  - `engagement_rate_bps` = (likes + comments + shares + saves) * 10000 / reach, over the creator's posts
    published (live, not hidden) in the last 30 days. Engagement comes from the post counters; reach is the
    sum of `post_daily_stats.unique_viewers` for those posts (per-day uniques, so a viewer returning on
    another day counts again). Without reach it falls back to followers * posts (average engagement per
    post over followers). Capped at 10000 (100%).
  - `avg_campaign_rating` = mean of brand-side `collaboration_reviews` about the creator (2 dp, NULL if none).
  - `completed_collaborations` = collaborations in status `completed`.
  - `quality_score` (0..100, rounded) =
        40 * min(engagement_rate_bps, 1000) / 1000        engagement, saturating at 10%
      + 30 * (avg_rating - 1) / 4                          brand ratings; a neutral 15 when unrated
      + 15 * min(completed_collaborations, 10) / 10        track record
      + 10 if verified                                     verification
      +  5 * min(posts_last_30d, 12) / 12                  posting consistency

* `aggregate_daily_metrics(session, now)` — recomputes yesterday's and today's (partial) values of every
  metric into `platform_daily_metrics` (UTC days). For each day the rows of those metrics are replaced, except
  `active_users`, which only ever grows (`GREATEST`) because "last seen" columns move forward over time.

Dashboards read live data scoped to the caller and are cached briefly in Redis (`analytics.cache_seconds`).
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import String, case, cast, delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, PaymentRequired
from app.core.logging import get_logger
from app.core.redis import get_redis
from app.core.security import utcnow
from app.db.models.ads import AdCampaign, AdClick, AdImpression
from app.db.models.affiliates import AffiliateCommission, AffiliateConversion, AffiliateLink, AffiliateProgram
from app.db.models.analytics import PlatformDailyMetric
from app.db.models.business import BrandFollow, BrandProfile, CreatorProfile
from app.db.models.commerce import Product, ProductClick
from app.db.models.follows import Follow
from app.db.models.identity import User, VerificationApplication
from app.db.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.db.models.marketplace import (
    Campaign,
    CampaignApplication,
    CampaignInvitation,
    Collaboration,
    CollaborationDeliverable,
)
from app.db.models.moderation import Dispute, Report, SupportTicket
from app.db.models.payments import Payment
from app.db.models.payouts import OPEN_PAYOUT_STATUSES, PayoutRequest
from app.db.models.social import Comment, Like, Post, PostDailyStat, PostProductTag
from app.db.models.subscriptions import LIVE_SUBSCRIPTION_STATUSES, Subscription, SubscriptionPlan
from app.schemas.analytics import AdminOverview, BrandDashboard, CreatorDashboard, Timeseries
from app.services import earnings as earnings_svc
from app.services import entitlements
from app.services import profiles as profiles_svc
from app.services.platform_settings import get_setting
from app.services.tenancy import require_brand_access

log = get_logger(__name__)

ENGAGEMENT_WINDOW = timedelta(days=30)
TOP_POSTS = 5
TOP_PRODUCTS = 5
TOP_SPONSORED = 10
BPS = 10_000
DEAD_CONVERSION = ("rejected", "reversed")
OPEN_COLLAB = ("awaiting_funding", "active", "in_review")
CAPTURED_PAYMENT = ("captured", "refunded", "partially_refunded")


# ---------------------------------------------------------------- helpers
def _midnight(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=UTC)


def _day(col: Any) -> Any:
    return func.date(func.timezone("UTC", col))


def _window(now: datetime, days: int) -> tuple[date, date, datetime, list[date]]:
    end = now.astimezone(UTC).date()
    start = end - timedelta(days=days - 1)
    return start, end, _midnight(start), [start + timedelta(days=i) for i in range(days)]


def _rate_bps(numerator: int, denominator: int) -> int:
    return min(BPS, numerator * BPS // denominator) if denominator > 0 else 0


async def _scalar(session: AsyncSession, stmt: Any) -> int:
    return int((await session.execute(stmt)).scalar_one() or 0)


async def _by_day(session: AsyncSession, stmt: Any) -> dict[date, tuple]:
    """Run a `SELECT day, v1, v2...` grouped query into {day: (v1, v2...)}."""
    return {r[0]: tuple(int(v or 0) for v in r[1:]) for r in (await session.execute(stmt)).all()}


async def _cache_get(key: str) -> Any:
    try:
        raw = await get_redis().get(key)
        return json.loads(raw) if raw else None
    except (RedisError, ValueError):
        return None


async def _cache_set(session: AsyncSession, key: str, value: Any) -> None:
    ttl = int(await get_setting(session, "analytics.cache_seconds"))
    if ttl <= 0:
        return
    try:
        await get_redis().set(key, json.dumps(value), ex=ttl)
    except RedisError:
        log.warning("analytics_cache_write_failed", key=key)


# ---------------------------------------------------------------- creator metrics (scheduled)
_CREATOR_METRICS_SQL = text("""
WITH recent AS (
    SELECT p.id, p.author_id, p.like_count + p.comment_count + p.share_count + p.save_count AS engagement
    FROM posts p JOIN creator_profiles c ON c.user_id = p.author_id
    WHERE p.status = 'published' AND p.deleted_at IS NULL AND p.hidden_reason IS NULL AND p.published_at >= :since
),
eng AS (SELECT author_id, count(*) AS n_posts, sum(engagement) AS engagement FROM recent GROUP BY author_id),
reach AS (
    SELECT r.author_id, sum(s.unique_viewers) AS reach
    FROM recent r JOIN post_daily_stats s ON s.post_id = r.id GROUP BY r.author_id
),
ratings AS (
    SELECT reviewee_id AS user_id, CAST(round(avg(rating), 2) AS numeric(3, 2)) AS avg_rating
    FROM collaboration_reviews WHERE reviewer_side = 'brand' GROUP BY reviewee_id
),
done AS (SELECT creator_id AS user_id, count(*) AS n FROM collaborations WHERE status = 'completed' GROUP BY creator_id),
calc AS (
    SELECT c.user_id, c.is_verified, ra.avg_rating, coalesce(d.n, 0) AS completed, coalesce(e.n_posts, 0) AS n_posts,
           LEAST(10000, CASE
               WHEN coalesce(r.reach, 0) > 0 THEN coalesce(e.engagement, 0) * 10000 / r.reach
               WHEN coalesce(up.followers_count, 0) > 0 AND coalesce(e.n_posts, 0) > 0
                   THEN coalesce(e.engagement, 0) * 10000 / (up.followers_count * e.n_posts)
               ELSE 0 END) AS er
    FROM creator_profiles c
    LEFT JOIN user_profiles up ON up.user_id = c.user_id
    LEFT JOIN eng e ON e.author_id = c.user_id
    LEFT JOIN reach r ON r.author_id = c.user_id
    LEFT JOIN ratings ra ON ra.user_id = c.user_id
    LEFT JOIN done d ON d.user_id = c.user_id
),
scored AS (
    SELECT user_id, CAST(floor(er) AS integer) AS er, avg_rating, CAST(completed AS integer) AS completed,
           CAST(LEAST(100, GREATEST(0, round(
               40.0 * LEAST(er, 1000) / 1000
             + CASE WHEN avg_rating IS NULL THEN 15 ELSE 30.0 * (avg_rating - 1) / 4 END
             + 15.0 * LEAST(completed, 10) / 10
             + CASE WHEN is_verified THEN 10 ELSE 0 END
             + 5.0 * LEAST(n_posts, 12) / 12))) AS integer) AS q
    FROM calc
)
UPDATE creator_profiles cp
SET engagement_rate_bps = s.er, avg_campaign_rating = s.avg_rating, completed_collaborations = s.completed,
    quality_score = s.q
FROM scored s
WHERE s.user_id = cp.user_id
  AND (cp.engagement_rate_bps, cp.avg_campaign_rating, cp.completed_collaborations, cp.quality_score)
      IS DISTINCT FROM (s.er, s.avg_rating, s.completed, s.q)
""")


async def refresh_creator_metrics(session: AsyncSession, now: datetime) -> dict[str, int]:
    result = await session.execute(_CREATOR_METRICS_SQL, {"since": now - ENGAGEMENT_WINDOW})
    await session.flush()
    return {"updated": int(result.rowcount or 0)}


# ---------------------------------------------------------------- platform daily rollups (scheduled)
# Each query yields (dimension, value) rows for the UTC day [:start, :end) (or :day for date columns).
# When a query returns no '' row, the overall total is the sum of its dimensions.
_IN_DAY = "{c} >= :start AND {c} < :end"
DAILY_METRIC_QUERIES: dict[str, str] = {
    "signups": f"SELECT account_type, count(*) FROM users WHERE {_IN_DAY.format(c='created_at')} GROUP BY account_type",
    "posts_published": f"SELECT '', count(*) FROM posts WHERE {_IN_DAY.format(c='published_at')} "
                       "AND status IN ('published', 'removed')",
    "comments": f"SELECT '', count(*) FROM comments WHERE {_IN_DAY.format(c='created_at')}",
    "follows": f"SELECT 'user', count(*) FROM follows WHERE {_IN_DAY.format(c='created_at')} AND status = 'accepted' "
               f"UNION ALL SELECT 'brand', count(*) FROM brand_follows WHERE {_IN_DAY.format(c='created_at')}",
    "product_clicks": "SELECT '', count(*) FILTER (WHERE NOT is_suspected_fraud) FROM product_clicks "
                      f"WHERE {_IN_DAY.format(c='created_at')} UNION ALL SELECT 'suspected_fraud', "
                      f"count(*) FILTER (WHERE is_suspected_fraud) FROM product_clicks WHERE {_IN_DAY.format(c='created_at')}",
    "affiliate_conversions": f"SELECT '', count(*) FROM affiliate_conversions WHERE {_IN_DAY.format(c='created_at')} "
                             "AND status NOT IN ('rejected', 'reversed')",
    "affiliate_commission_paise": "SELECT '', coalesce(sum(commission_paise), 0) FROM affiliate_conversions "
                                  f"WHERE {_IN_DAY.format(c='created_at')} AND status NOT IN ('rejected', 'reversed')",
    "ad_impressions": "SELECT '', count(*) FROM ad_impressions WHERE day = :day "
                      "UNION ALL SELECT 'billable', count(*) FROM ad_impressions WHERE day = :day AND billable",
    "ad_clicks": "SELECT '', count(*) FROM ad_clicks WHERE day = :day "
                 "UNION ALL SELECT 'billable', count(*) FROM ad_clicks WHERE day = :day AND billable",
    "ad_spend_paise": "SELECT '', coalesce(sum(e.amount_paise), 0) FROM ledger_entries e "
                      "JOIN ledger_transactions t ON t.id = e.transaction_id JOIN ledger_accounts a ON a.id = e.account_id "
                      "WHERE t.kind = 'ad_spend' AND a.code = 'ad_escrow' AND e.direction = 'debit' "
                      f"AND {_IN_DAY.format(c='e.created_at')}",
    "bookings": "SELECT '', count(*) FROM bookings b JOIN payments p ON p.id = b.payment_id "
                f"WHERE p.captured_at IS NOT NULL AND {_IN_DAY.format(c='b.created_at')}",
    "bookings_value_paise": "SELECT '', coalesce(sum(b.price_paise), 0) FROM bookings b JOIN payments p "
                            f"ON p.id = b.payment_id WHERE p.captured_at IS NOT NULL AND {_IN_DAY.format(c='b.created_at')}",
    "collaborations_funded": f"SELECT '', count(*) FROM collaborations WHERE {_IN_DAY.format(c='funded_at')}",
    "collaborations_funded_paise": "SELECT '', coalesce(sum(agreed_fee_paise + brand_fee_paise), 0) "
                                   f"FROM collaborations WHERE {_IN_DAY.format(c='funded_at')}",
    "revenue_paise": "SELECT substr(a.code, 9), coalesce(sum(CASE WHEN e.direction = 'credit' THEN e.amount_paise "
                     "ELSE -e.amount_paise END), 0) FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.account_id "
                     "WHERE a.code LIKE 'revenue:%' AND a.owner_user_id IS NULL AND a.currency = 'INR' "
                     f"AND {_IN_DAY.format(c='e.created_at')} GROUP BY a.code",
    "gmv_paise": f"SELECT purpose, coalesce(sum(amount_paise), 0) FROM payments WHERE {_IN_DAY.format(c='captured_at')} "
                 "GROUP BY purpose",
    "payouts_paid": f"SELECT '', count(*) FROM payout_requests WHERE status = 'paid' AND {_IN_DAY.format(c='paid_at')}",
    "payouts_paid_paise": "SELECT '', coalesce(sum(amount_paise), 0) FROM payout_requests WHERE status = 'paid' "
                          f"AND {_IN_DAY.format(c='paid_at')}",
    "subscriptions_started": "SELECT p.code, count(*) FROM subscriptions s JOIN subscription_plans p ON p.id = s.plan_id "
                             f"WHERE s.current_period_start IS NOT NULL AND {_IN_DAY.format(c='s.created_at')} GROUP BY p.code",
    "subscriptions_cancelled": "SELECT p.code, count(*) FROM subscriptions s JOIN subscription_plans p "
                               f"ON p.id = s.plan_id WHERE {_IN_DAY.format(c='s.cancelled_at')} GROUP BY p.code",
}
# Distinct users seen during the day: sessions created or last seen, or the user's last activity/login stamps.
_ACTIVE_USERS_SQL = (
    "SELECT '', count(*) FROM (SELECT user_id FROM user_sessions WHERE "
    f"({_IN_DAY.format(c='last_seen_at')}) OR ({_IN_DAY.format(c='created_at')}) "
    f"UNION SELECT id FROM users WHERE ({_IN_DAY.format(c='last_active_at')}) OR ({_IN_DAY.format(c='last_login_at')})) a"
)
METRICS = (*DAILY_METRIC_QUERIES, "active_users")


async def _metric_rows(session: AsyncSession, sql: str, params: dict[str, Any]) -> dict[str, int]:
    used = {k: v for k, v in params.items() if f":{k}" in sql}
    out: dict[str, int] = {}
    for dim, value in (await session.execute(text(sql), used)).all():
        out[str(dim or "")] = out.get(str(dim or ""), 0) + int(value or 0)
    if "" not in out:
        out[""] = sum(out.values())
    return out


async def aggregate_daily_metrics(session: AsyncSession, now: datetime) -> dict[str, Any]:
    today = now.astimezone(UTC).date()
    days = [today - timedelta(days=1), today]
    written = 0
    for day in days:
        params = {"start": _midnight(day), "end": _midnight(day + timedelta(days=1)), "day": day}
        rows: list[dict[str, Any]] = []
        for metric, sql in DAILY_METRIC_QUERIES.items():
            rows.extend({"day": day, "metric": metric, "dimension": dim, "value": v}
                        for dim, v in (await _metric_rows(session, sql, params)).items())
        await session.execute(delete(PlatformDailyMetric).where(
            PlatformDailyMetric.day == day, PlatformDailyMetric.metric.in_(list(DAILY_METRIC_QUERIES))))
        if rows:
            await session.execute(pg_insert(PlatformDailyMetric).values(rows))
        active = (await _metric_rows(session, _ACTIVE_USERS_SQL, params))[""]
        stmt = pg_insert(PlatformDailyMetric).values(day=day, metric="active_users", dimension="", value=active)
        await session.execute(stmt.on_conflict_do_update(
            index_elements=["day", "metric", "dimension"],
            set_={"value": func.greatest(PlatformDailyMetric.value, stmt.excluded.value), "updated_at": func.now()}))
        written += len(rows) + 1
    await session.flush()
    return {"days": [d.isoformat() for d in days], "rows": written}


# ---------------------------------------------------------------- creator dashboard
async def creator_dashboard(session: AsyncSession, user_id: int, days: int, now: datetime | None = None
                            ) -> dict[str, Any]:
    key = f"analytics:creator:{user_id}:{days}"
    cached = await _cache_get(key)
    if cached is not None:
        return cached
    now = now or utcnow()
    start, end, since, dates = _window(now, days)
    own_posts = select(Post.id).where(Post.author_id == user_id)

    fday = _day(Follow.created_at)
    follows = await _by_day(session, select(fday, func.count()).where(
        Follow.followee_id == user_id, Follow.status == "accepted", Follow.created_at >= since).group_by(fday))
    stats = await _by_day(session, select(
        PostDailyStat.day, func.sum(PostDailyStat.impressions), func.sum(PostDailyStat.unique_viewers),
        func.sum(PostDailyStat.saves), func.sum(PostDailyStat.shares), func.sum(PostDailyStat.profile_visits),
        func.sum(PostDailyStat.product_clicks),
    ).where(PostDailyStat.post_id.in_(own_posts), PostDailyStat.day >= start).group_by(PostDailyStat.day))
    lday = _day(Like.created_at)
    likes = await _by_day(session, select(lday, func.count()).where(
        Like.post_id.in_(own_posts), Like.user_id != user_id, Like.created_at >= since).group_by(lday))
    cday = _day(Comment.created_at)
    comments = await _by_day(session, select(cday, func.count()).where(
        Comment.post_id.in_(own_posts), Comment.author_id != user_id, Comment.deleted_at.is_(None),
        Comment.created_at >= since).group_by(cday))

    series = []
    for d in dates:
        imp, reach, saves, shares, visits, clicks = stats.get(d, (0, 0, 0, 0, 0, 0))
        lk, cm = likes.get(d, (0,))[0], comments.get(d, (0,))[0]
        series.append({"date": d, "impressions": imp, "reach": reach, "likes": lk, "comments": cm, "saves": saves,
                       "shares": shares, "profile_visits": visits, "product_clicks": clicks,
                       "engagement": lk + cm + saves + shares})
    totals = {k: sum(p[k] for p in series) for k in series[0] if k != "date"}
    totals["engagement_rate_bps"] = _rate_bps(totals["engagement"], totals["reach"])

    # Top posts by in-period engagement, then impressions.
    st = (select(PostDailyStat.post_id, func.sum(PostDailyStat.impressions).label("imp"),
                 func.sum(PostDailyStat.unique_viewers).label("reach"), func.sum(PostDailyStat.saves).label("saves"),
                 func.sum(PostDailyStat.shares).label("shares"))
          .where(PostDailyStat.post_id.in_(own_posts), PostDailyStat.day >= start)
          .group_by(PostDailyStat.post_id).subquery())
    lk_q = (select(Like.post_id, func.count().label("n")).where(
        Like.post_id.in_(own_posts), Like.user_id != user_id, Like.created_at >= since).group_by(Like.post_id).subquery())
    cm_q = (select(Comment.post_id, func.count().label("n")).where(
        Comment.post_id.in_(own_posts), Comment.author_id != user_id, Comment.deleted_at.is_(None),
        Comment.created_at >= since).group_by(Comment.post_id).subquery())
    c = func.coalesce
    eng = c(lk_q.c.n, 0) + c(cm_q.c.n, 0) + c(st.c.saves, 0) + c(st.c.shares, 0)
    top_rows = (await session.execute(
        select(Post.id, Post.caption, Post.published_at, c(st.c.imp, 0), c(st.c.reach, 0), c(lk_q.c.n, 0),
               c(cm_q.c.n, 0), c(st.c.saves, 0), c(st.c.shares, 0), eng)
        .outerjoin(st, st.c.post_id == Post.id).outerjoin(lk_q, lk_q.c.post_id == Post.id)
        .outerjoin(cm_q, cm_q.c.post_id == Post.id)
        .where(Post.author_id == user_id, Post.deleted_at.is_(None), Post.status == "published")
        .order_by(eng.desc(), c(st.c.imp, 0).desc(), Post.id.desc()).limit(TOP_POSTS)
    )).all()
    top_posts = [{"id": r[0], "caption": r[1], "published_at": r[2], "impressions": int(r[3]), "reach": int(r[4]),
                  "likes": int(r[5]), "comments": int(r[6]), "saves": int(r[7]), "shares": int(r[8]),
                  "engagement": int(r[9])} for r in top_rows]

    aff_clicks = await _scalar(session, select(func.count()).select_from(ProductClick)
                               .join(AffiliateLink, AffiliateLink.id == ProductClick.affiliate_link_id)
                               .where(AffiliateLink.creator_id == user_id, ProductClick.created_at >= since,
                                      ProductClick.is_suspected_fraud.is_(False)))
    conv_n, conv_sales = (await session.execute(
        select(func.count(), c(func.sum(AffiliateConversion.order_amount_paise), 0)).where(
            AffiliateConversion.creator_id == user_id, AffiliateConversion.created_at >= since,
            AffiliateConversion.status.notin_(DEAD_CONVERSION)))).one()
    commission = await _scalar(session, select(c(func.sum(AffiliateCommission.creator_amount_paise), 0)).where(
        AffiliateCommission.creator_id == user_id, AffiliateCommission.created_at >= since,
        AffiliateCommission.status != "reversed"))

    applications = await _scalar(session, select(func.count()).select_from(CampaignApplication).where(
        CampaignApplication.creator_id == user_id, CampaignApplication.created_at >= since))
    invitations = await _scalar(session, select(func.count()).select_from(CampaignInvitation).where(
        CampaignInvitation.creator_id == user_id, CampaignInvitation.created_at >= since))
    active = await _scalar(session, select(func.count()).select_from(Collaboration).where(
        Collaboration.creator_id == user_id, Collaboration.status.in_(OPEN_COLLAB)))
    done_n, done_paise = (await session.execute(
        select(func.count(), c(func.sum(Collaboration.agreed_fee_paise - Collaboration.creator_fee_paise), 0)).where(
            Collaboration.creator_id == user_id, Collaboration.status == "completed",
            Collaboration.completed_at >= since))).one()

    profile = await profiles_svc.analytics(session, user_id)
    cp = await session.get(CreatorProfile, user_id)
    out = CreatorDashboard(
        days=days, start=start, end=end, generated_at=now,
        followers={"total": profile["followers_count"], "new_in_period": sum(v[0] for v in follows.values()),
                   "growth": [{"date": d, "new_followers": follows.get(d, (0,))[0]} for d in dates]},
        content={"totals": totals, "series": series},
        top_posts=top_posts,
        earnings=await earnings_svc.wallet_summary(session, user_id),
        affiliate={"clicks": aff_clicks, "conversions": int(conv_n), "attributed_sales_paise": int(conv_sales),
                   "commission_paise": commission},
        collaborations={"applications": applications, "invitations": invitations, "active_collaborations": active,
                        "completed_in_period": int(done_n), "earnings_in_period_paise": int(done_paise)},
        profile={k: profile[k] for k in ("profile_views", "followers_count", "following_count")},
        scores=None if cp is None else {
            "engagement_rate_bps": cp.engagement_rate_bps, "completed_collaborations": cp.completed_collaborations,
            "avg_campaign_rating": float(cp.avg_campaign_rating) if cp.avg_campaign_rating is not None else None,
            "quality_score": cp.quality_score},
    ).model_dump(mode="json")
    await _cache_set(session, key, out)
    return out


# ---------------------------------------------------------------- brand dashboard
async def brand_dashboard(session: AsyncSession, user_id: int, brand_id: int, days: int,
                          now: datetime | None = None) -> dict[str, Any]:
    brand = await require_brand_access(session, user_id, brand_id, min_role="analyst")
    key = f"analytics:brand:{brand_id}:{user_id}:{days}"
    cached = await _cache_get(key)
    if cached is not None:
        return cached
    now = now or utcnow()
    start, end, since, dates = _window(now, days)
    c = func.coalesce
    brand_products = select(Product.id).where(Product.brand_id == brand_id)

    bday = _day(BrandFollow.created_at)
    follows = await _by_day(session, select(bday, func.count()).where(
        BrandFollow.brand_id == brand_id, BrandFollow.created_at >= since).group_by(bday))

    clicks_ok = [ProductClick.created_at >= since, ProductClick.is_suspected_fraud.is_(False)]
    pday = _day(ProductClick.created_at)
    clicks = await _by_day(session, select(pday, func.count()).where(
        ProductClick.product_id.in_(brand_products), *clicks_ok).group_by(pday))
    tagged_impressions = await _scalar(session, select(c(func.sum(PostDailyStat.impressions), 0)).where(
        PostDailyStat.day >= start, PostDailyStat.post_id.in_(
            select(PostProductTag.post_id).where(PostProductTag.product_id.in_(brand_products)))))

    conv_filter = [
        or_(AffiliateConversion.product_id.in_(brand_products),
            AffiliateConversion.program_id.in_(select(AffiliateProgram.id).where(AffiliateProgram.brand_id == brand_id))),
        AffiliateConversion.created_at >= since, AffiliateConversion.status.notin_(DEAD_CONVERSION),
    ]
    vday = _day(AffiliateConversion.created_at)
    conversions = await _by_day(session, select(vday, func.count(), c(func.sum(AffiliateConversion.order_amount_paise), 0))
                                .where(*conv_filter).group_by(vday))
    commission = await _scalar(session, select(c(func.sum(AffiliateConversion.commission_paise), 0)).where(*conv_filter))

    pc = (select(ProductClick.product_id, func.count().label("n")).where(
        ProductClick.product_id.in_(brand_products), *clicks_ok).group_by(ProductClick.product_id).subquery())
    pv = (select(AffiliateConversion.product_id, func.count().label("n"),
                 func.sum(AffiliateConversion.order_amount_paise).label("sales"))
          .where(*conv_filter).group_by(AffiliateConversion.product_id).subquery())
    top_rows = (await session.execute(
        select(Product.id, Product.name, c(pc.c.n, 0), c(pv.c.n, 0), c(pv.c.sales, 0))
        .outerjoin(pc, pc.c.product_id == Product.id).outerjoin(pv, pv.c.product_id == Product.id)
        .where(Product.brand_id == brand_id, or_(pc.c.n > 0, pv.c.n > 0))
        .order_by(c(pc.c.n, 0).desc(), c(pv.c.n, 0).desc(), Product.id.desc()).limit(TOP_PRODUCTS)
    )).all()

    campaign_ids = select(Campaign.id).where(Campaign.brand_id == brand_id)
    active_campaigns = await _scalar(session, select(func.count()).select_from(Campaign).where(
        Campaign.brand_id == brand_id, Campaign.deleted_at.is_(None), Campaign.status == "published"))
    apps, apps_ok = (await session.execute(select(
        func.count(), func.count().filter(CampaignApplication.status == "accepted"))
        .where(CampaignApplication.campaign_id.in_(campaign_ids), CampaignApplication.created_at >= since))).one()
    invs, invs_ok = (await session.execute(select(
        func.count(), func.count().filter(CampaignInvitation.status == "accepted"))
        .where(CampaignInvitation.campaign_id.in_(campaign_ids), CampaignInvitation.created_at >= since))).one()
    collabs, funded, completed = (await session.execute(select(
        func.count().filter(Collaboration.created_at >= since), func.count().filter(Collaboration.funded_at >= since),
        func.count().filter(Collaboration.completed_at >= since)).where(Collaboration.brand_id == brand_id))).one()
    deliv_sub, deliv_ok = (await session.execute(select(
        func.count().filter(CollaborationDeliverable.submitted_at >= since),
        func.count().filter(CollaborationDeliverable.status == "approved", CollaborationDeliverable.reviewed_at >= since))
        .join(Collaboration, Collaboration.id == CollaborationDeliverable.collaboration_id)
        .where(Collaboration.brand_id == brand_id))).one()

    ad_ids = select(AdCampaign.id).where(AdCampaign.brand_id == brand_id)
    ad_imps = await _by_day(session, select(AdImpression.day, func.count(), func.count().filter(AdImpression.billable))
                            .where(AdImpression.campaign_id.in_(ad_ids), AdImpression.day >= start)
                            .group_by(AdImpression.day))
    ad_clicks = await _by_day(session, select(AdClick.day, func.count()).where(
        AdClick.campaign_id.in_(ad_ids), AdClick.day >= start).group_by(AdClick.day))
    sday = _day(LedgerEntry.created_at)
    ad_spend = await _by_day(session, select(sday, func.sum(LedgerEntry.amount_paise))
                             .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
                             .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
                             .where(LedgerTransaction.kind == "ad_spend", LedgerTransaction.reference_type == "ad_campaign",
                                    LedgerTransaction.reference_id.in_(
                                        select(cast(AdCampaign.id, String)).where(AdCampaign.brand_id == brand_id)),
                                    LedgerAccount.code == "ad_escrow", LedgerEntry.direction == "debit",
                                    LedgerEntry.created_at >= since)
                             .group_by(sday))

    sp_stats = (select(PostDailyStat.post_id, func.sum(PostDailyStat.impressions).label("imp"),
                       func.sum(PostDailyStat.unique_viewers).label("reach"))
                .where(PostDailyStat.day >= start).group_by(PostDailyStat.post_id).subquery())
    sponsored_where = [Post.sponsor_brand_id == brand_id, Post.deleted_at.is_(None), Post.status == "published"]
    sp_eng = Post.like_count + Post.comment_count + Post.save_count + Post.share_count
    sp_n, sp_imp, sp_reach, sp_engagement = (await session.execute(
        select(func.count(), c(func.sum(sp_stats.c.imp), 0), c(func.sum(sp_stats.c.reach), 0), c(func.sum(sp_eng), 0))
        .outerjoin(sp_stats, sp_stats.c.post_id == Post.id).where(*sponsored_where))).one()
    sp_rows = (await session.execute(
        select(Post.id, Post.author_id, Post.caption, Post.published_at, c(sp_stats.c.imp, 0), c(sp_stats.c.reach, 0),
               Post.like_count, Post.comment_count, Post.save_count, Post.share_count)
        .outerjoin(sp_stats, sp_stats.c.post_id == Post.id).where(*sponsored_where)
        .order_by(c(sp_stats.c.imp, 0).desc(), Post.id.desc()).limit(TOP_SPONSORED))).all()

    series = []
    for d in dates:
        conv = conversions.get(d, (0, 0))
        imps = ad_imps.get(d, (0, 0))
        series.append({"date": d, "new_followers": follows.get(d, (0,))[0], "product_clicks": clicks.get(d, (0,))[0],
                       "conversions": conv[0], "attributed_sales_paise": conv[1], "ad_impressions": imps[0],
                       "ad_clicks": ad_clicks.get(d, (0,))[0], "ad_spend_paise": ad_spend.get(d, (0,))[0]})
    total_imps = sum(p["ad_impressions"] for p in series)
    total_ad_clicks = sum(p["ad_clicks"] for p in series)
    out = BrandDashboard(
        brand_id=brand.id, days=days, start=start, end=end, generated_at=now,
        followers={"total": brand.followers_count, "new_in_period": sum(p["new_followers"] for p in series),
                   "growth": [{"date": p["date"], "new_followers": p["new_followers"]} for p in series]},
        products={"tagged_post_impressions": tagged_impressions, "clicks": sum(p["product_clicks"] for p in series),
                  "top_products": [{"id": r[0], "name": r[1], "clicks": int(r[2]), "conversions": int(r[3]),
                                    "attributed_sales_paise": int(r[4])} for r in top_rows]},
        affiliate={"conversions": sum(p["conversions"] for p in series),
                   "attributed_sales_paise": sum(p["attributed_sales_paise"] for p in series),
                   "commission_paise": commission},
        campaigns={"active_campaigns": active_campaigns, "applications": int(apps), "applications_accepted": int(apps_ok),
                   "invitations": int(invs), "invitations_accepted": int(invs_ok), "collaborations": int(collabs),
                   "collaborations_funded": int(funded), "collaborations_completed": int(completed),
                   "deliverables_submitted": int(deliv_sub), "deliverables_approved": int(deliv_ok)},
        ads={"impressions": total_imps, "billable_impressions": sum(v[1] for v in ad_imps.values()),
             "clicks": total_ad_clicks, "ctr_bps": _rate_bps(total_ad_clicks, total_imps),
             "spend_paise": sum(p["ad_spend_paise"] for p in series)},
        sponsored={"posts": int(sp_n), "impressions": int(sp_imp), "reach": int(sp_reach),
                   "engagement": int(sp_engagement), "engagement_rate_bps": _rate_bps(int(sp_engagement), int(sp_reach)),
                   "top": [{"id": r[0], "author_id": r[1], "caption": r[2], "published_at": r[3], "impressions": int(r[4]),
                            "reach": int(r[5]), "likes": r[6], "comments": r[7], "saves": r[8], "shares": r[9]}
                           for r in sp_rows]},
        series=series,
    ).model_dump(mode="json")
    await _cache_set(session, key, out)
    return out


# ---------------------------------------------------------------- CSV export
async def require_export(session: AsyncSession, plan_user_id: int) -> None:
    """`analytics_export` is a 0/1 plan flag (None = unlimited, i.e. included)."""
    allowed = await entitlements.get_limit(session, plan_user_id, "analytics_export")
    if allowed is not None and allowed < 1:
        raise PaymentRequired("Analytics export is not included in your plan. Upgrade to export.",
                              code="plan_limit_reached", details={"feature": "analytics_export"})


async def creator_export(session: AsyncSession, user_id: int, days: int) -> tuple[str, Iterator[str]]:
    await require_export(session, user_id)
    data = await creator_dashboard(session, user_id, days)
    growth = {g["date"]: g["new_followers"] for g in data["followers"]["growth"]}
    cols = ["date", "new_followers", "impressions", "reach", "likes", "comments", "saves", "shares",
            "profile_visits", "product_clicks", "engagement"]
    rows = [{**p, "new_followers": growth.get(p["date"], 0)} for p in data["content"]["series"]]
    return f"creator-{user_id}-{data['start']}-{data['end']}.csv", _csv(cols, rows)


async def brand_export(session: AsyncSession, user_id: int, brand_id: int, days: int) -> tuple[str, Iterator[str]]:
    brand = await require_brand_access(session, user_id, brand_id, min_role="analyst")
    await require_export(session, brand.owner_user_id)
    data = await brand_dashboard(session, user_id, brand_id, days)
    cols = ["date", "new_followers", "product_clicks", "conversions", "attributed_sales_paise", "ad_impressions",
            "ad_clicks", "ad_spend_paise"]
    return f"brand-{brand_id}-{data['start']}-{data['end']}.csv", _csv(cols, data["series"])


def _csv(cols: list[str], rows: list[dict[str, Any]]) -> Iterator[str]:
    def _line(values: list[Any]) -> str:
        buf = io.StringIO()
        csv.writer(buf).writerow(values)
        return buf.getvalue()

    yield _line(cols)
    for r in rows:
        yield _line([r.get(col, "") for col in cols])


# ---------------------------------------------------------------- admin
async def _count_delta(session: AsyncSession, ts: Any, now: datetime, *where: Any, join: Any = None) -> dict[str, int]:
    def between(a: int, b: int) -> Any:
        return func.count().filter(ts >= now - timedelta(days=a), ts < now - timedelta(days=b))

    stmt = select(func.count(), between(7, 0), between(14, 7), between(30, 0), between(60, 30)).select_from(join)
    total, n7, p7, n30, p30 = (await session.execute(stmt.where(*where))).one()
    return {"total": total, "new_7d": n7, "new_30d": n30, "delta_7d": n7 - p7, "delta_30d": n30 - p30}


async def admin_overview(session: AsyncSession, now: datetime | None = None) -> dict[str, Any]:
    key = "analytics:admin:overview"
    cached = await _cache_get(key)
    if cached is not None:
        return cached
    now = now or utcnow()
    month = now - timedelta(days=30)
    c = func.coalesce

    users = await _count_delta(session, User.created_at, now, User.deleted_at.is_(None), join=User)
    creators = await _count_delta(session, CreatorProfile.created_at, now, User.deleted_at.is_(None),
                                  join=CreatorProfile.__table__.join(User.__table__, User.id == CreatorProfile.user_id))
    brands = await _count_delta(session, BrandProfile.created_at, now, BrandProfile.deleted_at.is_(None), join=BrandProfile)
    posts = await _count_delta(session, Post.published_at, now, Post.deleted_at.is_(None), Post.status == "published",
                               join=Post)

    signed_amt = case((LedgerEntry.direction == "credit", LedgerEntry.amount_paise), else_=-LedgerEntry.amount_paise)
    rev_rows = (await session.execute(
        select(LedgerAccount.code, c(func.sum(signed_amt), 0), c(func.sum(signed_amt).filter(LedgerEntry.created_at >= month), 0))
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(LedgerAccount.code.like("revenue:%"), LedgerAccount.owner_user_id.is_(None), LedgerAccount.currency == "INR")
        .group_by(LedgerAccount.code))).all()
    revenue = {code.split(":", 1)[1]: {"all_time_paise": int(a), "last_30d_paise": int(m)} for code, a, m in rev_rows}

    gmv_all, gmv_30 = (await session.execute(select(
        c(func.sum(Payment.amount_paise), 0), c(func.sum(Payment.amount_paise).filter(Payment.captured_at >= month), 0))
        .where(Payment.captured_at.is_not(None), Payment.status.in_(CAPTURED_PAYMENT)))).one()

    pend_n, pend_amt, paid_n, paid_amt, paid_30 = (await session.execute(select(
        func.count().filter(PayoutRequest.status.in_(OPEN_PAYOUT_STATUSES)),
        c(func.sum(PayoutRequest.amount_paise).filter(PayoutRequest.status.in_(OPEN_PAYOUT_STATUSES)), 0),
        func.count().filter(PayoutRequest.status == "paid"),
        c(func.sum(PayoutRequest.amount_paise).filter(PayoutRequest.status == "paid"), 0),
        c(func.sum(PayoutRequest.amount_paise).filter(PayoutRequest.status == "paid", PayoutRequest.paid_at >= month), 0),
    ))).one()

    queues = {
        "open_reports": await _scalar(session, select(func.count()).select_from(Report)
                                      .where(Report.status.in_(("open", "reviewing")))),
        "pending_verifications": await _scalar(session, select(func.count()).select_from(VerificationApplication)
                                               .where(VerificationApplication.status == "pending")),
        "open_disputes": await _scalar(session, select(func.count()).select_from(Dispute)
                                       .where(Dispute.status.in_(("open", "under_review")))),
        "open_tickets": await _scalar(session, select(func.count()).select_from(SupportTicket)
                                      .where(SupportTicket.status.in_(("open", "pending")))),
    }
    subs = (await session.execute(
        select(SubscriptionPlan.code, func.count()).join(Subscription, Subscription.plan_id == SubscriptionPlan.id)
        .where(Subscription.status.in_(LIVE_SUBSCRIPTION_STATUSES)).group_by(SubscriptionPlan.code))).all()

    out = AdminOverview(
        users=users, creators=creators, brands=brands, posts=posts, generated_at=now,
        revenue_by_source=revenue,
        revenue_total={"all_time_paise": sum(v["all_time_paise"] for v in revenue.values()),
                       "last_30d_paise": sum(v["last_30d_paise"] for v in revenue.values())},
        gmv={"all_time_paise": int(gmv_all), "last_30d_paise": int(gmv_30)},
        payouts={"pending_count": pend_n, "pending_paise": int(pend_amt), "paid_count": paid_n,
                 "paid_paise": int(paid_amt), "paid_30d_paise": int(paid_30)},
        queues=queues,
        active_subscriptions_by_plan={code: int(n) for code, n in subs},
    ).model_dump(mode="json")
    await _cache_set(session, key, out)
    return out


async def timeseries(session: AsyncSession, metric: str, dimension: str, days: int,
                     now: datetime | None = None) -> dict[str, Any]:
    if metric not in METRICS:
        raise BadRequest("Unknown metric", code="unknown_metric", details={"metrics": sorted(METRICS)})
    start, _, _, dates = _window(now or utcnow(), days)
    rows = dict((await session.execute(
        select(PlatformDailyMetric.day, PlatformDailyMetric.value).where(
            PlatformDailyMetric.metric == metric, PlatformDailyMetric.dimension == dimension,
            PlatformDailyMetric.day >= start))).all())
    points = [{"date": d, "value": int(rows.get(d, 0))} for d in dates]
    return Timeseries(metric=metric, dimension=dimension, days=days, total=sum(p["value"] for p in points),
                      points=points).model_dump()
