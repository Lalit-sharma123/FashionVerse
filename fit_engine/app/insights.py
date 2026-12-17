"""Brand sizing insights: size-related returns, fit feedback, problem areas and a verdict per product."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from . import db
from .engine.measurements import FIT_LABELS, garment_type_for, sort_sizes

SIZE_RETURN_REASONS = ("too_small", "too_large", "fit_issue")
ORDER_STATUSES = ("purchased", "returned", "exchanged")
RETURN_STATUSES = ("returned", "exchanged")
MIN_VERDICT_REPORTS = 3
PROBLEM_SHARE = 0.3
AREA_LABEL = {"chest": "chest", "waist": "waist", "hip": "hips", "shoulder": "shoulder", "sleeve": "sleeves",
              "inseam": "inseam", "length": "length"}
AREA_FIX_SMALL = {"chest": "adding 2-3 cm at the chest", "waist": "adding 2 cm at the waist",
                  "hip": "adding 2-3 cm at the hips", "shoulder": "adding 1-2 cm to shoulder width",
                  "sleeve": "lengthening the sleeves by 1-2 cm", "inseam": "lengthening the inseam by 2 cm",
                  "length": "adding length"}
AREA_FIX_LARGE = {"chest": "taking in the chest by 2-3 cm", "waist": "taking in the waist by 2 cm",
                  "hip": "taking in the hips by 2-3 cm", "shoulder": "narrowing the shoulders by 1-2 cm",
                  "sleeve": "shortening the sleeves by 1-2 cm", "inseam": "shortening the inseam by 2 cm",
                  "length": "shortening the length"}


class BrandNotFound(Exception):
    pass


def _rate(a: int, b: int) -> float:
    return round(a / b, 3) if b else 0.0


def brand_insights(brand_id: int, days: int = 90) -> dict[str, Any]:
    with db.conn() as c:
        brand = c.execute("select id, name from brands where id = %s", (brand_id,)).fetchone()
        if not brand:
            raise BrandNotFound("Brand not found.")
        products = c.execute(
            """select p.id, p.name, p.category, p.sizes, (ch.id is not null) as has_chart, (s.id is not null) as has_spec
               from products p
               left join product_size_charts ch on ch.product_id = p.id
               left join product_fit_specs s on s.product_id = p.id
               where p.brand_id = %s order by p.id""",
            (brand_id,),
        ).fetchall()
        purchases = c.execute(
            """select product_id, size, status, return_reason from fit_purchases
               where brand_id = %s and status = any(%s) and created_at >= now() - make_interval(days => %s)""",
            (brand_id, list(ORDER_STATUSES), days),
        ).fetchall()
        feedback = c.execute(
            """select f.product_id, f.size_worn, f.overall, f.areas, f.verified, f.return_reason, f.returned
               from fit_feedback f join products p on p.id = f.product_id
               where p.brand_id = %s and f.created_at >= now() - make_interval(days => %s)""",
            (brand_id, days),
        ).fetchall()
        served = c.execute(
            """select count(*)::int as n from fit_predictions fp join products p on p.id = fp.product_id
               where p.brand_id = %s and fp.created_at >= now() - make_interval(days => %s)""",
            (brand_id, days),
        ).fetchone()["n"]

    by_product_purchases: dict[int, list[dict]] = defaultdict(list)
    for r in purchases:
        by_product_purchases[r["product_id"]].append(r)
    by_product_feedback: dict[int, list[dict]] = defaultdict(list)
    for r in feedback:
        by_product_feedback[r["product_id"]].append(r)

    out_products = []
    missing_chart, missing_spec = [], []
    for p in products:
        sized = garment_type_for(p["category"], p["name"]) != "none"
        pp, ff = by_product_purchases.get(p["id"], []), by_product_feedback.get(p["id"], [])
        if not sized and not pp and not ff:
            continue
        if sized and not p["has_chart"]:
            missing_chart.append(p["name"])
        if sized and not p["has_spec"]:
            missing_spec.append(p["name"])
        out_products.append(_product(p, pp, ff))

    out_products.sort(key=lambda x: (-(x["sizeReturns"] + x["feedback"]["tight"] + x["feedback"]["loose"]),
                                     -x["orders"], x["name"]))
    orders = sum(x["orders"] for x in out_products)
    returns = sum(x["returns"] for x in out_products)
    size_returns = sum(x["sizeReturns"] for x in out_products)
    fb_total = len(feedback)
    perfect = sum(1 for f in feedback if f["overall"] == "perfect")
    summary = {
        "orders": orders, "returns": returns, "sizeReturns": size_returns, "sizeReturnRate": _rate(size_returns, orders),
        "feedbackCount": fb_total, "verifiedFeedback": sum(1 for f in feedback if f["verified"]),
        "perfectFitRate": _rate(perfect, fb_total), "predictionsServed": served,
    }
    return {
        "brandId": brand_id,
        "brandName": brand["name"],  # addition
        "days": days,
        "summary": summary,
        "products": out_products,
        "insights": _brand_sentences(summary, out_products, missing_chart, missing_spec, days),
    }


def _product(p: dict, purchases: list[dict], feedback: list[dict]) -> dict[str, Any]:
    orders = len(purchases)
    returns = [r for r in purchases if r["status"] in RETURN_STATUSES]
    size_returns = [r for r in returns if r["return_reason"] in SIZE_RETURN_REASONS]
    reasons: dict[str, int] = defaultdict(int)
    for r in returns:
        if r["return_reason"]:
            reasons[r["return_reason"]] += 1
    fb = {k: 0 for k in FIT_LABELS}
    area_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"tight": 0, "loose": 0, "total": 0})
    for f in feedback:
        if f["overall"] in fb:
            fb[f["overall"]] += 1
        areas = f["areas"] if isinstance(f["areas"], dict) else {}
        for area, label in areas.items():
            if label not in ("tight", "perfect", "regular", "loose"):
                continue
            ac = area_counts[area]
            ac["total"] += 1
            if label in ("tight", "loose"):
                ac[label] += 1
    problems = []
    for area, ac in area_counts.items():
        worst = max(ac["tight"], ac["loose"])
        if worst >= 2 and worst / ac["total"] >= PROBLEM_SHARE:
            problems.append({"area": area, **ac})
    problems.sort(key=lambda a: -max(a["tight"], a["loose"]))

    size_rows: dict[str, dict[str, int]] = {}
    product_sizes = [str(s) for s in (p["sizes"] or [])]
    for s in product_sizes:
        size_rows[s] = {"orders": 0, "returns": 0, "tight": 0, "perfect": 0, "loose": 0}
    for r in purchases:
        row = size_rows.setdefault(r["size"] or "?", {"orders": 0, "returns": 0, "tight": 0, "perfect": 0, "loose": 0})
        row["orders"] += 1
        if r["status"] in RETURN_STATUSES:
            row["returns"] += 1
    for f in feedback:
        row = size_rows.setdefault(f["size_worn"], {"orders": 0, "returns": 0, "tight": 0, "perfect": 0, "loose": 0})
        if f["overall"] in FIT_LABELS:
            row[f["overall"]] += 1
    sizes = [{"size": s, **size_rows[s]} for s in sort_sizes(list(size_rows))]

    small = fb["tight"] + reasons.get("too_small", 0)
    large = fb["loose"] + reasons.get("too_large", 0)
    ok = fb["perfect"]
    n = small + large + ok
    if n < MIN_VERDICT_REPORTS:
        verdict = "not_enough_data"
    elif small / n >= 0.4 and small >= 1.5 * large:
        verdict = "runs_small"
    elif large / n >= 0.4 and large >= 1.5 * small:
        verdict = "runs_large"
    elif ok / n >= 0.6:
        verdict = "true_to_size"
    else:
        verdict = "mixed"

    result = {
        "productId": p["id"], "name": p["name"], "category": p["category"],
        "orders": orders, "returns": len(returns), "sizeReturns": len(size_returns),
        "sizeReturnRate": _rate(len(size_returns), orders),
        "returnReasons": dict(reasons),
        "feedback": {"total": len(feedback), **fb},
        "problemAreas": problems,
        "sizes": sizes,
        "verdict": verdict,
        "insight": "",
        "hasSizeChart": bool(p["has_chart"]), "hasFitSpec": bool(p["has_spec"]),
    }
    result["insight"] = _product_sentence(result, small, large, ok, n)
    return result


def _product_sentence(p: dict, small: int, large: int, ok: int, n: int) -> str:
    verdict = p["verdict"]
    problems = p["problemAreas"]
    if verdict in ("runs_small", "runs_large"):
        side = "tight" if verdict == "runs_small" else "loose"
        word = "small" if verdict == "runs_small" else "large"
        area = next((a for a in problems if a[side] >= a["tight" if side == "loose" else "loose"]), None)
        if area:
            fix = (AREA_FIX_SMALL if side == "tight" else AREA_FIX_LARGE)[area["area"]]
            text = (f"Runs {word} at the {AREA_LABEL.get(area['area'], area['area'])}: {area[side]} of {area['total']} "
                    f"shoppers found it {side}. Consider {fix} or advising one size {'up' if side == 'tight' else 'down'}.")
        else:
            count = small if side == "tight" else large
            text = (f"Runs {word}: {count} of {n} fit reports say {side} or were returned too {word}. "
                    f"Advise shoppers to size {'up' if side == 'tight' else 'down'} or review the size chart.")
    elif verdict == "true_to_size":
        text = f"Fits true to size: {ok} of {n} shoppers reported a perfect fit."
        if problems:
            a = problems[0]
            side = "tight" if a["tight"] >= a["loose"] else "loose"
            text += f" Watch the {AREA_LABEL.get(a['area'], a['area'])}: {a[side]} of {a['total']} found it {side}."
    elif verdict == "mixed":
        text = f"Mixed fit reports ({small} tight, {ok} perfect, {large} loose); check the size chart against real garments."
    else:
        text = "Not enough fit data yet."
    worst = max(p["sizes"], key=lambda s: s["returns"], default=None)
    if worst and worst["returns"] >= 2 and verdict != "not_enough_data":
        text += f" Size {worst['size']} has the most returns ({worst['returns']})."
    if not p["hasSizeChart"]:
        text += " Add a size chart so shoppers get brand-specific size advice."
    return text


def _brand_sentences(summary: dict, products: list[dict], missing_chart: list[str], missing_spec: list[str],
                     days: int) -> list[str]:
    out = []
    if summary["orders"] == 0 and summary["feedbackCount"] == 0:
        out.append(f"No tracked orders or fit feedback in the last {days} days yet.")
    if summary["orders"]:
        out.append(f"{round(summary['sizeReturnRate'] * 100, 1)}% of orders were returned for size or fit "
                   f"({summary['sizeReturns']} of {summary['orders']}).")
    if summary["feedbackCount"]:
        out.append(f"{round(summary['perfectFitRate'] * 100)}% of {summary['feedbackCount']} fit reports say the fit was "
                   f"perfect ({summary['verifiedFeedback']} verified purchases).")
    flagged = [p for p in products if p["verdict"] in ("runs_small", "runs_large")]
    if flagged:
        top = flagged[0]
        out.append(f"{top['name']}: {top['insight']}")
        if len(flagged) > 1:
            out.append(f"{len(flagged)} products run small or large; size advice on their pages already accounts for it.")
    if missing_chart:
        n = len(missing_chart)
        out.append(f"{n} product{'s have' if n != 1 else ' has'} no size chart; shoppers get standard-chart predictions for "
                   f"{'them' if n != 1 else 'it'}.")
    if missing_spec:
        n = len(missing_spec)
        out.append(f"{n} product{'s have' if n != 1 else ' has'} no fit details (chart type, stretch, fit type); "
                   f"predictions assume a regular fit with low stretch.")
    return out

