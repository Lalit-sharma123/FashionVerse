"""Shared sizing vocabulary: body areas, the standard chart, garment typing and size ordering.

Ported from src/services/fitService.ts so the web app's Fit Score card and the engine agree on
garment types, the standard chart and what "smallest size" means. Keep both in sync.
"""
from __future__ import annotations

import math
from typing import Any, Optional

AREAS = ["chest", "waist", "hip", "shoulder", "sleeve", "inseam", "length"]
# Areas with a body counterpart (there is no body "length"; garment length is shown but not scored).
BODY_AREAS = ["chest", "waist", "hip", "shoulder", "sleeve", "inseam"]
CIRCUMFERENCE_AREAS = {"chest", "waist", "hip"}

GARMENT_AREAS: dict[str, list[str]] = {
    "top": ["chest", "shoulder", "sleeve", "length"],
    "dress": ["chest", "waist", "hip", "shoulder", "length"],
    "bottom": ["waist", "hip", "inseam"],
    "none": [],
}
# The measurement a size is mainly chosen by; without it we ask for a profile.
PRIMARY_AREAS: dict[str, list[str]] = {
    "top": ["chest"],
    "dress": ["chest", "waist", "hip"],  # any one of them
    "bottom": ["waist"],
    "none": [],
}

FIT_PREFERENCES = ["slim", "regular", "relaxed"]
FIT_TYPES = ["slim", "regular", "relaxed", "oversized"]
STRETCH_LEVELS = ["none", "low", "medium", "high"]
CHART_TYPES = ["body", "garment"]
GARMENT_TYPES = ["top", "dress", "bottom", "none"]
FIT_LABELS = ["tight", "perfect", "loose"]
REVIEW_VALUES = ["runs_small", "true_to_size", "runs_large"]
FIT_RETURN_LABELS = {"too_small": "tight", "too_large": "loose"}

LETTER_SIZES = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL"]
NUMERIC_SIZES = [str(24 + i) for i in range(21)]  # waist sizes in inches (jeans, trousers)
ONE_SIZE_WORDS = ("free size", "one size", "onesize", "free-size", "os")

# Standard body chart (cm) used when a brand has not uploaded one; identical to STANDARD_CHART in fitService.ts.
STANDARD_CHART: dict[str, dict[str, float]] = {
    "XXS": {"chest": 78, "waist": 60, "hip": 82},
    "XS": {"chest": 83, "waist": 64, "hip": 87},
    "S": {"chest": 88, "waist": 70, "hip": 92},
    "M": {"chest": 94, "waist": 76, "hip": 98},
    "L": {"chest": 100, "waist": 82, "hip": 104},
    "XL": {"chest": 106, "waist": 88, "hip": 110},
    "XXL": {"chest": 112, "waist": 94, "hip": 116},
    "XXXL": {"chest": 118, "waist": 100, "hip": 122},
}
for _n in NUMERIC_SIZES:
    # JS Math.round rounds .5 up; Python's round() is banker's rounding, so use floor(x + 0.5).
    _w = math.floor(int(_n) * 2.54 + 0.5)
    STANDARD_CHART[_n] = {"waist": _w, "hip": _w + 20}

TOP_WORDS = ["top", "shirt", "tee", "t-shirt", "jacket", "coat", "blazer", "kurta", "kurti", "sweater", "hoodie",
             "cardigan", "blouse", "sherwani", "ethnic", "sportswear", "knit", "vest", "outerwear", "trench"]
DRESS_WORDS = ["dress", "gown", "jumpsuit", "anarkali", "lehenga", "saree", "romper"]
BOTTOM_WORDS = ["trouser", "jean", "skirt", "short", "pant", "chino", "legging", "jogger", "palazzo", "denim"]
NO_SIZE_WORDS = ["bag", "shoe", "sneaker", "boot", "accessor", "watch", "jewel", "belt", "scarf", "sunglass",
                 "hat", "cap", "footwear", "sandal", "heel", "flats", "kolhapuri", "jutti", "mojari", "loafer",
                 "slipper", "earring", "jhumka", "potli", "clutch", "tote"]


def _has_word(text: str, words: list[str]) -> bool:
    return any(w in text for w in words)


def garment_type_for(category: str, name: str = "") -> str:
    """Map a product category (and name as a hint) to top | dress | bottom | none. Same as garmentTypeFor()."""
    cat = (category or "").lower()
    if _has_word(cat, NO_SIZE_WORDS):
        return "none"
    if _has_word(cat, DRESS_WORDS):
        return "dress"
    if _has_word(cat, BOTTOM_WORDS):
        return "bottom"
    if _has_word(cat, [w for w in TOP_WORDS if w not in ("ethnic", "sportswear")]):
        return "top"
    nm = (name or "").lower()
    if _has_word(nm, DRESS_WORDS):
        return "dress"
    if _has_word(nm, BOTTOM_WORDS):
        return "bottom"
    if _has_word(nm, NO_SIZE_WORDS):
        return "none"
    if _has_word(cat, ["ethnic", "sportswear", "apparel", "clothing", "wear"]):
        return "top"
    return "top" if _has_word(nm, TOP_WORDS) else "none"


def size_rank(size: str) -> int:
    """Sort key so that "smallest size" is well defined; unknown sizes sort last (same as sizeRank())."""
    if size in LETTER_SIZES:
        return LETTER_SIZES.index(size)
    try:
        n = float(str(size).strip())
    except (TypeError, ValueError):
        return 1000
    if n.is_integer() and 24 <= n <= 44:
        return 100 + int(n)
    return 1000


def sort_sizes(sizes: list[str]) -> list[str]:
    # Python's sort is stable, like Array.prototype.sort in modern engines.
    return sorted(sizes, key=size_rank)


def is_one_size(size: str) -> bool:
    return (size or "").strip().lower() in ONE_SIZE_WORDS


def num(value: Any) -> Optional[float]:
    """A finite positive float, or None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f <= 0:
        return None
    return f


def clean_chart(raw: Any) -> dict[str, dict[str, float]]:
    """Normalise a product_size_charts.chart value to {size: {area: cm}} with known areas only."""
    out: dict[str, dict[str, float]] = {}
    if not isinstance(raw, dict):
        return out
    for size, row in raw.items():
        if not isinstance(row, dict):
            continue
        clean = {a: v for a in AREAS if (v := num(row.get(a))) is not None}
        if clean:
            out[str(size)] = clean
    return out


def chart_row_for(size: str, brand_chart: dict[str, dict[str, float]]) -> tuple[Optional[dict[str, float]], Optional[str]]:
    """Brand chart wins per size; the standard chart fills sizes the brand left out. Returns (row, source)."""
    if size in brand_chart:
        return brand_chart[size], "brand"
    if size in STANDARD_CHART:
        return STANDARD_CHART[size], "standard"
    return None, None


# ---- Body snapshot <-> area mapping -------------------------------------------------------------------------

BODY_KEYS = {
    "height": "heightCm",
    "weight": "weightKg",
    "chest": "chestCm",
    "waist": "waistCm",
    "hip": "hipCm",
    "shoulder": "shoulderCm",
    "inseam": "inseamCm",
    "sleeve": "sleeveCm",
}
PROFILE_COLUMNS = {
    "heightCm": "height_cm",
    "weightKg": "weight_kg",
    "chestCm": "chest_cm",
    "waistCm": "waist_cm",
    "hipCm": "hip_cm",
    "shoulderCm": "shoulder_cm",
    "inseamCm": "inseam_cm",
    "sleeveCm": "sleeve_cm",
    "usualTopSize": "usual_top_size",
    "usualBottomSize": "usual_bottom_size",
    "fitPreference": "fit_preference",
}


def profile_row_to_snapshot(row: Optional[dict]) -> dict[str, Any]:
    """fit_profiles row (snake_case) -> body snapshot (camelCase)."""
    if not row:
        return {}
    return {camel: row.get(col) for camel, col in PROFILE_COLUMNS.items() if row.get(col) not in (None, "")}


def body_from_snapshot(snapshot: Optional[dict]) -> dict[str, float]:
    """{area|height|weight: value} from a camelCase body snapshot, dropping empty values."""
    out: dict[str, float] = {}
    if not isinstance(snapshot, dict):
        return out
    for key, camel in BODY_KEYS.items():
        v = num(snapshot.get(camel))
        if v is not None:
            out[key] = v
    return out


def fit_preference_of(snapshot: Optional[dict]) -> str:
    pref = (snapshot or {}).get("fitPreference")
    return pref if pref in FIT_PREFERENCES else "regular"
