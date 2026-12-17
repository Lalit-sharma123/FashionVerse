"""Labelled training rows from production data.

Sources:
* fit_feedback: the overall fit a shopper reported for the size they wore (verified only, unless
  FIT_TRAIN_INCLUDE_UNVERIFIED=true), with the body snapshot taken when they submitted it.
* fit_purchases returned or exchanged because of size: too_small -> tight, too_large -> loose,
  with the body snapshot taken at click-out. Other return reasons are not fit labels.
A feedback row linked to a purchase wins over that purchase; rows are also de-duplicated per (user, product, size).

Each row is joined with the product's current size chart (brand row for the size, or the standard chart),
fit spec (chart type, stretch, fit type) and category.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

import pandas as pd

from .. import db
from ..config import settings
from ..engine.base import FitContext
from ..engine.measurements import (FIT_LABELS, FIT_RETURN_LABELS, body_from_snapshot, clean_chart, fit_preference_of,
                                   garment_type_for, sort_sizes)
from .features import prepare_training_frame, raw_row, rows_to_frame

_PRODUCT_COLS = """
    p.id as product_id, p.brand_id, p.category, p.name, p.sizes,
    c.chart, s.chart_type, s.fabric_stretch, s.fit_type
"""
_PRODUCT_JOINS = """
    join products p on p.id = x.product_id
    left join product_size_charts c on c.product_id = x.product_id
    left join product_fit_specs s on s.product_id = x.product_id
"""


def _context(r: dict) -> FitContext:
    ctx = FitContext(
        product_id=r["product_id"],
        brand_id=r["brand_id"],
        category=r["category"] or "",
        name=r["name"] or "",
        garment_type=garment_type_for(r["category"] or "", r["name"] or ""),
        sizes=sort_sizes([str(s) for s in (r["sizes"] or [])]),
        brand_chart=clean_chart(r["chart"]) if r["chart"] else {},
        body=body_from_snapshot(r["body_snapshot"]),
        fit_preference=fit_preference_of(r["body_snapshot"]),
    )
    if r.get("chart_type"):
        ctx.chart_type = r["chart_type"]
        ctx.fabric_stretch = r["fabric_stretch"]
        ctx.fit_type = r["fit_type"]
        ctx.has_fit_spec = True
    return ctx


def load_rows(include_unverified: Optional[bool] = None) -> list[dict[str, Any]]:
    """All labelled raw rows (not yet cleaned). Each has the raw feature columns, label and metadata."""
    unverified = settings.include_unverified if include_unverified is None else include_unverified
    feedback = db.fetch_all(
        f"""select x.id, x.user_id, x.purchase_id, x.size_worn as size, x.overall as label, x.verified,
                   x.body_snapshot, x.created_at, {_PRODUCT_COLS}
            from fit_feedback x {_PRODUCT_JOINS}
            where x.overall = any(%s) and (x.verified or %s)""",
        (FIT_LABELS, unverified),
    )
    returns = db.fetch_all(
        f"""select x.id, x.user_id, x.size, x.return_reason, x.body_snapshot,
                   coalesce(x.confirmed_at, x.updated_at, x.created_at) as created_at, {_PRODUCT_COLS}
            from fit_purchases x {_PRODUCT_JOINS}
            where x.status in ('returned', 'exchanged') and x.return_reason = any(%s)
              and x.body_snapshot is not null and x.size <> ''""",
        (list(FIT_RETURN_LABELS),),
    )
    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple] = set()
    linked_purchases = {r["purchase_id"] for r in feedback if r["purchase_id"] is not None}
    for r in feedback:
        key = (r["user_id"], r["product_id"], r["size"])
        seen_keys.add(key)
        rows.append(_row(r, r["label"], "feedback", bool(r["verified"])))
    for r in returns:
        key = (r["user_id"], r["product_id"], r["size"])
        if r["id"] in linked_purchases or key in seen_keys:
            continue
        seen_keys.add(key)
        rows.append(_row(r, FIT_RETURN_LABELS[r["return_reason"]], "return", True))
    return [r for r in rows if r["garment_type"] != "none"]


def _row(r: dict, label: str, source: str, verified: bool) -> dict[str, Any]:
    ctx = _context(r)
    size = str(r["size"])
    if size not in ctx.sizes:
        ctx.sizes = sort_sizes(ctx.sizes + [size])
    out = raw_row(ctx, size)
    out.update({"label": label, "source": source, "verified": verified, "created_at": r["created_at"],
                "product_id": r["product_id"], "brand_id": r["brand_id"], "user_id": r["user_id"]})
    return out


def load_frame(include_unverified: Optional[bool] = None) -> tuple[pd.DataFrame, dict[str, int]]:
    """Cleaned, usable labelled rows plus drop counts."""
    rows = load_rows(include_unverified)
    if not rows:
        return rows_to_frame([]).assign(label=pd.Series(dtype=str), created_at=pd.Series(dtype="datetime64[ns]")), {
            "input": 0, "badLabel": 0, "noUsableArea": 0, "kept": 0}
    return prepare_training_frame(rows_to_frame(rows))


def readiness() -> dict[str, Any]:
    df, _ = load_frame()
    last = db.fetch_one(
        "select max(trained_at) as at from fit_model_versions where data_source = 'production'"
    )
    last_at: Optional[datetime] = last["at"] if last else None
    if last_at is None or df.empty:
        new = int(len(df))
    else:
        created = pd.to_datetime(df["created_at"])
        new = int((created > pd.Timestamp(last_at)).sum())
    counts = df["label"].value_counts().to_dict() if not df.empty else {}
    return {
        "labelledSamples": int(len(df)),
        "minSamples": settings.min_train_samples,
        "newSinceLastTraining": new,
        "byClass": {k: int(counts.get(k, 0)) for k in FIT_LABELS},  # addition
    }
