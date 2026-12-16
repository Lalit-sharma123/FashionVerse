"""Creator/platform split of affiliate commissions.

The split is fully configurable. For a conversion (creator, merchant, program, campaign, time) every
active rule whose scope matches is a candidate; the winner is the most specific:

    creator_agreement > campaign > program > merchant > global
    then creator-specific rules before generic ones, then higher `priority`, then the newest rule.

`creator_agreement` rules always name a creator; their optional `scope_id` restricts them to one merchant.
Rules of other scopes may also name a creator, in which case they only apply to that creator.
With no matching rule the setting `affiliate.default_creator_share_bps` applies. Nothing is hardcoded.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequest, NotFound
from app.core.security import utcnow
from app.db.models.affiliates import AffiliateProgram, CommissionRule
from app.db.models.commerce import Merchant, Product
from app.db.models.identity import User
from app.schemas.affiliates import RuleCreate, RuleUpdate
from app.schemas.common import PaginationParams
from app.services.audit import audit
from app.services.platform_settings import get_setting

SCOPE_RANK = {"creator_agreement": 5, "campaign": 4, "program": 3, "merchant": 2, "global": 1}
_FIELDS = ("scope", "scope_id", "creator_id", "creator_share_bps", "priority", "active_from", "active_until",
           "is_active", "note")


@dataclass
class Resolution:
    creator_share_bps: int
    rule: CommissionRule | None
    source: str  # "rule" | "default_setting"
    candidates: list[tuple[CommissionRule, bool, str]] = field(default_factory=list)

    @property
    def explanation(self) -> str:
        if self.rule is None:
            return (f"No active commission rule matches; the platform default "
                    f"affiliate.default_creator_share_bps = {self.creator_share_bps} applies.")
        r = self.rule
        who = f" for creator {r.creator_id}" if r.creator_id else ""
        target = f" {r.scope_id}" if r.scope_id is not None else ""
        return (f"Rule #{r.id} ({r.scope}{target}{who}, priority {r.priority}) is the most specific active rule: "
                f"creator receives {r.creator_share_bps} bps.")


def _rank(rule: CommissionRule) -> tuple[int, int, int, int]:
    return SCOPE_RANK[rule.scope], 1 if rule.creator_id is not None else 0, rule.priority, rule.id


def _applies(rule: CommissionRule, creator_id: int | None, at: datetime) -> tuple[bool, str]:
    if not rule.is_active:
        return False, "inactive"
    if rule.active_from is not None and rule.active_from > at:
        return False, "not yet active"
    if rule.active_until is not None and rule.active_until <= at:
        return False, "expired"
    if rule.creator_id is not None and rule.creator_id != creator_id:
        return False, "different creator"
    return True, "matches"


async def resolve(
    session: AsyncSession, *, creator_id: int | None, merchant_id: int | None, program_id: int | None,
    campaign_id: int | None, at: datetime | None = None,
) -> Resolution:
    at = at or utcnow()
    scope_match = [CommissionRule.scope == "global"]
    if merchant_id is not None:
        scope_match.append(and_(CommissionRule.scope == "merchant", CommissionRule.scope_id == merchant_id))
    if program_id is not None:
        scope_match.append(and_(CommissionRule.scope == "program", CommissionRule.scope_id == program_id))
    if campaign_id is not None:
        scope_match.append(and_(CommissionRule.scope == "campaign", CommissionRule.scope_id == campaign_id))
    if creator_id is not None:
        scope_match.append(and_(
            CommissionRule.scope == "creator_agreement", CommissionRule.creator_id == creator_id,
            or_(CommissionRule.scope_id.is_(None), CommissionRule.scope_id == merchant_id),
        ))
    rules = (await session.execute(select(CommissionRule).where(or_(*scope_match)))).scalars().all()
    candidates = [(r, *_applies(r, creator_id, at)) for r in sorted(rules, key=_rank, reverse=True)]
    winner = next((r for r, ok, _ in candidates if ok), None)
    if winner is not None:
        candidates = [(r, ok, "selected" if r is winner else (reason if not ok else "outranked"))
                      for r, ok, reason in candidates]
        return Resolution(winner.creator_share_bps, winner, "rule", candidates)
    default = int(await get_setting(session, "affiliate.default_creator_share_bps"))
    return Resolution(default, None, "default_setting", candidates)


async def preview(session: AsyncSession, *, creator_id: int, product_id: int | None, program_id: int | None,
                  campaign_id: int | None) -> dict[str, Any]:
    merchant_id = None
    if product_id is not None:
        product = await session.get(Product, product_id)
        if product is None or product.deleted_at is not None:
            raise NotFound("Product not found")
        merchant_id = product.merchant_id
        if program_id is None:
            from app.services.affiliates import default_program_for

            program = await default_program_for(session, product)
            program_id = program.id if program else None
    res = await resolve(session, creator_id=creator_id, merchant_id=merchant_id, program_id=program_id,
                        campaign_id=campaign_id)
    return {
        "creator_id": creator_id, "product_id": product_id, "merchant_id": merchant_id, "program_id": program_id,
        "campaign_id": campaign_id, "creator_share_bps": res.creator_share_bps,
        "platform_share_bps": 10_000 - res.creator_share_bps, "source": res.source, "rule": res.rule,
        "explanation": res.explanation,
        "candidates": [{"rule": r, "applies": ok, "reason": reason} for r, ok, reason in res.candidates],
    }


# ---------------------------------------------------------------- admin CRUD
def _snapshot(rule: CommissionRule) -> dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v := getattr(rule, k), datetime) else v) for k in _FIELDS}


async def _validate_targets(session: AsyncSession, scope: str, scope_id: int | None, creator_id: int | None) -> None:
    if scope == "merchant" or (scope == "creator_agreement" and scope_id is not None):
        if await session.get(Merchant, scope_id) is None:
            raise NotFound("Merchant not found")
    elif scope == "program" and await session.get(AffiliateProgram, scope_id) is None:
        raise NotFound("Affiliate program not found")
    if creator_id is not None:
        user = await session.get(User, creator_id)
        if user is None or user.deleted_at is not None:
            raise NotFound("Creator not found")


async def create_rule(session: AsyncSession, actor_id: int, data: RuleCreate) -> CommissionRule:
    await _validate_targets(session, data.scope, data.scope_id, data.creator_id)
    rule = CommissionRule(**data.model_dump(), created_by_id=actor_id)
    session.add(rule)
    await session.flush()
    await audit(session, actor_id=actor_id, action="commission_rule.create", entity_type="commission_rule",
                entity_id=rule.id, after=_snapshot(rule))
    return rule


async def get_rule(session: AsyncSession, rule_id: int, *, lock: bool = False) -> CommissionRule:
    stmt = select(CommissionRule).where(CommissionRule.id == rule_id)
    if lock:
        stmt = stmt.with_for_update()
    rule = (await session.execute(stmt)).scalar_one_or_none()
    if rule is None:
        raise NotFound("Commission rule not found")
    return rule


async def update_rule(session: AsyncSession, actor_id: int, rule_id: int, data: RuleUpdate) -> CommissionRule:
    rule = await get_rule(session, rule_id, lock=True)
    before = _snapshot(rule)
    changes = data.model_dump(exclude_unset=True)
    for key in ("creator_share_bps", "priority", "is_active"):
        if key in changes and changes[key] is None:
            raise BadRequest(f"'{key}' cannot be null")
    for key, value in changes.items():
        setattr(rule, key, value)
    if rule.active_from and rule.active_until and rule.active_until <= rule.active_from:
        raise BadRequest("active_until must be after active_from")
    await session.flush()
    await audit(session, actor_id=actor_id, action="commission_rule.update", entity_type="commission_rule",
                entity_id=rule.id, before=before, after=_snapshot(rule))
    return rule


async def deactivate_rule(session: AsyncSession, actor_id: int, rule_id: int) -> CommissionRule:
    """Rules are never hard-deleted: commissions keep a reference to the rule that priced them."""
    rule = await get_rule(session, rule_id, lock=True)
    before = _snapshot(rule)
    rule.is_active = False
    await session.flush()
    await audit(session, actor_id=actor_id, action="commission_rule.deactivate", entity_type="commission_rule",
                entity_id=rule.id, before=before, after=_snapshot(rule))
    return rule


async def list_rules(session: AsyncSession, page: PaginationParams, *, scope: str | None = None,
                     creator_id: int | None = None, active: bool | None = None) -> tuple[list[CommissionRule], int]:
    where = []
    if scope:
        where.append(CommissionRule.scope == scope)
    if creator_id is not None:
        where.append(CommissionRule.creator_id == creator_id)
    if active is not None:
        where.append(CommissionRule.is_active.is_(active))
    total = (await session.execute(select(func.count()).select_from(CommissionRule).where(*where))).scalar_one()
    items = (await session.execute(
        select(CommissionRule).where(*where).order_by(CommissionRule.created_at.desc(), CommissionRule.id.desc())
        .limit(page.limit).offset(page.offset)
    )).scalars().all()
    return list(items), total
