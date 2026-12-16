"""FashionVerse AI service.

Endpoints (all but /health require `X-AI-Token` when AI_SERVICE_TOKEN is set):
  GET  /health                 which models are configured / loaded
  POST /v1/embed               image -> FashionCLIP vector      {model, dims, vector}
  POST /v1/embed-text          {"text"} -> FashionCLIP vector   {model, dims, vector}
  POST /v1/classify            image -> zero-shot category / pattern / style scores
  POST /v1/detect              image -> YOLO clothing detections (boxes, labels, confidences)
  POST /v1/remove-background   image -> PNG with alpha (RMBG-2.0)
  POST /v1/try-on              person + garment images -> PNG (IDM-VTON / CatVTON adapter; 501 if not configured)

Models load lazily on first use. A model whose dependencies/weights are missing makes only its own
endpoints answer 503. Inference runs in a worker thread so the event loop stays responsive; a semaphore
bounds concurrent GPU work.
"""

from __future__ import annotations

import asyncio
import hmac
import io
import os
from collections.abc import Callable
from typing import Annotated, Any, TypeVar

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from app.models import (
    ModelUnavailable,
    NotConfigured,
    clip,
    detector,
    device,
    segmenter,
    tryon,
)

TOKEN = os.environ.get("AI_SERVICE_TOKEN", "")
MAX_IMAGE_BYTES = int(os.environ.get("MAX_IMAGE_BYTES", str(15 * 1024 * 1024)))
MAX_SIDE = int(os.environ.get("MAX_IMAGE_SIDE", "2048"))
CONCURRENCY = int(os.environ.get("INFERENCE_CONCURRENCY", "2"))
Image.MAX_IMAGE_PIXELS = 50_000_000  # decompression-bomb guard

app = FastAPI(title="FashionVerse AI Service", version="1.0.0")
_slots = asyncio.Semaphore(CONCURRENCY)
T = TypeVar("T")


def require_token(x_ai_token: Annotated[str | None, Header()] = None) -> None:
    if TOKEN and not (x_ai_token and hmac.compare_digest(x_ai_token, TOKEN)):
        raise HTTPException(status_code=401, detail="invalid or missing X-AI-Token")


Auth = Depends(require_token)


async def read_image(upload: UploadFile) -> Image.Image:
    data = await upload.read(MAX_IMAGE_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="image too large")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=400, detail="file is not a valid image") from exc
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    return img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")


async def infer(fn: Callable[..., T], *args: Any) -> T:
    async with _slots:
        try:
            return await run_in_threadpool(fn, *args)
        except NotConfigured as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc
        except ModelUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ImportError as exc:  # optional ML dependency not installed
            raise HTTPException(status_code=503, detail=f"missing dependency: {exc.name}") from exc


def _rgb(img: Image.Image) -> Image.Image:
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        return bg
    return img.convert("RGB")


@app.exception_handler(HTTPException)
async def _http_error(_request: Any, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "device": device(),
        "auth": bool(TOKEN),
        "models": {
            "fashion_clip": {"name": clip.MODEL_NAME, **clip.clip_model.status()},
            "detector": {"name": detector.model_name(), "configured": bool(detector.WEIGHTS),
                         **detector.detector_model.status()},
            "background_removal": {"name": segmenter.MODEL_NAME, **segmenter.segmenter_model.status()},
            "try_on": {"backend": tryon.backend_name(), "configured": tryon.configured(),
                       **tryon.pipeline.status()},
        },
    }


@app.post("/v1/embed", dependencies=[Auth])
async def embed(file: UploadFile = File(...)) -> dict[str, Any]:
    vector = await infer(clip.embed_image, _rgb(await read_image(file)))
    return {"model": clip.MODEL_NAME, "dims": len(vector), "vector": vector}


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


@app.post("/v1/embed-text", dependencies=[Auth])
async def embed_text(body: TextIn) -> dict[str, Any]:
    vector = await infer(clip.embed_text, body.text)
    return {"model": clip.MODEL_NAME, "dims": len(vector), "vector": vector}


@app.post("/v1/classify", dependencies=[Auth])
async def classify(file: UploadFile = File(...)) -> dict[str, Any]:
    return await infer(clip.classify, _rgb(await read_image(file)))


@app.post("/v1/detect", dependencies=[Auth])
async def detect(file: UploadFile = File(...)) -> dict[str, Any]:
    return await infer(detector.detect, _rgb(await read_image(file)))


@app.post("/v1/remove-background", dependencies=[Auth])
async def remove_background(file: UploadFile = File(...)) -> Response:
    png = await infer(segmenter.remove_background, _rgb(await read_image(file)))
    return Response(content=png, media_type="image/png")


@app.post("/v1/try-on", dependencies=[Auth])
async def try_on(person: UploadFile = File(...), garment: UploadFile = File(...),
                 category: str = Form("upper_body"), garment_source: str | None = Form(None)) -> Response:
    if not tryon.configured():
        raise HTTPException(status_code=501, detail="Virtual try-on is not configured on this AI service "
                                                    "(set TRYON_ENDPOINT or TRYON_PIPELINE).")
    if category not in ("upper_body", "lower_body", "dresses"):
        raise HTTPException(status_code=400, detail="category must be upper_body, lower_body or dresses")
    png = await infer(tryon.try_on, _rgb(await read_image(person)), _rgb(await read_image(garment)), category)
    return Response(content=png, media_type="image/png")
