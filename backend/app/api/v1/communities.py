"""Community endpoints: discovery, membership, moderation, threads, comments, polls, ratings and events."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.schemas.challenges import LeaderboardOut
from app.schemas.common import Page
from app.schemas.communities import (
    BanRequest,
    CommentCreate,
    CommentOut,
    CommunityCreate,
    CommunityDetail,
    CommunityOut,
    CommunityUpdate,
    EventCreate,
    EventOut,
    EventUpdate,
    FlagRequest,
    JoinRequestIn,
    JoinRequestOut,
    JoinResult,
    MediaOut,
    MemberOut,
    PollOut,
    RatingIn,
    RatingOut,
    RemoveRequest,
    RoleChange,
    RsvpIn,
    RuleIn,
    RuleOut,
    RuleUpdate,
    ThreadCreate,
    ThreadOut,
    ThreadType,
    ThreadUpdate,
    VoteIn,
)
from app.services import communities as svc
from app.services import leaderboards

router = APIRouter(prefix="/communities", tags=["communities"])

Creator = Annotated[CurrentUser, Depends(require_permissions("communities:create"))]
Participant = Annotated[CurrentUser, Depends(require_permissions("communities:participate"))]
STAFF = "moderation:act"


def _staff(p: CurrentUser | None) -> bool:
    return p is not None and p.has(STAFF)


def _vid(p: CurrentUser | None) -> int | None:
    return p.id if p else None


def _no_content() -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ communities
@router.get("", response_model=Page[CommunityOut])
async def discover(db: DbSession, principal: OptionalPrincipal, page: Pagination,
                   q: str | None = Query(None, max_length=80), category: str | None = Query(None, max_length=50),
                   sort: Literal["popular", "new"] = "popular") -> Page[CommunityOut]:
    return await svc.discover(db, page, q=q, category=category, sort=sort, viewer_id=_vid(principal))


@router.post("", response_model=CommunityDetail, status_code=status.HTTP_201_CREATED)
async def create_community(body: CommunityCreate, principal: Creator, db: DbSession) -> CommunityDetail:
    community = await svc.create_community(db, principal.id, body)
    return await svc.community_detail(db, community, principal.id)


@router.get("/recommended", response_model=list[CommunityOut])
async def recommended(principal: Principal, db: DbSession,
                      limit: Annotated[int, Query(ge=1, le=50)] = 10) -> list[CommunityOut]:
    return await svc.recommended(db, principal.id, limit=limit)


@router.post("/media", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
async def upload_media(principal: Participant, image: Annotated[UploadFile, File()]) -> MediaOut:
    """Upload an image to use in threads (image_urls, this-or-that options) or as a cover."""
    return await svc.upload_media(principal.id, image)


@router.get("/{slug}", response_model=CommunityDetail)
async def get_community(slug: str, db: DbSession, principal: OptionalPrincipal) -> CommunityDetail:
    return await svc.community_detail(db, await svc.get_by_slug(db, slug), _vid(principal))


@router.patch("/{community_id}", response_model=CommunityDetail)
async def update_community(community_id: int, body: CommunityUpdate, principal: Principal,
                           db: DbSession) -> CommunityDetail:
    community = await svc.update_community(db, principal.id, community_id, body, staff=_staff(principal))
    return await svc.community_detail(db, community, principal.id)


@router.delete("/{community_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_community(community_id: int, principal: Principal, db: DbSession) -> Response:
    await svc.delete_community(db, principal.id, community_id, staff=_staff(principal))
    return _no_content()


@router.get("/{community_id}/leaderboard", response_model=LeaderboardOut)
async def community_leaderboard(community_id: int, db: DbSession, principal: OptionalPrincipal,
                                period: Literal["week", "month", "all"] = "week",
                                limit: Annotated[int, Query(ge=1, le=100)] = 50) -> LeaderboardOut:
    community = await svc.get_community(db, community_id)
    await svc.require_read(db, community, _vid(principal), staff=_staff(principal))
    return await leaderboards.leaderboard(db, period=period, community_id=community.id, limit=limit,
                                          viewer_id=_vid(principal))


# ------------------------------------------------------------------ membership
@router.post("/{community_id}/join", response_model=JoinResult)
async def join(community_id: int, principal: Participant, db: DbSession,
               body: JoinRequestIn | None = None) -> JoinResult:
    return await svc.join(db, principal.id, community_id, body.message if body else None)


@router.post("/{community_id}/leave", status_code=status.HTTP_204_NO_CONTENT)
async def leave(community_id: int, principal: Principal, db: DbSession) -> Response:
    await svc.leave(db, principal.id, community_id)
    return _no_content()


@router.get("/{community_id}/join-requests", response_model=list[JoinRequestOut])
async def join_requests(community_id: int, principal: Principal, db: DbSession) -> list[JoinRequestOut]:
    return await svc.list_join_requests(db, principal.id, community_id, staff=_staff(principal))


@router.post("/{community_id}/join-requests/{request_id}/approve", response_model=JoinRequestOut)
async def approve_request(community_id: int, request_id: int, principal: Principal, db: DbSession) -> JoinRequestOut:
    return await svc.decide_join_request(db, principal.id, community_id, request_id, approve=True,
                                         staff=_staff(principal))


@router.post("/{community_id}/join-requests/{request_id}/reject", response_model=JoinRequestOut)
async def reject_request(community_id: int, request_id: int, principal: Principal, db: DbSession) -> JoinRequestOut:
    return await svc.decide_join_request(db, principal.id, community_id, request_id, approve=False,
                                         staff=_staff(principal))


@router.get("/{community_id}/members", response_model=Page[MemberOut])
async def members(community_id: int, db: DbSession, principal: OptionalPrincipal, page: Pagination,
                  role: Literal["owner", "moderator", "member"] | None = None,
                  banned: bool = False) -> Page[MemberOut]:
    return await svc.list_members(db, _vid(principal), community_id, page, role=role, include_banned=banned,
                                  staff=_staff(principal))


@router.post("/{community_id}/members/{user_id}/role", response_model=MemberOut)
async def change_role(community_id: int, user_id: int, body: RoleChange, principal: Principal,
                      db: DbSession) -> MemberOut:
    return await svc.set_member_role(db, principal.id, community_id, user_id, body.role)


@router.post("/{community_id}/members/{user_id}/ban", status_code=status.HTTP_204_NO_CONTENT)
async def ban(community_id: int, user_id: int, principal: Principal, db: DbSession,
              body: BanRequest | None = None) -> Response:
    await svc.ban_member(db, principal.id, community_id, user_id, body.reason if body else None,
                         staff=_staff(principal))
    return _no_content()


@router.post("/{community_id}/members/{user_id}/unban", status_code=status.HTTP_204_NO_CONTENT)
async def unban(community_id: int, user_id: int, principal: Principal, db: DbSession) -> Response:
    await svc.unban_member(db, principal.id, community_id, user_id, staff=_staff(principal))
    return _no_content()


# ------------------------------------------------------------------ rules
@router.get("/{community_id}/rules", response_model=list[RuleOut])
async def rules(community_id: int, db: DbSession) -> list[RuleOut]:
    return await svc.list_rules(db, await svc.get_community(db, community_id))


@router.post("/{community_id}/rules", response_model=RuleOut, status_code=status.HTTP_201_CREATED)
async def create_rule(community_id: int, body: RuleIn, principal: Principal, db: DbSession) -> RuleOut:
    return await svc.create_rule(db, principal.id, community_id, body, staff=_staff(principal))


@router.patch("/{community_id}/rules/{rule_id}", response_model=RuleOut)
async def update_rule(community_id: int, rule_id: int, body: RuleUpdate, principal: Principal,
                      db: DbSession) -> RuleOut:
    return await svc.update_rule(db, principal.id, community_id, rule_id, body, staff=_staff(principal))


@router.delete("/{community_id}/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(community_id: int, rule_id: int, principal: Principal, db: DbSession) -> Response:
    await svc.delete_rule(db, principal.id, community_id, rule_id, staff=_staff(principal))
    return _no_content()


# ------------------------------------------------------------------ threads
@router.get("/{community_id}/threads", response_model=Page[ThreadOut])
async def list_threads(community_id: int, db: DbSession, principal: OptionalPrincipal, page: Pagination,
                       type_: Annotated[ThreadType | None, Query(alias="type")] = None,
                       sort: Literal["new", "top"] = "new") -> Page[ThreadOut]:
    return await svc.list_threads(db, _vid(principal), community_id, page, thread_type=type_, sort=sort,
                                  staff=_staff(principal))


@router.post("/{community_id}/threads", response_model=ThreadOut, status_code=status.HTTP_201_CREATED)
async def create_thread(community_id: int, body: ThreadCreate, principal: Participant, db: DbSession) -> ThreadOut:
    thread = await svc.create_thread(db, principal.id, community_id, body)
    return (await svc.threads_out(db, [thread], principal.id))[0]


@router.get("/threads/{thread_id}", response_model=ThreadOut)
async def get_thread(thread_id: int, db: DbSession, principal: OptionalPrincipal) -> ThreadOut:
    thread, _ = await svc.get_readable_thread(db, thread_id, _vid(principal), staff=_staff(principal))
    return (await svc.threads_out(db, [thread], _vid(principal)))[0]


@router.patch("/threads/{thread_id}", response_model=ThreadOut)
async def update_thread(thread_id: int, body: ThreadUpdate, principal: Principal, db: DbSession) -> ThreadOut:
    thread = await svc.update_thread(db, principal.id, thread_id, body)
    return (await svc.threads_out(db, [thread], principal.id))[0]


@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thread(thread_id: int, principal: Principal, db: DbSession) -> Response:
    await svc.delete_thread(db, principal.id, thread_id, staff=_staff(principal))
    return _no_content()


@router.post("/threads/{thread_id}/pin", response_model=ThreadOut)
async def pin_thread(thread_id: int, principal: Principal, db: DbSession, body: FlagRequest | None = None) -> ThreadOut:
    thread = await svc.set_thread_flag(db, principal.id, thread_id, "pinned", (body or FlagRequest()).value,
                                       staff=_staff(principal))
    return (await svc.threads_out(db, [thread], principal.id))[0]


@router.post("/threads/{thread_id}/lock", response_model=ThreadOut)
async def lock_thread(thread_id: int, principal: Principal, db: DbSession,
                      body: FlagRequest | None = None) -> ThreadOut:
    thread = await svc.set_thread_flag(db, principal.id, thread_id, "locked", (body or FlagRequest()).value,
                                       staff=_staff(principal))
    return (await svc.threads_out(db, [thread], principal.id))[0]


@router.post("/threads/{thread_id}/remove", status_code=status.HTTP_204_NO_CONTENT)
async def remove_thread(thread_id: int, body: RemoveRequest, principal: Principal, db: DbSession) -> Response:
    await svc.remove_thread(db, principal.id, thread_id, body.reason, staff=_staff(principal))
    return _no_content()


@router.get("/threads/{thread_id}/comments", response_model=Page[CommentOut])
async def list_comments(thread_id: int, db: DbSession, principal: OptionalPrincipal,
                        page: Pagination) -> Page[CommentOut]:
    return await svc.list_comments(db, _vid(principal), thread_id, page, staff=_staff(principal))


@router.post("/threads/{thread_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
async def create_comment(thread_id: int, body: CommentCreate, principal: Participant, db: DbSession) -> CommentOut:
    return await svc.create_comment(db, principal.id, thread_id, body)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(comment_id: int, principal: Principal, db: DbSession) -> Response:
    await svc.delete_comment(db, principal.id, comment_id, staff=_staff(principal))
    return _no_content()


@router.post("/comments/{comment_id}/remove", status_code=status.HTTP_204_NO_CONTENT)
async def remove_comment(comment_id: int, body: RemoveRequest, principal: Principal, db: DbSession) -> Response:
    await svc.remove_comment(db, principal.id, comment_id, body.reason, staff=_staff(principal))
    return _no_content()


@router.post("/threads/{thread_id}/vote", response_model=PollOut)
async def vote(thread_id: int, body: VoteIn, principal: Participant, db: DbSession) -> PollOut:
    return await svc.vote_poll(db, principal.id, thread_id, body.option_ids)


@router.get("/threads/{thread_id}/poll", response_model=PollOut)
async def poll_results(thread_id: int, db: DbSession, principal: OptionalPrincipal) -> PollOut:
    return await svc.poll_results(db, _vid(principal), thread_id, staff=_staff(principal))


@router.post("/threads/{thread_id}/rate", response_model=RatingOut)
async def rate(thread_id: int, body: RatingIn, principal: Participant, db: DbSession) -> RatingOut:
    return await svc.rate_thread(db, principal.id, thread_id, body.rating)


# ------------------------------------------------------------------ events
@router.get("/{community_id}/events", response_model=list[EventOut])
async def list_events(community_id: int, db: DbSession, principal: OptionalPrincipal,
                      include_past: bool = False) -> list[EventOut]:
    return await svc.list_events(db, _vid(principal), community_id, include_past=include_past,
                                 staff=_staff(principal))


@router.post("/{community_id}/events", response_model=EventOut, status_code=status.HTTP_201_CREATED)
async def create_event(community_id: int, body: EventCreate, principal: Principal, db: DbSession) -> EventOut:
    return await svc.create_event(db, principal.id, community_id, body, staff=_staff(principal))


@router.patch("/events/{event_id}", response_model=EventOut)
async def update_event(event_id: int, body: EventUpdate, principal: Principal, db: DbSession) -> EventOut:
    return await svc.update_event(db, principal.id, event_id, body, staff=_staff(principal))


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_event(event_id: int, principal: Principal, db: DbSession) -> Response:
    await svc.cancel_event(db, principal.id, event_id, staff=_staff(principal))
    return _no_content()


@router.post("/events/{event_id}/rsvp", response_model=EventOut)
async def rsvp(event_id: int, body: RsvpIn, principal: Participant, db: DbSession) -> EventOut:
    return await svc.rsvp(db, principal.id, event_id, body.status)
