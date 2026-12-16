"""Media uploads for posts. Upload first, then reference the returned ids when creating a post."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from app.api.deps import CurrentUser, DbSession, require_permissions
from app.schemas.social import MediaUploadOut
from app.services import posts as svc

router = APIRouter(prefix="/media", tags=["media"])

Author = Annotated[CurrentUser, Depends(require_permissions("posts:create"))]


@router.post("/uploads", response_model=MediaUploadOut, status_code=status.HTTP_201_CREATED)
async def upload(principal: Author, db: DbSession, file: Annotated[UploadFile, File()]) -> MediaUploadOut:
    return MediaUploadOut.model_validate(await svc.create_upload(db, principal.id, file))


@router.get("/uploads", response_model=list[MediaUploadOut])
async def my_unattached_uploads(principal: Author, db: DbSession,
                                limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[MediaUploadOut]:
    return [MediaUploadOut.model_validate(u) for u in await svc.list_my_uploads(db, principal.id, limit)]


@router.delete("/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_upload(upload_id: int, principal: Author, db: DbSession) -> Response:
    await svc.delete_upload(db, principal.id, upload_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
