"""Measurement engine and response assembly (pure: no database)."""
from __future__ import annotations

import pytest

from app.engine import service
from app.engine.base import FitContext
from app.engine.measurements import STANDARD_CHART, garment_type_for, sort_sizes
from app.engine.rules import assess_area, review_summary


@pytest.fixture(autouse=True)
def no_ml(monkeypatch):
    monkeypatch.setattr(service.model_store, "get", lambda: None)


def ctx(**kw) -> FitContext:
    base = dict(product_id=1, category="Shirts", name="Test shirt", garment_type="top",
                sizes=["S", "M", "L", "XL"], body={"chest": 94.0}, has_fit_spec=True)
    base.update(kw)
    return FitContext(**base)


def predict(c: FitContext, has_profile=True) -> dict:
    return service.build_prediction(c, {"hasProfile": has_profile, "userExists": False, "hasBody": False})


# ---- ported vocabulary -----------------------------------------------------------------------------------------

def test_garment_typing_matches_web_app():
    assert garment_type_for("Coats", "Trench") == "top"
    assert garment_type_for("Bags", "Tote") == "none"
    assert garment_type_for("Ethnic Wear", "Rosewater Mulmul Anarkali Kurta Set") == "dress"
    assert garment_type_for("Ethnic Wear", "Ink Raw-Silk Nehru Jacket") == "top"
    assert garment_type_for("Jeans", "") == "bottom"
    assert garment_type_for("Sarees", "") == "dress"
    assert garment_type_for("Footwear", "Cloud White Leather Sneakers") == "none"
    assert garment_type_for("Jewellery", "") == "none"


def test_size_order_and_standard_chart():
    assert sort_sizes(["XL", "S", "32", "M", "28", "Free Size", "XS"]) == ["XS", "S", "M", "XL", "28", "32", "Free Size"]
    assert STANDARD_CHART["M"] == {"chest": 94, "waist": 76, "hip": 98}
    assert STANDARD_CHART["25"] == {"waist": 64, "hip": 84}  # Math.round(63.5) = 64 as in JS
    assert STANDARD_CHART["30"] == {"waist": 76, "hip": 96}


def test_review_summary_same_rule_as_web():
    assert review_summary({"runs_small": 4, "true_to_size": 2, "runs_large": 0})["strong"] is True
    assert review_summary({"runs_small": 1, "true_to_size": 1, "runs_large": 0})["verdict"] is None
    assert review_summary({"runs_small": 2, "true_to_size": 0, "runs_large": 0})["strong"] is False


# ---- rules -----------------------------------------------------------------------------------------------------

def test_body_chart_and_garment_chart_agree_for_equivalent_charts():
    body_chart = {s: {"chest": STANDARD_CHART[s]["chest"]} for s in ["S", "M", "L", "XL"]}
    garment_chart = {s: {"chest": v["chest"] + 9} for s, v in body_chart.items()}  # + regular design ease
    a = predict(ctx(brand_chart=body_chart, chart_type="body"))
    b = predict(ctx(brand_chart=garment_chart, chart_type="garment"))
    assert a["recommendedSize"] == b["recommendedSize"] == "M"
    assert a["sizes"][1]["probabilities"] == b["sizes"][1]["probabilities"]
    area = b["sizes"][1]["areas"][0]
    assert area["area"] == "chest" and area["garmentCm"] == 103 and area["easeCm"] == 9 and area["fit"] == "regular"


def test_stretch_forgives_a_snug_size():
    snug = dict(body_cm=98.0, chart_cm=94.0, chart_type="body", fit_type="regular", preference="regular")
    assert assess_area("chest", stretch="none", **snug)["fit"] == "tight"
    assert assess_area("chest", stretch="high", **snug)["fit"] == "regular"
    # Stretch never makes a baggy size fit.
    baggy = dict(body_cm=90.0, chart_cm=100.0, chart_type="body", fit_type="regular", preference="regular")
    assert assess_area("chest", stretch="high", **baggy)["fit"] == "loose"


def test_fit_preference_shifts_the_size():
    chart = {s: {"chest": STANDARD_CHART[s]["chest"]} for s in ["S", "M", "L", "XL"]}
    slim = predict(ctx(brand_chart=chart, body={"chest": 96.0}, fit_preference="slim"))
    relaxed = predict(ctx(brand_chart=chart, body={"chest": 96.0}, fit_preference="relaxed"))
    order = ["S", "M", "L", "XL"]
    assert order.index(slim["recommendedSize"]) < order.index(relaxed["recommendedSize"])


def test_tight_anywhere_is_not_perfect():
    chart = {"M": {"chest": 104, "shoulder": 42}, "L": {"chest": 110, "shoulder": 46}}
    r = predict(ctx(sizes=["M", "L"], brand_chart=chart, chart_type="garment", body={"chest": 94.0, "shoulder": 46.0}))
    m = r["sizes"][0]
    assert [a["fit"] for a in m["areas"]] == ["regular", "tight"]
    assert m["fit"] == "tight"
    assert r["recommendedSize"] == "L"
    assert any("shoulders" in s for s in r["explanation"])


def test_probabilities_sum_to_one_and_confidence_in_range():
    r = predict(ctx())
    for s in r["sizes"]:
        assert abs(sum(s["probabilities"].values()) - 1) < 1e-6
    assert 0 <= r["confidence"] <= 1
    assert r["engine"] == {"type": "rules", "modelVersion": None, "label": "Measurement-based"}


def test_brand_chart_is_more_confident_than_standard():
    chart = {s: {"chest": STANDARD_CHART[s]["chest"]} for s in ["S", "M", "L", "XL"]}
    brand = predict(ctx(brand_chart=chart))
    standard = predict(ctx())
    assert brand["chart"]["source"] == "brand" and standard["chart"]["source"] == "standard"
    assert brand["recommendedSize"] == standard["recommendedSize"]
    assert brand["confidence"] > standard["confidence"]


def test_missing_measurements_are_listed_and_lower_confidence():
    chart = {s: {"chest": 92 + 6 * i, "shoulder": 40 + 2 * i, "sleeve": 59 + i} for i, s in enumerate(["S", "M", "L", "XL"])}
    partial = predict(ctx(brand_chart=chart, body={"chest": 94.0}))
    full = predict(ctx(brand_chart=chart, body={"chest": 94.0, "shoulder": 42.0, "sleeve": 60.0}))
    assert partial["missingMeasurements"] == ["shoulder", "sleeve"]
    assert full["missingMeasurements"] == []
    assert partial["confidence"] < full["confidence"]
    assert any(s.startswith("Add your shoulder and sleeve measurements") for s in partial["explanation"])


def test_too_big_for_every_size_recommends_the_largest():
    r = predict(ctx(body={"chest": 130.0}))
    assert r["recommendedSize"] == "XL" and r["sizes"][-1]["fit"] == "tight"
    assert r["explanation"][0].startswith("Even XL, the largest size, may feel tight")
    assert r["confidence"] < 0.5
    r = predict(ctx(body={"chest": 60.0}))
    assert r["recommendedSize"] == "S" and any("smallest size" in line for line in r["explanation"])
    assert r["measurementWarnings"] and r["confidence"] <= 0.3


def test_no_profile_needs_profile():
    r = predict(ctx(body={}), has_profile=False)
    assert r["needsProfile"] is True and r["recommendedSize"] is None and r["hasProfile"] is False
    assert all(s["fit"] is None for s in r["sizes"])


def test_usual_size_gives_low_confidence_answer():
    r = predict(ctx(body={}, usual_top_size="L"))
    assert r["needsProfile"] is True and r["basis"] == "usual_size"
    assert r["recommendedSize"] == "L"
    assert r["confidence"] < 0.6


def test_free_size_apparel():
    r = predict(ctx(category="Sarees", name="Silk saree", garment_type="dress", sizes=["Free Size"]))
    assert r["applicable"] is True and r["basis"] == "one_size"
    assert r["recommendedSize"] == "Free Size" and r["confidence"] == 0.4
    assert r["sizes"][0]["fit"] is None


def test_non_sized_products():
    r = predict(ctx(category="Bags", name="Tote", garment_type="none", sizes=["One Size"]))
    assert r["applicable"] is False and r["sizes"] == [] and r["recommendedSize"] is None
    shoes = predict(ctx(category="Footwear", name="Strappy sandals", garment_type="top", sizes=["UK 5", "UK 6"]))
    assert shoes["applicable"] is False and shoes["sizes"] == []


def test_runs_small_reviews_shift_up():
    body = {"chest": 95.0}
    plain = predict(ctx(body=body, fit_preference="regular"))
    small = predict(ctx(body=body, review_counts={"runs_small": 5, "true_to_size": 1, "runs_large": 0}))
    order = ["S", "M", "L", "XL"]
    assert order.index(small["recommendedSize"]) >= order.index(plain["recommendedSize"])
    m_plain = next(s for s in plain["sizes"] if s["size"] == "M")["probabilities"]["tight"]
    m_small = next(s for s in small["sizes"] if s["size"] == "M")["probabilities"]["tight"]
    assert m_small > m_plain
    assert any("runs small" in s for s in small["explanation"])
    assert small["reviewSignal"]["verdict"] == "runs_small"


def test_verified_feedback_shifts():
    loose = predict(ctx(feedback_counts={"tight": 0, "perfect": 1, "loose": 8}))
    plain = predict(ctx())
    p = lambda r: next(s for s in r["sizes"] if s["size"] == "L")["probabilities"]["loose"]  # noqa: E731
    assert p(loose) > p(plain)
    assert loose["feedbackSignal"] == {"verified": 9, "tight": 0, "perfect": 1, "loose": 8}
