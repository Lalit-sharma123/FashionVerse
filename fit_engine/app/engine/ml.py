"""ML fit engine: serves the active LightGBM / XGBoost model from the registry (fit_model_versions)."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional

import joblib
import numpy as np

from ..config import settings
from .base import FitContext, SizeScore
from .measurements import FIT_LABELS

log = logging.getLogger("fit_engine.ml")


class MLPredictor:
    type = "ml"

    def __init__(self, artifact: dict[str, Any], row: dict[str, Any]) -> None:
        self.model = artifact["model"]
        self.pipeline = artifact["pipeline"]
        self.algorithm = artifact.get("algorithm", row.get("algorithm", "lightgbm"))
        self.version: Optional[str] = row["version"]
        self.train_samples = int(row.get("train_samples") or 0)
        self.classes: list[str] = list(artifact.get("classes", FIT_LABELS))
        self.label = f"Fit model {self.version} ({'LightGBM' if self.algorithm == 'lightgbm' else 'XGBoost'})"
        # Predictions run on the CPU with few threads: a request scores a handful of sizes, and the API serves
        # many requests at once, so per-request parallelism would only oversubscribe the cores.
        try:
            self.model.set_params(n_jobs=settings.predict_threads)
        except Exception:  # noqa: BLE001 - older pickles without the parameter still predict
            pass

    def rows_for(self, ctx: FitContext, sizes: list[str]) -> Optional[list[tuple[str, dict]]]:
        """Raw rows for the sizes that have chart data, or None when a required feature is missing."""
        from ..ml.features import has_required, raw_row

        rows = []
        for size in sizes:
            row, _src, _t = ctx.chart_for(size)
            if not row:
                continue
            raw = raw_row(ctx, size)
            if not has_required(raw):
                return None
            rows.append((size, raw))
        return rows or None

    def predict(self, ctx: FitContext, sizes: list[str]) -> dict[str, SizeScore]:
        from ..ml.features import rows_to_frame

        rows = self.rows_for(ctx, sizes)
        if not rows:
            return {}
        X = self.pipeline.transform(rows_to_frame([r for _, r in rows]))
        proba = np.asarray(self.model.predict_proba(X), dtype=float)
        out = {}
        for (size, _), p in zip(rows, proba):
            probs = {label: 0.0 for label in FIT_LABELS}
            for cls_idx, label in enumerate(self.classes):
                probs[label] = float(p[cls_idx])
            total = sum(probs.values()) or 1.0
            out[size] = SizeScore(probabilities={k: v / total for k, v in probs.items()})
        return out


class ModelStore:
    """Caches the active model; re-reads the registry at most every FIT_MODEL_REFRESH_SECONDS so that
    several workers pick up activations made by another worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._checked_at = 0.0
        self._version: Optional[str] = None
        self._predictor: Optional[MLPredictor] = None
        self._failed: set[str] = set()

    def invalidate(self) -> None:
        with self._lock:
            self._checked_at = 0.0

    def active_version(self) -> Optional[str]:
        self._refresh()
        return self._version

    def get(self) -> Optional[MLPredictor]:
        self._refresh()
        return self._predictor

    def _refresh(self) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._checked_at < settings.model_refresh_seconds:
                return
            self._checked_at = now
        try:
            from .. import db

            row = db.fetch_one(
                "select version, algorithm, artifact_path, train_samples from fit_model_versions "
                "where status = 'active' order by activated_at desc nulls last limit 1"
            )
        except Exception as exc:  # noqa: BLE001 - keep serving with the cached model
            log.warning("could not read the model registry: %s", exc)
            return
        with self._lock:
            if not row:
                self._version, self._predictor = None, None
                return
            if row["version"] == self._version and self._predictor is not None:
                return
            self._version = row["version"]
            self._predictor = None
            if row["version"] in self._failed:
                return
            try:
                artifact = load_artifact(row["artifact_path"])
                self._predictor = MLPredictor(artifact, row)
                log.info("loaded fit model %s", row["version"])
            except Exception as exc:  # noqa: BLE001 - fall back to rules
                self._failed.add(row["version"])
                log.error("could not load model %s from %s: %s", row["version"], row["artifact_path"], exc)


def load_artifact(path: str) -> dict[str, Any]:
    p = Path(path)
    if not p.is_absolute():
        p = settings.model_dir / p
    return joblib.load(p)


store = ModelStore()
