"""Analytics dashboards (creator, brand, admin) and global search responses."""

from __future__ import annotations

from datetime import date, datetime

from app.schemas.common import Schema
from app.schemas.communities import CommunityOut
from app.schemas.earnings import EarningsOut
from app.schemas.social import HashtagOut, PostOut


# ---------------------------------------------------------------- creator dashboard
class FollowerPoint(Schema):
    date: date
    new_followers: int


class ContentPoint(Schema):
    date: date
    impressions: int
    reach: int
    likes: int
    comments: int
    saves: int
    shares: int
    profile_visits: int
    product_clicks: int
    engagement: int


class ContentTotals(Schema):
    impressions: int
    reach: int
    likes: int
    comments: int
    saves: int
    shares: int
    profile_visits: int
    product_clicks: int
    engagement: int
    engagement_rate_bps: int


class TopPost(Schema):
    id: int
    caption: str | None
    published_at: datetime | None
    impressions: int
    reach: int
    likes: int
    comments: int
    saves: int
    shares: int
    engagement: int


class FollowersBlock(Schema):
    total: int
    new_in_period: int
    growth: list[FollowerPoint]


class ContentBlock(Schema):
    totals: ContentTotals
    series: list[ContentPoint]


class AffiliateBlock(Schema):
    clicks: int
    conversions: int
    attributed_sales_paise: int
    commission_paise: int


class CreatorCollabBlock(Schema):
    applications: int
    invitations: int
    active_collaborations: int
    completed_in_period: int
    earnings_in_period_paise: int


class ProfileBlock(Schema):
    profile_views: int
    followers_count: int
    following_count: int


class CreatorScores(Schema):
    engagement_rate_bps: int
    avg_campaign_rating: float | None
    completed_collaborations: int
    quality_score: int


class CreatorDashboard(Schema):
    days: int
    start: date
    end: date
    followers: FollowersBlock
    content: ContentBlock
    top_posts: list[TopPost]
    earnings: EarningsOut
    affiliate: AffiliateBlock
    collaborations: CreatorCollabBlock
    profile: ProfileBlock
    scores: CreatorScores | None = None
    generated_at: datetime


# ---------------------------------------------------------------- brand dashboard
class BrandPoint(Schema):
    date: date
    new_followers: int
    product_clicks: int
    conversions: int
    attributed_sales_paise: int
    ad_impressions: int
    ad_clicks: int
    ad_spend_paise: int


class TopProduct(Schema):
    id: int
    name: str
    clicks: int
    conversions: int
    attributed_sales_paise: int


class BrandProductsBlock(Schema):
    tagged_post_impressions: int  # impressions of posts tagging the brand's products (no product-page view log)
    clicks: int
    top_products: list[TopProduct]


class BrandAffiliateBlock(Schema):
    conversions: int
    attributed_sales_paise: int
    commission_paise: int


class CampaignFunnel(Schema):
    active_campaigns: int
    applications: int
    applications_accepted: int
    invitations: int
    invitations_accepted: int
    collaborations: int
    collaborations_funded: int
    collaborations_completed: int
    deliverables_submitted: int
    deliverables_approved: int


class AdsBlock(Schema):
    impressions: int
    billable_impressions: int
    clicks: int
    ctr_bps: int
    spend_paise: int


class SponsoredPost(Schema):
    id: int
    author_id: int
    caption: str | None
    published_at: datetime | None
    impressions: int
    reach: int
    likes: int
    comments: int
    saves: int
    shares: int


class SponsoredBlock(Schema):
    posts: int
    impressions: int
    reach: int
    engagement: int
    engagement_rate_bps: int
    top: list[SponsoredPost]


class BrandDashboard(Schema):
    brand_id: int
    days: int
    start: date
    end: date
    followers: FollowersBlock
    products: BrandProductsBlock
    affiliate: BrandAffiliateBlock
    campaigns: CampaignFunnel
    ads: AdsBlock
    sponsored: SponsoredBlock
    series: list[BrandPoint]
    generated_at: datetime


# ---------------------------------------------------------------- admin
class CountDelta(Schema):
    total: int
    new_7d: int
    new_30d: int
    delta_7d: int  # new in the last 7 days minus new in the 7 days before
    delta_30d: int  # new in the last 30 days minus new in the 30 days before


class MoneyPeriod(Schema):
    all_time_paise: int
    last_30d_paise: int


class PayoutsBlock(Schema):
    pending_count: int
    pending_paise: int
    paid_count: int
    paid_paise: int
    paid_30d_paise: int


class QueuesBlock(Schema):
    open_reports: int
    pending_verifications: int
    open_disputes: int
    open_tickets: int


class AdminOverview(Schema):
    users: CountDelta
    creators: CountDelta
    brands: CountDelta
    posts: CountDelta
    revenue_by_source: dict[str, MoneyPeriod]
    revenue_total: MoneyPeriod
    gmv: MoneyPeriod
    payouts: PayoutsBlock
    queues: QueuesBlock
    active_subscriptions_by_plan: dict[str, int]
    generated_at: datetime


class TimeseriesPoint(Schema):
    date: date
    value: int


class Timeseries(Schema):
    metric: str
    dimension: str
    days: int
    total: int
    points: list[TimeseriesPoint]


# ---------------------------------------------------------------- search
class SearchUser(Schema):
    id: int
    username: str
    display_name: str
    avatar_url: str | None = None
    is_verified: bool = False
    account_type: str


class SearchCreator(Schema):
    user_id: int
    username: str
    display_name: str
    avatar_url: str | None
    category: str | None
    niches: list[str]
    is_verified: bool
    followers_count: int
    engagement_rate_bps: int


class SearchBrand(Schema):
    id: int
    name: str
    slug: str
    logo_url: str | None
    categories: list[str]
    is_verified: bool
    followers_count: int


class SearchProduct(Schema):
    id: int
    name: str
    slug: str
    brand_id: int | None
    category: str
    price_paise: int
    currency: str
    image_urls: list[str]
    availability: str


class SearchResults(Schema):
    q: str
    type: str
    users: list[SearchUser] | None = None
    creators: list[SearchCreator] | None = None
    brands: list[SearchBrand] | None = None
    posts: list[PostOut] | None = None
    products: list[SearchProduct] | None = None
    communities: list[CommunityOut] | None = None
    hashtags: list[HashtagOut] | None = None
    next_cursor: str | None = None
