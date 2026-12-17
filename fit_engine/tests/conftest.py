"""Test setup. DB-backed tests use DATABASE_URL (default: the local dev database on port 55432) and create
clearly-marked rows (username fitenginetest_*, brand "FIT-ENGINE-TEST ...") that are deleted afterwards.
They are skipped when the database is unreachable."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid

import pytest

os.environ.setdefault("DATABASE_URL", "postgres://fashionverse:fashionverse@localhost:55432/fashionverse_web")
os.environ["FIT_RETRAIN_ENABLED"] = "false"
os.environ.setdefault("FIT_TASK_BACKEND", "thread")  # tests run jobs in-process; Celery is tested in eager mode
os.environ["FIT_MODEL_REFRESH_SECONDS"] = "0"
_MODEL_DIR = tempfile.mkdtemp(prefix="fit-engine-test-models-")
os.environ["FIT_MODEL_DIR"] = _MODEL_DIR

from app import db  # noqa: E402
from app.config import settings  # noqa: E402

TEST_TAG = "FIT-ENGINE-TEST"


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    shutil.rmtree(_MODEL_DIR, ignore_errors=True)


@pytest.fixture(scope="session")
def db_ok() -> bool:
    if not db.ping():
        pytest.skip("database not reachable")
    return True


@pytest.fixture(scope="session")
def fixture_data(db_ok):
    """A test user, brand and two products (a garment-chart shirt with a fit spec, and jeans without a chart)."""
    tag = uuid.uuid4().hex[:8]
    with db.conn() as c:
        user = c.execute(
            "insert into users (uid, email, username, display_name) values (%s, %s, %s, %s) returning id",
            (f"fitenginetest-{tag}", f"fitenginetest-{tag}@example.invalid", f"fitenginetest_{tag}", "Fit engine test"),
        ).fetchone()["id"]
        brand = c.execute(
            "insert into brands (owner_user_id, name, slug, description) values (%s, %s, %s, %s) returning id",
            (user, f"{TEST_TAG} brand {tag}", f"fit-engine-test-{tag}", "Test data, deleted after the tests."),
        ).fetchone()["id"]
        shirt = c.execute(
            "insert into products (brand_id, name, description, category, price_inr, sizes) values "
            "(%s, %s, 'test', 'Shirts', 1000, %s::jsonb) returning id",
            (brand, f"{TEST_TAG} shirt", json.dumps(["S", "M", "L", "XL"])),
        ).fetchone()["id"]
        jeans = c.execute(
            "insert into products (brand_id, name, description, category, price_inr, sizes) values "
            "(%s, %s, 'test', 'Jeans', 1000, %s::jsonb) returning id",
            (brand, f"{TEST_TAG} jeans", json.dumps(["28", "30", "32", "34"])),
        ).fetchone()["id"]
        chart = {"S": {"chest": 98, "shoulder": 42, "sleeve": 60, "length": 70},
                 "M": {"chest": 104, "shoulder": 44, "sleeve": 61, "length": 72},
                 "L": {"chest": 110, "shoulder": 46, "sleeve": 62, "length": 74},
                 "XL": {"chest": 116, "shoulder": 48, "sleeve": 63, "length": 76}}
        c.execute("insert into product_size_charts (product_id, chart) values (%s, %s::jsonb)", (shirt, json.dumps(chart)))
        c.execute("insert into product_fit_specs (product_id, chart_type, fabric_stretch, fit_type, fabric) values "
                  "(%s, 'garment', 'low', 'regular', 'Cotton poplin')", (shirt,))
        c.execute("insert into fit_profiles (user_id, chest_cm, waist_cm, shoulder_cm, fit_preference) values "
                  "(%s, 94, 80, 44, 'regular')", (user,))
    data = {"user": user, "brand": brand, "shirt": shirt, "jeans": jeans, "tag": tag}
    yield data
    with db.conn() as c:
        # Cascades: brand -> products -> charts, specs, feedback, purchases, predictions; user -> profile.
        c.execute("delete from fit_predictions where product_id = any(%s)", ([shirt, jeans],))
        c.execute("delete from users where id = %s", (user,))


@pytest.fixture
def model_versions_cleanup(db_ok):
    """Collects model versions created by a test and deletes them (and their artifacts) afterwards,
    restoring whichever model was active before."""
    before = db.fetch_one("select version from fit_model_versions where status = 'active'")
    created: list[str] = []
    yield created
    for v in created:
        row = db.fetch_one("select artifact_path from fit_model_versions where version = %s", (v,))
        if row:
            path = settings.model_dir / row["artifact_path"]
            if path.exists():
                path.unlink()
        db.execute("delete from fit_model_versions where version = %s", (v,))
    if before:
        db.execute("update fit_model_versions set status = 'active' where version = %s", (before["version"],))
    from app.engine.ml import store

    store.invalidate()
