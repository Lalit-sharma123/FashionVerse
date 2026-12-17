"""Training on synthetic data, the promotion gate, and serving the trained model through /v1/predict."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app
from app.ml import dataset, registry, runner, scheduler
from app.ml.synthetic import generate
from app.ml.train import gate, train


def test_synthetic_training_metrics_and_gate(model_versions_cleanup, monkeypatch, fixture_data):
    monkeypatch.setattr(settings, "allow_synthetic_activation", False)
    result = train("synthetic", frame=generate(3000, seed=11))
    model_versions_cleanup.append(result["version"])
    m = result["metrics"]
    assert result["dataSource"] == "synthetic" and result["algorithm"] in ("lightgbm", "xgboost")
    assert result["trainSamples"] + result["testSamples"] > 2900
    assert m["accuracy"] > 0.6 and m["f1Macro"] > 0.6
    assert m["f1Macro"] > m["baselineRulesF1Macro"]
    assert set(m["perClass"]) == {"tight", "perfect", "loose"}
    assert m["confusionMatrix"]["labels"] == ["tight", "perfect", "loose"]
    assert sum(map(sum, m["confusionMatrix"]["matrix"])) == result["testSamples"]
    # Synthetic models are never auto-activated, and can't be activated without the flag.
    assert result["status"] == "candidate" and "synthetic" in result["notes"]
    with pytest.raises(registry.RegistryError) as exc:
        registry.activate(result["version"])
    assert exc.value.status == 409

    # With the flag, activate it and serve predictions through the API.
    monkeypatch.setattr(settings, "allow_synthetic_activation", True)
    monkeypatch.setattr(settings, "token", "")
    client = TestClient(app)
    r = client.post(f"/v1/models/{result['version']}/activate")
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert client.get("/health").json()["activeModel"] == result["version"]
    body = client.post("/v1/predict", json={"productId": fixture_data["shirt"], "body": {"chestCm": 94, "shoulderCm": 44,
                                                                                          "heightCm": 172}, "log": False}).json()
    assert body["engine"]["type"] == "ml" and body["engine"]["modelVersion"] == result["version"]
    for s in body["sizes"]:
        assert abs(sum(s["probabilities"].values()) - 1) < 1e-3
        assert s["areas"]  # per-area output stays measurement-based
    assert any("fit model" in e for e in body["explanation"])
    # Missing the primary feature (chest) -> rules.
    body = client.post("/v1/predict", json={"productId": fixture_data["shirt"], "body": {"shoulderCm": 44}, "log": False}).json()
    assert body["engine"]["type"] == "rules"
    models = client.get("/v1/models").json()
    assert models["active"] == result["version"]
    assert client.post("/v1/models/deactivate").status_code == 200
    assert client.get("/health").json()["activeModel"] is None


def test_xgboost_and_rejection(model_versions_cleanup, monkeypatch):
    monkeypatch.setattr(settings, "min_f1", 0.99)
    result = train("synthetic", frame=generate(1200, seed=5), algorithm="xgboost")
    model_versions_cleanup.append(result["version"])
    assert result["algorithm"] == "xgboost" and result["status"] == "rejected"
    assert "below the minimum" in result["notes"]


def test_gate_rules():
    metrics = {"f1Macro": 0.8, "baselineRulesF1Macro": 0.7}
    counts = {"tight": 200, "perfect": 200, "loose": 200}
    assert gate("production", 600, counts, metrics, None)[0] in ("active", "candidate")
    assert gate("production", 100, counts, metrics, None)[0] == "candidate"
    assert gate("production", 600, {"tight": 5, "perfect": 300, "loose": 295}, metrics, None)[0] == "candidate"
    assert gate("production", 600, counts, {"f1Macro": 0.65, "baselineRulesF1Macro": 0.7}, None)[0] == "rejected"
    assert gate("production", 100, counts, metrics, True)[0] == "active"


def test_production_dataset_labels_and_dedup(fixture_data):
    """Feedback rows and size returns become labels; a feedback row linked to its purchase wins."""
    u, shirt, brand, tag = fixture_data["user"], fixture_data["shirt"], fixture_data["brand"], fixture_data["tag"]
    snap = json.dumps({"chestCm": 94, "shoulderCm": 44, "fitPreference": "regular"})
    with db.conn() as c:
        p1 = c.execute("insert into fit_purchases (ref, user_id, product_id, brand_id, size, status, return_reason, "
                       "body_snapshot) values (%s, %s, %s, %s, 'S', 'returned', 'too_small', %s::jsonb) returning id",
                       (f"fitenginetest-{tag}-a", u, shirt, brand, snap)).fetchone()["id"]
        c.execute("insert into fit_purchases (ref, user_id, product_id, brand_id, size, status, return_reason, body_snapshot) "
                  "values (%s, %s, %s, %s, 'XL', 'returned', 'too_large', %s::jsonb)",
                  (f"fitenginetest-{tag}-b", u, shirt, brand, snap))
        c.execute("insert into fit_purchases (ref, user_id, product_id, brand_id, size, status, return_reason, body_snapshot) "
                  "values (%s, %s, %s, %s, 'L', 'returned', 'quality', %s::jsonb)",
                  (f"fitenginetest-{tag}-c", u, shirt, brand, snap))
        c.execute("insert into fit_feedback (user_id, product_id, purchase_id, size_worn, overall, verified, body_snapshot) "
                  "values (%s, %s, %s, 'S', 'perfect', true, %s::jsonb)", (u, shirt, p1, snap))
        c.execute("insert into fit_feedback (user_id, product_id, size_worn, overall, verified, body_snapshot) "
                  "values (%s, %s, 'M', 'loose', false, %s::jsonb)", (u, shirt, snap))
    try:
        mine = [r for r in dataset.load_rows() if r["user_id"] == u]
        got = sorted((r["size"], r["label"], r["source"]) for r in mine)
        # S: feedback wins over its too_small purchase; XL: too_large -> loose; quality return and unverified skipped.
        assert got == [("S", "perfect", "feedback"), ("XL", "loose", "return")]
        s_row = next(r for r in mine if r["size"] == "S")
        assert s_row["chart_chest"] == 98 and s_row["chart_type"] == "garment" and s_row["body_chest"] == 94
        mine_all = [r for r in dataset.load_rows(include_unverified=True) if r["user_id"] == u]
        assert len(mine_all) == 3
        assert dataset.readiness()["labelledSamples"] >= 2
    finally:
        db.execute("delete from fit_feedback where user_id = %s", (u,))
        db.execute("delete from fit_purchases where user_id = %s", (u,))


def test_scheduler_skips_without_enough_data(monkeypatch, db_ok):
    monkeypatch.setattr(settings, "min_train_samples", 10_000_000)
    assert scheduler.check_and_train().startswith("skip")


def test_training_lock_is_exclusive(db_ok):
    started = []
    assert runner.start_background(lambda: (started.append(1), time.sleep(0.5))) is True
    assert runner.start_background(lambda: None) is False
    assert runner.run_locked(lambda: "x") is None or runner.status()["running"]
    for _ in range(50):
        if not runner.status()["running"]:
            break
        time.sleep(0.05)
    assert started == [1] and runner.status()["running"] is False
    assert runner.run_locked(lambda: "x") == "x"
