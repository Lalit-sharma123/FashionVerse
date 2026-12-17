"""Synthetic training data for development and tests. Generated in memory only: it is NEVER written to
fit_feedback or fit_purchases, and models trained on it are stored with data_source 'synthetic' and are not
activated unless FIT_ALLOW_SYNTHETIC_ACTIVATION=true.

Labels come from a hidden ground-truth function that is deliberately *not* the rules engine:
* the garment's real measurements differ from the chart (brand vanity sizing, cut tolerance);
* stretch forgives more than the rules engine assumes, and heavier bodies are more sensitive at the waist;
* tall shoppers feel shoulders more; relaxed-preference shoppers call a fit tight sooner;
* recorded measurements carry tape-measure error and each person has their own tolerance;
* a share of labels is flipped (people answer feedback forms carelessly).
So a model can learn structure the rules miss, while noise keeps the task realistic.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from ..engine.measurements import BODY_AREAS, LETTER_SIZES, NUMERIC_SIZES, STANDARD_CHART

FIT_TYPES = ["slim", "regular", "relaxed", "oversized"]
STRETCH = ["none", "low", "medium", "high"]
CATEGORIES = {
    "top": ["Shirts", "Tops", "Jackets", "Ethnic Wear", "Sweaters"],
    "dress": ["Dresses", "Jumpsuits"],
    "bottom": ["Jeans", "Trousers", "Skirts"],
}
# Ground truth ("how garments really behave"), intentionally different from the rules engine constants.
TRUE_DESIGN = {
    "chest": {"slim": 6, "regular": 10, "relaxed": 14, "oversized": 22},
    "waist": {"slim": 2, "regular": 5, "relaxed": 9, "oversized": 13},
    "hip": {"slim": 4, "regular": 7, "relaxed": 10, "oversized": 15},
    "shoulder": {"slim": 0, "regular": 1, "relaxed": 2.5, "oversized": 7},
    "sleeve": {"slim": 0, "regular": 1, "relaxed": 1.5, "oversized": 2},
    "inseam": {"slim": 0, "regular": 0, "relaxed": 0, "oversized": 0},
}
TRUE_PREF = {"slim": -4, "regular": 0, "relaxed": 5}
TRUE_TOL = {"chest": (2.5, 5.5), "waist": (2.0, 4.5), "hip": (3.0, 5.5), "shoulder": (1.2, 2.5),
            "sleeve": (2.5, 3.5), "inseam": (2.5, 3.5)}
TRUE_STRETCH = {"none": 0.0, "low": 1.5, "medium": 4.0, "high": 6.0}
MISSING_RATE = {"height": 0.1, "weight": 0.2, "chest": 0.05, "waist": 0.08, "hip": 0.15, "shoulder": 0.35,
                "sleeve": 0.5, "inseam": 0.45}
LABEL_NOISE = 0.07
AREAS_FOR = {"top": ["chest", "shoulder", "sleeve"], "dress": ["chest", "waist", "hip", "shoulder"],
             "bottom": ["waist", "hip", "inseam"]}


def _letter_row(size: str) -> dict[str, float]:
    i = LETTER_SIZES.index(size)
    row = dict(STANDARD_CHART[size])
    row.update({"shoulder": 36.0 + 2 * i, "sleeve": 57.0 + 1.0 * i, "length": 64.0 + 2 * i})
    return row


def _products(rng: np.random.Generator, n: int) -> list[dict]:
    products = []
    for pid in range(n):
        gt = rng.choice(["top", "dress", "bottom"], p=[0.5, 0.25, 0.25])
        category = str(rng.choice(CATEGORIES[gt]))
        numeric = gt == "bottom" and rng.random() < 0.6
        if numeric:
            start = int(rng.integers(0, 4))
            sizes = NUMERIC_SIZES[start * 2: start * 2 + 12: 2]  # e.g. 26..36 in steps of 2
        else:
            start = int(rng.integers(0, 3))
            sizes = LETTER_SIZES[start: start + int(rng.integers(4, 7))]
        source = rng.choice(["body", "garment", "standard"], p=[0.45, 0.3, 0.25])
        fit_type = str(rng.choice(FIT_TYPES, p=[0.2, 0.5, 0.2, 0.1]))
        stretch = str(rng.choice(STRETCH, p=[0.25, 0.35, 0.25, 0.15]))
        vanity = rng.normal(0, 2.0)  # brand sizing offset, circumference areas
        inseam = float(rng.choice([72, 76, 78, 80, 82]))
        true_rows, chart_rows = {}, {}
        for s in sizes:
            base = _letter_row(s) if s in LETTER_SIZES else {**STANDARD_CHART[s], "inseam": inseam}
            body_cut = {a: v + (vanity if a in ("chest", "waist", "hip") else 0.0) for a, v in base.items()}
            true = {}
            for a, v in body_cut.items():
                design = TRUE_DESIGN[a][fit_type] if a in TRUE_DESIGN else 0.0
                true[a] = v + design + rng.normal(0, 1.0)
            true_rows[s] = true
            if source == "body":
                chart_rows[s] = {a: round(v, 1) for a, v in body_cut.items()}
            elif source == "garment":
                chart_rows[s] = {a: round(v + rng.normal(0, 0.5), 1) for a, v in true.items()}
            else:
                chart_rows[s] = {a: v for a, v in STANDARD_CHART[s].items()}
        products.append({
            "garment_type": str(gt), "category": category, "sizes": list(sizes), "source": str(source),
            "fit_type": fit_type, "stretch": stretch, "true": true_rows, "chart": chart_rows,
        })
    return products


def _body(rng: np.random.Generator) -> dict[str, float]:
    h = float(np.clip(rng.normal(166, 9), 145, 200))
    bmi = float(np.clip(rng.normal(23.5, 3.5), 16.5, 38))
    w = bmi * (h / 100) ** 2
    return {
        "height": h, "weight": w,
        "chest": 58 + 0.2 * h + 1.8 * (bmi - 22) + rng.normal(0, 4),
        "waist": 0.45 * h + 3.0 * (bmi - 22) + rng.normal(0, 5),
        "hip": 0.58 * h + 2.2 * (bmi - 22) + rng.normal(0, 4),
        "shoulder": 0.25 * h + 0.4 * (bmi - 22) + rng.normal(0, 1.8),
        "sleeve": 0.36 * h + rng.normal(0, 2),
        "inseam": 0.46 * h + rng.normal(0, 2.5),
        "_bmi": bmi,
    }


def _truth(rng: np.random.Generator, p: dict, size: str, body: dict, pref: str) -> str:
    true = p["true"][size]
    personal = rng.normal(0, 1.2)  # this person's own idea of "fits"
    tight = loose = False
    for a in AREAS_FOR[p["garment_type"]]:
        if a not in true:
            continue
        room = true[a] - body[a]
        circ = a in ("chest", "waist", "hip")
        target = TRUE_DESIGN[a][p["fit_type"]] + (TRUE_PREF[pref] if circ else TRUE_PREF[pref] * 0.15)
        e = room - target + personal
        t_tol, l_tol = TRUE_TOL[a]
        t_tol += TRUE_STRETCH[p["stretch"]] * (1.0 if circ else 0.25)
        if a == "waist":
            t_tol -= 0.2 * max(0.0, body["_bmi"] - 25)
        if a == "shoulder" and body["height"] > 178:
            t_tol -= 0.6
        if pref == "relaxed" and circ:
            t_tol -= 0.8
        if p["fit_type"] == "oversized":
            l_tol += 4
        if a in ("sleeve", "inseam"):
            continue_tight = e < -t_tol - 2.5  # only very short sleeves / legs make people call it tight
            tight |= continue_tight
            continue
        tight |= e < -t_tol
        if circ:
            loose |= e > l_tol
    label = "tight" if tight else "loose" if loose else "perfect"
    if rng.random() < LABEL_NOISE:
        label = str(rng.choice([x for x in ("tight", "perfect", "loose") if x != label]))
    return label


def generate(n: int = 4000, seed: int = 7, n_products: Optional[int] = None) -> pd.DataFrame:
    """n labelled raw rows (same schema as app.ml.dataset rows, plus label)."""
    rng = np.random.default_rng(seed)
    products = _products(rng, n_products or max(40, n // 25))
    rows = []
    for _ in range(n):
        p = products[int(rng.integers(0, len(products)))]
        body = _body(rng)
        pref = str(rng.choice(["slim", "regular", "relaxed"], p=[0.25, 0.55, 0.2]))
        # Shoppers pick around their size: nearest by the primary area, give or take one size.
        primary = "waist" if p["garment_type"] == "bottom" else "chest"
        dists = [abs(p["true"][s][primary] - TRUE_DESIGN[primary][p["fit_type"]] - body[primary]) for s in p["sizes"]]
        ideal = int(np.argmin(dists))
        idx = int(np.clip(ideal + rng.choice([-1, 0, 1], p=[0.27, 0.46, 0.27]), 0, len(p["sizes"]) - 1))
        size = p["sizes"][idx]
        label = _truth(rng, p, size, body, pref)
        recorded = {k: v + rng.normal(0, 1.0) for k, v in body.items() if not k.startswith("_")}
        for k, rate in MISSING_RATE.items():
            if rng.random() < rate:
                recorded[k] = np.nan
        chart = p["chart"][size]
        row = {f"body_{k}": recorded.get(k, np.nan) for k in ["height", "weight", *BODY_AREAS]}
        row.update({f"chart_{a}": chart.get(a, np.nan) for a in [*BODY_AREAS, "length"]})
        row.update({
            "fit_preference": pref,
            "garment_type": p["garment_type"],
            "chart_type": "garment" if p["source"] == "garment" else "body",
            "chart_source": "standard" if p["source"] == "standard" else "brand",
            "fabric_stretch": p["stretch"],
            "fit_type": p["fit_type"],
            "category": p["category"].lower(),
            "size": size,
            "size_index": idx,
            "n_sizes": len(p["sizes"]),
            "label": label,
            "source": "synthetic",
            "verified": True,
        })
        rows.append(row)
    return pd.DataFrame(rows)
