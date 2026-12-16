"""Outbound click fraud controls.

Every click is recorded, but only clicks that are *unique* (not a repeat by the same visitor on the same
link/product inside `affiliate.click_dedupe_seconds`) and *not suspected fraud* increment counters and
are eligible for clean attribution. Suspected-fraud signals:

  * bot        — user agent matches a crawler/automation pattern, or is missing
  * self_click — the link's own creator clicking (signed in as the creator, or from an IP address the
                 creator has an active session on)
  * ip_velocity — more than `affiliate.max_clicks_per_ip_per_hour` clicks from one IP in the last hour

Conversions attributed to a suspected-fraud click are held for manual review rather than discarded.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token
from app.db.models.commerce import ProductClick
from app.db.models.identity import UserSession
from app.services.platform_settings import get_setting

BOT_UA_RE = re.compile(
    r"bot\b|bot/|crawl|spider|slurp|scrapy|curl/|wget/|python-|httpclient|java/|go-http-client|okhttp|"
    r"libwww|headless|phantomjs|puppeteer|playwright|selenium|facebookexternalhit|preview|monitor|axios/",
    re.I,
)
# Sessions seen within this window are considered for IP-based self-click detection.
SELF_CLICK_SESSION_LOOKBACK = timedelta(days=30)


@dataclass(frozen=True)
class ClickVerdict:
    is_unique: bool
    is_suspected_fraud: bool
    reason: str | None

    @property
    def counted(self) -> bool:
        return self.is_unique and not self.is_suspected_fraud


def visitor_fingerprint(ip: str | None, user_agent: str | None) -> tuple[str, str]:
    """(visitor_hash, ip_hash) — keyed hashes, so raw IPs are never stored."""
    ip_part = ip or "unknown"
    return hash_token(f"{ip_part}|{user_agent or ''}"), hash_token(f"ip|{ip_part}")


def is_bot_user_agent(user_agent: str | None) -> bool:
    return not user_agent or bool(BOT_UA_RE.search(user_agent))


async def _creator_uses_ip(session: AsyncSession, creator_id: int, ip: str | None, now: datetime) -> bool:
    if not ip:
        return False
    try:
        addr = str(ipaddress.ip_address(ip))
    except ValueError:
        return False
    row = (
        await session.execute(
            select(UserSession.id).where(
                UserSession.user_id == creator_id,
                UserSession.revoked_at.is_(None),
                UserSession.last_seen_at >= now - SELF_CLICK_SESSION_LOOKBACK,
                UserSession.ip_address == cast(addr, INET),
            ).limit(1)
        )
    ).first()
    return row is not None


async def evaluate_click(
    session: AsyncSession,
    *,
    product_id: int,
    link_id: int | None,
    link_creator_id: int | None,
    user_id: int | None,
    ip: str | None,
    user_agent: str | None,
    visitor_hash: str,
    ip_hash: str,
    now: datetime,
) -> ClickVerdict:
    # Serialise concurrent clicks by the same visitor on the same target so dedupe is exact.
    lock_key = f"click:{link_id if link_id is not None else f'p{product_id}'}:{visitor_hash}"
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))

    dedupe_seconds = int(await get_setting(session, "affiliate.click_dedupe_seconds"))
    target = (ProductClick.affiliate_link_id == link_id) if link_id is not None else (
        (ProductClick.product_id == product_id) & ProductClick.affiliate_link_id.is_(None)
    )
    duplicate = (
        await session.execute(
            select(ProductClick.id).where(
                target, ProductClick.visitor_hash == visitor_hash,
                ProductClick.created_at >= now - timedelta(seconds=dedupe_seconds),
            ).limit(1)
        )
    ).first()
    is_unique = duplicate is None

    reason: str | None = None
    if is_bot_user_agent(user_agent):
        reason = "bot"
    elif link_creator_id is not None and (
        user_id == link_creator_id or await _creator_uses_ip(session, link_creator_id, ip, now)
    ):
        reason = "self_click"
    else:
        max_per_hour = int(await get_setting(session, "affiliate.max_clicks_per_ip_per_hour"))
        recent = (
            await session.execute(
                select(func.count()).select_from(ProductClick).where(
                    ProductClick.ip_hash == ip_hash, ProductClick.created_at >= now - timedelta(hours=1)
                )
            )
        ).scalar_one()
        if recent >= max_per_hour:
            reason = "ip_velocity"
    return ClickVerdict(is_unique=is_unique, is_suspected_fraud=reason is not None, reason=reason)
