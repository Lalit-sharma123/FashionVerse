"""Virtual try-on adapter (IDM-VTON / CatVTON).

Diffusion try-on models are large (10-24 GB VRAM) and usually run as their own server, so the service
supports two configurable backends:

* `TRYON_ENDPOINT` — an HTTP endpoint of a self-hosted IDM-VTON / CatVTON server that accepts multipart
  `person` + `garment` (+ optional `category`) and returns an image (`TRYON_ENDPOINT_TOKEN` is sent as a
  bearer token if set).
* `TRYON_PIPELINE=package.module:function` — an in-process callable
  `fn(person: PIL.Image, garment: PIL.Image, category: str) -> PIL.Image`, e.g. a thin wrapper around the
  CatVTON pipeline with `TRYON_WEIGHTS` pointing at its checkpoint directory.

Without either the endpoint answers 501 (not configured).

LICENCE WARNING: IDM-VTON weights are CC BY-NC-SA 4.0 (non-commercial); CatVTON is also released for
non-commercial use. Confirm licensing before commercial deployment.
"""

from __future__ import annotations

import importlib
import io
import os
from collections.abc import Callable
from typing import Any

from PIL import Image

from app.models import LazyModel, ModelUnavailable, NotConfigured

ENDPOINT = os.environ.get("TRYON_ENDPOINT", "")
ENDPOINT_TOKEN = os.environ.get("TRYON_ENDPOINT_TOKEN", "")
PIPELINE = os.environ.get("TRYON_PIPELINE", "")
TIMEOUT = float(os.environ.get("TRYON_TIMEOUT_SECONDS", "240"))


def configured() -> bool:
    return bool(ENDPOINT or PIPELINE)


def _load() -> Callable[[Image.Image, Image.Image, str], Image.Image]:
    if not PIPELINE:
        raise NotConfigured("try-on: set TRYON_ENDPOINT or TRYON_PIPELINE")
    module_name, _, attr = PIPELINE.partition(":")
    if not attr:
        raise ModelUnavailable("try-on: TRYON_PIPELINE must look like 'package.module:function'")
    fn = getattr(importlib.import_module(module_name), attr, None)
    if not callable(fn):
        raise ModelUnavailable(f"try-on: {PIPELINE} is not callable")
    return fn


pipeline: LazyModel[Callable[[Image.Image, Image.Image, str], Image.Image]] = LazyModel("try-on", _load)


def backend_name() -> str:
    return "endpoint" if ENDPOINT else ("pipeline:" + PIPELINE if PIPELINE else "none")


def _to_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def _call_endpoint(person: bytes, garment: bytes, category: str) -> bytes:
    import httpx

    headers = {"Authorization": f"Bearer {ENDPOINT_TOKEN}"} if ENDPOINT_TOKEN else {}
    try:
        resp = httpx.post(ENDPOINT, headers=headers, timeout=TIMEOUT,
                          files={"person": ("person.png", person, "image/png"),
                                 "garment": ("garment.png", garment, "image/png")},
                          data={"category": category})
    except httpx.HTTPError as exc:
        raise ModelUnavailable(f"try-on endpoint unreachable: {type(exc).__name__}") from exc
    if resp.status_code != 200 or not resp.headers.get("content-type", "").startswith("image/"):
        raise ModelUnavailable(f"try-on endpoint returned HTTP {resp.status_code}")
    # Re-encode to PNG so callers always receive a validated image.
    with Image.open(io.BytesIO(resp.content)) as out:
        out.load()
        return _to_png(out.convert("RGB"))


def try_on(person: Image.Image, garment: Image.Image, category: str = "upper_body") -> bytes:
    """PNG bytes of the person wearing the garment."""
    if not configured():
        raise NotConfigured("Virtual try-on is not configured on this AI service (set TRYON_ENDPOINT or "
                            "TRYON_PIPELINE).")
    if ENDPOINT:
        return _call_endpoint(_to_png(person.convert("RGB")), _to_png(garment.convert("RGB")), category)
    result: Any = pipeline.get()(person.convert("RGB"), garment.convert("RGB"), category)
    if not isinstance(result, Image.Image):
        raise ModelUnavailable("try-on pipeline did not return an image")
    return _to_png(result.convert("RGB"))
