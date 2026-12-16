"""Garment and outfit image analysis.

Uses the AI microservice (`/v1/classify` zero-shot FashionCLIP, `/v1/detect` YOLO clothing detector)
when available; otherwise falls back to transparent, low-confidence heuristics:

  * colours: `app.services.color.dominant_colors`
  * category: aspect ratio + colour layout guess (confidence <= 0.35)
  * pattern: colour count and texture (edge density)

Only clothing, colours and styling are analysed — never the person wearing them.
"""

from __future__ import annotations

import asyncio
import io
from dataclasses import asdict, dataclass, field
from typing import Any

from PIL import Image, ImageFilter, ImageStat

from app.ai import client
from app.ai.stylist_rules import WARDROBE_CATEGORIES
from app.services import color as colorsvc

PATTERNS = ("solid", "striped", "checked", "floral", "printed", "polka dot", "embroidered", "colour-block",
            "denim", "textured")
STYLES = ("minimalist", "classic", "smart casual", "streetwear", "ethnic", "bohemian", "athleisure", "formal",
          "party", "vintage")

# Detector label -> wardrobe category (DeepFashion2 classes + common accessory classes).
_LABEL_CATEGORY = {
    "short_sleeved_shirt": "t_shirts", "short sleeve top": "t_shirts", "t-shirt": "t_shirts", "tshirt": "t_shirts",
    "long_sleeved_shirt": "shirts", "long sleeve top": "shirts", "shirt": "shirts", "top": "shirts",
    "blouse": "shirts", "vest": "t_shirts", "sling": "t_shirts", "sweater": "jackets", "hoodie": "jackets",
    "short_sleeved_outwear": "jackets", "long_sleeved_outwear": "jackets", "jacket": "jackets", "blazer": "jackets",
    "coat": "coats", "outwear": "jackets", "shorts": "trousers", "trousers": "trousers", "pants": "trousers",
    "jeans": "jeans", "skirt": "skirts", "short_sleeved_dress": "dresses", "long_sleeved_dress": "dresses",
    "vest_dress": "dresses", "sling_dress": "dresses", "dress": "dresses", "jumpsuit": "dresses",
    "saree": "ethnic_wear", "sari": "ethnic_wear", "kurta": "ethnic_wear", "lehenga": "ethnic_wear",
    "shoe": "shoes", "shoes": "shoes", "sneaker": "shoes", "sneakers": "shoes", "boot": "shoes", "boots": "shoes",
    "heels": "shoes", "sandal": "shoes", "sandals": "shoes", "bag": "bags", "handbag": "bags", "backpack": "bags",
    "watch": "watches", "hat": "accessories", "cap": "accessories", "sunglasses": "accessories",
    "glasses": "accessories", "belt": "accessories", "scarf": "accessories", "tie": "accessories",
    "necklace": "accessories", "earring": "accessories", "earrings": "accessories", "bracelet": "accessories",
    "ring": "accessories",
}
ACCESSORY_CATEGORIES = {"bags", "watches", "accessories"}


def label_to_category(label: str) -> str:
    key = label.strip().lower()
    if key in WARDROBE_CATEGORIES:
        return key
    return _LABEL_CATEGORY.get(key) or _LABEL_CATEGORY.get(key.replace("_", " ")) or "other"


@dataclass
class GarmentAnalysis:
    category: str
    confidence: float
    category_scores: list[dict[str, Any]]
    subcategory: str | None
    pattern: str
    pattern_confidence: float
    colors: list[dict[str, Any]]
    seasons: list[str]
    style: str | None
    style_confidence: float
    provider: str  # ai_service | heuristic
    model: str
    fallback_used: bool
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def color_names(self) -> list[str]:
        return [c["name"] for c in self.colors]

    def attributes(self) -> dict[str, Any]:
        """Compact attribute dict stored on wardrobe items (`ai_attributes`)."""
        return {"category": self.category, "subcategory": self.subcategory, "pattern": self.pattern,
                "colors": self.color_names, "seasons": self.seasons, "style": self.style,
                "confidence": round(self.confidence, 3), "provider": self.provider, "model": self.model}

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("raw", None)
        return d


# ---------------------------------------------------------------- heuristics
def _colors(image_bytes: bytes, k: int = 5) -> list[dict[str, Any]]:
    return [{"name": c.name, "hex": c.hex, "share": round(c.share, 3)}
            for c in colorsvc.dominant_colors(image_bytes, k=k)]


def _texture(img: Image.Image) -> float:
    gray = img.convert("L").resize((96, 96))
    edges = gray.filter(ImageFilter.FIND_EDGES)
    return ImageStat.Stat(edges).mean[0] / 255


def heuristic_pattern(img: Image.Image, colors: list[dict[str, Any]]) -> tuple[str, float]:
    significant = [c for c in colors if c["share"] >= 0.12]
    texture = _texture(img)
    if colors and colors[0]["share"] >= 0.75 and texture < 0.08:
        return ("denim", 0.3) if colors[0]["name"] == "denim" else ("solid", 0.45)
    if len(significant) >= 3 and texture >= 0.12:
        return "printed", 0.3
    if len(significant) == 2 and texture >= 0.1:
        return "striped", 0.2  # two alternating colours with strong edges — low confidence
    if len(significant) >= 2 and texture < 0.1:
        return "colour-block", 0.25
    return "solid", 0.3


def heuristic_category(img: Image.Image) -> tuple[str, float, list[dict[str, Any]]]:
    """Silhouette-ratio guess. Deliberately low confidence; the user is asked to confirm."""
    w, h = img.size
    ratio = h / w if w else 1.0
    if ratio >= 1.7:
        scores = [("dresses", 0.3), ("trousers", 0.25), ("ethnic_wear", 0.15)]
    elif ratio >= 1.25:
        scores = [("shirts", 0.28), ("t_shirts", 0.24), ("jackets", 0.18)]
    elif ratio >= 0.85:
        scores = [("t_shirts", 0.26), ("shirts", 0.22), ("bags", 0.15)]
    else:
        scores = [("shoes", 0.3), ("bags", 0.2), ("accessories", 0.15)]
    return scores[0][0], scores[0][1], [{"label": c, "score": s} for c, s in scores]


_DARK = {"black", "charcoal", "navy", "maroon", "brown", "olive"}
_LIGHT = {"white", "ivory", "cream", "beige", "sky blue", "mint", "blush", "lavender", "yellow"}


def season_guess(category: str, color_names: list[str]) -> list[str]:
    if category in ("coats",):
        return ["winter", "autumn"]
    if category in ("jackets",):
        return ["winter", "autumn", "spring"]
    main = color_names[0] if color_names else None
    if main in _LIGHT:
        return ["summer", "spring"]
    if main in _DARK:
        return ["autumn", "winter", "all"]
    return ["all"]


def style_guess(categories: list[str], color_names: list[str]) -> tuple[str, float]:
    cats = set(categories)
    if "ethnic_wear" in cats:
        return "ethnic", 0.45
    if "sportswear" in cats:
        return "athleisure", 0.4
    accents = [c for c in color_names if c not in colorsvc.NEUTRALS]
    if cats & {"shirts", "trousers", "coats"} and len(accents) <= 1:
        return ("formal" if "coats" in cats or "jackets" in cats else "smart casual"), 0.3
    if cats & {"t_shirts", "jeans"} and len(set(accents)) >= 2:
        return "streetwear", 0.25
    if not accents:
        return "minimalist", 0.3
    if len(set(accents)) >= 3:
        return "bohemian", 0.2
    return "smart casual", 0.2


def _top(scores: Any) -> tuple[str | None, float, list[dict[str, Any]]]:
    if not isinstance(scores, list) or not scores:
        return None, 0.0, []
    cleaned = [{"label": str(s.get("label")), "score": float(s.get("score", 0))} for s in scores
               if isinstance(s, dict) and s.get("label")]
    cleaned.sort(key=lambda s: s["score"], reverse=True)
    return (cleaned[0]["label"], cleaned[0]["score"], cleaned[:5]) if cleaned else (None, 0.0, [])


async def analyze_garment(image_bytes: bytes, *, allow_remote: bool = True) -> GarmentAnalysis:
    colors = await asyncio.to_thread(_colors, image_bytes)
    names = [c["name"] for c in colors]
    with Image.open(io.BytesIO(image_bytes)) as src:
        src.load()
        img = src.convert("RGB")
    body = await client.post_image("/v1/classify", image_bytes) if allow_remote else None
    if body is not None:
        cat, cat_conf, cat_scores = _top(body.get("category"))
        pat, pat_conf, _ = _top(body.get("pattern"))
        sty, sty_conf, _ = _top(body.get("style"))
        if cat:
            category = label_to_category(cat)
            return GarmentAnalysis(
                category=category, confidence=cat_conf,
                category_scores=[{"label": label_to_category(s["label"]), "score": s["score"]} for s in cat_scores],
                subcategory=body.get("subcategory") if isinstance(body.get("subcategory"), str) else None,
                pattern=pat or "solid", pattern_confidence=pat_conf, colors=colors,
                seasons=season_guess(category, names), style=sty, style_confidence=sty_conf,
                provider="ai_service", model=str(body.get("model") or "fashion-clip"), fallback_used=False,
                latency_ms=int(body.get("_latency_ms", 0)), raw=body,
            )
    category, conf, scores = heuristic_category(img)
    pattern, pconf = heuristic_pattern(img, colors)
    style, sconf = style_guess([category], names)
    return GarmentAnalysis(category=category, confidence=conf, category_scores=scores, subcategory=None,
                           pattern=pattern, pattern_confidence=pconf, colors=colors,
                           seasons=season_guess(category, names), style=style, style_confidence=sconf,
                           provider="heuristic", model="fv-heuristics-v1", fallback_used=True)


def _crop_bytes(img: Image.Image, box: tuple[int, int, int, int]) -> bytes:
    out = io.BytesIO()
    img.crop(box).save(out, "PNG")
    return out.getvalue()


def _heuristic_garments(img: Image.Image) -> list[dict[str, Any]]:
    """Split the central column into upper/lower halves; same dominant colour => one-piece/matching set."""
    w, h = img.size
    x0, x1 = int(w * 0.2), int(w * 0.8)
    upper = _colors(_crop_bytes(img, (x0, int(h * 0.12), x1, int(h * 0.52))), k=3)
    lower = _colors(_crop_bytes(img, (x0, int(h * 0.52), x1, int(h * 0.92))), k=3)
    if upper and lower and upper[0]["name"] == lower[0]["name"]:
        return [{"label": "one-piece or matching set", "category": None, "confidence": 0.2, "box": None,
                 "colors": [c["name"] for c in upper[:2]]}]
    garments = []
    if upper:
        garments.append({"label": "top", "category": None, "confidence": 0.3, "box": None,
                         "colors": [c["name"] for c in upper[:2]]})
    if lower:
        garments.append({"label": "bottom", "category": None, "confidence": 0.3, "box": None,
                         "colors": [c["name"] for c in lower[:2]]})
    return garments


def _suggestions(harmony: dict[str, Any], garments: list[dict[str, Any]], accessories: list[dict[str, Any]],
                 pattern: str, colors: list[str]) -> list[str]:
    out: list[str] = []
    scheme = harmony.get("scheme")
    if scheme == "busy":
        out.append("Several bold colours are competing — try swapping one piece for a neutral (white, navy or "
                   "beige) so one colour can lead.")
    elif scheme == "neutral":
        main = colors[0] if colors else "neutral"
        picks = ", ".join(colorsvc.suggest_matches(main)[4:7]) or "rust, olive or blush"
        out.append(f"The neutral palette is timeless; one accent ({picks}) in a bag, shoes or scarf would add a "
                   "focal point.")
    elif scheme == "complementary":
        out.append("Complementary colours pop — keep one dominant (around 70%) and repeat the other in a small "
                   "accessory.")
    elif scheme == "mixed":
        out.append("A neutral layer or neutral shoes would bridge these colours and make the look more cohesive.")
    else:
        out.append(harmony.get("tip") or "The colours work well together.")
    if pattern not in ("solid", "denim"):
        out.append(f"With a {pattern} piece in the mix, keep the other pieces solid to let it stand out.")
    if not accessories:
        out.append("A finishing accessory — a watch, belt, bag or simple jewellery — can make the outfit feel "
                   "complete.")
    if len(garments) <= 1:
        out.append("Adding a layer such as a jacket, shrug or overshirt creates depth and versatility.")
    return out[:4]


async def analyze_outfit_photo(image_bytes: bytes) -> dict[str, Any]:
    """Garments, colours, pattern, accessories, overall style and harmony — clothing only."""
    with Image.open(io.BytesIO(image_bytes)) as src:
        src.load()
        img = src.convert("RGB")
    colors = await asyncio.to_thread(_colors, image_bytes, 5)
    color_names = [c["name"] for c in colors]
    provider, model, fallback = "heuristic", "fv-heuristics-v1", True
    latency = 0

    garments: list[dict[str, Any]] = []
    accessories: list[dict[str, Any]] = []
    detected = await client.post_image("/v1/detect", image_bytes)
    if detected is not None and isinstance(detected.get("detections"), list):
        provider, model, fallback = "ai_service", str(detected.get("model") or "yolo"), False
        latency += int(detected.get("_latency_ms", 0))
        for d in detected["detections"]:
            if not isinstance(d, dict) or not d.get("label"):
                continue
            category = label_to_category(str(d["label"]))
            entry = {"label": str(d["label"]).replace("_", " "), "category": category,
                     "confidence": round(float(d.get("confidence", 0)), 3),
                     "box": d.get("box") if isinstance(d.get("box"), list) else None, "colors": []}
            if entry["box"] and len(entry["box"]) == 4:
                x1, y1, x2, y2 = (int(v) for v in entry["box"])
                if x2 > x1 and y2 > y1:
                    crop = _crop_bytes(img, (max(0, x1), max(0, y1), min(img.width, x2), min(img.height, y2)))
                    entry["colors"] = [c["name"] for c in (await asyncio.to_thread(_colors, crop, 2))]
            (accessories if category in ACCESSORY_CATEGORIES else garments).append(entry)
    else:
        garments = await asyncio.to_thread(_heuristic_garments, img)

    classified = await client.post_image("/v1/classify", image_bytes)
    style_label, style_conf, _ = _top(classified.get("style")) if classified else (None, 0.0, [])
    pattern_label, pattern_conf, _ = _top(classified.get("pattern")) if classified else (None, 0.0, [])
    if classified is not None:
        latency += int(classified.get("_latency_ms", 0))
        if provider == "heuristic":
            provider, model, fallback = "ai_service", str(classified.get("model") or "fashion-clip"), False
    if not style_label:
        style_label, style_conf = style_guess([g["category"] for g in garments if g.get("category")], color_names)
    if not pattern_label:
        pattern_label, pattern_conf = heuristic_pattern(img, colors)

    harmony = colorsvc.harmony(color_names[:4])
    return {
        "garments": garments,
        "colors": colors,
        "pattern": {"label": pattern_label, "confidence": round(pattern_conf, 3)},
        "accessories": accessories,
        "style": {"label": style_label, "confidence": round(style_conf, 3)},
        "harmony": harmony,
        "suggestions": _suggestions(harmony, garments, accessories, pattern_label, color_names),
        "provider": provider,
        "model": model,
        "fallback_used": fallback,
        "latency_ms": latency,
    }
