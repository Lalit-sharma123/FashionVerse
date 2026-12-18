"""Assembles a /v1/predict response: loads the product and shopper, picks the engine, explains the result
and logs the prediction to fit_predictions."""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

from .. import db
from ..config import settings
from .base import FitContext, SizeScore
from .measurements import (FIT_LABELS, GARMENT_AREAS, PRIMARY_AREAS, STANDARD_CHART, body_from_snapshot, clean_chart,
                           fit_preference_of, garment_type_for, is_one_size, profile_row_to_snapshot, sort_sizes)
from .ml import store as model_store
from .rules import AREA_NAMES, RulesPredictor, public_area, review_summary, signal_bias, size_areas

log = logging.getLogger("fit_engine.service")

RULES = RulesPredictor()
# Prefer sizing up over sizing down when no size is clearly right: a loose size counts for part of a fit.
LOOSE_CREDIT = 0.35
STANDARD_CHART_FACTOR = 0.88
USUAL_SIZE_FACTOR = 0.65
ONE_SIZE_CONFIDENCE = 0.4
SNUG_WORDS = {"chest": "at the chest", "waist": "at the waist", "hip": "at the hips", "shoulder": "across the shoulders"}


class NotFound(Exception):
    pass


# ---- loading ---------------------------------------------------------------------------------------------------

def load_context(product_id: int, user_id: Optional[int], body_override: Optional[dict]) -> tuple[FitContext, dict]:
    """Build the FitContext. Returns (ctx, meta) where meta has hasProfile, userExists, basis inputs."""
    with db.conn() as c:
        product = c.execute(
            "select id, brand_id, name, category, sizes, in_stock from products where id = %s", (product_id,)
        ).fetchone()
        if not product:
            raise NotFound("Product not found.")
        chart = c.execute("select chart from product_size_charts where product_id = %s", (product_id,)).fetchone()
        spec = c.execute(
            "select chart_type, fabric_stretch, fit_type, fabric from product_fit_specs where product_id = %s",
            (product_id,),
        ).fetchone()
        reviews = c.execute(
            "select fit_feedback as fit, count(*)::int as n from product_reviews "
            "where product_id = %s and fit_feedback <> '' group by fit_feedback",
            (product_id,),
        ).fetchall()
        feedback = c.execute(
            "select overall, count(*)::int as n from fit_feedback where product_id = %s and verified group by overall",
            (product_id,),
        ).fetchall()
        profile = None
        user_exists = False
        if user_id is not None:
            user_exists = c.execute("select 1 from users where id = %s", (user_id,)).fetchone() is not None
            profile = c.execute("select * from fit_profiles where user_id = %s", (user_id,)).fetchone()

    snapshot = profile_row_to_snapshot(profile)
    if body_override:
        snapshot.update({k: v for k, v in body_override.items() if v not in (None, "")})
    sizes_raw = product["sizes"] if isinstance(product["sizes"], list) else []
    ctx = FitContext(
        product_id=product["id"],
        brand_id=product["brand_id"],
        category=product["category"] or "",
        name=product["name"] or "",
        garment_type=garment_type_for(product["category"] or "", product["name"] or ""),
        sizes=sort_sizes([str(s) for s in sizes_raw]),
        in_stock=bool(product["in_stock"]),
        brand_chart=clean_chart(chart["chart"]) if chart else {},
        body=body_from_snapshot(snapshot),
        fit_preference=fit_preference_of(snapshot),
        usual_top_size=str(snapshot.get("usualTopSize") or ""),
        usual_bottom_size=str(snapshot.get("usualBottomSize") or ""),
        review_counts={k: 0 for k in ("runs_small", "true_to_size", "runs_large")}
        | {r["fit"]: r["n"] for r in reviews if r["fit"] in ("runs_small", "true_to_size", "runs_large")},
        feedback_counts={k: 0 for k in FIT_LABELS} | {r["overall"]: r["n"] for r in feedback if r["overall"] in FIT_LABELS},
    )
    if spec:
        ctx.has_fit_spec = True
        ctx.chart_type = spec["chart_type"] if spec["chart_type"] in ("body", "garment") else "body"
        ctx.fabric_stretch = spec["fabric_stretch"] if spec["fabric_stretch"] in ("none", "low", "medium", "high") else "low"
        ctx.fit_type = spec["fit_type"] if spec["fit_type"] in ("slim", "regular", "relaxed", "oversized") else "regular"
        ctx.fabric = spec["fabric"] or ""
    meta = {"hasProfile": profile is not None, "userExists": user_exists, "hasBody": bool(body_override)}
    return ctx, meta


# ---- prediction ------------------------------------------------------------------------------------------------

def charted_sizes(ctx: FitContext) -> list[str]:
    """Sizes with chart data for at least one scored area of this garment type."""
    areas = [a for a in GARMENT_AREAS.get(ctx.garment_type, []) if a != "length"]
    out = []
    for s in ctx.sizes:
        row, _, _ = ctx.chart_for(s)
        if row and any(a in row for a in areas):
            out.append(s)
    return out


def _round_probs(p: dict[str, float]) -> dict[str, float]:
    tight, loose = round(p["tight"], 3), round(p["loose"], 3)
    perfect = round(max(0.0, 1.0 - tight - loose), 3)
    return {"tight": tight, "perfect": perfect, "loose": loose}


def _join(words: list[str]) -> str:
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def _cm(x: float) -> str:
    r = round(x)
    return str(int(r))


def predict(product_id: int, user_id: Optional[int] = None, body: Optional[dict] = None, log_it: bool = True) -> dict:
    t0 = time.perf_counter()
    ctx, meta = load_context(product_id, user_id, body)
    result = build_prediction(ctx, meta)
    latency = int((time.perf_counter() - t0) * 1000)
    result["predictionId"] = None
    if log_it:
        try:
            result["predictionId"] = log_prediction(ctx, meta, result, user_id, latency)
        except Exception as exc:  # noqa: BLE001 - never fail a prediction because logging failed
            log.warning("could not log prediction: %s", exc)
    return result


def build_prediction(ctx: FitContext, meta: dict) -> dict:
    """Pure assembly from a loaded context (no database access except the cached model store)."""
    gt = ctx.garment_type
    rs = review_summary(ctx.review_counts)
    fb = ctx.feedback_counts
    base: dict[str, Any] = {
        "productId": ctx.product_id,
        "predictionId": None,
        "garmentType": gt,
        "applicable": True,
        "hasProfile": bool(meta.get("hasProfile")),
        "needsProfile": False,
        "missingMeasurements": [],
        "recommendedSize": None,
        "confidence": 0.0,
        "engine": {"type": "rules", "modelVersion": None, "label": RULES.label},
        "chart": {"source": None, "type": None},
        "fabric": {"stretch": ctx.fabric_stretch, "fitType": ctx.fit_type, "fabric": ctx.fabric,
                   "specified": ctx.has_fit_spec},
        "basis": "none",
        "sizes": [],
        "explanation": [],
        "reviewSignal": {k: rs[k] for k in ("total", "runsSmall", "trueToSize", "runsLarge", "verdict")},
        "feedbackSignal": {"verified": sum(fb.values()), "tight": fb.get("tight", 0), "perfect": fb.get("perfect", 0),
                           "loose": fb.get("loose", 0)},
    }

    if gt == "none":
        base["applicable"] = False
        base["explanation"] = ["Size advice isn't available for this item: it isn't a garment we size by body measurements."]
        if len(ctx.sizes) == 1:
            base["explanation"].append(f"It comes in one size ({ctx.sizes[0]}).")
        return base

    charted = charted_sizes(ctx)
    if not charted:
        if len(ctx.sizes) == 1:
            # One-size apparel (Free Size saree, One Size kaftan): honest, low-confidence answer.
            size = ctx.sizes[0]
            base.update({
                "basis": "one_size",
                "recommendedSize": size,
                "confidence": ONE_SIZE_CONFIDENCE,
                "sizes": [{"size": size, "available": ctx.in_stock, "fit": None, "probabilities": None, "areas": []}],
                "explanation": [
                    f"This comes in one size ({size}), so there is no size to choose.",
                    "There are no measurements for it, so we can't predict how it will fit you."
                    + (" Free-size pieces are usually draped or adjustable." if is_one_size(size) else ""),
                ],
            })
            base["explanation"] += _signal_sentences(rs, fb)
            return base
        base["applicable"] = False
        base["explanation"] = [
            "Size advice isn't available for this item: we have no measurements for its sizes"
            + (f" ({', '.join(ctx.sizes[:4])}{', …' if len(ctx.sizes) > 4 else ''})." if ctx.sizes else ".")
        ]
        return base

    brand_used = any(ctx.chart_for(s)[1] == "brand" for s in charted)
    base["chart"] = {"source": "brand" if brand_used else "standard", "type": ctx.chart_type if brand_used else "body"}

    # Which body numbers do we have?
    relevant = [a for a in GARMENT_AREAS[gt] if a != "length"]
    chart_areas = sorted({a for s in charted for a in (ctx.chart_for(s)[0] or {}) if a in relevant}, key=relevant.index)
    base["missingMeasurements"] = [a for a in relevant if a not in ctx.body]
    primary = PRIMARY_AREAS[gt]
    measured = any(a in ctx.body for a in primary) if gt == "dress" else all(a in ctx.body for a in primary)

    work = ctx
    basis = "measurements"
    usual = ""
    if not measured:
        usual = ctx.usual_bottom_size if gt == "bottom" else (ctx.usual_top_size or (ctx.usual_bottom_size if gt == "dress" else ""))
        row = STANDARD_CHART.get(usual) if usual else None
        if row and any(a in row for a in relevant):
            # Your usual size already reflects how you like clothes to fit, so estimate a body that size is cut
            # for and use the regular preference.
            est = dict(ctx.body)
            for a in relevant:
                if a not in est and a in row:
                    est[a] = float(row[a])
            work = _copy_ctx(ctx, body=est, fit_preference="regular")
            basis = "usual_size"
        else:
            basis = "none"
    base["basis"] = basis
    base["needsProfile"] = not measured

    if basis == "none":
        base["sizes"] = [{"size": s, "available": ctx.in_stock, "fit": None, "probabilities": None, "areas": []}
                         for s in ctx.sizes]
        need = "waist" if gt == "bottom" else "chest"
        base["explanation"] = [
            f"Add your {need} measurement (or your usual size) to see which size fits you."
            if meta.get("hasProfile") or meta.get("hasBody") else "Add your measurements to see your size."
        ]
        if rs["strong"] and rs["verdict"] in ("runs_small", "runs_large"):
            base["explanation"].append(
                f"Most reviewers say size {'up' if rs['verdict'] == 'runs_small' else 'down'} "
                f"({rs['leaderCount']} of {rs['total']})."
            )
        base["explanation"] += _signal_sentences(rs, fb, include_reviews=False)
        return base

    # Score sizes: ML when an active model exists and its features are present, else rules.
    bias, bias_parts = signal_bias(work)
    scores: dict[str, SizeScore] = {}
    engine = RULES
    ml = model_store.get() if basis == "measurements" else None
    if ml is not None:
        try:
            ml_scores = ml.predict(work, charted)
            if ml_scores and all(s in ml_scores for s in charted):
                scores, engine = ml_scores, ml
        except Exception as exc:  # noqa: BLE001 - fall back to rules
            log.error("ML prediction failed, using rules: %s", exc)
    if not scores:
        scores = RULES.predict(work, charted)
    base["engine"] = {"type": engine.type, "modelVersion": engine.version, "label": engine.label}

    sizes_out = []
    area_map: dict[str, list[dict]] = {}
    for s in ctx.sizes:
        areas = size_areas(work, s, bias) or []
        area_map[s] = areas
        sc = scores.get(s)
        if sc is None:
            sizes_out.append({"size": s, "available": ctx.in_stock, "fit": None, "probabilities": None,
                              "areas": [public_area(a) for a in areas]})
            continue
        probs = _round_probs(sc.probabilities)
        fit = max(FIT_LABELS, key=lambda k: probs[k])
        sizes_out.append({"size": s, "available": ctx.in_stock, "fit": fit, "probabilities": probs,
                          "areas": [public_area(a) for a in areas]})
    if basis == "usual_size":
        # Areas were computed from an estimated body; show only the size-level answer.
        for so in sizes_out:
            so["areas"] = []
    base["sizes"] = sizes_out

    scored = [so for so in sizes_out if so["probabilities"]]
    candidates = [so for so in scored if so["available"]] or scored
    def rank_score(so: dict) -> float:
        # Unrounded probabilities, so that when every size is tight the largest still wins (and vice versa).
        p = scores[so["size"]].probabilities
        return p["perfect"] + LOOSE_CREDIT * p["loose"]

    ranked = sorted(candidates, key=lambda so: -rank_score(so))
    if not ranked:
        # No size could be scored (e.g. no shared measurement with the chart): answer like the 'none' basis.
        base["basis"] = "none"
        base["needsProfile"] = True
        base["explanation"] = ["We could not compare your measurements with this size chart. "
                               "Add your chest, waist or hip measurement, or your usual size."]
        return base
    best = ranked[0]
    runner = ranked[1] if len(ranked) > 1 else None
    base["recommendedSize"] = best["size"]

    # Confidence: how sure the engine is, how much we measured, which chart, and the margin to the runner-up.
    p_best = best["probabilities"]["perfect"]
    rec_row = ctx.chart_for(best["size"])[0] or {}
    have = [a for a in relevant if a in rec_row]
    coverage = (sum(1 for a in have if a in ctx.body) / len(have)) if have else 0.0
    margin = p_best - (runner["probabilities"]["perfect"] if runner else 0.0)
    q = 0.35 + 0.65 * p_best
    q *= 0.7 + 0.3 * coverage
    q *= 1.0 if ctx.chart_for(best["size"])[1] == "brand" else STANDARD_CHART_FACTOR
    q *= 0.85 + 0.15 * min(1.0, max(0.0, margin) / 0.4)
    if basis == "usual_size":
        q *= USUAL_SIZE_FACTOR
    if ctx.chart_for(best["size"])[1] == "brand" and not ctx.has_fit_spec:
        q *= 0.95
    base["confidence"] = round(max(0.05, min(0.97, q)), 2)

    base["explanation"] = _explain(ctx, work, basis, usual, best, runner, area_map[best["size"]], rs, fb, bias_parts,
                                   engine, brand_used, chart_areas, sizes_out)
    warnings = measurement_warnings(ctx.body) if basis == "measurements" else []
    if warnings:
        # Implausible numbers (often a typo or inches) make any size unreliable: say so first and lower confidence.
        base["explanation"] = [*warnings, "Please check your fit profile; measure in centimetres around the fullest part.",
                               *base["explanation"]]
        base["confidence"] = min(base["confidence"], 0.3)
    base["measurementWarnings"] = warnings
    return base


# Mirrors src/lib/fitPlausibility.ts (adult minimums and unusual combinations).
ADULT_MIN_CM = {"chest": 65, "waist": 50, "hip": 65}


def measurement_warnings(body: dict) -> list[str]:
    def v(key: str) -> Optional[float]:
        x = body.get(key)
        return float(x) if isinstance(x, (int, float)) else None

    out: list[str] = []
    names = {"chest": "chest", "waist": "waist", "hip": "hips"}
    for area, minimum in ADULT_MIN_CM.items():
        x = v(area)
        if x is not None and x < minimum:
            out.append(f"Your {names[area]} measurement ({_cm(x)} cm) is smaller than any adult size.")
    h, w, chest, waist, hip = v("height"), v("weight"), v("chest"), v("waist"), v("hip")
    if h and w:
        bmi = w / (h / 100) ** 2
        if bmi >= 27:
            if chest is not None and 65 <= chest < 85:
                out.append(f"A {_cm(chest)} cm chest is unusually small for {_cm(h)} cm and {_cm(w)} kg.")
            if hip is not None and 65 <= hip < 85:
                out.append(f"{_cm(hip)} cm hips are unusually small for {_cm(h)} cm and {_cm(w)} kg.")
            if waist is not None and waist < 75:
                out.append(f"A {_cm(waist)} cm waist is unusually small for {_cm(h)} cm and {_cm(w)} kg.")
        if bmi <= 18.5:
            if chest is not None and chest > 115:
                out.append(f"A {_cm(chest)} cm chest is unusually large for {_cm(h)} cm and {_cm(w)} kg.")
            if waist is not None and waist > 100:
                out.append(f"A {_cm(waist)} cm waist is unusually large for {_cm(h)} cm and {_cm(w)} kg.")
    if chest is not None and waist is not None and waist > chest + 30:
        out.append(f"Your waist ({_cm(waist)} cm) is much larger than your chest ({_cm(chest)} cm).")
    if waist is not None and hip is not None and waist > hip + 25:
        out.append(f"Your waist ({_cm(waist)} cm) is much larger than your hips ({_cm(hip)} cm).")
    return out


def _copy_ctx(ctx: FitContext, **changes: Any) -> FitContext:
    from dataclasses import replace

    return replace(ctx, **changes)


def _signal_sentences(rs: dict, fb: dict, include_reviews: bool = True, shifted: float = 0.0) -> list[str]:
    out = []
    if include_reviews and rs["total"] > 0 and rs["verdict"]:
        lead, total = rs["leaderCount"], rs["total"]
        who = f"{lead} of {total} reviewer{'s' if total != 1 else ''}"
        if rs["verdict"] == "true_to_size":
            out.append(f"{who} say it's true to size.")
        else:
            word = "small" if rs["verdict"] == "runs_small" else "large"
            tail = ""
            if shifted < 0:
                tail = ", so we allowed for a smaller cut"
            elif shifted > 0:
                tail = ", so we allowed for a bigger cut"
            out.append(f"{who} say this runs {word}{tail}.")
    elif include_reviews and rs["total"] > 0:
        out.append(f"Reviewers are split on the fit ({rs['total']} fit reviews).")
    n = sum(fb.values())
    if n:
        parts = [f"{fb.get(k, 0)} {k}" for k in FIT_LABELS if fb.get(k, 0)]
        out.append(f"{n} verified buyer{'s' if n != 1 else ''} reported the fit: {_join(parts)}.")
    return out


def _explain(ctx: FitContext, work: FitContext, basis: str, usual: str, best: dict, runner: Optional[dict],
             areas: list[dict], rs: dict, fb: dict, bias_parts: dict, engine: Any, brand_used: bool,
             chart_areas: list[str], sizes_out: list[dict]) -> list[str]:
    out: list[str] = []
    size = best["size"]
    fit = best["fit"]
    pref = work.fit_preference
    order = [so["size"] for so in sizes_out if so["probabilities"]]
    is_largest = order and size == order[-1]
    is_smallest = order and size == order[0]

    if basis == "usual_size":
        out.append(f"Based on your usual size ({usual}), {size} is the closest match. Add your measurements for a sharper answer.")
    else:
        # Lead with the decisive primary area: the one with the least room relative to its target.
        prim = [a for a in areas if a["area"] in PRIMARY_AREAS[ctx.garment_type]]
        primary = min(prim, key=lambda a: a["_e"]) if prim else (areas[0] if areas else None)
        if primary is None:
            out.append(f"{size} is the closest match for your measurements.")
        elif fit == "tight" and is_largest:
            out.append(f"Even {size}, the largest size, may feel tight for your {AREA_NAMES[primary['area']]} "
                       f"({_cm(primary['bodyCm'])} cm). Check the brand's size chart.")
        elif fit == "loose" and is_smallest:
            out.append(f"{size} is the smallest size and may still feel roomy for your {AREA_NAMES[primary['area']]} "
                       f"({_cm(primary['bodyCm'])} cm).")
        else:
            room = primary["easeCm"]
            room_txt = f"about {_cm(room)} cm of room" if room >= 1 else "a close fit"
            pref_txt = {"slim": "your slim fit preference", "regular": "your regular fit preference",
                        "relaxed": "your relaxed fit preference"}[pref]
            where = AREA_NAMES[primary["area"]]
            if primary["fit"] == "regular":
                out.append(f"Size {size} fits your {where} ({_cm(primary['bodyCm'])} cm) with {room_txt}, "
                           f"which matches {pref_txt}.")
            else:
                out.append(f"Size {size} is the best option for your {where} ({_cm(primary['bodyCm'])} cm) "
                           f"and {pref_txt}, with {room_txt}.")
        for a in areas:
            if a["fit"] == "regular":
                continue
            out.append(a["note"] + ".")
        # Why not the size below? Name the area that rules it out.
        idx = order.index(size) if size in order else -1
        if idx > 0 and fit != "tight":
            below = next(so for so in sizes_out if so["size"] == order[idx - 1])
            snug = [a for a in below["areas"] if a["fit"] == "tight" and a["area"] in SNUG_WORDS]
            if snug:
                out.append(f"The next size down, {below['size']}, may feel snug {SNUG_WORDS[snug[0]['area']]}.")
        if work.fabric_stretch in ("medium", "high") and any(a["fit"] == "tight" or a["easeCm"] < 2 for a in areas
                                                             if a["area"] in ("chest", "waist", "hip")):
            out.append(f"The fabric has {work.fabric_stretch} stretch, so a snug fit will give a little.")
    if ctx.fit_type == "oversized":
        out.append("It's cut oversized, so expect extra room by design.")
    elif ctx.fit_type == "slim" and ctx.has_fit_spec:
        out.append("It's a slim cut, designed to sit close to the body.")

    if runner and runner["probabilities"]["perfect"] >= 0.35:
        bigger = order.index(runner["size"]) > order.index(size) if runner["size"] in order else True
        out.append(f"If you like {'more room' if bigger else 'a closer fit'}, {runner['size']} is the next best choice.")

    out += _signal_sentences(rs, fb, shifted=bias_parts.get("review", 0.0))

    if not brand_used:
        out.append("This brand hasn't shared a size chart, so we used a standard size chart.")
    elif ctx.chart_type == "garment":
        out.append(f"The brand lists garment measurements; we compared them with your body plus the room a {ctx.fit_type} cut is designed to have.")
    if engine.type == "ml":
        out.append(f"Size probabilities come from our fit model ({engine.version}), trained on "
                   f"{engine.train_samples} real fittings; the body-area details use your measurements.")
    if basis == "measurements":
        missing = [a for a in chart_areas if a not in ctx.body]
        if missing:
            out.append(f"Add your {_join(missing)} "
                       f"measurement{'s' if len(missing) > 1 else ''} for a sharper prediction.")
    return out


# ---- logging ---------------------------------------------------------------------------------------------------

def log_prediction(ctx: FitContext, meta: dict, result: dict, user_id: Optional[int], latency_ms: int) -> Optional[int]:
    sizes = {so["size"]: {"fit": so["fit"], "probabilities": so["probabilities"]}
             for so in result["sizes"] if so.get("probabilities")}
    from ..ml.features import body_features_for_log

    features = body_features_for_log(ctx.body)
    if features is not None:
        features["fitPreference"] = ctx.fit_preference
        features["basis"] = result.get("basis")
    row = db.fetch_one(
        "insert into fit_predictions (user_id, product_id, recommended_size, confidence, engine, model_version, sizes, "
        "features, latency_ms) values (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s) returning id",
        (
            user_id if meta.get("userExists") else None,
            ctx.product_id,
            result["recommendedSize"],
            float(result["confidence"]),
            result["engine"]["type"],
            result["engine"]["modelVersion"],
            json.dumps(sizes),
            json.dumps(features) if features is not None else None,
            latency_ms,
        ),
    )
    return row["id"] if row else None


__all__ = ["predict", "build_prediction", "load_context", "NotFound", "settings"]
