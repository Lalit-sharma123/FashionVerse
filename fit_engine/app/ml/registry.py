"""Model registry on fit_model_versions: list, version naming, activation."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from .. import db
from ..config import settings
from ..engine.ml import store as model_store

COLUMNS = ("version, algorithm, status, data_source, train_samples, test_samples, metrics, feature_schema, "
           "artifact_path, notes, trained_at, activated_at")


class RegistryError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)  # timestamps are written with now() by a UTC server
    return dt.isoformat().replace("+00:00", "Z")


def public(row: dict) -> dict[str, Any]:
    return {
        "version": row["version"],
        "algorithm": row["algorithm"],
        "status": row["status"],
        "dataSource": row["data_source"],
        "trainSamples": row["train_samples"],
        "testSamples": row["test_samples"],
        "trainedAt": _iso(row["trained_at"]),
        "activatedAt": _iso(row["activated_at"]),
        "notes": row["notes"],
        "metrics": row["metrics"] or {},
    }


def list_models(limit: int = 50) -> list[dict]:
    rows = db.fetch_all(f"select {COLUMNS} from fit_model_versions order by trained_at desc, id desc limit %s", (limit,))
    return [public(r) for r in rows]


def get(version: str) -> Optional[dict]:
    return db.fetch_one(f"select {COLUMNS} from fit_model_versions where version = %s", (version,))


def active() -> Optional[dict]:
    return db.fetch_one(f"select {COLUMNS} from fit_model_versions where status = 'active' "
                        "order by activated_at desc nulls last limit 1")


def next_version(now: Optional[datetime] = None) -> str:
    day = (now or datetime.now(timezone.utc)).strftime("%Y.%m.%d")
    rows = db.fetch_all("select version from fit_model_versions where version like %s", (day + "-%",))
    n = 0
    for r in rows:
        m = re.fullmatch(re.escape(day) + r"-(\d+)", r["version"])
        if m:
            n = max(n, int(m.group(1)))
    return f"{day}-{n + 1}"


def insert(row: dict[str, Any]) -> None:
    db.execute(
        "insert into fit_model_versions (version, algorithm, status, data_source, train_samples, test_samples, metrics, "
        "feature_schema, artifact_path, notes, trained_at) values (%s, %s, 'candidate', %s, %s, %s, %s::jsonb, %s::jsonb, "
        "%s, %s, now())",
        (row["version"], row["algorithm"], row["dataSource"], row["trainSamples"], row["testSamples"],
         json.dumps(row["metrics"]), json.dumps(row["featureSchema"]), row["artifactPath"], row["notes"]),
    )


def set_status(version: str, status: str, notes: Optional[str] = None) -> None:
    if notes is None:
        db.execute("update fit_model_versions set status = %s where version = %s", (status, version))
    else:
        db.execute("update fit_model_versions set status = %s, notes = %s where version = %s", (status, notes, version))


def activate(version: str, check: bool = True) -> dict:
    row = get(version)
    if not row:
        raise RegistryError("Model version not found.", 404)
    if check:
        if row["status"] == "rejected":
            raise RegistryError("This model was rejected by the quality gate and can't be activated.")
        if row["data_source"] == "synthetic" and not settings.allow_synthetic_activation:
            raise RegistryError("Models trained on synthetic data can only be activated with "
                                "FIT_ALLOW_SYNTHETIC_ACTIVATION=true.")
    with db.conn() as c:
        with c.transaction():
            c.execute("update fit_model_versions set status = 'retired' where status = 'active' and version <> %s",
                      (version,))
            c.execute("update fit_model_versions set status = 'active', activated_at = now() where version = %s",
                      (version,))
    model_store.invalidate()
    return public(get(version))


def deactivate() -> Optional[str]:
    row = active()
    db.execute("update fit_model_versions set status = 'retired' where status = 'active'")
    model_store.invalidate()
    return row["version"] if row else None
