"""Creator/stylist earnings wallet derived entirely from the ledger.

Other modules credit `earnings_pending` with transaction meta `{"available_at": <ISO-8601>}`.
`release_matured_earnings` (scheduler) moves matured amounts to `earnings_available` with key
`earning-release:{source_txn_id}`.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import String, and_, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.services import ledger

log = get_logger(__name__)

WALLET_CODES = ("earnings_pending", "earnings_available", "payout_reserved")
_INTERNAL_KINDS = ("earning_release", "payout_reserve", "payout_release", "payout_failed")


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


async def _unreleased_pending_credits(session: AsyncSession, *, owner_user_id: int | None = None, limit: int = 2000
                                      ) -> list[tuple[LedgerTransaction, LedgerEntry, LedgerAccount]]:
    release = aliased(LedgerTransaction)
    release_key = func.concat("earning-release:", cast(LedgerTransaction.id, String))
    stmt = (
        select(LedgerTransaction, LedgerEntry, LedgerAccount)
        .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .outerjoin(release, release.idempotency_key == release_key)
        .where(LedgerAccount.code == "earnings_pending", LedgerEntry.direction == "credit",
               LedgerTransaction.meta.has_key("available_at"), release.id.is_(None))
        .order_by(LedgerTransaction.id)
        .limit(limit)
    )
    if owner_user_id is not None:
        stmt = stmt.where(LedgerAccount.owner_user_id == owner_user_id)
    return list((await session.execute(stmt)).tuples().all())


async def _reversed_amount(session: AsyncSession, source_txn_id: int, pending_account_id: int) -> int:
    """Sum of earnings_pending debits made by clawbacks that name `source_txn_id` as the earning they reverse."""
    total = (await session.execute(
        select(func.coalesce(func.sum(LedgerEntry.amount_paise), 0))
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .where(LedgerEntry.account_id == pending_account_id, LedgerEntry.direction == "debit",
               LedgerTransaction.meta["reverses_transaction_id"].astext == str(source_txn_id))
    )).scalar_one()
    return int(total)


async def clawback_leg(session: AsyncSession, *, source_txn_id: int, owner_user_id: int, amount_paise: int
                       ) -> tuple[ledger.Leg, bool]:
    """Debit leg that takes back (part of) an earning credited by `source_txn_id`.

    Before the hold period ends the money is still in earnings_pending; afterwards it is in earnings_available
    (which may go negative and is netted against future earnings by the payout checks). The caller must put
    `reverses_transaction_id: source_txn_id` in the reversing transaction's meta so the release task nets it out.
    Returns the leg and whether the earning had already been released.
    """
    await ledger.get_account(session, "earnings_pending", owner_user_id=owner_user_id, lock=True)
    released = (await session.execute(select(LedgerTransaction.id).where(
        LedgerTransaction.idempotency_key == f"earning-release:{source_txn_id}"))).first() is not None
    code = "earnings_available" if released else "earnings_pending"
    account = await ledger.get_account(session, code, owner_user_id=owner_user_id)
    return ledger.Leg(account, "debit", amount_paise), released


async def release_matured_earnings(session: AsyncSession, now: datetime | None = None) -> int:
    """Move matured pending earnings to available. Returns the number of release transactions posted."""
    now = now or utcnow()
    grouped: dict[int, list[tuple[LedgerTransaction, LedgerEntry, LedgerAccount]]] = defaultdict(list)
    for txn, entry, account in await _unreleased_pending_credits(session):
        available_at = _parse_ts(txn.meta.get("available_at"))
        if available_at is None:
            log.warning("earning_bad_available_at", transaction_id=txn.id)
            continue
        if available_at <= now:
            grouped[txn.id].append((txn, entry, account))

    released = 0
    for txn_id, rows in grouped.items():
        legs: list[ledger.Leg] = []
        per_owner: dict[int, int] = defaultdict(int)
        for _, entry, account in rows:
            if account.owner_user_id is not None:
                per_owner[account.owner_user_id] += entry.amount_paise
        for owner, amount in per_owner.items():
            # Lock first: clawback_leg takes the same lock, so a reversal and a release never interleave.
            pending = await ledger.get_account(session, "earnings_pending", owner_user_id=owner, lock=True)
            amount -= await _reversed_amount(session, txn_id, pending.id)
            if amount <= 0:
                continue
            available = await ledger.get_account(session, "earnings_available", owner_user_id=owner)
            legs += [ledger.Leg(pending, "debit", amount), ledger.Leg(available, "credit", amount)]
        if not legs:
            continue
        source = rows[0][0]
        _, created = await ledger.post_transaction(
            session, kind="earning_release", idempotency_key=f"earning-release:{txn_id}", legs=legs,
            reference_type=source.reference_type, reference_id=source.reference_id,
            description="Earnings released after hold period", meta={"source_txn": txn_id, "source_kind": source.kind},
        )
        released += int(created)
    log.info("earnings_released", count=released)
    return released


async def wallet_summary(session: AsyncSession, user_id: int) -> dict[str, Any]:
    pending = await ledger.user_balance(session, user_id, "earnings_pending")
    available = await ledger.user_balance(session, user_id, "earnings_available")
    reserved = await ledger.user_balance(session, user_id, "payout_reserved")
    credit_rows = (
        await session.execute(
            select(LedgerTransaction.kind, func.coalesce(func.sum(LedgerEntry.amount_paise), 0))
            .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .where(LedgerAccount.owner_user_id == user_id, LedgerAccount.currency == "INR",
                   LedgerEntry.direction == "credit",
                   LedgerAccount.code.in_(("earnings_pending", "earnings_available")),
                   LedgerTransaction.kind.notin_(_INTERNAL_KINDS))
            .group_by(LedgerTransaction.kind)
        )
    ).all()
    by_source = {kind: int(total) for kind, total in credit_rows}
    next_release: datetime | None = None
    for txn, _, _ in await _unreleased_pending_credits(session, owner_user_id=user_id):
        ts = _parse_ts(txn.meta.get("available_at"))
        if ts is not None and (next_release is None or ts < next_release):
            next_release = ts
    paid_out = (
        await session.execute(
            select(func.coalesce(func.sum(LedgerEntry.amount_paise), 0))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
            .where(LedgerAccount.owner_user_id == user_id, LedgerAccount.code == "payout_reserved",
                   LedgerEntry.direction == "debit", LedgerTransaction.kind == "payout_paid")
        )
    ).scalar_one()
    return {
        "pending_paise": pending, "available_paise": available, "reserved_paise": reserved,
        "lifetime_earned_paise": sum(by_source.values()), "paid_out_paise": int(paid_out),
        "by_source": by_source, "next_release_at": next_release, "currency": "INR",
    }


def _statement_query(user_id: int, start: datetime | None, end: datetime | None):
    signed = case((LedgerEntry.direction == "credit", LedgerEntry.amount_paise), else_=-LedgerEntry.amount_paise)
    conditions = [LedgerAccount.owner_user_id == user_id, LedgerAccount.code.in_(WALLET_CODES),
                  LedgerAccount.currency == "INR"]
    if end is not None:
        conditions.append(LedgerEntry.created_at < end)
    inner = (
        select(
            LedgerEntry.id.label("entry_id"), LedgerEntry.created_at.label("created_at"),
            LedgerAccount.code.label("account"), LedgerEntry.direction.label("direction"),
            LedgerEntry.amount_paise.label("amount_paise"), LedgerTransaction.kind.label("kind"),
            LedgerTransaction.description.label("description"), LedgerTransaction.reference_type.label("reference_type"),
            LedgerTransaction.reference_id.label("reference_id"), LedgerTransaction.id.label("transaction_id"),
            func.sum(signed).over(partition_by=LedgerAccount.code, order_by=LedgerEntry.id).label("balance_after"),
        )
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .where(and_(*conditions))
        .subquery()
    )
    stmt = select(inner)
    if start is not None:
        stmt = stmt.where(inner.c.created_at >= start)
    return stmt, inner


async def statement(session: AsyncSession, user_id: int, *, start: datetime | None, end: datetime | None,
                    limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    stmt, inner = _statement_query(user_id, start, end)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await session.execute(stmt.order_by(inner.c.entry_id.desc()).limit(limit).offset(offset))
    ).mappings().all()
    return [dict(r) for r in rows], total


async def statement_csv(session: AsyncSession, user_id: int, *, start: datetime | None, end: datetime | None
                        ) -> AsyncIterator[str]:
    stmt, inner = _statement_query(user_id, start, end)
    rows = (await session.execute(stmt.order_by(inner.c.entry_id))).mappings().all()

    async def _gen() -> AsyncIterator[str]:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["date", "account", "type", "direction", "amount_inr", "balance_after_inr", "description",
                         "reference_type", "reference_id", "transaction_id"])
        for r in rows:
            writer.writerow([r["created_at"].isoformat(), r["account"], r["kind"], r["direction"],
                             f"{r['amount_paise'] / 100:.2f}", f"{int(r['balance_after']) / 100:.2f}",
                             _csv_safe(r["description"] or ""), r["reference_type"] or "", r["reference_id"] or "",
                             r["transaction_id"]])
            if buf.tell() > 16_384:
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
        yield buf.getvalue()

    return _gen()


def _csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value
