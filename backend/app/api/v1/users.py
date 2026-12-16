"""User relationships and personal settings: follow graph, follow requests, blocks, mutes, preferences,
onboarding, privacy settings, personal data export and user search."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.schemas.common import Message, Page
from app.schemas.profiles import (
    FollowEntry,
    FollowResult,
    OnboardingIn,
    OnboardingOut,
    PreferencesIn,
    PreferencesOut,
    PrivacyIn,
    PrivacyOut,
    RelationEntry,
    UserSummary,
)
from app.services import follows as follow_svc
from app.services import privacy as privacy_svc
from app.services import profiles as profile_svc

router = APIRouter(prefix="/users", tags=["users"])

Editor = Annotated[CurrentUser, Depends(require_permissions("profile:update"))]
Engager = Annotated[CurrentUser, Depends(require_permissions("social:engage"))]


# ---------------------------------------------------------------- search
@router.get("/search", response_model=list[UserSummary])
async def search_users(
    principal: OptionalPrincipal, db: DbSession, q: Annotated[str, Query(min_length=1, max_length=30)],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> list[dict]:
    return await profile_svc.search_users(db, principal.id if principal else None, q, limit)


# ---------------------------------------------------------------- preferences, onboarding, privacy
@router.get("/me/preferences", response_model=PreferencesOut)
async def get_preferences(principal: Principal, db: DbSession) -> dict:
    return await profile_svc.get_preferences(db, principal.id)


@router.put("/me/preferences", response_model=PreferencesOut)
async def update_preferences(body: PreferencesIn, principal: Editor, db: DbSession) -> dict:
    return await profile_svc.update_preferences(db, principal.id, body)


@router.post("/me/onboarding", response_model=OnboardingOut)
async def onboarding(body: OnboardingIn, principal: Editor, db: DbSession) -> dict:
    return await profile_svc.onboard(db, principal.user, body)


@router.get("/me/privacy", response_model=PrivacyOut)
async def get_privacy(principal: Principal, db: DbSession) -> dict:
    return profile_svc.privacy_out(await profile_svc.get_privacy(db, principal.id))


@router.put("/me/privacy", response_model=PrivacyOut)
async def update_privacy(body: PrivacyIn, principal: Editor, db: DbSession) -> dict:
    return await profile_svc.update_privacy(db, principal.id, body)


@router.get("/me/export")
async def export_my_data(principal: Principal, db: DbSession) -> dict[str, Any]:
    """Machine-readable copy of the caller's personal data (DPDP right of access)."""
    return await privacy_svc.export_user_data(db, principal.user)


# ---------------------------------------------------------------- follow requests & own graph
@router.get("/me/follow-requests", response_model=Page[FollowEntry])
async def follow_requests(principal: Principal, db: DbSession, page: Pagination) -> Page:
    return await follow_svc.list_follow_requests(db, principal.id, page)


@router.post("/me/follow-requests/{follower_id}/accept", response_model=Message)
async def accept_request(follower_id: int, principal: Principal, db: DbSession) -> Message:
    await follow_svc.accept_request(db, principal.user, follower_id)
    return Message(message="Follow request accepted")


@router.post("/me/follow-requests/{follower_id}/reject", response_model=Message)
async def reject_request(follower_id: int, principal: Principal, db: DbSession) -> Message:
    await follow_svc.reject_request(db, principal.id, follower_id)
    return Message(message="Follow request rejected")


@router.delete("/me/followers/{follower_id}", response_model=Message)
async def remove_follower(follower_id: int, principal: Principal, db: DbSession) -> Message:
    await follow_svc.remove_follower(db, principal.id, follower_id)
    return Message(message="Follower removed")


@router.get("/me/blocked", response_model=Page[RelationEntry])
async def list_blocked(principal: Principal, db: DbSession, page: Pagination) -> Page:
    return await follow_svc.list_blocked(db, principal.id, page)


@router.get("/me/muted", response_model=Page[RelationEntry])
async def list_muted(principal: Principal, db: DbSession, page: Pagination) -> Page:
    return await follow_svc.list_muted(db, principal.id, page)


# ---------------------------------------------------------------- other users
@router.post("/{user_id}/follow", response_model=FollowResult, status_code=status.HTTP_200_OK)
async def follow(user_id: int, principal: Engager, db: DbSession) -> FollowResult:
    result = await follow_svc.follow(db, principal.user, user_id)
    return FollowResult(user_id=user_id, status=result)


@router.delete("/{user_id}/follow", response_model=FollowResult)
async def unfollow(user_id: int, principal: Principal, db: DbSession) -> FollowResult:
    await follow_svc.unfollow(db, principal.id, user_id)
    return FollowResult(user_id=user_id, status=None)


@router.get("/{user_id}/followers", response_model=Page[FollowEntry])
async def list_followers(user_id: int, principal: OptionalPrincipal, db: DbSession, page: Pagination) -> Page:
    return await follow_svc.list_followers(db, principal.id if principal else None, user_id, page)


@router.get("/{user_id}/following", response_model=Page[FollowEntry])
async def list_following(user_id: int, principal: OptionalPrincipal, db: DbSession, page: Pagination) -> Page:
    return await follow_svc.list_following(db, principal.id if principal else None, user_id, page)


@router.post("/{user_id}/block", response_model=Message)
async def block(user_id: int, principal: Principal, db: DbSession) -> Message:
    await follow_svc.block(db, principal.id, user_id)
    return Message(message="User blocked")


@router.delete("/{user_id}/block", response_model=Message)
async def unblock(user_id: int, principal: Principal, db: DbSession) -> Message:
    await follow_svc.unblock(db, principal.id, user_id)
    return Message(message="User unblocked")


@router.post("/{user_id}/mute", response_model=Message)
async def mute(user_id: int, principal: Principal, db: DbSession) -> Message:
    await follow_svc.mute(db, principal.id, user_id)
    return Message(message="User muted")


@router.delete("/{user_id}/mute", response_model=Message)
async def unmute(user_id: int, principal: Principal, db: DbSession) -> Message:
    await follow_svc.unmute(db, principal.id, user_id)
    return Message(message="User unmuted")
