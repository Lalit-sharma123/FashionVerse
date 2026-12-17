"""Prediction monitoring: engine mix, confidence, realised accuracy against later feedback, feature drift."""
from __future__ import annotations

from typing import Any

from . import db
from .config import settings

DRIFT_KEYS = ["heightCm", "weightKg", "chestCm", "waistCm", "hipCm", "shoulderCm", "sleeveCm", "inseamCm"]


def monitoring(days: int = 30) -> dict[str, Any]:
    with db.conn() as c:
        totals = c.execute(
            """select count(*)::int as n, avg(confidence)::float as avg_conf,
                      count(*) filter (where confidence < %s)::int as low
               from fit_predictions where created_at >= now() - make_interval(days => %s)""",
            (settings.low_confidence, days),
        ).fetchone()
        engines = c.execute(
            """select engine, count(*)::int as n from fit_predictions
               where created_at >= now() - make_interval(days => %s) group by engine""",
            (days,),
        ).fetchall()
        daily = c.execute(
            """select to_char(date_trunc('day', created_at), 'YYYY-MM-DD') as date, count(*)::int as predictions,
                      avg(confidence)::float as avg_conf
               from fit_predictions where created_at >= now() - make_interval(days => %s)
               group by 1 order by 1""",
            (days,),
        ).fetchall()
        # Feedback in the window vs. the latest prediction the same shopper saw for that product before reporting.
        realised = c.execute(
            """select p.engine, f.overall, p.sizes -> f.size_worn ->> 'fit' as predicted
               from fit_feedback f
               join lateral (
                   select engine, sizes from fit_predictions fp
                   where fp.user_id = f.user_id and fp.product_id = f.product_id and fp.created_at <= f.created_at
                   order by fp.created_at desc limit 1
               ) p on true
               where f.created_at >= now() - make_interval(days => %s)""",
            (days,),
        ).fetchall()
        active = c.execute(
            "select version, feature_schema from fit_model_versions where status = 'active' "
            "order by activated_at desc nulls last limit 1"
        ).fetchone()
        recent = c.execute(
            "select " + ", ".join(
                f"avg((features ->> '{k}')::float) as \"{k}\", count(features ->> '{k}')::int as \"n_{k}\"" for k in DRIFT_KEYS
            ) + " from fit_predictions where features is not null and created_at >= now() - make_interval(days => %s)",
            (days,),
        ).fetchone()

    n = totals["n"]
    by_engine = {"rules": 0, "ml": 0}
    for r in engines:
        by_engine[r["engine"]] = r["n"]
    acc: dict[str, dict[str, Any]] = {"rules": {"n": 0, "accuracy": None}, "ml": {"n": 0, "accuracy": None}}
    hits: dict[str, int] = {"rules": 0, "ml": 0}
    for r in realised:
        if not r["predicted"]:
            continue
        e = r["engine"]
        acc.setdefault(e, {"n": 0, "accuracy": None})
        hits.setdefault(e, 0)
        acc[e]["n"] += 1
        hits[e] += int(r["predicted"] == r["overall"])
    for e, a in acc.items():
        a["accuracy"] = round(hits[e] / a["n"], 3) if a["n"] else None

    drift: dict[str, Any] = {}
    stats = ((active or {}).get("feature_schema") or {}).get("trainStats", {}) if active else {}
    for k in DRIFT_KEYS:
        st = stats.get(k)
        if not st or recent is None or recent[k] is None:
            continue
        std = float(st.get("std") or 1.0) or 1.0
        drift[k] = {"trainMean": round(float(st["mean"]), 1), "recentMean": round(float(recent[k]), 1),
                    "shift": round((float(recent[k]) - float(st["mean"])) / std, 2), "n": recent[f"n_{k}"]}

    return {
        "days": days,
        "predictions": n,
        "byEngine": by_engine,
        "avgConfidence": round(totals["avg_conf"], 3) if totals["avg_conf"] is not None else None,
        "lowConfidenceShare": round(totals["low"] / n, 3) if n else 0.0,
        "lowConfidenceThreshold": settings.low_confidence,  # addition
        "realisedAccuracy": acc,
        "activeModel": active["version"] if active else None,  # addition: drift baseline
        "drift": drift,
        "daily": [{"date": d["date"], "predictions": d["predictions"],
                   "avgConfidence": round(d["avg_conf"], 3) if d["avg_conf"] is not None else None} for d in daily],
    }
