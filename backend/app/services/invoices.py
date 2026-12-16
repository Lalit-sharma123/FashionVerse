"""Billing: GST helpers, sale/refund ledger postings, tax invoices for every captured payment, brand
billing summaries, platform revenue reporting & reconciliation, and enterprise sales inquiries.

Prices on FashionVerse are GST-inclusive. When a payment is created its `tax_paise` is the GST
portion of the gross amount (rate from setting `tax.gst_bps`, snapshotted into `payment.meta`), so a
later rate change never alters what was charged. On capture:

    debit gateway_clearing (gross) / credit revenue:<source> (taxable) + credit tax_payable (tax)

Invoices are numbered `FV/<FY>/<000123>` with a row-locked per-financial-year counter (Indian FY:
April–March, Asia/Kolkata). `ensure_invoice_for_payment` is idempotent; `backfill_invoices` runs
from the scheduler so payments fulfilled by other modules' handlers get invoices too.
"""

from __future__ import annotations

import html
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import String, case, cast, func, literal, or_, select, true, union_all
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, NotFound
from app.core.logging import get_logger
from app.core.rate_limit import hit
from app.core.security import utcnow
from app.db.models.ads import AdCampaign
from app.db.models.billing import EnterpriseInquiry, Invoice, InvoiceCounter
from app.db.models.business import BrandProfile
from app.db.models.identity import User, UserProfile
from app.db.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.db.models.payments import Payment, PaymentWebhookEvent, Refund
from app.db.models.payouts import OPEN_PAYOUT_STATUSES, PayoutRequest
from app.db.models.subscriptions import Subscription, SubscriptionPlan
from app.services import ledger
from app.services.entitlements import get_live_subscription
from app.services.platform_settings import get_setting
from app.services.tenancy import ROLE_RANK, brand_role, require_brand_access

log = get_logger(__name__)

IST = ZoneInfo("Asia/Kolkata")
CAPTURED_STATUSES = ("captured", "refunded", "partially_refunded")
ESCROW_CODES = ("campaign_escrow", "booking_escrow", "ad_escrow")
PURPOSE_KIND = {
    "subscription": "subscription",
    "campaign_funding": "campaign_funding",
    "ad_campaign": "ad_campaign",
    "ai_credits": "ai_credits",
    "booking": "booking",
    "enterprise": "enterprise",
}
_DEFAULT_DESCRIPTIONS = {
    "subscription": "FashionVerse subscription",
    "campaign_funding": "Campaign funding",
    "ad_campaign": "Sponsored advertising budget",
    "ai_credits": "AI credits",
    "booking": "Stylist booking",
    "enterprise": "Enterprise services",
}


# ---------------------------------------------------------------- tax & ledger helpers
async def gst_bps(session: AsyncSession) -> int:
    return int(await get_setting(session, "tax.gst_bps"))


def split_inclusive(gross_paise: int, bps: int) -> tuple[int, int]:
    """Split a tax-inclusive amount into (taxable value, tax), integer paise, round half up."""
    if bps <= 0 or gross_paise <= 0:
        return gross_paise, 0
    taxable = (gross_paise * 10_000 + (10_000 + bps) // 2) // (10_000 + bps)
    return taxable, gross_paise - taxable


async def tax_for(session: AsyncSession, gross_paise: int) -> tuple[int, int]:
    """(tax_paise, bps) for a GST-inclusive gross amount using the current rate."""
    bps = await gst_bps(session)
    return split_inclusive(gross_paise, bps)[1], bps


async def record_captured_sale(session: AsyncSession, payment: Payment, revenue_source: str) -> None:
    """Post `payment-captured:{id}`: gateway cash in, revenue (taxable) + tax payable."""
    tax = min(payment.tax_paise, payment.amount_paise)
    clearing = await ledger.get_account(session, "gateway_clearing")
    revenue = await ledger.get_account(session, f"revenue:{revenue_source}")
    legs = [ledger.Leg(clearing, "debit", payment.amount_paise)]
    if payment.amount_paise - tax > 0:
        legs.append(ledger.Leg(revenue, "credit", payment.amount_paise - tax))
    if tax > 0:
        legs.append(ledger.Leg(await ledger.get_account(session, "tax_payable"), "credit", tax))
    await ledger.post_transaction(
        session, kind="payment_captured", idempotency_key=f"payment-captured:{payment.id}", legs=legs,
        reference_type="payment", reference_id=payment.id, description=f"{payment.purpose} payment captured",
    )


def refund_tax_portion(payment: Payment, refund_amount: int) -> int:
    """Tax share of a (partial) refund, proportional to the original payment's tax."""
    if payment.amount_paise <= 0:
        return 0
    return refund_amount * payment.tax_paise // payment.amount_paise


async def reverse_sale(session: AsyncSession, payment: Payment, refund: Refund, revenue_source: str,
                       *, actor_id: int | None = None) -> None:
    """Post `refund:{refund.id}`: reverse revenue and tax proportionally, cash back out of clearing."""
    tax = refund_tax_portion(payment, refund.amount_paise)
    clearing = await ledger.get_account(session, "gateway_clearing")
    legs = [ledger.Leg(clearing, "credit", refund.amount_paise)]
    if refund.amount_paise - tax > 0:
        legs.append(ledger.Leg(await ledger.get_account(session, f"revenue:{revenue_source}"), "debit",
                               refund.amount_paise - tax))
    if tax > 0:
        legs.append(ledger.Leg(await ledger.get_account(session, "tax_payable"), "debit", tax))
    await ledger.post_transaction(
        session, kind="refund", idempotency_key=f"refund:{refund.id}", legs=legs, reference_type="refund",
        reference_id=refund.id, description=f"Refund of {payment.purpose} payment {payment.id}",
        created_by_id=actor_id,
    )
    await sync_invoice_refund(session, payment)


# ---------------------------------------------------------------- invoices
def financial_year(moment: datetime) -> str:
    local = moment.astimezone(IST)
    start = local.year if local.month >= 4 else local.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


async def next_invoice_number(session: AsyncSession, issued_at: datetime) -> str:
    fy = financial_year(issued_at)
    await session.execute(pg_insert(InvoiceCounter).values(fy=fy, last_number=0).on_conflict_do_nothing())
    counter = (
        await session.execute(select(InvoiceCounter).where(InvoiceCounter.fy == fy).with_for_update())
    ).scalar_one()
    counter.last_number += 1
    await session.flush()
    return f"FV/{fy}/{counter.last_number:06d}"


async def _bill_to_brand(session: AsyncSession, payment: Payment, user: User) -> BrandProfile | None:
    brand_id: Any = (payment.meta or {}).get("brand_id")
    if brand_id is None and payment.reference_type == "ad_campaign":
        brand_id = (
            await session.execute(select(AdCampaign.brand_id).where(AdCampaign.id == int(payment.reference_id)))
        ).scalar_one_or_none()
    if brand_id is not None:
        brand = await session.get(BrandProfile, int(brand_id))
        if brand is not None:
            return brand
    if user.account_type in ("brand", "agency"):
        return (
            await session.execute(
                select(BrandProfile).where(BrandProfile.owner_user_id == user.id, BrandProfile.deleted_at.is_(None))
                .order_by(BrandProfile.id).limit(1)
            )
        ).scalar_one_or_none()
    return None


async def ensure_invoice_for_payment(session: AsyncSession, payment: Payment) -> Invoice | None:
    """Create the tax invoice for a captured payment (idempotent). Returns None for uncaptured payments."""
    if payment.status not in CAPTURED_STATUSES:
        return None
    # Serialise concurrent creators on the payment row.
    await session.execute(select(Payment.id).where(Payment.id == payment.id).with_for_update())
    existing = (await session.execute(select(Invoice).where(Invoice.payment_id == payment.id))).scalar_one_or_none()
    if existing is not None:
        return existing

    user = await session.get(User, payment.user_id)
    if user is None:  # pragma: no cover - FK guarantees the user
        raise NotFound("Payer not found")
    profile = await session.get(UserProfile, user.id)
    brand = await _bill_to_brand(session, payment, user)
    bill_to: dict[str, Any] = {"name": profile.display_name if profile else user.username, "email": user.email}
    if brand is not None:
        bill_to.update({"brand_id": brand.id, "name": brand.legal_name or brand.name, "brand_name": brand.name,
                        "gstin": brand.gstin, "city": brand.city, "country": brand.country,
                        "email": brand.contact_email or user.email})

    meta = payment.meta or {}
    tax = min(payment.tax_paise, payment.amount_paise)
    subtotal = payment.amount_paise - tax
    tax_bps = int(meta.get("tax_bps") or (await gst_bps(session) if tax else 0))
    seller = dict(await get_setting(session, "billing.seller"))
    description = str(meta.get("description") or f"{_DEFAULT_DESCRIPTIONS.get(payment.purpose, 'Payment')} "
                                                   f"#{payment.reference_id}")
    issued_at = payment.captured_at or utcnow()
    invoice = Invoice(
        number=await next_invoice_number(session, issued_at), user_id=user.id,
        brand_id=brand.id if brand else None, payment_id=payment.id,
        kind=PURPOSE_KIND.get(payment.purpose, "enterprise"), bill_to=bill_to, seller=seller,
        line_items=[{"description": description[:300], "quantity": 1, "unit_price_paise": subtotal,
                     "amount_paise": subtotal, "sac": seller.get("sac_code") or None}],
        subtotal_paise=subtotal, tax_paise=tax, tax_bps=tax_bps, total_paise=payment.amount_paise,
        refunded_paise=payment.refunded_paise, currency=payment.currency, issued_at=issued_at,
        status="refunded" if payment.status == "refunded" else "issued",
    )
    session.add(invoice)
    await session.flush()
    log.info("invoice_issued", invoice_id=invoice.id, number=invoice.number, payment_id=payment.id)
    return invoice


async def sync_invoice_refund(session: AsyncSession, payment: Payment) -> None:
    invoice = (await session.execute(select(Invoice).where(Invoice.payment_id == payment.id))).scalar_one_or_none()
    if invoice is None:
        return
    invoice.refunded_paise = payment.refunded_paise
    if payment.refunded_paise >= payment.amount_paise:
        invoice.status = "refunded"
    await session.flush()


async def backfill_invoices(session: AsyncSession, *, batch_size: int = 500) -> int:
    """Scheduler: issue invoices for captured payments that have none; sync refund state. Returns count."""
    missing = (
        await session.execute(
            select(Payment)
            .outerjoin(Invoice, Invoice.payment_id == Payment.id)
            .where(Payment.status.in_(CAPTURED_STATUSES), Invoice.id.is_(None))
            .order_by(Payment.captured_at.nulls_last(), Payment.id)
            .limit(batch_size)
            .with_for_update(of=Payment, skip_locked=True)
        )
    ).scalars().all()
    created = 0
    for payment in missing:
        if await ensure_invoice_for_payment(session, payment) is not None:
            created += 1
    stale = (
        await session.execute(
            select(Payment).join(Invoice, Invoice.payment_id == Payment.id)
            .where(Payment.refunded_paise != Invoice.refunded_paise).limit(batch_size)
        )
    ).scalars().all()
    for payment in stale:
        await sync_invoice_refund(session, payment)
    return created


async def get_invoice_for_viewer(session: AsyncSession, *, user_id: int, permissions: set[str],
                                 invoice_id: int) -> Invoice:
    invoice = await session.get(Invoice, invoice_id)
    if invoice is None:
        raise NotFound("Invoice not found")
    if invoice.user_id == user_id or "admin:finance" in permissions:
        return invoice
    if invoice.brand_id is not None and "billing:manage" in permissions:
        role = await brand_role(session, user_id, invoice.brand_id)
        if role is not None and ROLE_RANK[role] >= ROLE_RANK["manager"]:
            return invoice
    raise NotFound("Invoice not found")


async def list_invoices(session: AsyncSession, *, user_id: int, brand_id: int | None, limit: int, offset: int
                        ) -> tuple[list[Invoice], int]:
    if brand_id is not None:
        await require_brand_access(session, user_id, brand_id, min_role="manager")
        where = Invoice.brand_id == brand_id
    else:
        where = Invoice.user_id == user_id
    total = (await session.execute(select(func.count()).select_from(Invoice).where(where))).scalar_one()
    items = (
        await session.execute(select(Invoice).where(where).order_by(Invoice.issued_at.desc(), Invoice.id.desc())
                              .limit(limit).offset(offset))
    ).scalars().all()
    return list(items), total


def _inr(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    rupees, p = divmod(abs(paise), 100)
    return f"{sign}₹{rupees:,}.{p:02d}"


def render_invoice_html(invoice: Invoice) -> str:
    """Printable GST tax invoice. Every interpolated value is HTML-escaped."""
    e = html.escape
    seller, bill_to = invoice.seller or {}, invoice.bill_to or {}
    buyer_state = (bill_to.get("gstin") or "")[:2]
    seller_state = seller.get("state_code") or (seller.get("gstin") or "")[:2]
    intra_state = bool(seller_state) and buyer_state == seller_state
    rate = invoice.tax_bps / 100
    if invoice.tax_paise and intra_state:
        half = invoice.tax_paise // 2
        tax_rows = (f"<tr><td>CGST @ {rate / 2:g}%</td><td class='r'>{_inr(half)}</td></tr>"
                    f"<tr><td>SGST @ {rate / 2:g}%</td><td class='r'>{_inr(invoice.tax_paise - half)}</td></tr>")
    elif invoice.tax_paise:
        tax_rows = f"<tr><td>IGST @ {rate:g}%</td><td class='r'>{_inr(invoice.tax_paise)}</td></tr>"
    else:
        tax_rows = "<tr><td>Tax</td><td class='r'>₹0.00</td></tr>"
    lines = "".join(
        f"<tr><td>{e(str(li.get('description', '')))}</td><td>{e(str(li.get('sac') or ''))}</td>"
        f"<td class='r'>{int(li.get('quantity', 1))}</td><td class='r'>{_inr(int(li.get('amount_paise', 0)))}</td></tr>"
        for li in invoice.line_items
    )
    buyer_lines = "".join(
        f"<div>{e(label)}{e(str(bill_to[key]))}</div>"
        for key, label in (("name", ""), ("brand_name", ""), ("email", ""), ("gstin", "GSTIN: "),
                           ("city", ""), ("country", ""))
        if bill_to.get(key)
    )
    refund_row = (f"<tr><td>Refunded</td><td class='r'>-{_inr(invoice.refunded_paise)}</td></tr>"
                  if invoice.refunded_paise else "")
    issued = invoice.issued_at.astimezone(IST).strftime("%d %b %Y")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Invoice {e(invoice.number)}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:800px;margin:2rem auto;color:#111}}
table{{width:100%;border-collapse:collapse;margin-top:1rem}}td,th{{border-bottom:1px solid #ddd;padding:.4rem;
text-align:left}}.r{{text-align:right}}.muted{{color:#666}}@media print{{body{{margin:0}}}}</style></head>
<body><h1>Tax Invoice</h1>
<p><strong>{e(invoice.number)}</strong> · Issued {e(issued)} · Status: {e(invoice.status)}</p>
<div style="display:flex;justify-content:space-between">
<div><h3>From</h3><div>{e(str(seller.get('legal_name') or 'FashionVerse'))}</div>
<div>{e(str(seller.get('address') or ''))}</div>
<div>{('GSTIN: ' + e(str(seller['gstin']))) if seller.get('gstin') else ''}</div></div>
<div><h3>Bill to</h3>{buyer_lines}</div></div>
<table><thead><tr><th>Description</th><th>SAC</th><th class="r">Qty</th><th class="r">Taxable value</th></tr>
</thead><tbody>{lines}</tbody></table>
<table><tbody><tr><td>Subtotal</td><td class="r">{_inr(invoice.subtotal_paise)}</td></tr>{tax_rows}
<tr><th>Total ({e(invoice.currency)})</th><th class="r">{_inr(invoice.total_paise)}</th></tr>{refund_row}</tbody></table>
<p class="muted">Prices are inclusive of GST. This is a computer-generated invoice.</p></body></html>"""


async def list_transactions(session: AsyncSession, user_id: int, *, limit: int, offset: int
                            ) -> tuple[list[dict[str, Any]], int]:
    pays = select(
        literal("payment").label("type"), Payment.id.label("id"), Payment.id.label("payment_id"),
        Payment.purpose.label("purpose"), Payment.amount_paise.label("amount_paise"),
        Payment.status.label("status"), Payment.created_at.label("created_at"),
    ).where(Payment.user_id == user_id)
    refunds = select(
        literal("refund").label("type"), Refund.id.label("id"), Refund.payment_id.label("payment_id"),
        Payment.purpose.label("purpose"), Refund.amount_paise.label("amount_paise"),
        Refund.status.label("status"), Refund.created_at.label("created_at"),
    ).join(Payment, Payment.id == Refund.payment_id).where(Payment.user_id == user_id)
    u = union_all(pays, refunds).subquery()
    total = (await session.execute(select(func.count()).select_from(u))).scalar_one()
    rows = (
        await session.execute(
            select(u, Invoice.id.label("invoice_id"), Invoice.number.label("invoice_number"))
            .outerjoin(Invoice, Invoice.payment_id == u.c.payment_id)
            .order_by(u.c.created_at.desc(), u.c.id.desc()).limit(limit).offset(offset)
        )
    ).mappings().all()
    return [dict(r) for r in rows], total


# ---------------------------------------------------------------- brand billing summary
async def brand_billing_summary(session: AsyncSession, user_id: int, brand_id: int) -> dict[str, Any]:
    brand = await require_brand_access(session, user_id, brand_id, min_role="manager")
    rows = (
        await session.execute(
            select(Invoice.kind, func.sum(Invoice.total_paise - Invoice.refunded_paise), func.count())
            .where(Invoice.brand_id == brand.id).group_by(Invoice.kind)
        )
    ).all()
    sub = await get_live_subscription(session, brand.owner_user_id)
    plan = await session.get(SubscriptionPlan, sub.plan_id) if sub else None
    return {
        "brand_id": brand.id,
        "spend_by_kind": {kind: int(total or 0) for kind, total, _ in rows},
        "invoice_count": sum(int(c) for _, _, c in rows),
        "total_spend_paise": sum(int(total or 0) for _, total, _ in rows),
        "subscription": None if sub is None else {
            "id": sub.id, "plan_code": plan.code if plan else None, "plan_name": plan.name if plan else None,
            "status": sub.status, "billing_cycle": sub.billing_cycle,
            "current_period_end": sub.current_period_end, "cancel_at_period_end": sub.cancel_at_period_end,
        },
        "campaign_escrow_paise": await ledger.user_balance(session, brand.owner_user_id, "campaign_escrow"),
        "ad_budget_remaining_paise": await ledger.user_balance(session, brand.owner_user_id, "ad_escrow"),
    }


# ---------------------------------------------------------------- platform revenue reporting
def _signed_credit() -> Any:
    return case((LedgerEntry.direction == "credit", LedgerEntry.amount_paise), else_=-LedgerEntry.amount_paise)


async def _code_totals(session: AsyncSession, codes_filter: Any, start: datetime | None = None,
                       end: datetime | None = None) -> dict[str, int]:
    """Credits minus debits per account code (all owners), INR, optionally within a time range."""
    stmt = (
        select(LedgerAccount.code, func.coalesce(func.sum(_signed_credit()), 0))
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(LedgerAccount.currency == "INR", codes_filter)
        .group_by(LedgerAccount.code)
    )
    if start is not None:
        stmt = stmt.where(LedgerEntry.created_at >= start)
    if end is not None:
        stmt = stmt.where(LedgerEntry.created_at < end)
    return {code: int(total) for code, total in (await session.execute(stmt)).all()}


async def revenue_summary(session: AsyncSession, start: datetime, end: datetime) -> dict[str, Any]:
    if end <= start:
        raise BadRequest("'to' must be after 'from'")
    revenue = await _code_totals(session, LedgerAccount.code.like("revenue:%"), start, end)
    in_range = await _code_totals(session, LedgerAccount.code.in_(("tax_payable",)), start, end)
    balances = await _code_totals(session, LedgerAccount.code.in_(
        ("payout_reserved", "payouts_in_transit", "earnings_pending", "earnings_available", *ESCROW_CODES)))
    paid_in_range = (
        await session.execute(
            select(func.coalesce(func.sum(LedgerEntry.amount_paise), 0))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
            .where(LedgerAccount.code == "payouts_in_transit", LedgerEntry.direction == "credit",
                   LedgerTransaction.kind == "payout_paid", LedgerEntry.created_at >= start,
                   LedgerEntry.created_at < end)
        )
    ).scalar_one()
    refunds = (
        await session.execute(
            select(func.coalesce(func.sum(Refund.amount_paise), 0), func.count())
            .where(Refund.created_at >= start, Refund.created_at < end, Refund.status != "failed")
        )
    ).one()
    captured = (
        await session.execute(
            select(func.coalesce(func.sum(Payment.amount_paise), 0), func.count())
            .where(Payment.status.in_(CAPTURED_STATUSES), Payment.captured_at >= start, Payment.captured_at < end)
        )
    ).one()
    by_source = {code.split(":", 1)[1]: total for code, total in sorted(revenue.items())}
    return {
        "from": start, "to": end,
        "revenue_by_source": by_source,
        "total_revenue_paise": sum(by_source.values()),
        "gross_captured_paise": int(captured[0]), "payments_captured": int(captured[1]),
        "refunds_paise": int(refunds[0]), "refunds_count": int(refunds[1]),
        "tax_collected_paise": in_range.get("tax_payable", 0),
        "payouts": {
            "reserved_paise": balances.get("payout_reserved", 0),
            "in_transit_paise": balances.get("payouts_in_transit", 0),
            "paid_in_range_paise": int(paid_in_range),
            "creator_liability_paise": balances.get("earnings_pending", 0) + balances.get("earnings_available", 0),
        },
        "escrow_balances": {code: balances.get(code, 0) for code in ESCROW_CODES},
        "mrr_paise": await monthly_recurring_revenue(session),
    }


async def monthly_recurring_revenue(session: AsyncSession) -> int:
    rows = (
        await session.execute(
            select(Subscription.billing_cycle, func.coalesce(func.sum(Subscription.price_paise), 0))
            .where(Subscription.status.in_(("active", "past_due")))
            .group_by(Subscription.billing_cycle)
        )
    ).all()
    total = 0
    for cycle, amount in rows:
        total += int(amount) if cycle == "monthly" else int(amount) // 12
    return total


def _month_start(moment: datetime, back: int = 0) -> datetime:
    y, m = moment.year, moment.month - back
    while m <= 0:
        m += 12
        y -= 1
    return moment.replace(year=y, month=m, day=1, hour=0, minute=0, second=0, microsecond=0)


async def revenue_monthly(session: AsyncSession, months: int = 12) -> list[dict[str, Any]]:
    now = utcnow()
    start = _month_start(now, months - 1)
    month = func.to_char(func.date_trunc("month", func.timezone("UTC", LedgerEntry.created_at)), "YYYY-MM")
    rows = (
        await session.execute(
            select(month.label("m"), LedgerAccount.code, func.sum(_signed_credit()))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .where(LedgerAccount.code.like("revenue:%"), LedgerAccount.currency == "INR",
                   LedgerEntry.created_at >= start)
            .group_by("m", LedgerAccount.code)
        )
    ).all()
    buckets: dict[str, dict[str, int]] = {}
    for i in range(months - 1, -1, -1):
        buckets[_month_start(now, i).strftime("%Y-%m")] = {}
    for m, code, total in rows:
        if m in buckets:
            buckets[m][code.split(":", 1)[1]] = int(total)
    return [{"month": m, "by_source": src, "total_paise": sum(src.values())} for m, src in buckets.items()]


async def reconciliation(session: AsyncSession) -> dict[str, Any]:
    trial = await ledger.trial_balance(session)
    captured_total = (
        await session.execute(
            select(func.coalesce(func.sum(Payment.amount_paise), 0)).where(Payment.status.in_(CAPTURED_STATUSES))
        )
    ).scalar_one()
    capture_key = func.concat("payment-captured:", cast(Payment.id, String))
    clearing_debits = (
        await session.execute(
            select(func.coalesce(func.sum(LedgerEntry.amount_paise), 0))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
            .where(LedgerAccount.code == "gateway_clearing", LedgerEntry.direction == "debit",
                   LedgerTransaction.idempotency_key.like("payment-captured:%"))
        )
    ).scalar_one()
    unposted = (
        await session.execute(
            select(Payment.id).outerjoin(LedgerTransaction, LedgerTransaction.idempotency_key == capture_key)
            .where(Payment.status.in_(CAPTURED_STATUSES), LedgerTransaction.id.is_(None))
            .order_by(Payment.id).limit(100)
        )
    ).scalars().all()
    no_invoice = (
        await session.execute(
            select(Payment.id).outerjoin(Invoice, Invoice.payment_id == Payment.id)
            .where(Payment.status.in_(CAPTURED_STATUSES), Invoice.id.is_(None)).order_by(Payment.id).limit(100)
        )
    ).scalars().all()

    open_requests = dict(
        (await session.execute(
            select(PayoutRequest.user_id, func.sum(PayoutRequest.amount_paise))
            .where(PayoutRequest.status.in_(OPEN_PAYOUT_STATUSES)).group_by(PayoutRequest.user_id)
        )).all()
    )
    reserved = dict(
        (await session.execute(
            select(LedgerAccount.owner_user_id, func.sum(_signed_credit()))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .where(LedgerAccount.code == "payout_reserved", LedgerAccount.currency == "INR")
            .group_by(LedgerAccount.owner_user_id)
        )).all()
    )
    payout_mismatches = [
        {"user_id": uid, "open_requests_paise": int(open_requests.get(uid) or 0),
         "reserved_balance_paise": int(reserved.get(uid) or 0)}
        for uid in sorted(set(open_requests) | set(reserved), key=lambda x: x or 0)
        if int(open_requests.get(uid) or 0) != int(reserved.get(uid) or 0)
    ]
    failed_hooks = (
        await session.execute(
            select(PaymentWebhookEvent)
            .where(or_(PaymentWebhookEvent.status.notin_(("processed",)), PaymentWebhookEvent.error.is_not(None)))
            .order_by(PaymentWebhookEvent.created_at.desc()).limit(50)
        )
    ).scalars().all()
    pending_refunds = (
        await session.execute(select(func.count()).select_from(Refund).where(Refund.status == "pending"))
    ).scalar_one()
    return {
        "trial_balance": trial,
        "trial_balance_ok": all(v == 0 for v in trial.values()),
        "captured_payments_paise": int(captured_total),
        "gateway_clearing_capture_debits_paise": int(clearing_debits),
        "capture_difference_paise": int(captured_total) - int(clearing_debits),
        "payments_missing_ledger": list(unposted),
        "payments_missing_invoice": list(no_invoice),
        "payout_reserve_mismatches": payout_mismatches,
        "webhook_events_unprocessed": [
            {"id": ev.id, "event_id": ev.event_id, "event_type": ev.event_type, "status": ev.status,
             "error": ev.error, "created_at": ev.created_at} for ev in failed_hooks
        ],
        "refunds_pending": int(pending_refunds),
    }


def parse_range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    now = utcnow()
    end = end or now
    start = start or (end - timedelta(days=30))
    if start.tzinfo is None:
        start = start.replace(tzinfo=ZoneInfo("UTC"))
    if end.tzinfo is None:
        end = end.replace(tzinfo=ZoneInfo("UTC"))
    return start, end


# ---------------------------------------------------------------- enterprise inquiries
async def create_enterprise_inquiry(session: AsyncSession, *, data: dict[str, Any], user_id: int | None,
                                    client_ip: str) -> EnterpriseInquiry:
    limit = int(await get_setting(session, "enterprise.inquiries_per_hour"))
    await hit(f"enterprise-inquiry:ip{client_ip}", limit=limit, window_seconds=3600)
    inquiry = EnterpriseInquiry(user_id=user_id, **data)
    session.add(inquiry)
    await session.flush()
    log.info("enterprise_inquiry_received", inquiry_id=inquiry.id)
    return inquiry


async def list_enterprise_inquiries(session: AsyncSession, *, status: str | None, limit: int, offset: int
                                    ) -> tuple[list[EnterpriseInquiry], int]:
    where = true() if status is None else EnterpriseInquiry.status == status
    total = (await session.execute(select(func.count()).select_from(EnterpriseInquiry).where(where))).scalar_one()
    items = (
        await session.execute(select(EnterpriseInquiry).where(where).order_by(EnterpriseInquiry.created_at.desc())
                              .limit(limit).offset(offset))
    ).scalars().all()
    return list(items), total


async def update_enterprise_inquiry(session: AsyncSession, inquiry_id: int, *, status: str | None,
                                    notes: str | None, actor_id: int) -> EnterpriseInquiry:
    inquiry = await session.get(EnterpriseInquiry, inquiry_id)
    if inquiry is None:
        raise NotFound("Inquiry not found")
    if status is not None:
        inquiry.status = status
    if notes is not None:
        inquiry.notes = notes
    inquiry.handled_by_id = actor_id
    await session.flush()
    return inquiry

