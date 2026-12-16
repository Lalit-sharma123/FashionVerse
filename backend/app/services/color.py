"""Colour utilities: dominant colour extraction, naming, and outfit colour-harmony scoring."""

from __future__ import annotations

import colorsys
import io
from dataclasses import dataclass

from PIL import Image

# Named fashion palette (name -> RGB). Neutrals are flagged for harmony rules.
PALETTE: dict[str, tuple[int, int, int]] = {
    "black": (20, 20, 20), "white": (245, 245, 245), "ivory": (255, 250, 235), "cream": (240, 228, 200),
    "beige": (216, 196, 160), "tan": (190, 150, 100), "camel": (193, 154, 107), "brown": (110, 70, 40),
    "grey": (128, 128, 128), "charcoal": (60, 60, 65), "navy": (25, 35, 80), "blue": (40, 90, 200),
    "sky blue": (135, 195, 235), "denim": (70, 100, 140), "teal": (0, 128, 128), "green": (40, 140, 60),
    "olive": (110, 115, 50), "mint": (170, 230, 190), "yellow": (240, 210, 50), "mustard": (210, 165, 40),
    "orange": (240, 130, 40), "rust": (180, 80, 40), "red": (200, 30, 40), "maroon": (110, 20, 35),
    "pink": (240, 150, 180), "blush": (240, 200, 200), "magenta": (200, 40, 140), "purple": (110, 50, 150),
    "lavender": (190, 170, 230), "violet": (130, 60, 220), "gold": (212, 175, 55), "silver": (192, 192, 200),
}
NEUTRALS = {"black", "white", "ivory", "cream", "beige", "tan", "camel", "brown", "grey", "charcoal", "navy",
            "denim", "silver", "gold"}


def nearest_name(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    return min(PALETTE, key=lambda n: (PALETTE[n][0] - r) ** 2 + (PALETTE[n][1] - g) ** 2 + (PALETTE[n][2] - b) ** 2)


def to_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


@dataclass
class DominantColor:
    name: str
    hex: str
    share: float  # fraction of (non-background) pixels


def dominant_colors(image_bytes: bytes, k: int = 4, ignore_background: bool = True) -> list[DominantColor]:
    """k-means-ish palette via Pillow median-cut quantisation on a thumbnail."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    img.thumbnail((160, 160))
    pixels = [(r, g, b) for r, g, b, a in img.getdata() if a > 128]
    if ignore_background and pixels:
        # Drop near-white/near-uniform studio backgrounds sampled from the border.
        w, h = img.size
        border = [img.getpixel((x, 0))[:3] for x in range(w)] + [img.getpixel((0, y))[:3] for y in range(h)]
        bg = max(set(border), key=border.count)
        pixels = [p for p in pixels if sum(abs(p[i] - bg[i]) for i in range(3)) > 40] or pixels
    if not pixels:
        return []
    flat = Image.new("RGB", (len(pixels), 1))
    flat.putdata(pixels)
    quant = flat.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    palette = quant.getpalette() or []
    counts = sorted(quant.getcolors() or [], reverse=True)
    total = sum(c for c, _ in counts) or 1
    merged: dict[str, DominantColor] = {}
    for count, idx in counts:
        rgb = tuple(palette[idx * 3: idx * 3 + 3])
        name = nearest_name(rgb)  # type: ignore[arg-type]
        if name in merged:
            merged[name].share += count / total
        else:
            merged[name] = DominantColor(name=name, hex=to_hex(rgb), share=count / total)  # type: ignore[arg-type]
    return sorted(merged.values(), key=lambda d: d.share, reverse=True)


def _hue(name: str) -> float | None:
    if name in NEUTRALS or name not in PALETTE:
        return None
    r, g, b = (c / 255 for c in PALETTE[name])
    h, _, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360 if s > 0.15 else None


def harmony(colors: list[str]) -> dict:
    """Score 0..100 how well a set of colour names work together, with the rule that applied."""
    names = [c.lower() for c in colors if c]
    accents = [n for n in names if _hue(n) is not None]
    unique_accents = sorted(set(accents))
    if not unique_accents:
        return {"score": 90, "scheme": "neutral",
                "tip": "An all-neutral palette is timeless; add texture or one accent."}
    if len(unique_accents) == 1:
        return {"score": 92, "scheme": "monochrome-accent",
                "tip": f"Neutrals anchor the {unique_accents[0]} accent nicely."}
    hues = [_hue(n) for n in unique_accents]
    diffs = []
    for i in range(len(hues)):
        for j in range(i + 1, len(hues)):
            d = abs(hues[i] - hues[j]) % 360  # type: ignore[operator]
            diffs.append(min(d, 360 - d))
    max_d = max(diffs)
    if len(unique_accents) > 3:
        return {"score": 45, "scheme": "busy", "tip": "Too many accent colours compete; keep to two or three."}
    if all(d <= 40 for d in diffs):
        return {"score": 85, "scheme": "analogous", "tip": "Neighbouring hues create an easy, cohesive look."}
    if any(150 <= d <= 210 for d in diffs) and len(unique_accents) == 2:
        return {"score": 80, "scheme": "complementary",
                "tip": "Complementary colours pop — let one dominate and use the other as an accent."}
    if len(unique_accents) == 3 and all(90 <= d <= 150 for d in diffs):
        return {"score": 75, "scheme": "triadic", "tip": "Triadic palettes are bold; balance them with neutrals."}
    score = 60 if max_d < 100 else 55
    return {"score": score, "scheme": "mixed",
            "tip": "These colours can clash; anchor the look with a neutral piece."}


def suggest_matches(color: str) -> list[str]:
    """Colours that pair well with `color` (neutrals + harmonic accents)."""
    base = color.lower()
    hue = _hue(base)
    neutrals = ["white", "black", "beige", "navy", "denim", "grey"]
    if hue is None:
        return [n for n in ["navy", "white", "camel", "olive", "rust", "blush", "black"] if n != base]
    scored = []
    for name in PALETTE:
        h = _hue(name)
        if h is None or name == base:
            continue
        d = abs(h - hue) % 360
        d = min(d, 360 - d)
        if d <= 35 or 160 <= d <= 200:
            scored.append((d, name))
    return neutrals[:4] + [n for _, n in sorted(scored)[:4]]
