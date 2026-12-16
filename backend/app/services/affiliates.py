"""Affiliate marketing: creator links, click tracking & redirects, conversion postbacks, commission approval,
reversals, merchant settlements and reports.

Lifecycle of a commission
-------------------------
1. A shopper clicks a creator's link (`/go/{code}`) or a product button; the click is recorded with fraud
   signals (see `click_fraud`) and the shopper is redirected to the merchant with `fv_click`/`fv_ref` params.
2. The merchant posts the order back (`POST /affiliates/postback/{merchant_slug}`, HMAC-SHA256 signed).
   The conversion is upserted idempotently by (merchant, order id), attributed to the click (inside the
   program/merchant cookie window) → link → creator, and a *pending* commission row records the
   creator/platform split resolved from `commission_rules`. Conversions from suspected-fraud or
   self-clicks are `held_for_review`.
3. `approve_eligible_commissions` (scheduler) approves commissions whose order is *confirmed*, whose
   return window has passed (`eligible_at`) and that are not held. Approval posts one balanced ledger
   transaction `affiliate-commission:{commission.id}`:
       debit  affiliate_receivable              commission total
       credit earnings_pending (creator)        creator share   (meta.available_at = now + payout.hold_days)
       credit revenue:affiliate                 platform share
4. A cancellation/return after approval posts `affiliate-reversal:{commission.id}`, the exact mirror. If the
   creator's earnings were already released (`earning-release:{approval_txn.id}` exists) the creator leg
   debits `earnings_available` instead of `earnings_pending`; that balance may go negative and is netted
   against future earnings before any payout. The reversal transaction carries
   `meta.reverses_transaction_id = approval_txn.id` so the earnings-release task can skip releasing an
   approval that has already been reversed. Before approval a cancellation only marks the conversion
   rejected (nothing was posted to the ledger).
5. Merchants pay us: `record_settlement` posts `affiliate-settlement:{settlement.id}`
   (debit gateway_clearing / credit affiliate_receivable).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import ValidationError
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound, Unauthorized
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.affiliates import (
    AffiliateCommission,
    AffiliateConversion,
    AffiliateLink,
    AffiliateProgram,
    AffiliateSettlement,
)
from app.db.models.commerce import Merchant, Product, ProductClick
from app.db.models.ledger import LedgerTransaction
from app.schemas.affiliates import (
    LinkCreate,
    PostbackPayload,
    ProgramCreate,
    ProgramUpdate,
    SettlementCreate,
)
from app.schemas.common import PaginationParams
from app.services import click_fraud, commission_rules, earnings, ledger, references, tenancy
from app.services.audit import audit
from app.services.merchants import get_merchant, postback_secret
from app.services.notifications import notify
from app.services.platform_settings import apply_bps, get_setting
from app.services.products import get_visible_product, product_cards

log = get_logger(__name__)

CODE_LENGTH = 10
TRACKING_PARAMS = ("utm_source", "utm_medium", "utm_campaign", "fv_click", "fv_ref")

# ---------------------------------------------------------------- link context validators
# Modules that own posts / campaigns register a validator that checks the creator may attach an affiliate
# link to that object: validator(session, creator_id, object_id, product_id) raises Forbidden/NotFound.
LinkContextValidator = Callable[[AsyncSession, int, int, int], Awaitable[None]]
LINK_CONTEXT_VALIDATORS: dict[str, LinkContextValidator] = {}


def register_link_context_validator(kind: str, validator: LinkContextValidator) -> None:
    if kind not in ("post", "campaign"):
        raise ValueError(f"Unknown link context {kind!r}")
    LINK_CONTEXT_VALIDATORS[kind] = validator


def link_url(code: str) -> str:
    return f"{settings.PUBLIC_BASE_URL.rstrip('/')}{settings.API_V1_PREFIX}/go/{code}"


# ---------------------------------------------------------------- programs
def program_is_live(program: AffiliateProgram, at: datetime) -> bool:
    return (program.status == "active" and (program.starts_at is None or program.starts_at <= at)
            and (program.ends_at is None or program.ends_at > at))


def _live_program_conditions(at: datetime) -> list[Any]:
    return [AffiliateProgram.status == "active",
            or_(AffiliateProgram.starts_at.is_(None), AffiliateProgram.starts_at <= at),
            or_(AffiliateProgram.ends_at.is_(None), AffiliateProgram.ends_at > at)]


def program_matches_product(program: AffiliateProgram, product: Product) -> bool:
    return ((program.merchant_id is not None and program.merchant_id == product.merchant_id)
            or (program.brand_id is not None and program.brand_id == product.brand_id))


async def default_program_for(session: AsyncSession, product: Product, at: datetime | None = None
                              ) -> AffiliateProgram | None:
    """Best live program covering a product: merchant programs first, then brand programs, highest rate."""
    at = at or utcnow()
    owners = []
    if product.merchant_id is not None:
        owners.append(AffiliateProgram.merchant_id == product.merchant_id)
    if product.brand_id is not None:
        owners.append(AffiliateProgram.brand_id == product.brand_id)
    if not owners:
        return None
    return (await session.execute(
        select(AffiliateProgram).where(or_(*owners), *_live_program_conditions(at))
        .order_by((AffiliateProgram.merchant_id == product.merchant_id).desc().nulls_last(),
                  AffiliateProgram.commission_bps.desc(), AffiliateProgram.id.desc()).limit(1)
    )).scalar_one_or_none()


async def list_live_programs(session: AsyncSession, page: PaginationParams) -> tuple[list[AffiliateProgram], int]:
    where = _live_program_conditions(utcnow())
    total = (await session.execute(select(func.count()).select_from(AffiliateProgram).where(*where))).scalar_one()
    items = (await session.execute(
        select(AffiliateProgram).where(*where).order_by(AffiliateProgram.commission_bps.desc(), AffiliateProgram.id)
        .limit(page.limit).offset(page.offset)
    )).scalars().all()
    return list(items), total


async def list_brand_programs(session: AsyncSession, actor_id: int, brand_id: int) -> list[AffiliateProgram]:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role="analyst")
    return list((await session.execute(
        select(AffiliateProgram).where(AffiliateProgram.brand_id == brand_id).order_by(AffiliateProgram.id.desc())
    )).scalars().all())


async def create_program(session: AsyncSession, actor_id: int, data: ProgramCreate, *, brand_id: int | None = None,
                         merchant_id: int | None = None, check_brand_access: bool = True) -> AffiliateProgram:
    if brand_id is not None:
        if check_brand_access:
            await tenancy.require_brand_access(session, actor_id, brand_id, min_role="manager")
        else:
            await tenancy.get_brand_or_404(session, brand_id)
    if merchant_id is not None:
        await get_merchant(session, merchant_id)
    program = AffiliateProgram(brand_id=brand_id, merchant_id=merchant_id, created_by_id=actor_id,
                               **data.model_dump(exclude={"merchant_id", "brand_id"}))
    session.add(program)
    await session.flush()
    await audit(session, actor_id=actor_id, action="affiliate_program.create", entity_type="affiliate_program",
                entity_id=program.id, after={"brand_id": brand_id, "merchant_id": merchant_id,
                                             "commission_bps": program.commission_bps, "status": program.status})
    return program


async def get_program(session: AsyncSession, program_id: int) -> AffiliateProgram:
    program = await session.get(AffiliateProgram, program_id)
    if program is None:
        raise NotFound("Affiliate program not found")
    return program


async def update_program(session: AsyncSession, actor_id: int, program: AffiliateProgram,
                         data: ProgramUpdate) -> AffiliateProgram:
    changes = data.model_dump(exclude_unset=True)
    for key in ("name", "commission_bps", "cookie_days", "status"):
        if key in changes and changes[key] is None:
            raise BadRequest(f"'{key}' cannot be null")
    before = {k: getattr(program, k) for k in changes}
    for key, value in changes.items():
        setattr(program, key, value)
    if program.starts_at and program.ends_at and program.ends_at <= program.starts_at:
        raise BadRequest("ends_at must be after starts_at")
    await session.flush()
    await audit(session, actor_id=actor_id, action="affiliate_program.update", entity_type="affiliate_program",
                entity_id=program.id, before=_jsonable(before), after=_jsonable(changes))
    return program


async def get_brand_program(session: AsyncSession, actor_id: int, brand_id: int, program_id: int,
                            ) -> AffiliateProgram:
    await tenancy.require_brand_access(session, actor_id, brand_id, min_role="manager")
    program = await get_program(session, program_id)
    if program.brand_id != brand_id:
        raise NotFound("Affiliate program not found")
    return program


def _jsonable(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in d.items()}


# ---------------------------------------------------------------- links
async def _generate_code(session: AsyncSession) -> str:
    for _ in range(10):
        code = secrets.token_urlsafe(8)[:CODE_LENGTH]
        if not (await session.execute(select(AffiliateLink.id).where(AffiliateLink.code == code))).first():
            return code
    raise Conflict("Could not allocate a link code, try again")


async def create_link(session: AsyncSession, creator_id: int, data: LinkCreate) -> tuple[AffiliateLink, bool]:
    product = await get_visible_product(session, data.product_id)
    now = utcnow()
    program: AffiliateProgram | None
    if data.program_id is not None:
        program = await get_program(session, data.program_id)
        if not program_is_live(program, now):
            raise BadRequest("This affiliate program is not active", code="program_inactive")
        if not program_matches_product(program, product):
            raise BadRequest("This program does not cover the product", code="program_mismatch")
    else:
        program = await default_program_for(session, product, now)
    if product.merchant_id is None and program is None:
        raise BadRequest("This product is not part of any affiliate program", code="not_affiliatable")
    for kind, ref_id in (("post", data.post_id), ("campaign", data.campaign_id)):
        if ref_id is None:
            continue
        validator = LINK_CONTEXT_VALIDATORS.get(kind)
        if validator is None:
            raise BadRequest(f"Linking to a {kind} is not available", code="link_context_unavailable")
        await validator(session, creator_id, ref_id, product.id)

    program_id = program.id if program else None
    existing = (await session.execute(select(AffiliateLink).where(
        AffiliateLink.creator_id == creator_id, AffiliateLink.product_id == product.id, AffiliateLink.is_active.is_(True),
        AffiliateLink.program_id.is_(None) if program_id is None else AffiliateLink.program_id == program_id,
        AffiliateLink.campaign_id.is_(None) if data.campaign_id is None else AffiliateLink.campaign_id == data.campaign_id,
        AffiliateLink.post_id.is_(None) if data.post_id is None else AffiliateLink.post_id == data.post_id,
    ).limit(1))).scalar_one_or_none()
    if existing is not None:
        return existing, False
    link = AffiliateLink(creator_id=creator_id, product_id=product.id, program_id=program_id,
                         campaign_id=data.campaign_id, post_id=data.post_id, code=await _generate_code(session))
    session.add(link)
    await session.flush()
    await session.refresh(link)
    return link, True


async def _link_earnings(session: AsyncSession, link_ids: list[int]) -> dict[int, tuple[int, int]]:
    if not link_ids:
        return {}
    rows = (await session.execute(
        select(AffiliateConversion.link_id,
               func.coalesce(func.sum(case((AffiliateCommission.status == "approved",
                                            AffiliateCommission.creator_amount_paise), else_=0)), 0),
               func.coalesce(func.sum(case((AffiliateCommission.status == "pending",
                                            AffiliateCommission.creator_amount_paise), else_=0)), 0))
        .join(AffiliateCommission, AffiliateCommission.conversion_id == AffiliateConversion.id)
        .where(AffiliateConversion.link_id.in_(link_ids)).group_by(AffiliateConversion.link_id)
    )).all()
    return {lid: (int(a), int(p)) for lid, a, p in rows}


async def links_out(session: AsyncSession, links: list[AffiliateLink]) -> list[dict[str, Any]]:
    earnings = await _link_earnings(session, [lk.id for lk in links])
    products = {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_({lk.product_id for lk in links}))
    )).scalars().all()} if links else {}
    cards = {c["id"]: c for c in await product_cards(session, list(products.values()))}
    out = []
    for lk in links:
        approved, pending = earnings.get(lk.id, (0, 0))
        out.append({
            "id": lk.id, "code": lk.code, "url": link_url(lk.code), "creator_id": lk.creator_id,
            "product_id": lk.product_id, "program_id": lk.program_id, "campaign_id": lk.campaign_id,
            "post_id": lk.post_id, "clicks_count": lk.clicks_count, "conversions_count": lk.conversions_count,
            "earnings_paise": approved, "pending_earnings_paise": pending, "is_active": lk.is_active,
            "created_at": lk.created_at, "product": cards.get(lk.product_id),
        })
    return out


async def list_links(session: AsyncSession, creator_id: int, page: PaginationParams, *, active: bool | None = None
                     ) -> tuple[list[dict[str, Any]], int]:
    where = [AffiliateLink.creator_id == creator_id]
    if active is not None:
        where.append(AffiliateLink.is_active.is_(active))
    total = (await session.execute(select(func.count()).select_from(AffiliateLink).where(*where))).scalar_one()
    links = (await session.execute(
        select(AffiliateLink).where(*where).order_by(AffiliateLink.created_at.desc(), AffiliateLink.id.desc())
        .limit(page.limit).offset(page.offset)
    )).scalars().all()
    return await links_out(session, list(links)), total


async def deactivate_link(session: AsyncSession, creator_id: int, link_id: int) -> None:
    link = await session.get(AffiliateLink, link_id)
    if link is None or link.creator_id != creator_id:
        raise NotFound("Link not found")
    if link.is_active:
        link.is_active = False
        link.deactivated_at = utcnow()
        await session.flush()


# ---------------------------------------------------------------- clicks & redirects
def tracking_url(product_url: str, click_id: int, code: str | None) -> str:
    parts = urlsplit(product_url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in TRACKING_PARAMS]
    query += [("utm_source", "fashionverse"), ("utm_medium", "affiliate" if code else "referral"),
              ("fv_click", str(click_id))]
    if code:
        query.append(("fv_ref", code))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


async def record_click(
    session: AsyncSession, product: Product, *, link: AffiliateLink | None, user_id: int | None, ip: str | None,
    user_agent: str | None, source: str, source_id: int | None, now: datetime | None = None,
) -> tuple[ProductClick, click_fraud.ClickVerdict]:
    now = now or utcnow()
    visitor_hash, ip_hash = click_fraud.visitor_fingerprint(ip, user_agent)
    verdict = await click_fraud.evaluate_click(
        session, product_id=product.id, link_id=link.id if link else None,
        link_creator_id=link.creator_id if link else None, user_id=user_id, ip=ip, user_agent=user_agent,
        visitor_hash=visitor_hash, ip_hash=ip_hash, now=now,
    )
    click = ProductClick(product_id=product.id, user_id=user_id, affiliate_link_id=link.id if link else None,
                         visitor_hash=visitor_hash, ip_hash=ip_hash, source=source, source_id=source_id,
                         is_suspected_fraud=verdict.is_suspected_fraud, fraud_reason=verdict.reason,
                         is_unique=verdict.is_unique, created_at=now)
    session.add(click)
    await session.flush()
    if verdict.counted:
        await session.execute(update(Product).where(Product.id == product.id)
                              .values(click_count=Product.click_count + 1).execution_options(synchronize_session=False))
        if link is not None:
            await session.execute(update(AffiliateLink).where(AffiliateLink.id == link.id)
                                  .values(clicks_count=AffiliateLink.clicks_count + 1)
                                  .execution_options(synchronize_session=False))
    return click, verdict


async def click_product(session: AsyncSession, product_id: int, *, user_id: int | None, ip: str | None,
                        user_agent: str | None, source: str, source_id: int | None, ref: str | None
                        ) -> tuple[ProductClick, click_fraud.ClickVerdict, str]:
    product = await get_visible_product(session, product_id)
    link = None
    if ref:
        link = (await session.execute(select(AffiliateLink).where(
            AffiliateLink.code == ref, AffiliateLink.product_id == product.id, AffiliateLink.is_active.is_(True)
        ))).scalar_one_or_none()
    click, verdict = await record_click(session, product, link=link, user_id=user_id, ip=ip, user_agent=user_agent,
                                        source=source, source_id=source_id)
    return click, verdict, tracking_url(product.product_url, click.id, link.code if link else None)


async def follow_link(session: AsyncSession, code: str, *, user_id: int | None, ip: str | None,
                      user_agent: str | None, source: str | None) -> str:
    """Resolve `/go/{code}`. Deactivated links still take the shopper to the product, without attribution."""
    link = (await session.execute(select(AffiliateLink).where(AffiliateLink.code == code))).scalar_one_or_none()
    if link is None:
        raise NotFound("Link not found")
    product = await get_visible_product(session, link.product_id)
    if source is None:
        source = "campaign" if link.campaign_id else "post"
    source_id = link.post_id if source == "post" else link.campaign_id if source == "campaign" else None
    active = link if link.is_active else None
    click, _ = await record_click(session, product, link=active, user_id=user_id, ip=ip, user_agent=user_agent,
                                  source=source, source_id=source_id)
    return tracking_url(product.product_url, click.id, active.code if active else None)


# ---------------------------------------------------------------- conversions
def verify_postback_signature(merchant: Merchant, raw_body: bytes, signature: str | None) -> None:
    secret = postback_secret(merchant)
    if not secret or not signature:
        raise Unauthorized("Missing or invalid postback signature", code="invalid_signature")
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    provided = signature.strip().removeprefix("sha256=").lower()
    if not hmac.compare_digest(expected, provided):
        raise Unauthorized("Missing or invalid postback signature", code="invalid_signature")


def parse_postback(raw_body: bytes) -> PostbackPayload:
    try:
        return PostbackPayload.model_validate(json.loads(raw_body))
    except (ValueError, ValidationError) as exc:
        details = exc.errors(include_url=False, include_context=False) if isinstance(exc, ValidationError) else None
        raise BadRequest("Invalid postback payload", code="invalid_payload", details=details) from exc


async def _attribute(session: AsyncSession, merchant: Merchant, payload: PostbackPayload) -> dict[str, Any]:
    """Find click → link → creator for an order. Returns attribution fields and an optional hold reason."""
    result: dict[str, Any] = {"click": None, "link": None, "product": None, "program": None, "note": None}
    click: ProductClick | None = None
    link: AffiliateLink | None = None
    if payload.click_id is not None:
        click = await session.get(ProductClick, payload.click_id)
        if click is None:
            result["note"] = "unknown_click"
            return result
        if click.affiliate_link_id is not None:
            link = await session.get(AffiliateLink, click.affiliate_link_id)
    elif payload.ref:
        link = (await session.execute(select(AffiliateLink).where(AffiliateLink.code == payload.ref))).scalar_one_or_none()
        if link is None:
            result["note"] = "unknown_ref"
            return result
        # The most recent click on the link before the order is the attributable click.
        click = (await session.execute(
            select(ProductClick).where(ProductClick.affiliate_link_id == link.id,
                                       ProductClick.created_at <= payload.ordered_at)
            .order_by(ProductClick.is_suspected_fraud.asc(), ProductClick.created_at.desc()).limit(1)
        )).scalar_one_or_none()
        if click is None:
            result["note"] = "no_click_for_ref"
            return result
    else:
        result["note"] = "no_tracking"
        return result

    product = await session.get(Product, click.product_id)
    program = await session.get(AffiliateProgram, link.program_id) if link and link.program_id else None
    if product is None:
        result["note"] = "unknown_product"
        return result
    belongs = (product.merchant_id == merchant.id
               or (program is not None and program.merchant_id == merchant.id)
               or (merchant.brand_id is not None and product.brand_id == merchant.brand_id))
    if not belongs:
        result["note"] = "merchant_mismatch"
        return result
    if program is None:
        program = await default_program_for(session, product, payload.ordered_at)
    cookie_days = program.cookie_days if program else merchant.cookie_days
    if click.created_at > payload.ordered_at:
        result["note"] = "click_after_order"
        return result
    if payload.ordered_at - click.created_at > timedelta(days=cookie_days):
        result["note"] = "outside_cookie_window"
        return result
    result.update(click=click, link=link, product=product, program=program)
    return result


async def _notify_creator(session: AsyncSession, creator_id: int | None, title: str, conversion: AffiliateConversion,
                          commission: AffiliateCommission) -> None:
    if creator_id is None:
        return
    await notify(session, user_id=creator_id, type="commission_update", title=title,
                 body=f"Commission ₹{commission.creator_amount_paise / 100:,.2f} — status {commission.status}.",
                 data={"conversion_id": conversion.id, "commission_id": commission.id, "status": commission.status,
                       "amount_paise": commission.creator_amount_paise})


async def ingest_conversion(
    session: AsyncSession, merchant: Merchant, payload: PostbackPayload, *, source: str = "postback",
    actor_id: int | None = None, now: datetime | None = None,
) -> tuple[AffiliateConversion, bool, bool]:
    """Upsert a conversion by (merchant, order id). Returns (conversion, created, changed). Replays are no-ops."""
    now = now or utcnow()
    existing = (await session.execute(
        select(AffiliateConversion).where(AffiliateConversion.merchant_id == merchant.id,
                                          AffiliateConversion.merchant_order_id == payload.order_id).with_for_update()
    )).scalar_one_or_none()
    if existing is not None:
        changed = await _update_conversion(session, merchant, existing, payload, now)
        return existing, False, changed

    attr = await _attribute(session, merchant, payload)
    link: AffiliateLink | None = attr["link"]
    click: ProductClick | None = attr["click"]
    product: Product | None = attr["product"]
    program: AffiliateProgram | None = attr["program"]
    rate = program.commission_bps if program else merchant.default_commission_bps
    commission_paise = payload.commission_paise if payload.commission_paise is not None \
        else apply_bps(payload.order_amount_paise, rate)
    commission_paise = min(commission_paise, payload.order_amount_paise)
    return_days = int(await get_setting(session, "affiliate.return_window_days"))
    held = bool(click is not None and link is not None and click.is_suspected_fraud)
    creator_id = link.creator_id if link else None

    values = dict(
        merchant_id=merchant.id, merchant_order_id=payload.order_id, link_id=link.id if link else None,
        click_id=click.id if click else None, creator_id=creator_id, product_id=product.id if product else None,
        program_id=program.id if program else None, campaign_id=link.campaign_id if link else None,
        order_amount_paise=payload.order_amount_paise, commission_paise=commission_paise, currency=payload.currency,
        order_status=payload.status, status="pending", ordered_at=payload.ordered_at,
        eligible_at=payload.ordered_at + timedelta(days=return_days), raw=payload.model_dump(mode="json"),
        source=source, held_for_review=held,
        review_reason=f"click_flagged:{click.fraud_reason}" if held and click else attr["note"],
    )
    conv_id = (await session.execute(
        pg_insert(AffiliateConversion).values(**values)
        .on_conflict_do_nothing(index_elements=["merchant_id", "merchant_order_id"]).returning(AffiliateConversion.id)
    )).scalar_one_or_none()
    if conv_id is None:  # lost a race with a concurrent identical postback
        conv = (await session.execute(select(AffiliateConversion).where(
            AffiliateConversion.merchant_id == merchant.id, AffiliateConversion.merchant_order_id == payload.order_id
        ).with_for_update())).scalar_one()
        return conv, False, await _update_conversion(session, merchant, conv, payload, now)
    conv = (await session.execute(select(AffiliateConversion).where(AffiliateConversion.id == conv_id))).scalar_one()

    if creator_id is not None:
        res = await commission_rules.resolve(session, creator_id=creator_id, merchant_id=merchant.id,
                                             program_id=conv.program_id, campaign_id=conv.campaign_id,
                                             at=payload.ordered_at)
        share, rule_id = res.creator_share_bps, (res.rule.id if res.rule else None)
    else:
        share, rule_id = 0, None
    creator_amount = apply_bps(commission_paise, share)
    commission = AffiliateCommission(conversion_id=conv.id, creator_id=creator_id, rule_id=rule_id,
                                     creator_share_bps=share, creator_amount_paise=creator_amount,
                                     platform_amount_paise=commission_paise - creator_amount, status="pending")
    session.add(commission)
    if link is not None:
        await session.execute(update(AffiliateLink).where(AffiliateLink.id == link.id)
                              .values(conversions_count=AffiliateLink.conversions_count + 1)
                              .execution_options(synchronize_session=False))
    if payload.status in ("cancelled", "returned"):
        conv.status = "rejected"
        commission.status = "reversed"
        commission.reversed_at = now
    await session.flush()
    if actor_id is not None:
        await audit(session, actor_id=actor_id, action="affiliate_conversion.import", entity_type="affiliate_conversion",
                    entity_id=conv.id, after={"merchant_id": merchant.id, "order_id": payload.order_id,
                                              "commission_paise": commission_paise, "status": payload.status})
    await _notify_creator(session, creator_id, "New affiliate sale", conv, commission)
    return conv, True, True


async def _commission_for(session: AsyncSession, conversion_id: int) -> AffiliateCommission:
    return (await session.execute(
        select(AffiliateCommission).where(AffiliateCommission.conversion_id == conversion_id).with_for_update()
    )).scalar_one()


async def _update_conversion(session: AsyncSession, merchant: Merchant, conv: AffiliateConversion,
                             payload: PostbackPayload, now: datetime) -> bool:
    if conv.status in ("rejected", "reversed"):
        return False  # terminal
    commission = await _commission_for(session, conv.id)
    if payload.status in ("cancelled", "returned"):
        conv.order_status = payload.status
        conv.raw = payload.model_dump(mode="json")
        if conv.status == "approved":
            await reverse_commission(session, conv, commission, reason=f"order_{payload.status}", now=now)
        else:
            conv.status = "rejected"
            commission.status = "reversed"
            commission.reversed_at = now
            await session.flush()
            await _notify_creator(session, conv.creator_id, "Affiliate order cancelled", conv, commission)
        return True
    if conv.status == "approved":
        return False  # amounts and status are frozen once approved
    rate = None
    if payload.commission_paise is None:
        program = await session.get(AffiliateProgram, conv.program_id) if conv.program_id else None
        rate = program.commission_bps if program else merchant.default_commission_bps
    new_commission = payload.commission_paise if rate is None else apply_bps(payload.order_amount_paise, rate)
    new_commission = min(new_commission, payload.order_amount_paise)
    if (conv.order_status, conv.order_amount_paise, conv.commission_paise) == \
            (payload.status, payload.order_amount_paise, new_commission):
        return False
    conv.order_status = payload.status
    conv.order_amount_paise = payload.order_amount_paise
    conv.commission_paise = new_commission
    conv.raw = payload.model_dump(mode="json")
    commission.creator_amount_paise = apply_bps(new_commission, commission.creator_share_bps)
    commission.platform_amount_paise = new_commission - commission.creator_amount_paise
    await session.flush()
    return True


# ---------------------------------------------------------------- approval & reversal
def approval_key(commission_id: int) -> str:
    return f"affiliate-commission:{commission_id}"


def reversal_key(commission_id: int) -> str:
    return f"affiliate-reversal:{commission_id}"


async def _approve(session: AsyncSession, conv: AffiliateConversion, commission: AffiliateCommission, now: datetime,
                   actor_id: int | None = None) -> None:
    if conv.status != "pending" or commission.status != "pending":
        raise Conflict("Only pending commissions can be approved", code="not_pending")
    if conv.order_status != "confirmed":
        raise Conflict("The merchant has not confirmed this order", code="order_not_confirmed")
    if conv.held_for_review:
        raise Conflict("This conversion is held for review", code="held_for_review")
    if conv.eligible_at > now:
        raise Conflict("The return window has not passed yet", code="not_eligible_yet")
    total = commission.creator_amount_paise + commission.platform_amount_paise
    if total > 0:
        legs = [ledger.Leg(await ledger.get_account(session, "affiliate_receivable"), "debit", total)]
        if commission.creator_amount_paise > 0 and commission.creator_id is not None:
            legs.append(ledger.Leg(await ledger.get_account(session, "earnings_pending",
                                                            owner_user_id=commission.creator_id),
                                   "credit", commission.creator_amount_paise))
        if commission.platform_amount_paise > 0:
            legs.append(ledger.Leg(await ledger.get_account(session, "revenue:affiliate"), "credit",
                                   commission.platform_amount_paise))
        hold_days = int(await get_setting(session, "payout.hold_days"))
        await ledger.post_transaction(
            session, kind="affiliate_commission", idempotency_key=approval_key(commission.id), legs=legs,
            reference_type="affiliate_commission", reference_id=commission.id,
            description=f"Affiliate commission for order {conv.merchant_order_id}",
            meta={"available_at": (now + timedelta(days=hold_days)).isoformat(), "conversion_id": conv.id},
            created_by_id=actor_id,
        )
        commission.ledger_txn_key = approval_key(commission.id)
    commission.status = "approved"
    commission.approved_at = now
    conv.status = "approved"
    conv.approved_at = now
    await session.flush()
    await _notify_creator(session, commission.creator_id, "Affiliate commission approved", conv, commission)


async def reverse_commission(session: AsyncSession, conv: AffiliateConversion, commission: AffiliateCommission, *,
                             reason: str, now: datetime | None = None, actor_id: int | None = None) -> None:
    """Mirror the approval transaction (see module docstring for the released-earnings case)."""
    now = now or utcnow()
    if commission.status != "approved":
        raise Conflict("Only approved commissions can be reversed", code="not_approved")
    if commission.ledger_txn_key:
        approval = (await session.execute(select(LedgerTransaction).where(
            LedgerTransaction.idempotency_key == commission.ledger_txn_key))).scalar_one()
        released = False
        total = commission.creator_amount_paise + commission.platform_amount_paise
        legs = [ledger.Leg(await ledger.get_account(session, "affiliate_receivable"), "credit", total)]
        if commission.creator_amount_paise > 0 and commission.creator_id is not None:
            leg, released = await earnings.clawback_leg(session, source_txn_id=approval.id,
                                                       owner_user_id=commission.creator_id,
                                                       amount_paise=commission.creator_amount_paise)
            legs.append(leg)
        if commission.platform_amount_paise > 0:
            legs.append(ledger.Leg(await ledger.get_account(session, "revenue:affiliate"), "debit",
                                   commission.platform_amount_paise))
        await ledger.post_transaction(
            session, kind="affiliate_commission_reversal", idempotency_key=reversal_key(commission.id), legs=legs,
            reference_type="affiliate_commission", reference_id=commission.id,
            description=f"Reversal of affiliate commission for order {conv.merchant_order_id}",
            meta={"reverses_transaction_id": approval.id, "released": released, "reason": reason},
            created_by_id=actor_id,
        )
        commission.reversal_txn_key = reversal_key(commission.id)
    commission.status = "reversed"
    commission.reversed_at = now
    conv.status = "reversed"
    conv.reversed_at = now
    conv.review_reason = reason[:255]
    await session.flush()
    await _notify_creator(session, commission.creator_id, "Affiliate commission reversed", conv, commission)


async def approve_eligible_commissions(session: AsyncSession, now: datetime | None = None, *, limit: int = 1000) -> int:
    """Scheduler entry point: approve every confirmed, matured, un-held pending commission."""
    now = now or utcnow()
    convs = (await session.execute(
        select(AffiliateConversion).where(
            AffiliateConversion.status == "pending", AffiliateConversion.order_status == "confirmed",
            AffiliateConversion.eligible_at <= now, AffiliateConversion.held_for_review.is_(False),
        ).order_by(AffiliateConversion.eligible_at, AffiliateConversion.id).limit(limit)
        .with_for_update(skip_locked=True)
    )).scalars().all()
    approved = 0
    for conv in convs:
        commission = await _commission_for(session, conv.id)
        if commission.status != "pending":
            continue
        await _approve(session, conv, commission, now)
        approved += 1
    if approved:
        log.info("affiliate_commissions_approved", count=approved)
    return approved


async def _locked_commission(session: AsyncSession, commission_id: int
                             ) -> tuple[AffiliateConversion, AffiliateCommission]:
    commission = await session.get(AffiliateCommission, commission_id)
    if commission is None:
        raise NotFound("Commission not found")
    conv = (await session.execute(select(AffiliateConversion).where(
        AffiliateConversion.id == commission.conversion_id).with_for_update())).scalar_one()
    return conv, await _commission_for(session, conv.id)


async def admin_approve(session: AsyncSession, actor_id: int, commission_id: int, *, release_hold: bool,
                        note: str | None, now: datetime | None = None) -> tuple[AffiliateConversion, AffiliateCommission]:
    now = now or utcnow()
    conv, commission = await _locked_commission(session, commission_id)
    if conv.held_for_review and release_hold:
        conv.held_for_review = False
        conv.review_reason = (f"hold released: {note}" if note else "hold released after review")[:255]
    await _approve(session, conv, commission, now, actor_id)
    await audit(session, actor_id=actor_id, action="affiliate_commission.approve", entity_type="affiliate_commission",
                entity_id=commission.id, after={"status": "approved", "release_hold": release_hold,
                                                "creator_amount_paise": commission.creator_amount_paise,
                                                "platform_amount_paise": commission.platform_amount_paise},
                reason=note)
    return conv, commission


async def admin_reject(session: AsyncSession, actor_id: int, commission_id: int, *, reason: str,
                       now: datetime | None = None) -> tuple[AffiliateConversion, AffiliateCommission]:
    now = now or utcnow()
    conv, commission = await _locked_commission(session, commission_id)
    before = {"status": commission.status}
    if commission.status == "approved":
        await reverse_commission(session, conv, commission, reason=f"rejected: {reason}", now=now, actor_id=actor_id)
    elif commission.status == "pending":
        conv.status = "rejected"
        conv.review_reason = reason
        commission.status = "reversed"
        commission.reversed_at = now
        await session.flush()
        await _notify_creator(session, commission.creator_id, "Affiliate commission rejected", conv, commission)
    else:
        raise Conflict("This commission is already reversed", code="already_reversed")
    await audit(session, actor_id=actor_id, action="affiliate_commission.reject", entity_type="affiliate_commission",
                entity_id=commission.id, before=before, after={"status": commission.status}, reason=reason)
    return conv, commission


# ---------------------------------------------------------------- settlements
def settlement_key(settlement_id: int) -> str:
    return f"affiliate-settlement:{settlement_id}"


async def record_settlement(session: AsyncSession, actor_id: int, data: SettlementCreate) -> AffiliateSettlement:
    await get_merchant(session, data.merchant_id)
    exists_ = (await session.execute(select(AffiliateSettlement.id).where(
        AffiliateSettlement.merchant_id == data.merchant_id, AffiliateSettlement.reference == data.reference))).first()
    if exists_:
        raise Conflict("A settlement with this reference is already recorded", code="duplicate_settlement")
    settlement = AffiliateSettlement(**data.model_dump(), recorded_by_id=actor_id)
    session.add(settlement)
    await session.flush()
    await ledger.transfer(
        session, kind="affiliate_settlement", idempotency_key=settlement_key(settlement.id),
        debit=await ledger.get_account(session, "gateway_clearing"),
        credit=await ledger.get_account(session, "affiliate_receivable"), amount=data.amount_paise,
        reference_type="affiliate_settlement", reference_id=settlement.id,
        description=f"Merchant settlement {data.reference}", created_by_id=actor_id,
    )
    await audit(session, actor_id=actor_id, action="affiliate_settlement.record", entity_type="affiliate_settlement",
                entity_id=settlement.id, after={"merchant_id": data.merchant_id, "amount_paise": data.amount_paise,
                                                "reference": data.reference})
    await session.refresh(settlement)
    return settlement


def settlement_out(s: AffiliateSettlement) -> dict[str, Any]:
    return {k: getattr(s, k) for k in ("id", "merchant_id", "amount_paise", "currency", "reference", "period_start",
                                       "period_end", "note", "recorded_by_id", "created_at")} | {
        "ledger_txn_key": settlement_key(s.id)}


async def list_settlements(session: AsyncSession, page: PaginationParams, merchant_id: int | None = None
                           ) -> tuple[list[dict[str, Any]], int]:
    where = [] if merchant_id is None else [AffiliateSettlement.merchant_id == merchant_id]
    total = (await session.execute(select(func.count()).select_from(AffiliateSettlement).where(*where))).scalar_one()
    rows = (await session.execute(
        select(AffiliateSettlement).where(*where).order_by(AffiliateSettlement.created_at.desc(),
                                                           AffiliateSettlement.id.desc())
        .limit(page.limit).offset(page.offset)
    )).scalars().all()
    return [settlement_out(s) for s in rows], total


# ---------------------------------------------------------------- reports
def _sum_if(cond: Any, col: Any) -> Any:
    return func.coalesce(func.sum(case((cond, col), else_=0)), 0)


async def creator_earnings(session: AsyncSession, creator_id: int) -> dict[str, Any]:
    c, v = AffiliateCommission, AffiliateConversion
    base = select().select_from(c).join(v, v.id == c.conversion_id).where(c.creator_id == creator_id)
    totals = (await session.execute(base.add_columns(
        _sum_if(c.status == "pending", c.creator_amount_paise), _sum_if(c.status == "approved", c.creator_amount_paise),
        _sum_if(c.status == "reversed", c.creator_amount_paise), func.count(),
    ))).one()
    month = func.to_char(func.date_trunc("month", func.timezone("UTC", v.ordered_at)), "YYYY-MM")
    by_month = (await session.execute(base.add_columns(
        month.label("m"), _sum_if(c.status == "pending", c.creator_amount_paise),
        _sum_if(c.status == "approved", c.creator_amount_paise), _sum_if(c.status == "reversed", c.creator_amount_paise),
        func.count(),
    ).group_by("m").order_by(month.desc()).limit(24))).all()
    by_product = (await session.execute(base.add_columns(
        v.product_id, Product.name, func.count(), _sum_if(c.status.in_(("pending", "approved")), c.creator_amount_paise),
    ).outerjoin(Product, Product.id == v.product_id).group_by(v.product_id, Product.name)
        .order_by(_sum_if(c.status.in_(("pending", "approved")), c.creator_amount_paise).desc()).limit(20))).all()
    unique_clicks = (await session.execute(
        select(func.count()).select_from(ProductClick).join(AffiliateLink, AffiliateLink.id == ProductClick.affiliate_link_id)
        .where(AffiliateLink.creator_id == creator_id, ProductClick.is_unique.is_(True),
               ProductClick.is_suspected_fraud.is_(False))
    )).scalar_one()
    conversions = int(totals[3])
    return {
        "totals": {"pending_paise": int(totals[0]), "approved_paise": int(totals[1]), "reversed_paise": int(totals[2])},
        "by_month": [{"month": m, "pending_paise": int(p), "approved_paise": int(a), "reversed_paise": int(r),
                      "conversions": n} for m, p, a, r, n in by_month],
        "by_product": [{"product_id": pid, "product_name": name, "conversions": n, "earnings_paise": int(e)}
                       for pid, name, n, e in by_product],
        "unique_clicks": unique_clicks, "conversions": conversions,
        "conversion_rate_bps": conversions * 10_000 // unique_clicks if unique_clicks else 0,
    }


async def creator_conversions(session: AsyncSession, creator_id: int, page: PaginationParams,
                              status: str | None = None) -> tuple[list[dict[str, Any]], int]:
    where = [AffiliateConversion.creator_id == creator_id]
    if status:
        where.append(AffiliateConversion.status == status)
    total = (await session.execute(select(func.count()).select_from(AffiliateConversion).where(*where))).scalar_one()
    rows = (await session.execute(
        select(AffiliateConversion, AffiliateCommission)
        .outerjoin(AffiliateCommission, AffiliateCommission.conversion_id == AffiliateConversion.id).where(*where)
        .order_by(AffiliateConversion.ordered_at.desc(), AffiliateConversion.id.desc())
        .limit(page.limit).offset(page.offset)
    )).all()
    return [{
        "id": v.id, "merchant_id": v.merchant_id, "product_id": v.product_id, "link_id": v.link_id,
        "order_amount_paise": v.order_amount_paise, "order_status": v.order_status, "status": v.status,
        "ordered_at": v.ordered_at, "eligible_at": v.eligible_at, "held_for_review": v.held_for_review,
        "creator_amount_paise": c.creator_amount_paise if c else 0, "commission_status": c.status if c else None,
    } for v, c in rows], total


async def clicks_summary(session: AsyncSession, creator_id: int, days: int) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    p = ProductClick
    where = [AffiliateLink.creator_id == creator_id, p.created_at >= since]
    joined = select().select_from(p).join(AffiliateLink, AffiliateLink.id == p.affiliate_link_id).where(*where)
    counted = and_(p.is_unique.is_(True), p.is_suspected_fraud.is_(False))
    total, unique, dup, flagged = (await session.execute(joined.add_columns(
        func.count(), _sum_if(counted, 1), _sum_if(p.is_unique.is_(False), 1), _sum_if(p.is_suspected_fraud, 1),
    ))).one()
    by_source = (await session.execute(joined.where(counted).add_columns(p.source, func.count())
                                       .group_by(p.source).order_by(func.count().desc()))).all()
    day = func.to_char(func.date_trunc("day", func.timezone("UTC", p.created_at)), "YYYY-MM-DD")
    by_day = (await session.execute(joined.where(counted).add_columns(day.label("d"), func.count())
                                    .group_by("d").order_by("d"))).all()
    return {"days": days, "total_clicks": int(total), "unique_clicks": int(unique), "duplicate_clicks": int(dup),
            "flagged_clicks": int(flagged), "by_source": [{"source": s, "clicks": n} for s, n in by_source],
            "by_day": [{"day": d, "clicks": n} for d, n in by_day]}


def conversion_out(conv: AffiliateConversion, commission: AffiliateCommission | None) -> dict[str, Any]:
    data = {k: getattr(conv, k) for k in (
        "id", "merchant_id", "merchant_order_id", "link_id", "click_id", "creator_id", "product_id", "program_id",
        "campaign_id", "order_amount_paise", "commission_paise", "currency", "order_status", "status", "ordered_at",
        "eligible_at", "approved_at", "reversed_at", "held_for_review", "review_reason", "source", "created_at")}
    data["commission"] = commission
    return data


async def admin_conversions(session: AsyncSession, page: PaginationParams, *, status: str | None = None,
                            held: bool | None = None, merchant_id: int | None = None
                            ) -> tuple[list[dict[str, Any]], int]:
    where = []
    if status:
        where.append(AffiliateConversion.status == status)
    if held is not None:
        where.append(AffiliateConversion.held_for_review.is_(held))
    if merchant_id is not None:
        where.append(AffiliateConversion.merchant_id == merchant_id)
    total = (await session.execute(select(func.count()).select_from(AffiliateConversion).where(*where))).scalar_one()
    rows = (await session.execute(
        select(AffiliateConversion, AffiliateCommission)
        .outerjoin(AffiliateCommission, AffiliateCommission.conversion_id == AffiliateConversion.id).where(*where)
        .order_by(AffiliateConversion.created_at.desc(), AffiliateConversion.id.desc())
        .limit(page.limit).offset(page.offset)
    )).all()
    return [conversion_out(v, c) for v, c in rows], total


async def admin_overview(session: AsyncSession, days: int) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    p = ProductClick
    clicks, unique, flagged = (await session.execute(select(
        func.count(), _sum_if(and_(p.is_unique.is_(True), p.is_suspected_fraud.is_(False)), 1),
        _sum_if(p.is_suspected_fraud, 1),
    ).where(p.created_at >= since))).one()
    c, v = AffiliateCommission, AffiliateConversion
    in_window = v.created_at >= since
    conversions = (await session.execute(select(func.count()).select_from(v).where(in_window))).scalar_one()
    total_col = c.creator_amount_paise + c.platform_amount_paise
    pending, approved, reversed_, creator_approved, platform_approved = (await session.execute(
        select(_sum_if(c.status == "pending", total_col), _sum_if(c.status == "approved", total_col),
               _sum_if(c.status == "reversed", total_col), _sum_if(c.status == "approved", c.creator_amount_paise),
               _sum_if(c.status == "approved", c.platform_amount_paise))
        .select_from(c).join(v, v.id == c.conversion_id).where(in_window)
    )).one()
    settled = (
        select(AffiliateSettlement.merchant_id.label("mid"), func.sum(AffiliateSettlement.amount_paise).label("amt"))
        .group_by(AffiliateSettlement.merchant_id).subquery()
    )
    by_merchant = (await session.execute(
        select(Merchant.id, Merchant.name, func.count(v.id), _sum_if(c.status == "approved", total_col),
               _sum_if(c.status == "approved", c.platform_amount_paise),
               _sum_if(c.status == "approved", c.creator_amount_paise), func.coalesce(func.max(settled.c.amt), 0))
        .select_from(v).join(c, c.conversion_id == v.id).join(Merchant, Merchant.id == v.merchant_id)
        .outerjoin(settled, settled.c.mid == Merchant.id).where(in_window)
        .group_by(Merchant.id, Merchant.name).order_by(_sum_if(c.status == "approved", c.platform_amount_paise).desc())
    )).all()
    held_count = (await session.execute(select(func.count()).select_from(v).where(
        v.held_for_review.is_(True), v.status == "pending"))).scalar_one()
    held_rows = (await session.execute(
        select(v, c).outerjoin(c, c.conversion_id == v.id).where(v.held_for_review.is_(True), v.status == "pending")
        .order_by(v.created_at).limit(50)
    )).all()
    receivable = await ledger.balance(session, await ledger.get_account(session, "affiliate_receivable"))
    return {
        "days": days, "clicks": int(clicks), "unique_clicks": int(unique), "flagged_clicks": int(flagged),
        "fraud_flag_rate_bps": int(flagged) * 10_000 // int(clicks) if clicks else 0, "conversions": conversions,
        "commission_totals": {"pending_paise": int(pending), "approved_paise": int(approved),
                              "reversed_paise": int(reversed_), "creator_approved_paise": int(creator_approved),
                              "platform_approved_paise": int(platform_approved)},
        "platform_revenue_by_merchant": [
            {"merchant_id": mid, "merchant_name": name, "conversions": n, "commission_paise": int(tot),
             "platform_revenue_paise": int(plat), "creator_earnings_paise": int(cre), "settled_paise": int(st)}
            for mid, name, n, tot, plat, cre, st in by_merchant],
        "held_for_review_count": held_count,
        "held_for_review": [conversion_out(cv, cm) for cv, cm in held_rows],
        "affiliate_receivable_paise": receivable,
    }


async def require_creator_scope(principal_id: int, has_admin: bool, creator_id: int | None) -> int:
    if creator_id is None or creator_id == principal_id:
        return principal_id
    if not has_admin:
        raise Forbidden("You can only preview rules for yourself")
    return creator_id


# Posts and campaigns live in other modules; their reference checks are in app.services.references.
register_link_context_validator("post", references.affiliate_post_context)
register_link_context_validator("campaign", references.affiliate_campaign_context)
