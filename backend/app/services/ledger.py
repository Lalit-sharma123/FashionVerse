"""Double-entry ledger engine.

Every financial movement is a `LedgerTransaction` whose entries balance (sum of debits == sum of
credits). Transactions are idempotent by key. Balances are derived from entries and never edited.

Chart of accounts (code -> normal balance):
  Platform (owner NULL)
    gateway_clearing        debit   Cash received at the payment gateway, not yet settled
    affiliate_receivable    debit   Commissions owed to us by merchants/networks
    revenue:<source>        credit  Platform revenue by stream
    refunds_payable         credit  Refunds owed to customers
    payouts_in_transit      credit  Payouts initiated to creators/stylists, not yet confirmed
    tax_payable             credit  Indirect taxes collected
  Per user
    earnings_pending        credit  Earned, inside hold/return window — not withdrawable
    earnings_available      credit  Withdrawable earnings
    payout_reserved         credit  Reserved for a requested payout
    campaign_escrow         credit  Brand money held for a funded campaign/collaboration
    booking_escrow          credit  Customer money held for a stylist booking (owner = stylist)
    ad_escrow               credit  Prepaid ad budget not yet spent (owner = brand owner user)
    ai_credits              credit  Prepaid AI credits (in credits, not paise; currency 'CRD')

Earnings convention: credits to `earnings_pending` carry `meta={"available_at": <ISO-8601>}` on the
transaction; the earnings release task moves matured amounts to `earnings_available` with idempotency
key `earning-release:{transaction_id}`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict
from app.db.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction

Direction = Literal["debit", "credit"]

REVENUE_SOURCES = (
    "subscriptions", "brand_subscriptions", "campaign_fees", "affiliate", "ads", "stylist_commission",
    "ai_credits", "marketplace_fees", "enterprise",
)

NORMAL_BALANCE: dict[str, Direction] = {
    "gateway_clearing": "debit",
    "affiliate_receivable": "debit",
    "refunds_payable": "credit",
    "payouts_in_transit": "credit",
    "tax_payable": "credit",
    "earnings_pending": "credit",
    "earnings_available": "credit",
    "payout_reserved": "credit",
    "campaign_escrow": "credit",
    "booking_escrow": "credit",
    "ad_escrow": "credit",
    "ai_credits": "credit",
    "ai_credits_issued": "debit",
    **{f"revenue:{s}": "credit" for s in REVENUE_SOURCES},
}


@dataclass(frozen=True)
class Leg:
    account: LedgerAccount
    direction: Direction
    amount: int


async def get_account(
    session: AsyncSession, code: str, *, owner_user_id: int | None = None, currency: str = "INR",
    lock: bool = False,
) -> LedgerAccount:
    """Get or create a ledger account. Use `lock=True` to serialise balance-checked operations."""
    if code not in NORMAL_BALANCE:
        raise ValueError(f"Unknown ledger account code {code!r}")
    await session.execute(
        pg_insert(LedgerAccount)
        .values(owner_user_id=owner_user_id, code=code, currency=currency, normal_balance=NORMAL_BALANCE[code])
        .on_conflict_do_nothing()
    )
    stmt = select(LedgerAccount).where(
        LedgerAccount.code == code,
        LedgerAccount.currency == currency,
        LedgerAccount.owner_user_id.is_(None) if owner_user_id is None
        else LedgerAccount.owner_user_id == owner_user_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one()


async def post_transaction(
    session: AsyncSession,
    *,
    kind: str,
    idempotency_key: str,
    legs: Sequence[Leg],
    reference_type: str | None = None,
    reference_id: Any = None,
    description: str | None = None,
    meta: dict[str, Any] | None = None,
    created_by_id: int | None = None,
) -> tuple[LedgerTransaction, bool]:
    """Post a balanced transaction. Returns (transaction, created). Replays return the original."""
    if len(legs) < 2:
        raise BadRequest("A ledger transaction needs at least two legs")
    currencies = {leg.account.currency for leg in legs}
    if len(currencies) != 1:
        raise BadRequest("All legs of a transaction must share one currency")
    for leg in legs:
        if leg.amount <= 0:
            raise BadRequest("Ledger amounts must be positive")
    debits = sum(leg.amount for leg in legs if leg.direction == "debit")
    credits = sum(leg.amount for leg in legs if leg.direction == "credit")
    if debits != credits:
        raise BadRequest(f"Unbalanced transaction: debits {debits} != credits {credits}")

    result = await session.execute(
        pg_insert(LedgerTransaction)
        .values(
            kind=kind, idempotency_key=idempotency_key, reference_type=reference_type,
            reference_id=None if reference_id is None else str(reference_id), description=description,
            meta=meta or {}, created_by_id=created_by_id,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(LedgerTransaction.id)
    )
    txn_id = result.scalar_one_or_none()
    if txn_id is None:
        existing = (
            await session.execute(
                select(LedgerTransaction).where(LedgerTransaction.idempotency_key == idempotency_key)
            )
        ).scalar_one()
        if existing.kind != kind:
            raise Conflict("Idempotency key reused for a different operation")
        return existing, False

    session.add_all(
        LedgerEntry(transaction_id=txn_id, account_id=leg.account.id, direction=leg.direction,
                    amount_paise=leg.amount)
        for leg in legs
    )
    await session.flush()
    txn = (await session.execute(select(LedgerTransaction).where(LedgerTransaction.id == txn_id))).scalar_one()
    return txn, True


async def balance(session: AsyncSession, account: LedgerAccount) -> int:
    """Balance in the account's normal direction (positive = normal)."""
    signed = case(
        (LedgerEntry.direction == account.normal_balance, LedgerEntry.amount_paise),
        else_=-LedgerEntry.amount_paise,
    )
    value = (
        await session.execute(select(func.coalesce(func.sum(signed), 0)).where(LedgerEntry.account_id == account.id))
    ).scalar_one()
    return int(value)


async def user_balance(session: AsyncSession, user_id: int, code: str, currency: str = "INR") -> int:
    return await balance(session, await get_account(session, code, owner_user_id=user_id, currency=currency))


async def transfer(
    session: AsyncSession,
    *,
    kind: str,
    idempotency_key: str,
    debit: LedgerAccount,
    credit: LedgerAccount,
    amount: int,
    **kwargs: Any,
) -> tuple[LedgerTransaction, bool]:
    return await post_transaction(
        session, kind=kind, idempotency_key=idempotency_key,
        legs=[Leg(debit, "debit", amount), Leg(credit, "credit", amount)], **kwargs,
    )


async def trial_balance(session: AsyncSession) -> dict[str, int]:
    """Sum of debits minus credits across all entries per currency; must be zero."""
    signed = case((LedgerEntry.direction == "debit", LedgerEntry.amount_paise), else_=-LedgerEntry.amount_paise)
    rows = (
        await session.execute(
            select(LedgerAccount.currency, func.coalesce(func.sum(signed), 0))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .group_by(LedgerAccount.currency)
        )
    ).all()
    return {cur: int(total) for cur, total in rows}
