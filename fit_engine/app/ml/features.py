"""Cleaning, feature engineering and categorical encoding shared by training and inference.

A FeaturePipeline is fitted on the training rows and saved inside the model artifact, so prediction
applies exactly the same cleaning ranges, category vocabulary and column order.

Raw row schema (one row = one shopper x one size of one product):
    body_<area> for height, weight, chest, waist, hip, shoulder, sleeve, inseam  (cm / kg, may be NaN)
    chart_<area> for chest, waist, hip, shoulder, sleeve, inseam, length          (cm, may be NaN)
    fit_preference, garment_type, chart_type, chart_source, fabric_stretch, fit_type, category, size,
    size_index, n_sizes, [label]
"""
from __future__ import annotations

import math
import re
import warnings
from typing import Any, Optional

import numpy as np
import pandas as pd

from ..engine.base import FitContext
from ..engine.measurements import (BODY_AREAS, FIT_LABELS, FIT_PREFERENCES, FIT_TYPES, LETTER_SIZES,
                                   PRIMARY_AREAS, STRETCH_LEVELS, size_rank)
from ..engine.rules import DESIGN_EASE

BODY_COLS = [f"body_{k}" for k in ["height", "weight", *BODY_AREAS]]
CHART_COLS = [f"chart_{a}" for a in [*BODY_AREAS, "length"]]
CAT_COLS = ["fit_preference", "garment_type", "chart_type", "chart_source", "fabric_stretch", "fit_type", "category", "size"]
RAW_COLS = BODY_COLS + CHART_COLS + CAT_COLS + ["size_index", "n_sizes"]

# Plausible adult ranges. Values a little outside are clipped; values far outside (typos, inches vs cm)
# become missing.
BODY_RANGES: dict[str, tuple[float, float]] = {
    "height": (130, 210), "weight": (35, 180), "chest": (65, 150), "waist": (50, 150), "hip": (70, 160),
    "shoulder": (32, 58), "sleeve": (45, 72), "inseam": (60, 95),
}
HARD_MARGIN = 0.25  # beyond +-25% of the plausible range -> missing
CHART_MAX_CM = 250.0
CRITICAL_AREAS = ["chest", "waist", "hip", "shoulder"]
MIN_CATEGORY_COUNT = 5
LABEL_INDEX = {label: i for i, label in enumerate(FIT_LABELS)}


def raw_row(ctx: FitContext, size: str) -> dict[str, Any]:
    """Raw feature row for one size of the product in ctx (same schema as dataset rows)."""
    row, source, chart_type = ctx.chart_for(size)
    row = row or {}
    out: dict[str, Any] = {f"body_{k}": ctx.body.get(k, np.nan) for k in ["height", "weight", *BODY_AREAS]}
    out.update({f"chart_{a}": row.get(a, np.nan) for a in [*BODY_AREAS, "length"]})
    out.update({
        "fit_preference": ctx.fit_preference,
        "garment_type": ctx.garment_type,
        "chart_type": chart_type,
        "chart_source": source or "none",
        "fabric_stretch": ctx.fabric_stretch,
        "fit_type": ctx.fit_type,
        "category": (ctx.category or "").strip().lower(),
        "size": size,
        "size_index": ctx.sizes.index(size) if size in ctx.sizes else np.nan,
        "n_sizes": len(ctx.sizes),
    })
    return out


def has_required(row: dict[str, Any]) -> bool:
    """ML needs at least one primary area of the garment type with both a body and a chart value."""
    areas = PRIMARY_AREAS.get(row.get("garment_type", ""), [])
    return any(_ok(row.get(f"body_{a}")) and _ok(row.get(f"chart_{a}")) for a in areas)


def _ok(v: Any) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce types, drop impossible values, clip outliers, normalise categories. Never drops rows."""
    df = df.copy()
    for col in RAW_COLS:
        if col not in df.columns:
            df[col] = np.nan
    for key, (lo, hi) in BODY_RANGES.items():
        col = f"body_{key}"
        v = pd.to_numeric(df[col], errors="coerce").astype(float)
        span = hi - lo
        v = v.where((v >= lo - HARD_MARGIN * span) & (v <= hi + HARD_MARGIN * span))
        df[col] = v.clip(lo, hi)
    for col in CHART_COLS:
        v = pd.to_numeric(df[col], errors="coerce").astype(float)
        df[col] = v.where((v > 0) & (v <= CHART_MAX_CM))
    defaults = {"fit_preference": "regular", "garment_type": "top", "chart_type": "body", "chart_source": "standard",
                "fabric_stretch": "low", "fit_type": "regular", "category": "", "size": ""}
    allowed = {"fit_preference": FIT_PREFERENCES, "chart_type": ["body", "garment"], "fabric_stretch": STRETCH_LEVELS,
               "fit_type": FIT_TYPES}
    for col in CAT_COLS:
        s = df[col].astype("object").where(df[col].notna(), defaults[col]).astype(str).str.strip()
        if col in ("category", "fit_preference", "chart_type", "fabric_stretch", "fit_type", "garment_type", "chart_source"):
            s = s.str.lower()
        if col in allowed:
            s = s.where(s.isin(allowed[col]), defaults[col])
        df[col] = s
    df["size_index"] = pd.to_numeric(df["size_index"], errors="coerce").astype(float)
    df["n_sizes"] = pd.to_numeric(df["n_sizes"], errors="coerce").astype(float)
    return df


def usable_mask(df: pd.DataFrame) -> pd.Series:
    """Rows with at least one area that has both a body and a chart value."""
    mask = pd.Series(False, index=df.index)
    for a in BODY_AREAS:
        mask |= df[f"body_{a}"].notna() & df[f"chart_{a}"].notna()
    return mask


def _size_rank_value(size: str) -> float:
    r = size_rank(size)
    if r < len(LETTER_SIZES):
        return float(r)
    if 100 <= r < 1000:
        return float(r - 100)  # waist inches
    return np.nan


class FeaturePipeline:
    """Fitted transform from raw rows to a numeric matrix with a fixed column order."""

    version = 1

    def __init__(self) -> None:
        self.categories: list[str] = []
        self.columns: list[str] = []
        self.train_stats: dict[str, dict[str, float]] = {}
        self.fitted = False

    # -- fitting ------------------------------------------------------------------------------------------
    def fit(self, df: pd.DataFrame) -> "FeaturePipeline":
        df = clean(df)
        counts = df["category"].value_counts()
        self.categories = sorted(c for c, n in counts.items() if n >= MIN_CATEGORY_COUNT and c)
        self.train_stats = {}
        for col in BODY_COLS:
            v = df[col].dropna()
            if len(v):
                self.train_stats[col] = {"mean": float(v.mean()), "std": float(v.std(ddof=0) or 1.0), "n": int(len(v))}
        self.fitted = True
        self.columns = list(self._features(df.head(1)).columns)
        return self

    # -- transform ----------------------------------------------------------------------------------------
    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        if not self.fitted:
            raise RuntimeError("FeaturePipeline is not fitted")
        # float32 halves memory against float64; LightGBM/XGBoost bin features anyway.
        return self._features(clean(df))[self.columns].astype(np.float32)

    def _features(self, df: pd.DataFrame) -> pd.DataFrame:
        f: dict[str, Any] = {}
        is_garment = (df["chart_type"] == "garment").to_numpy()
        fit_type = df["fit_type"].to_numpy()
        pref = df["fit_preference"].to_numpy()
        devs = []
        for a in BODY_AREAS:
            body = df[f"body_{a}"].to_numpy(dtype=float)
            chart = df[f"chart_{a}"].to_numpy(dtype=float)
            design = np.array([DESIGN_EASE[a].get(t, DESIGN_EASE[a]["regular"]) for t in fit_type], dtype=float)
            garment = np.where(is_garment, chart, chart + design)
            room = garment - body
            dev = np.where(is_garment, room - design, chart - body)
            f[f"body_{a}"] = body
            f[f"chart_{a}"] = chart
            f[f"garment_{a}"] = garment
            f[f"room_{a}"] = room
            f[f"dev_{a}"] = dev
            f[f"ratio_{a}"] = np.divide(room, body, out=np.full_like(room, np.nan), where=np.isfinite(body) & (body > 0))
            f[f"missing_{a}"] = (~np.isfinite(dev)).astype(float)
            if a in CRITICAL_AREAS:
                devs.append(dev)
        dev_stack = np.vstack(devs)
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            any_dev = np.isfinite(dev_stack).any(axis=0)
            f["dev_min"] = np.where(any_dev, np.nanmin(np.where(np.isfinite(dev_stack), dev_stack, np.inf), axis=0), np.nan)
            f["dev_max"] = np.where(any_dev, np.nanmax(np.where(np.isfinite(dev_stack), dev_stack, -np.inf), axis=0), np.nan)
            f["dev_mean"] = np.where(any_dev, np.nanmean(np.where(np.isfinite(dev_stack), dev_stack, np.nan), axis=0), np.nan)
        f["n_areas"] = np.isfinite(dev_stack).sum(axis=0).astype(float)
        f["chart_length"] = df["chart_length"].to_numpy(dtype=float)
        h = df["body_height"].to_numpy(dtype=float)
        w = df["body_weight"].to_numpy(dtype=float)
        f["body_height"] = h
        f["body_weight"] = w
        with np.errstate(all="ignore"):
            f["bmi"] = w / np.square(h / 100.0)
        f["size_rank"] = np.array([_size_rank_value(s) for s in df["size"]], dtype=float)
        n = df["n_sizes"].to_numpy(dtype=float)
        idx = df["size_index"].to_numpy(dtype=float)
        with np.errstate(all="ignore"):
            f["size_position"] = np.where(n > 1, idx / (n - 1), 0.5)
        f["stretch"] = np.array([STRETCH_LEVELS.index(s) for s in df["fabric_stretch"]], dtype=float)
        f["fit_type_num"] = np.array([FIT_TYPES.index(t) for t in fit_type], dtype=float)
        f["preference"] = np.array([FIT_PREFERENCES.index(p) - 1 for p in pref], dtype=float)
        f["chart_garment"] = is_garment.astype(float)
        f["chart_brand"] = (df["chart_source"] == "brand").to_numpy().astype(float)
        for g in ["top", "dress", "bottom"]:
            f[f"gt_{g}"] = (df["garment_type"] == g).to_numpy().astype(float)
        cat = df["category"].to_numpy()
        for i, c in enumerate(self.categories):
            # Model libraries dislike spaces / JSON characters in feature names: use an index plus a slug.
            f[f"cat_{i}_{re.sub(r'[^a-z0-9]+', '_', c).strip('_')}"] = (cat == c).astype(float)
        f["cat_other"] = np.array([c not in self.categories for c in cat], dtype=float)
        return pd.DataFrame(f, index=df.index)

    # -- persistence ---------------------------------------------------------------------------------------
    def schema(self) -> dict[str, Any]:
        """Stored in fit_model_versions.feature_schema (columns, categories, training means for drift)."""
        means = {}
        for col, st in self.train_stats.items():
            camel = {"body_height": "heightCm", "body_weight": "weightKg"}.get(col, col.replace("body_", "") + "Cm")
            means[camel] = st
        return {
            "pipelineVersion": self.version,
            "columns": self.columns,
            "categories": self.categories,
            "trainStats": means,
            "required": {g: a for g, a in PRIMARY_AREAS.items() if a},
            "labels": FIT_LABELS,
        }


def encode_labels(labels: pd.Series) -> np.ndarray:
    return labels.map(LABEL_INDEX).to_numpy(dtype=int)


def labels_ok(labels: pd.Series) -> pd.Series:
    return labels.isin(FIT_LABELS)


def prepare_training_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Clean labelled rows and drop unusable ones. Returns (frame, drop counts)."""
    drops = {"input": int(len(df))}
    df = clean(df)
    if "label" not in df.columns:
        raise ValueError("training rows need a label column")
    ok = labels_ok(df["label"])
    drops["badLabel"] = int((~ok).sum())
    df = df[ok]
    use = usable_mask(df)
    drops["noUsableArea"] = int((~use).sum())
    df = df[use].reset_index(drop=True)
    drops["kept"] = int(len(df))
    return df, drops


def rows_to_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for col in RAW_COLS:
        if col not in df.columns:
            df[col] = np.nan
    return df


def body_features_for_log(body: dict[str, float]) -> Optional[dict[str, float]]:
    keys = {"height": "heightCm", "weight": "weightKg", "chest": "chestCm", "waist": "waistCm", "hip": "hipCm",
            "shoulder": "shoulderCm", "sleeve": "sleeveCm", "inseam": "inseamCm"}
    out = {keys[k]: v for k, v in body.items() if k in keys}
    return out or None
