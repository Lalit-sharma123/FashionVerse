"""Image embeddings for visual search and duplicate detection.

Primary: FashionCLIP (512-d) from the AI microservice `/v1/embed` — the service reports the model name.
Fallback: a deterministic 64-d hand-crafted descriptor computed with Pillow (pure Python, no numpy):

  * 32  hue x saturation histogram of chromatic, foreground pixels (16 hue bins x 2 saturation levels)
  *  4  achromatic histogram (black / dark grey / light grey / white)
  *  8  brightness histogram (soft-binned, low weight)
  * 16  edge density on a 4x4 grid (texture / pattern layout)
  *  4  global: edge density, horizontal-vs-vertical edge ratio, aspect ratio, colourfulness

Every vector is stored with its model name and dimension and only ever compared with vectors of the
same model, so the two spaces never mix.
"""

from __future__ import annotations

import asyncio
import io
import math
import time
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageFilter

from app.ai import client

FALLBACK_MODEL = "fv-hsv-edge-v1"
FALLBACK_DIMS = 64


@dataclass
class Embedding:
    model: str
    dims: int
    vector: list[float]
    provider: str  # ai_service | heuristic
    latency_ms: int = 0

    @property
    def fallback_used(self) -> bool:
        return self.provider != "ai_service"


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def l2_normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


def _l1(v: list[float]) -> list[float]:
    s = sum(v)
    return [x / s for x in v] if s else v


def _soft(bins: list[float], pos: float, weight: float, *, circular: bool) -> None:
    """Linear interpolation between the two nearest bin centres (robust to small shifts)."""
    n = len(bins)
    lo = int(pos // 1)
    frac = pos - lo
    for idx, share in ((lo, 1 - frac), (lo + 1, frac)):
        if circular:
            idx %= n
        else:
            idx = min(max(idx, 0), n - 1)
        bins[idx] += weight * share


_SOBEL_X = ImageFilter.Kernel((3, 3), [-1, 0, 1, -2, 0, 2, -1, 0, 1], scale=1)
_SOBEL_X_NEG = ImageFilter.Kernel((3, 3), [1, 0, -1, 2, 0, -2, 1, 0, -1], scale=1)
_SOBEL_Y = ImageFilter.Kernel((3, 3), [-1, -2, -1, 0, 0, 0, 1, 2, 1], scale=1)
_SOBEL_Y_NEG = ImageFilter.Kernel((3, 3), [1, 2, 1, 0, 0, 0, -1, -2, -1], scale=1)


def fallback_vector(image_bytes: bytes) -> list[float]:
    """Deterministic 64-d colour/texture descriptor (L2-normalised)."""
    with Image.open(io.BytesIO(image_bytes)) as src:
        src.load()
        w0, h0 = src.size
        rgba = src.convert("RGBA")
    size = 64
    small = rgba.resize((size, size), Image.Resampling.BILINEAR)
    rgb = small.convert("RGB")
    alpha = list(small.getchannel("A").getdata())
    rgb_px = list(rgb.getdata())
    hsv_px = list(rgb.convert("HSV").getdata())

    # Background = most common border colour; down-weight pixels close to it (studio backgrounds).
    border = [rgb_px[x] for x in range(size)] + [rgb_px[(size - 1) * size + x] for x in range(size)] + \
        [rgb_px[y * size] for y in range(size)] + [rgb_px[y * size + size - 1] for y in range(size)]
    quant = [(r // 16, g // 16, b // 16) for r, g, b in border]
    bg_q = max(set(quant), key=quant.count)
    bg_share = quant.count(bg_q) / len(quant)
    bg = tuple(c * 16 + 8 for c in bg_q)

    hue_sat = [0.0] * 32
    achroma = [0.0] * 4
    value = [0.0] * 8
    sat_total = 0.0
    weight_total = 0.0
    for (r, g, b), (h, s, v), a in zip(rgb_px, hsv_px, alpha, strict=True):
        if a < 128:
            continue
        weight = 1.0
        if bg_share > 0.5 and abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) < 48:
            weight = 0.15
        weight_total += weight
        _soft(value, v * 8 / 256 - 0.5, weight, circular=False)
        if s >= 51 and v >= 38:  # chromatic: saturation >= 0.2, value >= 0.15
            hue_bins = [0.0] * 16
            _soft(hue_bins, h * 16 / 256 - 0.5, weight, circular=True)
            level = 1 if s >= 128 else 0
            for i, amount in enumerate(hue_bins):
                if amount:
                    hue_sat[i * 2 + level] += amount
            sat_total += weight * s / 255
        else:
            idx = 0 if v < 51 else 1 if v < 128 else 2 if v < 204 else 3
            achroma[idx] += weight
    colour = _l1(hue_sat + achroma)
    value = _l1(value)

    gray = rgb.convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    edge_px = list(edges.getdata())
    cell = size // 4
    grid: list[float] = []
    for gy in range(4):
        for gx in range(4):
            cnt = sum(1 for y in range(gy * cell, (gy + 1) * cell) for x in range(gx * cell, (gx + 1) * cell)
                      if 0 < x < size - 1 and 0 < y < size - 1 and edge_px[y * size + x] > 32)
            grid.append(cnt / (cell * cell))
    gx_img = ImageChops.add(gray.filter(_SOBEL_X), gray.filter(_SOBEL_X_NEG))
    gy_img = ImageChops.add(gray.filter(_SOBEL_Y), gray.filter(_SOBEL_Y_NEG))
    sum_x = float(sum(gx_img.getdata()))
    sum_y = float(sum(gy_img.getdata()))
    edge_density = sum(grid) / 16
    h_ratio = sum_y / (sum_x + sum_y) if (sum_x + sum_y) else 0.5
    aspect = min(w0 / h0, 3.0) / 3.0 if h0 else 0.33
    colourfulness = sat_total / weight_total if weight_total else 0.0

    vector = [x * 1.0 for x in colour] + [x * 0.25 for x in value] + [x * 0.35 for x in grid] + \
        [edge_density * 0.5, h_ratio * 0.3, aspect * 0.3, colourfulness * 0.5]
    return l2_normalise(vector)


async def embed_image(image_bytes: bytes, *, allow_remote: bool = True) -> Embedding:
    """FashionCLIP via the AI service when available, else the deterministic fallback. Never raises for
    model unavailability (image decoding errors propagate as the caller validated the image)."""
    if allow_remote:
        body = await client.post_image("/v1/embed", image_bytes)
        if body is not None:
            vec = body.get("vector")
            model = body.get("model")
            if isinstance(vec, list) and vec and isinstance(model, str) and all(
                    isinstance(x, int | float) for x in vec):
                vector = l2_normalise([float(x) for x in vec])
                return Embedding(model=model, dims=len(vector), vector=vector, provider="ai_service",
                                 latency_ms=int(body.get("_latency_ms", 0)))
    started = time.perf_counter()
    vector = await asyncio.to_thread(fallback_vector, image_bytes)
    return Embedding(model=FALLBACK_MODEL, dims=FALLBACK_DIMS, vector=vector, provider="heuristic",
                     latency_ms=int((time.perf_counter() - started) * 1000))


async def embed_text(text: str) -> Embedding | None:
    """Text query embedding in the FashionCLIP space (only available from the AI service)."""
    body = await client.post_json("/v1/embed-text", {"text": text[:300]})
    if body is None or not isinstance(body.get("vector"), list) or not isinstance(body.get("model"), str):
        return None
    vector = l2_normalise([float(x) for x in body["vector"]])
    return Embedding(model=body["model"], dims=len(vector), vector=vector, provider="ai_service")
