"""AI platform endpoints: stylist chat, outfit generation/analysis, colours, wardrobe AI, visual search,
style profile, virtual try-on and usage."""

from __future__ import annotations

import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status

from app.ai import read_upload_image
from app.ai.vector_store import SearchFilters
from app.api.deps import CurrentUser, DbSession, OptionalPrincipal, Pagination, Principal
from app.core.exceptions import BadRequest
from app.core.rate_limit import client_ip, hit
from app.schemas.ai import (
    ChatRequest,
    ChatResponse,
    ChatSessionDetail,
    ChatSessionOut,
    ColorMatchRequest,
    ColorMatchResponse,
    CutoutResponse,
    GeneratedOutfitOut,
    OutfitAnalysisResponse,
    OutfitGenerateRequest,
    OutfitGenerateResponse,
    StyleProfileOut,
    TryOnOut,
    UsageResponse,
    VisualResult,
    VisualSearchResponse,
    WardrobeAnalysisResponse,
)
from app.schemas.common import Page
from app.services import ai_stylist, ai_usage, ai_wardrobe, try_on, visual_search
from app.services.ai_usage import Charge

router = APIRouter(prefix="/ai", tags=["ai"])


async def _ai_user(principal: Principal, db: DbSession) -> CurrentUser:
    """Authenticated, holds `ai:use`, and within the per-user AI rate limit."""
    principal.require("ai:use")
    await ai_usage.enforce_rate_limit(db, principal.id)
    return principal


AIUser = Annotated[CurrentUser, Depends(_ai_user)]


async def _public_rate_limit(request: Request, principal: OptionalPrincipal) -> None:
    ident = f"u{principal.id}" if principal else f"ip{client_ip(request)}"
    await hit(f"ai-similar:{ident}", limit=60, window_seconds=60)


# ---------------------------------------------------------------- stylist chat
@router.post("/stylist/chat", response_model=ChatResponse)
async def stylist_chat(body: ChatRequest, user: AIUser, db: DbSession) -> dict:
    return await ai_stylist.chat(db, user.id, body)


@router.get("/stylist/sessions", response_model=Page[ChatSessionOut])
async def stylist_sessions(user: Principal, db: DbSession, page: Pagination) -> dict:
    items, total = await ai_stylist.list_sessions(db, user.id, limit=page.limit, offset=page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/stylist/sessions/{session_id}", response_model=ChatSessionDetail)
async def stylist_session(session_id: int, user: Principal, db: DbSession) -> dict:
    return await ai_stylist.get_session_detail(db, user.id, session_id)


@router.delete("/stylist/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def stylist_session_delete(session_id: int, user: Principal, db: DbSession) -> Response:
    await ai_stylist.delete_session(db, user.id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- outfits
@router.post("/outfits/generate", response_model=OutfitGenerateResponse)
async def outfits_generate(body: OutfitGenerateRequest, user: AIUser, db: DbSession) -> dict:
    return await ai_stylist.generate_outfits(db, user.id, body)


@router.post("/outfits/analyze", response_model=OutfitAnalysisResponse)
async def outfits_analyze(user: AIUser, db: DbSession, photo: UploadFile = File(...),
                          save: bool = Form(False)) -> dict:
    image = await read_upload_image(photo)
    return await ai_stylist.analyze_photo(db, user.id, image, save=save)


@router.post("/outfits/{generated_id}/save", response_model=GeneratedOutfitOut)
async def outfits_save(generated_id: int, user: Principal, db: DbSession) -> object:
    return await ai_stylist.save_generated(db, user.id, generated_id)


@router.get("/outfits/history", response_model=Page[GeneratedOutfitOut])
async def outfits_history(user: Principal, db: DbSession, page: Pagination, saved: bool = False) -> dict:
    items, total = await ai_stylist.history(db, user.id, limit=page.limit, offset=page.offset, saved_only=saved)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


# ---------------------------------------------------------------- colours
@router.post("/colors/match", response_model=ColorMatchResponse)
async def colors_match(body: ColorMatchRequest, user: AIUser, db: DbSession) -> dict:
    return await ai_stylist.color_match(db, user.id, body.colors)


# ---------------------------------------------------------------- wardrobe AI
@router.post("/wardrobe/{item_id}/analyze", response_model=WardrobeAnalysisResponse)
async def wardrobe_analyze(item_id: int, user: AIUser, db: DbSession) -> dict:
    await ai_wardrobe.get_owned_item(db, user.id, item_id)
    charged = await ai_usage.charge(db, user.id, "classify")
    started = time.perf_counter()
    result = await ai_wardrobe.classify_item(db, item_id)
    await ai_usage.record(db, user_id=user.id, operation="classify", provider=result["provider"],
                          model=result.get("model"), fallback_used=result["fallback_used"],
                          input_hash=ai_usage.stable_hash("classify", item_id),
                          latency_ms=int((time.perf_counter() - started) * 1000), charged=charged,
                          status="ok" if result["ai_status"] == "done" else "error")
    return result


@router.post("/wardrobe/{item_id}/remove-background", response_model=CutoutResponse)
async def wardrobe_remove_background(item_id: int, user: AIUser, db: DbSession) -> dict:
    started = time.perf_counter()
    result = await ai_wardrobe.remove_background(db, user.id, item_id)
    await ai_usage.record(db, user_id=user.id, operation="remove_background", provider="ai_service", model=None,
                          fallback_used=False, input_hash=ai_usage.stable_hash("rmbg", item_id),
                          latency_ms=int((time.perf_counter() - started) * 1000), charged=Charge("free"))
    return result


# ---------------------------------------------------------------- visual search
@router.post("/visual-search", response_model=VisualSearchResponse)
async def visual_search_endpoint(
    user: AIUser, db: DbSession, image: UploadFile = File(...),
    category: str | None = Form(None, max_length=40), colors: str | None = Form(None, max_length=200),
    brand_id: int | None = Form(None), min_price_paise: int | None = Form(None, ge=0),
    max_price_paise: int | None = Form(None, ge=0), entity_types: str = Form("posts,products"),
    limit: int = Form(20, ge=1, le=50),
) -> dict:
    data = await read_upload_image(image)
    types = [visual_search.ENTITY_MAP[t.strip()] for t in entity_types.split(",") if t.strip() in visual_search.ENTITY_MAP]
    filters = SearchFilters(
        entity_types=types or list(visual_search.ENTITY_MAP.values()), category=category or None,
        colors=[c.strip().lower() for c in (colors or "").split(",") if c.strip()][:8], brand_id=brand_id,
        min_price_paise=min_price_paise, max_price_paise=max_price_paise)
    return await visual_search.search_by_image(db, user_id=user.id, image=data, filters=filters, limit=limit)


@router.get("/similar/posts/{post_id}", response_model=list[VisualResult],
            dependencies=[Depends(_public_rate_limit)])
async def similar_posts(post_id: int, principal: OptionalPrincipal, db: DbSession,
                        limit: Annotated[int, Query(ge=1, le=50)] = 12) -> list[dict]:
    return await visual_search.similar(db, entity_type="post_media", entity_id=post_id,
                                       viewer_id=principal.id if principal else None, limit=limit)


@router.get("/similar/products/{product_id}", response_model=list[VisualResult],
            dependencies=[Depends(_public_rate_limit)])
async def similar_products(product_id: int, principal: OptionalPrincipal, db: DbSession,
                           limit: Annotated[int, Query(ge=1, le=50)] = 12) -> list[dict]:
    return await visual_search.similar(db, entity_type="product", entity_id=product_id,
                                       viewer_id=principal.id if principal else None, limit=limit)


# ---------------------------------------------------------------- style profile
@router.get("/style-profile", response_model=StyleProfileOut)
async def get_style_profile(user: AIUser, db: DbSession) -> dict:
    return await ai_stylist.style_profile(db, user.id)


@router.post("/style-profile/refresh", response_model=StyleProfileOut)
async def refresh_style_profile(user: AIUser, db: DbSession) -> dict:
    return await ai_stylist.style_profile(db, user.id, refresh=True)


# ---------------------------------------------------------------- try-on
@router.post("/try-on", response_model=TryOnOut, status_code=status.HTTP_202_ACCEPTED)
async def create_try_on(
    user: AIUser, db: DbSession, person_image: UploadFile = File(...),
    garment_source: Literal["product", "wardrobe_item", "upload"] = Form(...),
    garment_ref_id: int | None = Form(None), garment_image: UploadFile | None = File(None),
    consent: bool = Form(False),
) -> dict:
    if not consent:
        raise BadRequest("Consent is required: confirm you are the person in the photo (or have their permission) "
                         "and agree to it being processed for this preview.", code="consent_required")
    person = await read_upload_image(person_image)
    garment = await read_upload_image(garment_image) if garment_image is not None else None
    job = await try_on.create_job(db, user.id, person_image=person, consent=consent, garment_source=garment_source,
                                  garment_ref_id=garment_ref_id, garment_image=garment)
    await db.refresh(job)
    return try_on.to_out(job, user.id)


@router.get("/try-on", response_model=Page[TryOnOut])
async def list_try_on(user: Principal, db: DbSession, page: Pagination) -> dict:
    items, total = await try_on.list_jobs(db, user.id, limit=page.limit, offset=page.offset)
    return {"items": [try_on.to_out(j, user.id) for j in items], "total": total, "limit": page.limit,
            "offset": page.offset}


@router.get("/try-on/{job_id}", response_model=TryOnOut)
async def get_try_on(job_id: int, user: Principal, db: DbSession) -> dict:
    return try_on.to_out(await try_on.get_job(db, user.id, job_id), user.id)


@router.get("/try-on/{job_id}/image", response_class=Response)
async def try_on_image(job_id: int, user: Principal, db: DbSession) -> Response:
    data, media_type = await try_on.result_image(db, user.id, job_id)
    return Response(content=data, media_type=media_type, headers={"Cache-Control": "private, no-store"})


@router.delete("/try-on/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_try_on(job_id: int, user: Principal, db: DbSession) -> Response:
    await try_on.delete_job(db, user.id, job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/try-on/{job_id}/share", response_model=TryOnOut)
async def share_try_on(job_id: int, user: Principal, db: DbSession) -> dict:
    job = await try_on.share_job(db, user.id, job_id)
    await db.refresh(job)
    return try_on.to_out(job, user.id)


# ---------------------------------------------------------------- usage
@router.get("/usage", response_model=UsageResponse)
async def usage(user: Principal, db: DbSession) -> dict:
    return await ai_usage.usage_summary(db, user.id)
