"""Measurement-based fit engine.

How a size is judged, per body area (all cm):

1. Room (wearing ease) = garment measurement - body measurement.
   * BODY chart: the size row is the body the size is cut for, so the garment is roughly
     chart + DESIGN_EASE[area][fit_type] and the deviation from the designed fit is simply chart - body.
   * GARMENT chart: the row is the garment itself, so room = chart - body and the deviation from the
     designed fit is room - DESIGN_EASE[area][fit_type].
   The standard chart (used when the brand has none for a size) is a body chart.
2. The shopper's fit preference moves the target: PREFERENCE_SHIFT (slim wants less room, relaxed more).
3. Deviation e = (deviation from designed fit) - preference shift + signal bias (reviews / verified feedback).
   The area is "regular" when -tight_tol <= e <= loose_tol (TOLERANCE), tight below, loose above.
   Fabric stretch widens the tight side only (STRETCH_GIVE): stretchy fabric forgives a snug fit, not a baggy one.
4. Soft probabilities per area: p_tight = sigmoid((-tight_tol - e) / scale), p_loose = sigmoid((e - loose_tol) / scale).
5. Overall size: a size that is tight in any fit-critical area (chest, waist, hip, shoulder) is not "perfect":
       P(tight) = 1 - prod(1 - w_a * p_tight_a)            over critical areas (TIGHT_WEIGHT)
   Length areas (sleeve, inseam) are shown per area ("may be short") but only weakly affect the overall label.
       P(loose) = weighted mean of p_loose_a                (LOOSE_WEIGHT)
       tight = P(tight); loose = (1 - P(tight)) * P(loose); perfect = the rest   -> sums to 1.
"""
from __future__ import annotations

import math
from typing import Optional

from .base import FitContext, SizeScore
from .measurements import CIRCUMFERENCE_AREAS, GARMENT_AREAS

# Typical room (garment - body) a garment is designed with, by fit type.
DESIGN_EASE: dict[str, dict[str, float]] = {
    "chest": {"slim": 5, "regular": 9, "relaxed": 13, "oversized": 20},
    "waist": {"slim": 2, "regular": 4, "relaxed": 8, "oversized": 12},
    "hip": {"slim": 3, "regular": 6, "relaxed": 9, "oversized": 14},
    "shoulder": {"slim": 0, "regular": 1, "relaxed": 2, "oversized": 6},
    "sleeve": {"slim": 0, "regular": 1, "relaxed": 1.5, "oversized": 2},
    "inseam": {"slim": 0, "regular": 0, "relaxed": 0, "oversized": 0},
}
# How much extra room (cm) the shopper wants compared with the designed fit.
PREFERENCE_SHIFT: dict[str, dict[str, float]] = {
    "chest": {"slim": -3, "regular": 0, "relaxed": 4},
    "waist": {"slim": -2, "regular": 0, "relaxed": 3},
    "hip": {"slim": -3, "regular": 0, "relaxed": 4},
    "shoulder": {"slim": -0.5, "regular": 0, "relaxed": 1},
    "sleeve": {"slim": 0, "regular": 0, "relaxed": 0},
    "inseam": {"slim": 0, "regular": 0, "relaxed": 0},
}
# (tight_tol, loose_tol): how far below / above the target the area still feels right.
TOLERANCE: dict[str, tuple[float, float]] = {
    "chest": (2.5, 5.0),
    "waist": (2.0, 4.0),
    "hip": (2.5, 5.0),
    "shoulder": (1.5, 2.5),
    "sleeve": (2.0, 3.0),
    "inseam": (2.0, 3.0),
}
# Extra tight-side tolerance from fabric stretch, for circumference areas; other areas get a fraction.
STRETCH_GIVE: dict[str, float] = {"none": 0.0, "low": 1.0, "medium": 2.5, "high": 4.0}
STRETCH_FRACTION: dict[str, float] = {"chest": 1.0, "waist": 1.0, "hip": 1.0, "shoulder": 0.3, "sleeve": 0.1, "inseam": 0.1}
# Logistic softness (cm) of the tight / loose boundaries.
SCALE: dict[str, float] = {"chest": 1.2, "waist": 1.0, "hip": 1.2, "shoulder": 0.6, "sleeve": 0.8, "inseam": 0.8}
TIGHT_WEIGHT: dict[str, float] = {"chest": 1.0, "waist": 1.0, "hip": 0.95, "shoulder": 0.9, "sleeve": 0.3, "inseam": 0.3}
LOOSE_WEIGHT: dict[str, float] = {"chest": 1.0, "waist": 1.0, "hip": 0.8, "shoulder": 0.5, "sleeve": 0.15, "inseam": 0.15}
# Share of the review / feedback bias applied per area (circumference areas take it all).
BIAS_FRACTION: dict[str, float] = {"chest": 1.0, "waist": 1.0, "hip": 1.0, "shoulder": 0.4, "sleeve": 0.2, "inseam": 0.2}
# Review / feedback adjustment (cm). Negative = the garment behaves smaller than its chart.
STRONG_REVIEW_BIAS = 2.5
WEAK_REVIEW_BIAS = 1.0
FEEDBACK_BIAS = 3.0
MAX_BIAS = 4.0

AREA_NAMES = {"chest": "chest", "waist": "waist", "hip": "hips", "shoulder": "shoulders", "sleeve": "sleeves",
              "inseam": "leg", "length": "length"}


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    z = math.exp(x)
    return z / (1.0 + z)


def review_summary(counts: dict[str, int]) -> dict:
    """Same rule as summarizeReviews() in fitService.ts: a unique leader is the verdict; 'strong' when
    at least 3 fit reviews and the leader has >= 60%."""
    small, tts, large = counts.get("runs_small", 0), counts.get("true_to_size", 0), counts.get("runs_large", 0)
    total = small + tts + large
    entries = [("runs_small", small), ("true_to_size", tts), ("runs_large", large)]
    top = max(small, tts, large)
    leaders = [k for k, c in entries if c == top]
    verdict = leaders[0] if total > 0 and len(leaders) == 1 else None
    share = top / total if total else 0.0
    strong = verdict is not None and total >= 3 and share >= 0.6
    return {"total": total, "runsSmall": small, "trueToSize": tts, "runsLarge": large, "verdict": verdict,
            "strong": strong, "leaderCount": top}


def signal_bias(ctx: FitContext) -> tuple[float, dict]:
    """cm added to every area's deviation from reviews and verified feedback (negative = runs small)."""
    rs = review_summary(ctx.review_counts)
    bias = 0.0
    review_part = 0.0
    if rs["verdict"] == "runs_small":
        review_part = -(STRONG_REVIEW_BIAS if rs["strong"] else WEAK_REVIEW_BIAS if rs["total"] >= 2 else 0.0)
    elif rs["verdict"] == "runs_large":
        review_part = STRONG_REVIEW_BIAS if rs["strong"] else WEAK_REVIEW_BIAS if rs["total"] >= 2 else 0.0
    bias += review_part
    fb = ctx.feedback_counts
    n = fb.get("tight", 0) + fb.get("perfect", 0) + fb.get("loose", 0)
    feedback_part = 0.0
    if n > 0:
        net = (fb.get("loose", 0) - fb.get("tight", 0)) / n  # >0: garments came up large
        feedback_part = FEEDBACK_BIAS * net * (n / (n + 4))
    bias += feedback_part
    bias = max(-MAX_BIAS, min(MAX_BIAS, bias))
    return bias, {"review": review_part, "feedback": feedback_part, "reviewSummary": rs}


def assess_area(area: str, body_cm: float, chart_cm: float, chart_type: str, fit_type: str, stretch: str,
                preference: str, bias: float = 0.0) -> dict:
    """Fit of one body area for one size. Returns the per-area dict served to shoppers plus internals."""
    fit_type = fit_type if fit_type in DESIGN_EASE["chest"] else "regular"
    preference = preference if preference in PREFERENCE_SHIFT["chest"] else "regular"
    design = DESIGN_EASE[area][fit_type]
    if chart_type == "garment":
        garment = chart_cm
        deviation = chart_cm - body_cm - design
    else:
        garment = chart_cm + design
        deviation = chart_cm - body_cm
    room = garment - body_cm
    e = deviation - PREFERENCE_SHIFT[area][preference] + bias * BIAS_FRACTION[area]
    tight_tol, loose_tol = TOLERANCE[area]
    tight_tol += STRETCH_GIVE.get(stretch, 1.0) * STRETCH_FRACTION[area]
    s = SCALE[area]
    p_tight = _sigmoid((-tight_tol - e) / s)
    p_loose = _sigmoid((e - loose_tol) / s)
    fit = "tight" if e < -tight_tol else "loose" if e > loose_tol else "regular"
    return {
        "area": area,
        "fit": fit,
        "bodyCm": round(body_cm, 1),
        "garmentCm": round(garment, 1),
        "chartCm": round(chart_cm, 1),
        "easeCm": round(room, 1),
        "note": area_note(area, fit, room, stretch),
        "_e": e,
        "_tight_tol": tight_tol,
        "_loose_tol": loose_tol,
        "_p_tight": p_tight,
        "_p_loose": p_loose,
    }


def _cm(x: float) -> str:
    r = round(x, 1)
    return str(int(r)) if r == int(r) else str(r)


def area_note(area: str, fit: str, room: float, stretch: str) -> str:
    stretchy = stretch in ("medium", "high")
    if area in CIRCUMFERENCE_AREAS:
        where = {"chest": "chest", "waist": "waist", "hip": "hips"}[area]
        if fit == "tight":
            if room <= 0:
                return f"Smaller than your {where}; likely tight" + (" even with the stretch" if stretchy else "")
            return f"Only {_cm(room)} cm of room: snug at the {where}" + (", the stretch will help" if stretchy else "")
        if fit == "loose":
            return f"{_cm(room)} cm of room: roomy at the {where}"
        return f"{_cm(room)} cm of room, a regular fit" if room > 0 else f"Close fit at the {where}, the fabric stretches"
    if area == "shoulder":
        return {"tight": "May feel snug across the shoulders", "loose": "Shoulder seams may sit past your shoulders",
                "regular": "Shoulders should sit right"}[fit]
    if area == "sleeve":
        return {"tight": "Sleeves may be short", "loose": "Sleeves may be long",
                "regular": "Sleeve length should suit you"}[fit]
    if area == "inseam":
        return {"tight": "May be short in the leg", "loose": "May be long in the leg; you may need to hem it",
                "regular": "Leg length should suit you"}[fit]
    return ""


def combine(areas: list[dict]) -> dict[str, float]:
    """Overall tight / perfect / loose probabilities for a size from its per-area assessments."""
    if not areas:
        return {"tight": 1 / 3, "perfect": 1 / 3, "loose": 1 / 3}
    not_tight = 1.0
    for a in areas:
        not_tight *= 1.0 - TIGHT_WEIGHT[a["area"]] * a["_p_tight"]
    p_tight = 1.0 - not_tight
    wsum = sum(LOOSE_WEIGHT[a["area"]] for a in areas)
    p_loose = sum(LOOSE_WEIGHT[a["area"]] * a["_p_loose"] for a in areas) / wsum if wsum else 0.0
    tight = p_tight
    loose = (1.0 - p_tight) * p_loose
    perfect = max(0.0, 1.0 - tight - loose)
    return {"tight": tight, "perfect": perfect, "loose": loose}


def size_areas(ctx: FitContext, size: str, bias: float = 0.0) -> Optional[list[dict]]:
    """Per-area assessments for one size, or None when the size has no chart data for any measured area.
    Garment length is listed for information (no body counterpart) when the chart has it."""
    row, _source, chart_type = ctx.chart_for(size)
    if not row:
        return None
    out = []
    for area in GARMENT_AREAS.get(ctx.garment_type, []):
        if area == "length":
            continue
        body = ctx.body.get(area)
        chart = row.get(area)
        if body is None or chart is None:
            continue
        out.append(assess_area(area, body, chart, chart_type, ctx.fit_type, ctx.fabric_stretch, ctx.fit_preference, bias))
    return out


def public_area(a: dict) -> dict:
    return {k: v for k, v in a.items() if not k.startswith("_")}


class RulesPredictor:
    type = "rules"
    label = "Measurement-based"
    version: Optional[str] = None

    def predict(self, ctx: FitContext, sizes: list[str]) -> dict[str, SizeScore]:
        bias, _ = signal_bias(ctx)
        out: dict[str, SizeScore] = {}
        for size in sizes:
            areas = size_areas(ctx, size, bias)
            if areas:
                out[size] = SizeScore(probabilities=combine(areas))
        return out

    def predict_label(self, ctx: FitContext, size: str, use_signals: bool = False) -> Optional[str]:
        """Most likely overall label for one size (used as the training baseline)."""
        bias = signal_bias(ctx)[0] if use_signals else 0.0
        areas = size_areas(ctx, size, bias)
        if not areas:
            return None
        p = combine(areas)
        return max(p, key=p.get)
