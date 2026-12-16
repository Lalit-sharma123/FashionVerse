"""Posts, engagement on posts and comments, bookmarks and per-user post lists."""

from __future__ import annotations

import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal, require_permissions
from app.core.rate_limit import client_ip
from app.schemas.common import CursorPage, Page
from app.schemas.social import (
    BookmarkState,
    CommentCreate,
    CommentLikeIn,
    CommentLikeState,
    CommentOut,
    CommentUpdate,
    LikerOut,
    LikeState,
    PostCreate,
    PostDailyStatOut,
    PostOut,
    PostStatEvents,
    PostUpdate,
    ReactionIn,
    ReactionState,
    RepostCreate,
    ShareIn,
    ShareOut,
    StatBatch,
    StatEvent,
    StatsAccepted,
)
from app.services import engagement as eng
from app.services import posts as svc

router = APIRouter(tags=["posts"])

Author = Annotated[CurrentUser, Depends(require_permissions("posts:create"))]
Engager = Annotated[CurrentUser, Depends(require_permissions("social:engage"))]
Commenter = Annotated[CurrentUser, Depends(require_permissions("comments:create"))]
Limit = Annotated[int, Query(ge=1, le=50)]


def _anon_key(request: Request) -> str:
    raw = f"{client_ip(request)}|{request.headers.get('user-agent', '')}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


# ---------------------------------------------------------------- posts
@router.post("/posts", response_model=PostOut, status_code=status.HTTP_201_CREATED)
async def create_post(body: PostCreate, principal: Author, db: DbSession) -> PostOut:
    return await svc.create_post(db, principal, body)


@router.get("/posts/drafts", response_model=Page[PostOut])
async def list_drafts(principal: Author, db: DbSession, page: Pagination) -> Page[PostOut]:
    return await svc.list_own_by_status(db, principal.id, "draft", page.limit, page.offset)


@router.get("/posts/scheduled", response_model=Page[PostOut])
async def list_scheduled(principal: Author, db: DbSession, page: Pagination) -> Page[PostOut]:
    return await svc.list_own_by_status(db, principal.id, "scheduled", page.limit, page.offset)


@router.post("/posts/impressions", response_model=StatsAccepted, status_code=status.HTTP_202_ACCEPTED)
async def record_impressions(body: StatBatch, request: Request, principal: OptionalPrincipal, db: DbSession
                             ) -> StatsAccepted:
    """Batch of client-observed events across posts (feed scroll)."""
    return StatsAccepted(accepted=await eng.record_stat_events(db, principal, _anon_key(request), body.events))


@router.get("/posts/{post_id}", response_model=PostOut)
async def get_post(post_id: int, principal: OptionalPrincipal, db: DbSession) -> PostOut:
    return await svc.get_post(db, post_id, principal)


@router.patch("/posts/{post_id}", response_model=PostOut)
async def update_post(post_id: int, body: PostUpdate, principal: Author, db: DbSession) -> PostOut:
    return await svc.update_post(db, principal, post_id, body)


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(post_id: int, principal: Author, db: DbSession) -> Response:
    await svc.delete_post(db, principal, post_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/posts/{post_id}/publish", response_model=PostOut)
async def publish_post(post_id: int, principal: Author, db: DbSession) -> PostOut:
    return await svc.publish_post(db, principal, post_id)


@router.post("/posts/{post_id}/repost", response_model=PostOut, status_code=status.HTTP_201_CREATED)
async def repost(post_id: int, principal: Author, db: DbSession, body: RepostCreate | None = None) -> PostOut:
    return await svc.repost(db, principal, post_id, body or RepostCreate())


@router.post("/posts/{post_id}/impressions", response_model=StatsAccepted, status_code=status.HTTP_202_ACCEPTED)
async def record_post_impressions(post_id: int, body: PostStatEvents, request: Request, principal: OptionalPrincipal,
                                  db: DbSession) -> StatsAccepted:
    events = [StatEvent(post_id=post_id, kind=body.kind, source=body.source)] * body.count
    return StatsAccepted(accepted=await eng.record_stat_events(db, principal, _anon_key(request), events))


@router.get("/posts/{post_id}/stats", response_model=list[PostDailyStatOut])
async def post_stats(post_id: int, principal: Principal, db: DbSession,
                     days: Annotated[int, Query(ge=1, le=90)] = 30) -> list[PostDailyStatOut]:
    return await eng.post_stats(db, principal, post_id, days)


@router.get("/users/{user_id}/posts", response_model=CursorPage[PostOut])
async def user_posts(user_id: int, principal: OptionalPrincipal, db: DbSession, limit: Limit = 20,
                     cursor: str | None = None,
                     post_type: Annotated[str | None, Query(pattern="^(image|video|outfit|repost)$")] = None,
                     ) -> CursorPage[PostOut]:
    return await svc.list_user_posts(db, user_id, principal, limit, cursor, post_type)


# ---------------------------------------------------------------- likes, reactions, bookmarks, shares
@router.post("/posts/{post_id}/like", response_model=LikeState)
async def like(post_id: int, principal: Engager, db: DbSession) -> LikeState:
    return await eng.like_post(db, principal, post_id)


@router.delete("/posts/{post_id}/like", response_model=LikeState)
async def unlike(post_id: int, principal: Engager, db: DbSession) -> LikeState:
    return await eng.unlike_post(db, principal, post_id)


@router.get("/posts/{post_id}/likes", response_model=CursorPage[LikerOut])
async def likers(post_id: int, principal: OptionalPrincipal, db: DbSession, limit: Limit = 20,
                 cursor: str | None = None) -> CursorPage[LikerOut]:
    return await eng.list_likers(db, principal, post_id, limit, cursor)


@router.put("/posts/{post_id}/reaction", response_model=ReactionState)
async def react(post_id: int, body: ReactionIn, principal: Engager, db: DbSession) -> ReactionState:
    return ReactionState(reaction=await eng.set_reaction(db, principal, post_id, body.emoji))


@router.delete("/posts/{post_id}/reaction", response_model=ReactionState)
async def unreact(post_id: int, principal: Engager, db: DbSession) -> ReactionState:
    await eng.clear_reaction(db, principal, post_id)
    return ReactionState(reaction=None)


@router.post("/posts/{post_id}/bookmark", response_model=BookmarkState)
async def bookmark(post_id: int, principal: Engager, db: DbSession) -> BookmarkState:
    return await eng.bookmark_post(db, principal, post_id)


@router.delete("/posts/{post_id}/bookmark", response_model=BookmarkState)
async def unbookmark(post_id: int, principal: Engager, db: DbSession) -> BookmarkState:
    return await eng.unbookmark_post(db, principal, post_id)


@router.get("/users/me/bookmarks", response_model=CursorPage[PostOut])
async def my_bookmarks(principal: Principal, db: DbSession, limit: Limit = 20, cursor: str | None = None
                       ) -> CursorPage[PostOut]:
    return await eng.list_bookmarks(db, principal, limit, cursor)


@router.post("/posts/{post_id}/share", response_model=ShareOut)
async def share(post_id: int, principal: Engager, db: DbSession, body: ShareIn | None = None) -> ShareOut:
    return await eng.share_post(db, principal, post_id, (body or ShareIn()).channel)


# ---------------------------------------------------------------- comments
@router.post("/posts/{post_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
async def create_comment(post_id: int, body: CommentCreate, principal: Commenter, db: DbSession) -> CommentOut:
    return await eng.create_comment(db, principal, post_id, body)


@router.get("/posts/{post_id}/comments", response_model=CursorPage[CommentOut])
async def list_comments(post_id: int, principal: OptionalPrincipal, db: DbSession, limit: Limit = 20,
                        cursor: str | None = None) -> CursorPage[CommentOut]:
    return await eng.list_comments(db, principal, post_id, limit, cursor)


@router.get("/comments/{comment_id}/replies", response_model=CursorPage[CommentOut])
async def list_replies(comment_id: int, principal: OptionalPrincipal, db: DbSession, limit: Limit = 20,
                       cursor: str | None = None) -> CursorPage[CommentOut]:
    return await eng.list_replies(db, principal, comment_id, limit, cursor)


@router.patch("/comments/{comment_id}", response_model=CommentOut)
async def update_comment(comment_id: int, body: CommentUpdate, principal: Commenter, db: DbSession) -> CommentOut:
    return await eng.update_comment(db, principal, comment_id, body.body)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(comment_id: int, principal: Principal, db: DbSession) -> Response:
    await eng.delete_comment(db, principal, comment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/comments/{comment_id}/like", response_model=CommentLikeState)
async def like_comment(comment_id: int, principal: Engager, db: DbSession, body: CommentLikeIn | None = None
                       ) -> CommentLikeState:
    return await eng.like_comment(db, principal, comment_id, body.emoji if body else None)


@router.delete("/comments/{comment_id}/like", response_model=CommentLikeState)
async def unlike_comment(comment_id: int, principal: Engager, db: DbSession) -> CommentLikeState:
    return await eng.unlike_comment(db, principal, comment_id)
