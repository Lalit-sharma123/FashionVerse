from __future__ import annotations

from datetime import datetime

from app.schemas.common import Schema


class EarningsOut(Schema):
    pending_paise: int
    available_paise: int
    reserved_paise: int
    lifetime_earned_paise: int
    paid_out_paise: int
    by_source: dict[str, int]
    next_release_at: datetime | None
    currency: str


class StatementLineOut(Schema):
    entry_id: int
    transaction_id: int
    created_at: datetime
    account: str
    kind: str
    direction: str
    amount_paise: int
    balance_after: int
    description: str | None
    reference_type: str | None
    reference_id: str | None
