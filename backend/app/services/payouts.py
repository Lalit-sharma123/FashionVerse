"""Payout methods and the payout request workflow.

Ledger effects (all keyed by request id):
  request         payout-reserve:{id}   debit earnings_available / credit payout_reserved
  cancel/reject   payout-release:{id}   debit payout_reserved    / credit earnings_available
  mark paid       payout-paid:{id}      debit payout_reserved    / credit payouts_in_transit
  settle          payout-settled:{id}   debit payouts_in_transit / credit gateway_clearing
  bounce (paid)   payout-failed:{id}    debit payouts_in_transit / credit earnings_available
Bank/UPI details are encrypted at rest and only ever returned masked.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.core.logging import get_logger
from app.core.security import decrypt_field, encrypt_field, utcnow
from app.db.models.identity import User
from app.db.models.payouts import OPEN_PAYOUT_STATUSES, PayoutMethod, PayoutRequest
from app.services import ledger
from app.services.audit import audit
from app.services.notifications import notify
from app.services.platform_settings import get_setting

log = get_logger(__name__)

UPI_RE = re.compile(r"^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z]{2,64}$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
ACCOUNT_RE = re.compile(r"^\d{9,18}$")
PAYOUT_PERMISSIONS = ("payouts:request", "stylist:manage")


def can_request_payouts(permissions: set[str]) -> bool:
    return any(p in permissions for p in PAYOUT_PERMISSIONS)


# ---------------------------------------------------------------- methods
def _mask(method_type: str, details: dict[str, str]) -> str:
    if method_type == "upi":
        return f"UPI ••••@{details['vpa'].split('@', 1)[1]}"
    return f"Bank ••••{details['account_number'][-4:]} · {details['ifsc'][:4]}"


async def add_method(session: AsyncSession, user_id: int, *, method_type: str, vpa: str | None,
                     account_number: str | None, ifsc: str | None, account_holder_name: str | None,
                     make_default: bool) -> PayoutMethod:
    if method_type == "upi":
        if not vpa or not UPI_RE.match(vpa.strip()):
            raise BadRequest("Enter a valid UPI ID (e.g. name@okicici)", code="invalid_upi")
        details = {"vpa": vpa.strip().lower()}
    elif method_type == "bank":
        acct = (account_number or "").replace(" ", "")
        code = (ifsc or "").strip().upper()
        if not ACCOUNT_RE.match(acct):
            raise BadRequest("Account number must be 9-18 digits", code="invalid_account_number")
        if not IFSC_RE.match(code):
            raise BadRequest("Enter a valid IFSC code", code="invalid_ifsc")
        if not account_holder_name or len(account_holder_name.strip()) < 2:
            raise BadRequest("Account holder name is required", code="invalid_account_holder")
        details = {"account_number": acct, "ifsc": code, "account_holder_name": account_holder_name.strip()}
    else:
        raise BadRequest("Unsupported payout method")

    has_methods = (
        await session.execute(select(func.count()).select_from(PayoutMethod)
                              .where(PayoutMethod.user_id == user_id, PayoutMethod.deleted_at.is_(None)))
    ).scalar_one()
    is_default = make_default or has_methods == 0
    if is_default:
        await _clear_default(session, user_id)
    method = PayoutMethod(user_id=user_id, method_type=method_type, details_encrypted=encrypt_field(json.dumps(details)),
                          display_masked=_mask(method_type, details), is_default=is_default)
    session.add(method)
    await session.flush()
    await audit(session, actor_id=user_id, action="payout_method.add", entity_type="payout_method",
                entity_id=method.id, after={"display": method.display_masked})
    return method


async def _clear_default(session: AsyncSession, user_id: int) -> None:
    await session.execute(update(PayoutMethod).where(PayoutMethod.user_id == user_id, PayoutMethod.is_default.is_(True))
                          .values(is_default=False))
    await session.flush()


async def list_methods(session: AsyncSession, user_id: int) -> list[PayoutMethod]:
    return list((await session.execute(
        select(PayoutMethod).where(PayoutMethod.user_id == user_id, PayoutMethod.deleted_at.is_(None))
        .order_by(PayoutMethod.is_default.desc(), PayoutMethod.id)
    )).scalars())


async def _own_method(session: AsyncSession, user_id: int, method_id: int) -> PayoutMethod:
    method = await session.get(PayoutMethod, method_id)
    if method is None or method.deleted_at is not None or method.user_id != user_id:
        raise NotFound("Payout method not found")
    return method


async def set_default_method(session: AsyncSession, user_id: int, method_id: int) -> PayoutMethod:
    method = await _own_method(session, user_id, method_id)
    await _clear_default(session, user_id)
    method.is_default = True
    await session.flush()
    return method


async def delete_method(session: AsyncSession, user_id: int, method_id: int) -> None:
    method = await _own_method(session, user_id, method_id)
    in_use = (await session.execute(
        select(PayoutRequest.id).where(PayoutRequest.method_id == method.id,
                                       PayoutRequest.status.in_(OPEN_PAYOUT_STATUSES)).limit(1)
    )).first()
    if in_use:
        raise Conflict("This method is used by an open payout request", code="method_in_use")
    method.deleted_at = utcnow()
    method.is_default = False
    await session.flush()
    await audit(session, actor_id=user_id, action="payout_method.delete", entity_type="payout_method",
                entity_id=method.id)


def decrypt_method_details(method: PayoutMethod) -> dict[str, str]:
    """Server-side only (payout file generation / provider calls). Never return to clients."""
    return json.loads(decrypt_field(method.details_encrypted))


# ---------------------------------------------------------------- requests
async def _accounts(session: AsyncSession, user_id: int, *, lock_available: bool = False):
    available = await ledger.get_account(session, "earnings_available", owner_user_id=user_id, lock=lock_available)
    reserved = await ledger.get_account(session, "payout_reserved", owner_user_id=user_id)
    return available, reserved


async def request_payout(session: AsyncSession, user: User, permissions: set[str], *, amount_paise: int,
                         method_id: int | None) -> PayoutRequest:
    if not can_request_payouts(permissions):
        raise Forbidden("You do not have permission to request payouts")
    if user.email_verified_at is None or user.phone_verified_at is None:
        raise Forbidden("Verify your email and phone number before requesting a payout", code="kyc_required")
    minimum = int(await get_setting(session, "payout.minimum_paise"))
    if amount_paise < minimum:
        raise BadRequest(f"Minimum payout is ₹{minimum / 100:,.2f}", code="below_minimum",
                         details={"minimum_paise": minimum})
    if method_id is None:
        method = (await session.execute(
            select(PayoutMethod).where(PayoutMethod.user_id == user.id, PayoutMethod.deleted_at.is_(None),
                                       PayoutMethod.is_default.is_(True))
        )).scalar_one_or_none()
        if method is None:
            raise BadRequest("Add a payout method first", code="no_payout_method")
    else:
        method = await _own_method(session, user.id, method_id)

    available, reserved = await _accounts(session, user.id, lock_available=True)
    open_request = (await session.execute(
        select(PayoutRequest.id).where(PayoutRequest.user_id == user.id, PayoutRequest.status.in_(OPEN_PAYOUT_STATUSES))
    )).first()
    if open_request:
        raise Conflict("You already have a payout in progress", code="payout_open")
    balance = await ledger.balance(session, available)
    if balance < amount_paise:
        raise BadRequest("Amount exceeds your available balance", code="insufficient_balance",
                         details={"available_paise": balance})

    req = PayoutRequest(user_id=user.id, method_id=method.id, amount_paise=amount_paise, status="requested")
    session.add(req)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("You already have a payout in progress", code="payout_open") from exc
    await ledger.transfer(session, kind="payout_reserve", idempotency_key=f"payout-reserve:{req.id}", debit=available,
                          credit=reserved, amount=amount_paise, reference_type="payout_request", reference_id=req.id,
                          created_by_id=user.id)
    await notify(session, user_id=user.id, type="payout_update", title="Payout requested",
                 body=f"₹{amount_paise / 100:,.2f} to {method.display_masked} is awaiting review.",
                 data={"payout_request_id": req.id, "status": req.status})
    return req


async def _lock_request(session: AsyncSession, request_id: int) -> PayoutRequest:
    req = (await session.execute(select(PayoutRequest).where(PayoutRequest.id == request_id).with_for_update())
           ).scalar_one_or_none()
    if req is None:
        raise NotFound("Payout request not found")
    return req


async def _release(session: AsyncSession, req: PayoutRequest, actor_id: int | None) -> None:
    available, reserved = await _accounts(session, req.user_id)
    await ledger.transfer(session, kind="payout_release", idempotency_key=f"payout-release:{req.id}", debit=reserved,
                          credit=available, amount=req.amount_paise, reference_type="payout_request",
                          reference_id=req.id, created_by_id=actor_id)


async def _notify_status(session: AsyncSession, req: PayoutRequest, title: str, body: str) -> None:
    await notify(session, user_id=req.user_id, type="payout_update", title=title, body=body,
                 data={"payout_request_id": req.id, "status": req.status})


async def cancel_request(session: AsyncSession, user_id: int, request_id: int) -> PayoutRequest:
    req = await _lock_request(session, request_id)
    if req.user_id != user_id:
        raise NotFound("Payout request not found")
    if req.status != "requested":
        raise Conflict("Only payouts awaiting review can be cancelled", code="invalid_status")
    req.status = "cancelled"
    await session.flush()
    await _release(session, req, user_id)
    await _notify_status(session, req, "Payout cancelled", "The amount is back in your available balance.")
    return req


async def list_requests(session: AsyncSession, user_id: int, *, limit: int, offset: int
                        ) -> tuple[list[PayoutRequest], int]:
    where = PayoutRequest.user_id == user_id
    total = (await session.execute(select(func.count()).select_from(PayoutRequest).where(where))).scalar_one()
    items = (await session.execute(select(PayoutRequest).where(where).order_by(PayoutRequest.created_at.desc())
                                   .limit(limit).offset(offset))).scalars().all()
    return list(items), total


# ---------------------------------------------------------------- admin
def _snapshot(req: PayoutRequest) -> dict[str, Any]:
    return {"status": req.status, "amount_paise": req.amount_paise, "provider_reference": req.provider_reference}


async def _transition(session: AsyncSession, request_id: int, *, allowed: tuple[str, ...], actor_id: int,
                      action: str) -> tuple[PayoutRequest, dict[str, Any]]:
    req = await _lock_request(session, request_id)
    if req.status not in allowed:
        raise Conflict(f"Payout is {req.status}; cannot {action}", code="invalid_status")
    return req, _snapshot(req)


async def admin_approve(session: AsyncSession, request_id: int, *, actor_id: int) -> PayoutRequest:
    req, before = await _transition(session, request_id, allowed=("requested", "approved"), actor_id=actor_id,
                                    action="approve")
    req.status, req.reviewed_by_id, req.reviewed_at = "processing", actor_id, utcnow()
    await session.flush()
    await audit(session, actor_id=actor_id, action="payout.approve", entity_type="payout_request", entity_id=req.id,
                before=before, after=_snapshot(req))
    await _notify_status(session, req, "Payout approved", "Your payout is being processed.")
    return req


async def admin_mark_paid(session: AsyncSession, request_id: int, *, reference: str, actor_id: int) -> PayoutRequest:
    req, before = await _transition(session, request_id, allowed=("processing",), actor_id=actor_id,
                                    action="mark paid")
    reserved = await ledger.get_account(session, "payout_reserved", owner_user_id=req.user_id)
    transit = await ledger.get_account(session, "payouts_in_transit")
    await ledger.transfer(session, kind="payout_paid", idempotency_key=f"payout-paid:{req.id}", debit=reserved,
                          credit=transit, amount=req.amount_paise, reference_type="payout_request",
                          reference_id=req.id, created_by_id=actor_id, meta={"reference": reference})
    req.status, req.provider_reference, req.paid_at = "paid", reference, utcnow()
    method = await session.get(PayoutMethod, req.method_id)
    if method is not None and method.verified_at is None:
        method.verified_at = utcnow()
    await session.flush()
    await audit(session, actor_id=actor_id, action="payout.mark_paid", entity_type="payout_request",
                entity_id=req.id, before=before, after=_snapshot(req))
    await _notify_status(session, req, "Payout sent", f"₹{req.amount_paise / 100:,.2f} has been sent. Ref: {reference}")
    return req


async def admin_settle(session: AsyncSession, request_id: int, *, actor_id: int) -> PayoutRequest:
    req = await _lock_request(session, request_id)
    if req.status != "paid":
        raise Conflict("Only paid payouts can be settled", code="invalid_status")
    if req.settled_at is not None:
        raise Conflict("Payout already settled", code="already_settled")
    transit = await ledger.get_account(session, "payouts_in_transit")
    clearing = await ledger.get_account(session, "gateway_clearing")
    await ledger.transfer(session, kind="payout_settled", idempotency_key=f"payout-settled:{req.id}", debit=transit,
                          credit=clearing, amount=req.amount_paise, reference_type="payout_request",
                          reference_id=req.id, created_by_id=actor_id)
    req.settled_at = utcnow()
    await session.flush()
    await audit(session, actor_id=actor_id, action="payout.settle", entity_type="payout_request", entity_id=req.id,
                after=_snapshot(req))
    await _notify_status(session, req, "Payout completed", "Your bank has confirmed the payout.")
    return req


async def admin_reject(session: AsyncSession, request_id: int, *, reason: str, actor_id: int) -> PayoutRequest:
    req, before = await _transition(session, request_id, allowed=("requested", "approved"), actor_id=actor_id,
                                    action="reject")
    req.status, req.failure_reason = "rejected", reason
    req.reviewed_by_id, req.reviewed_at = actor_id, utcnow()
    await session.flush()
    await _release(session, req, actor_id)
    await audit(session, actor_id=actor_id, action="payout.reject", entity_type="payout_request", entity_id=req.id,
                before=before, after=_snapshot(req), reason=reason)
    await _notify_status(session, req, "Payout rejected", f"{reason} The amount is back in your available balance.")
    return req


async def admin_fail(session: AsyncSession, request_id: int, *, reason: str, actor_id: int) -> PayoutRequest:
    req, before = await _transition(session, request_id, allowed=("processing", "paid"), actor_id=actor_id,
                                    action="mark failed")
    if req.status == "paid":
        if req.settled_at is not None:
            raise Conflict("Settled payouts cannot be marked failed", code="invalid_status")
        transit = await ledger.get_account(session, "payouts_in_transit")
        available = await ledger.get_account(session, "earnings_available", owner_user_id=req.user_id)
        await ledger.transfer(session, kind="payout_failed", idempotency_key=f"payout-failed:{req.id}", debit=transit,
                              credit=available, amount=req.amount_paise, reference_type="payout_request",
                              reference_id=req.id, created_by_id=actor_id)
    else:
        await _release(session, req, actor_id)
    req.status, req.failure_reason = "failed", reason
    await session.flush()
    await audit(session, actor_id=actor_id, action="payout.fail", entity_type="payout_request", entity_id=req.id,
                before=before, after=_snapshot(req), reason=reason)
    await _notify_status(session, req, "Payout failed", f"{reason} The amount is back in your available balance.")
    return req


async def admin_queue(session: AsyncSession, *, status: str | None, limit: int, offset: int
                      ) -> tuple[list[dict[str, Any]], int]:
    stmt = (select(PayoutRequest, User.username, User.email, PayoutMethod.display_masked, PayoutMethod.method_type)
            .join(User, User.id == PayoutRequest.user_id).join(PayoutMethod, PayoutMethod.id == PayoutRequest.method_id))
    if status:
        stmt = stmt.where(PayoutRequest.status == status)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(PayoutRequest.created_at).limit(limit).offset(offset))).all()
    items = []
    for req, username, email, masked, mtype in rows:
        items.append({
            "request": req, "username": username, "email": email, "method_display": masked, "method_type": mtype,
            "available_paise": await ledger.user_balance(session, req.user_id, "earnings_available"),
            "reserved_paise": await ledger.user_balance(session, req.user_id, "payout_reserved"),
            "lifetime_paid_requests": (await session.execute(
                select(func.count()).select_from(PayoutRequest)
                .where(PayoutRequest.user_id == req.user_id, PayoutRequest.status == "paid"))).scalar_one(),
        })
    return items, total
