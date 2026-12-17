"""CPU settings and background training jobs (thread backend, Celery task in eager mode, broker outage)."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import _cpu_count, _threads, settings
from app.main import app
from app.ml import jobs

TOKEN = "jobs-test-token"


@pytest.fixture
def runs_cleanup(db_ok):
    before = db.fetch_one("select coalesce(max(id), 0) as id from fit_training_runs")["id"]
    yield
    rows = db.fetch_all("select version from fit_training_runs where id > %s and version is not null", (before,))
    for r in rows:
        art = db.fetch_one("select artifact_path from fit_model_versions where version = %s", (r["version"],))
        if art and (settings.model_dir / art["artifact_path"]).exists():
            (settings.model_dir / art["artifact_path"]).unlink()
        db.execute("delete from fit_model_versions where version = %s", (r["version"],))
    db.execute("delete from fit_training_runs where id > %s", (before,))


def wait_for(run_id: int, timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = db.fetch_one("select * from fit_training_runs where id = %s", (run_id,))
        if row["status"] not in jobs.ACTIVE_STATUSES:
            return row
        time.sleep(0.3)
    raise AssertionError("training run did not finish")


def test_thread_settings_are_bounded(monkeypatch):
    monkeypatch.setenv("FIT_TRAIN_THREADS", "6")
    assert _threads("FIT_TRAIN_THREADS", 4) == min(6, _cpu_count())
    monkeypatch.setenv("FIT_TRAIN_THREADS", "0")
    assert _threads("FIT_TRAIN_THREADS", 4) == 1
    monkeypatch.setenv("FIT_TRAIN_THREADS", "9999")
    assert _threads("FIT_TRAIN_THREADS", 4) == _cpu_count()
    monkeypatch.setenv("FIT_TRAIN_THREADS", "not-a-number")
    assert _threads("FIT_TRAIN_THREADS", 4) == min(4, _cpu_count())


def test_make_model_is_cpu_with_configured_threads(monkeypatch):
    from app.ml.train import make_model

    monkeypatch.setattr(settings, "train_threads", 3)
    lgb = make_model("lightgbm", 1000).get_params()
    assert lgb["n_jobs"] == 3 and lgb["device_type"] == "cpu"
    xgb = make_model("xgboost", 1000).get_params()
    assert xgb["n_jobs"] == 3 and xgb["device"] == "cpu" and xgb["tree_method"] == "hist"


def test_thread_backend_runs_job_and_records_it(runs_cleanup, monkeypatch):
    monkeypatch.setattr(settings, "task_backend", "thread")
    out = jobs.enqueue("synthetic", 1000, "manual")
    assert out["started"] and out["backend"] == "thread"
    with pytest.raises(jobs.AlreadyRunning):
        jobs.enqueue("synthetic", 1000, "manual")
    row = wait_for(out["runId"])
    assert row["status"] == "succeeded", row["message"]
    assert row["version"] and row["train_threads"] == settings.train_threads
    assert row["duration_ms"] > 0 and row["peak_memory_mb"] > 0
    model = db.fetch_one("select metrics from fit_model_versions where version = %s", (row["version"],))
    assert model["metrics"]["device"] == "cpu" and model["metrics"]["trainThreads"] == settings.train_threads
    st = jobs.status()
    assert not st["running"] and not st["queued"] and st["lastResult"].startswith("Trained")
    assert st["recentRuns"][0]["id"] == out["runId"]


def test_celery_task_executes_job(runs_cleanup, monkeypatch):
    from app.celery_app import celery

    monkeypatch.setattr(settings, "task_backend", "celery")
    celery.conf.task_always_eager = True  # run the task in-process, exactly as a worker would
    try:
        out = jobs.enqueue("synthetic", 1000, "manual")
    finally:
        celery.conf.task_always_eager = False
    row = db.fetch_one("select * from fit_training_runs where id = %s", (out["runId"],))
    assert out["backend"] == "celery" and row["task_id"]
    assert row["status"] == "succeeded", row["message"]


def test_broker_down_fails_cleanly(runs_cleanup, monkeypatch):
    from app.celery_app import train_task

    def boom(*_a, **_k):
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(settings, "task_backend", "celery")
    monkeypatch.setattr(train_task, "apply_async", boom)
    with pytest.raises(jobs.QueueUnavailable):
        jobs.enqueue("synthetic", 1000, "manual")
    last = db.fetch_one("select status, message from fit_training_runs order by id desc limit 1")
    assert last["status"] == "failed" and "Could not queue" in last["message"]
    assert jobs.active_run() is None  # a failed enqueue does not block the next one

    monkeypatch.setattr(settings, "token", TOKEN)
    with TestClient(app) as c:
        r = c.post("/v1/models/train", json={"source": "synthetic"}, headers={"X-Fit-Token": TOKEN})
        assert r.status_code == 503 and "unavailable" in r.json()["error"]


def test_stale_runs_expire(runs_cleanup, monkeypatch):
    run_id = jobs.create_run("production", "scheduled", None)
    db.execute("update fit_training_runs set created_at = now() - interval '10 days' where id = %s", (run_id,))
    assert jobs.active_run() is None
    assert db.fetch_one("select status from fit_training_runs where id = %s", (run_id,))["status"] == "failed"


def test_api_train_returns_run_and_status(runs_cleanup, monkeypatch):
    monkeypatch.setattr(settings, "task_backend", "thread")
    monkeypatch.setattr(settings, "token", TOKEN)
    with TestClient(app) as c:
        c.headers.update({"X-Fit-Token": TOKEN})
        r = c.post("/v1/models/train", json={"source": "synthetic", "samples": 1000})
        assert r.status_code == 202 and r.json()["runId"]
        assert c.post("/v1/models/train", json={"source": "synthetic"}).status_code == 409
        wait_for(r.json()["runId"])
        training = c.get("/v1/models").json()["training"]
        assert training["backend"] == "thread" and training["recentRuns"][0]["status"] == "succeeded"
        health = c.get("/health").json()
        assert health["device"] == "cpu" and health["trainThreads"] >= 1


def test_predictor_uses_predict_threads(runs_cleanup, monkeypatch):
    from app.engine.ml import MLPredictor, load_artifact
    from app.ml.train import train

    result = train("synthetic", samples=1000, activate=False)
    row = db.fetch_one("select * from fit_model_versions where version = %s", (result["version"],))
    db.execute("insert into fit_training_runs (source, trigger, status, version) values ('synthetic','cli','succeeded',%s)",
               (result["version"],))  # so runs_cleanup removes the model too
    monkeypatch.setattr(settings, "predict_threads", 1)
    pred = MLPredictor(load_artifact(row["artifact_path"]), row)
    assert pred.model.get_params()["n_jobs"] == 1
