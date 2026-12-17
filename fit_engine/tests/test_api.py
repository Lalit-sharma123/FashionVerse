"""HTTP contract (DB-backed)."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app

TOKEN = "test-token"


@pytest.fixture
def client(monkeypatch, db_ok):
    monkeypatch.setattr(settings, "token", TOKEN)
    with TestClient(app) as c:
        c.headers.update({"X-Fit-Token": TOKEN})
        yield c


PREDICT_KEYS = {"productId", "predictionId", "garmentType", "applicable", "hasProfile", "needsProfile",
                "missingMeasurements", "recommendedSize", "confidence", "engine", "chart", "fabric", "sizes",
                "explanation", "reviewSignal", "feedbackSignal"}


def test_health_needs_no_token(client):
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["db"] is True and body["engines"] == ["rules", "ml"]


def test_token_required(client, fixture_data):
    r = TestClient(app).post("/v1/predict", json={"productId": fixture_data["shirt"]})
    assert r.status_code == 401 and "error" in r.json()
    r = TestClient(app).post("/v1/predict", json={"productId": fixture_data["shirt"]}, headers={"X-Fit-Token": "nope"})
    assert r.status_code == 401


def test_predict_not_found_and_validation(client):
    r = client.post("/v1/predict", json={"productId": 999999999})
    assert r.status_code == 404 and r.json() == {"error": "Product not found."}
    r = client.post("/v1/predict", json={"productId": "abc"})
    assert r.status_code == 400 and "error" in r.json()


def test_predict_contract_with_profile_and_logging(client, fixture_data):
    r = client.post("/v1/predict", json={"productId": fixture_data["shirt"], "userId": fixture_data["user"], "log": True})
    assert r.status_code == 200
    body = r.json()
    assert PREDICT_KEYS <= set(body)
    assert body["garmentType"] == "top" and body["applicable"] and body["hasProfile"] and not body["needsProfile"]
    assert body["recommendedSize"] == "M"
    assert body["chart"] == {"source": "brand", "type": "garment"}
    assert body["fabric"]["fabric"] == "Cotton poplin" and body["fabric"]["stretch"] == "low"
    assert [s["size"] for s in body["sizes"]] == ["S", "M", "L", "XL"]
    m = body["sizes"][1]
    assert set(m) >= {"size", "available", "fit", "probabilities", "areas"}
    assert {a["area"] for a in m["areas"]} == {"chest", "shoulder"}
    assert set(m["areas"][0]) >= {"area", "fit", "bodyCm", "garmentCm", "easeCm", "note"}
    assert body["missingMeasurements"] == ["sleeve"]
    assert isinstance(body["predictionId"], int)
    row = db.fetch_one("select user_id, engine, recommended_size, sizes, features from fit_predictions where id = %s",
                       (body["predictionId"],))
    assert row["user_id"] == fixture_data["user"] and row["engine"] == "rules" and row["recommended_size"] == "M"
    assert row["sizes"]["M"]["fit"] == body["sizes"][1]["fit"]
    assert row["features"]["chestCm"] == 94


def test_body_override_and_no_log(client, fixture_data):
    r = client.post("/v1/predict", json={"productId": fixture_data["shirt"], "body": {"chestCm": 106, "fitPreference": "slim"},
                                         "log": False})
    body = r.json()
    assert body["predictionId"] is None and body["hasProfile"] is False and body["recommendedSize"] in ("L", "XL")


def test_predict_without_profile(client, fixture_data):
    body = client.post("/v1/predict", json={"productId": fixture_data["jeans"], "log": False}).json()
    assert body["needsProfile"] is True and body["recommendedSize"] is None and body["chart"]["source"] == "standard"


def test_insights(client, fixture_data):
    with db.conn() as c:
        p = c.execute("insert into fit_purchases (ref, user_id, product_id, brand_id, size, status, return_reason) "
                      "values (%s, %s, %s, %s, 'M', 'returned', 'too_small') returning id",
                      (f"fitenginetest-{fixture_data['tag']}-1", fixture_data["user"], fixture_data["shirt"],
                       fixture_data["brand"])).fetchone()["id"]
        c.execute("insert into fit_purchases (ref, user_id, product_id, brand_id, size, status) values "
                  "(%s, %s, %s, %s, 'L', 'purchased')",
                  (f"fitenginetest-{fixture_data['tag']}-2", fixture_data["user"], fixture_data["shirt"], fixture_data["brand"]))
        c.execute("insert into fit_feedback (user_id, product_id, purchase_id, size_worn, overall, areas, verified, "
                  "body_snapshot) values (%s, %s, %s, 'M', 'tight', %s::jsonb, true, %s::jsonb)",
                  (fixture_data["user"], fixture_data["shirt"], p, json.dumps({"shoulder": "tight", "chest": "regular"}),
                   json.dumps({"chestCm": 94, "shoulderCm": 44})))
    try:
        r = client.get(f"/v1/brands/{fixture_data['brand']}/insights?days=30")
        assert r.status_code == 200
        body = r.json()
        assert body["brandId"] == fixture_data["brand"] and body["days"] == 30
        s = body["summary"]
        assert (s["orders"], s["returns"], s["sizeReturns"], s["feedbackCount"], s["verifiedFeedback"]) == (2, 1, 1, 1, 1)
        shirt = next(p for p in body["products"] if p["productId"] == fixture_data["shirt"])
        assert shirt["returnReasons"] == {"too_small": 1} and shirt["feedback"]["tight"] == 1
        assert shirt["hasSizeChart"] and shirt["hasFitSpec"] and shirt["verdict"] == "not_enough_data"
        assert next(x for x in shirt["sizes"] if x["size"] == "M") == {"size": "M", "orders": 1, "returns": 1, "tight": 1,
                                                                       "perfect": 0, "loose": 0}
        jeans = next(p for p in body["products"] if p["productId"] == fixture_data["jeans"])
        assert jeans["hasSizeChart"] is False
        assert any("no size chart" in x for x in body["insights"])
        assert client.get("/v1/brands/999999999/insights").status_code == 404
    finally:
        db.execute("delete from fit_feedback where user_id = %s", (fixture_data["user"],))
        db.execute("delete from fit_purchases where user_id = %s", (fixture_data["user"],))


def test_monitoring_shape(client):
    body = client.get("/v1/monitoring?days=7").json()
    assert set(body) >= {"days", "predictions", "byEngine", "avgConfidence", "lowConfidenceShare", "realisedAccuracy",
                         "drift", "daily"}
    assert set(body["byEngine"]) >= {"rules", "ml"}


def test_models_and_train_readiness(client, monkeypatch):
    body = client.get("/v1/models").json()
    assert set(body) >= {"models", "active", "training", "readiness"}
    assert set(body["readiness"]) >= {"labelledSamples", "minSamples", "newSinceLastTraining"}
    monkeypatch.setattr(settings, "min_train_samples", 10_000_000)
    r = client.post("/v1/models/train", json={"force": False, "source": "production"})
    assert r.status_code == 200 and r.json()["started"] is False and "need" in r.json()["reason"]
    assert client.post("/v1/models/no-such-version/activate").status_code == 404


def test_implausible_measurements_are_flagged(client, fixture_data):
    from app.engine.service import measurement_warnings

    assert measurement_warnings({"height": 170, "weight": 70, "chest": 94, "waist": 80, "hip": 98}) == []
    odd = {"heightCm": 170, "weightKg": 95, "chestCm": 56, "waistCm": 70, "hipCm": 70, "fitPreference": "regular"}
    r = client.post("/v1/predict", json={"productId": fixture_data["shirt"], "body": odd, "log": False})
    body = r.json()
    assert r.status_code == 200
    assert body["measurementWarnings"] and "smaller than any adult size" in body["measurementWarnings"][0]
    assert body["confidence"] <= 0.3
    assert body["explanation"][0] == body["measurementWarnings"][0]
    normal = {"heightCm": 175, "weightKg": 72, "chestCm": 96, "waistCm": 82, "hipCm": 98, "fitPreference": "regular"}
    r = client.post("/v1/predict", json={"productId": fixture_data["shirt"], "body": normal, "log": False})
    assert r.json()["measurementWarnings"] == []
