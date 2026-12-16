"""Extension points that let independent modules plug into moderation and disputes.

Moderation targets — each content module registers its reportable types:

    register_moderation_target("post", ModerationTarget(owner_of=..., hide=..., restore=...))

  * owner_of(session, target_id) -> owner user id, or None if the target does not exist
  * hide(session, target_id, reason)    remove/hide the content (soft)
  * restore(session, target_id)         undo a removal

Dispute subjects — modules with money at stake register how a dispute is validated and resolved:

    register_dispute_subject("booking", DisputeSubject(counterparty=..., resolve=...))

  * counterparty(session, subject_id, opener_id) -> the other party's user id; must raise
    Forbidden/NotFound if the opener is not a party to the subject
  * resolve(session, dispute, resolution, amount_paise, actor_id) applies the outcome (refund,
    release payment...). `resolution` is one of DISPUTE_RESOLUTIONS.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

DISPUTE_RESOLUTIONS = ("refund_full", "refund_partial", "release_payment", "no_action")


@dataclass
class FeedSlotRequest:
    user_id: int | None
    placement: str  # "feed" | "explore" | "product"
    count: int


# Feed injectors return sponsored items for a placement: list of {"post_id": int, "ad_creative_id": int,
# "label": "Sponsored", "sponsor_brand_id": int}. The feed must render the disclosure label.
FeedInjector = Callable[[AsyncSession, FeedSlotRequest], Awaitable[list[dict[str, Any]]]]
FEED_INJECTORS: list[FeedInjector] = []


def register_feed_injector(fn: FeedInjector) -> None:
    FEED_INJECTORS.append(fn)


@dataclass
class ModerationTarget:
    owner_of: Callable[[AsyncSession, int], Awaitable[int | None]]
    hide: Callable[[AsyncSession, int, str], Awaitable[None]]
    restore: Callable[[AsyncSession, int], Awaitable[None]]


@dataclass
class DisputeSubject:
    counterparty: Callable[[AsyncSession, int, int], Awaitable[int | None]]
    resolve: Callable[[AsyncSession, Any, str, int | None, int], Awaitable[None]]


MODERATION_TARGETS: dict[str, ModerationTarget] = {}
DISPUTE_SUBJECTS: dict[str, DisputeSubject] = {}


def register_moderation_target(target_type: str, target: ModerationTarget) -> None:
    MODERATION_TARGETS[target_type] = target


def register_dispute_subject(subject_type: str, subject: DisputeSubject) -> None:
    DISPUTE_SUBJECTS[subject_type] = subject
