"""Training: dataset -> features -> stratified split -> LightGBM / XGBoost -> evaluation -> registry.

CLI:
    python -m app.ml.train --source production|synthetic [--samples N] [--activate] [--algorithm lightgbm|xgboost]

Promotion gate (automatic activation) requires all of:
    data source is production (synthetic only with FIT_ALLOW_SYNTHETIC_ACTIVATION=true)
    samples >= FIT_MIN_TRAIN_SAMPLES and every class has >= FIT_MIN_CLASS_SAMPLES
    f1Macro >= FIT_MIN_F1, f1Macro better than the rules engine on the same test set,
    and f1Macro not worse than the currently active model.
Failing the quality floor (FIT_MIN_F1 or rules baseline) -> status 'rejected'; anything else -> 'candidate'.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from typing import Any, Optional

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, log_loss, precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from sklearn.utils.class_weight import compute_sample_weight

from ..config import settings
from ..engine.base import FitContext
from ..engine.measurements import BODY_AREAS, FIT_LABELS
from ..engine.rules import RulesPredictor
from . import registry
from .features import LABEL_INDEX, FeaturePipeline, encode_labels, prepare_training_frame

log = logging.getLogger("fit_engine.train")

TEST_SIZE = 0.2
RANDOM_STATE = 42
MIN_ROWS_TO_TRAIN = 60  # below this a train/test split says nothing


class TrainingError(Exception):
    pass


# ---- models ----------------------------------------------------------------------------------------------------

def _available(algorithm: str) -> bool:
    try:
        __import__("lightgbm" if algorithm == "lightgbm" else "xgboost")
        return True
    except Exception:  # noqa: BLE001 - ImportError or a broken native library (libgomp)
        return False


def pick_algorithm(requested: Optional[str] = None) -> str:
    want = (requested or settings.algorithm or "lightgbm").lower()
    if want not in ("lightgbm", "xgboost"):
        want = "lightgbm"
    other = "xgboost" if want == "lightgbm" else "lightgbm"
    if _available(want):
        return want
    if _available(other):
        log.warning("%s is not installed; falling back to %s", want, other)
        return other
    raise TrainingError("Neither lightgbm nor xgboost is installed.")


def make_model(algorithm: str, n_rows: int):
    min_child = max(5, min(20, n_rows // 50))
    if algorithm == "lightgbm":
        from lightgbm import LGBMClassifier

        return LGBMClassifier(objective="multiclass", n_estimators=300, learning_rate=0.05, num_leaves=31,
                              min_child_samples=min_child, subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                              reg_lambda=1.0, random_state=RANDOM_STATE, n_jobs=settings.train_threads, verbose=-1,
                              deterministic=True, force_col_wise=True, device_type="cpu", max_bin=255)
    from xgboost import XGBClassifier

    return XGBClassifier(objective="multi:softprob", num_class=3, n_estimators=300, learning_rate=0.05, max_depth=5,
                         min_child_weight=1.0, subsample=0.8, colsample_bytree=0.8, reg_lambda=1.0,
                         tree_method="hist", device="cpu", max_bin=256, eval_metric="mlogloss", random_state=RANDOM_STATE,
                         n_jobs=settings.train_threads)


# ---- evaluation ------------------------------------------------------------------------------------------------

def rules_label(row: pd.Series) -> str:
    """The rules engine's overall label for a raw row (baseline). Without chart data it says 'perfect'."""
    chart = {a: float(row[f"chart_{a}"]) for a in [*BODY_AREAS, "length"]
             if pd.notna(row.get(f"chart_{a}"))}
    body = {k: float(row[f"body_{k}"]) for k in ["height", "weight", *BODY_AREAS] if pd.notna(row.get(f"body_{k}"))}
    ctx = FitContext(garment_type=row["garment_type"], sizes=[row["size"]], brand_chart={row["size"]: chart},
                     chart_type=row["chart_type"], fabric_stretch=row["fabric_stretch"], fit_type=row["fit_type"],
                     body=body, fit_preference=row["fit_preference"])
    return RulesPredictor().predict_label(ctx, row["size"]) or "perfect"


def evaluate(y_true: np.ndarray, y_pred: np.ndarray, proba: Optional[np.ndarray] = None) -> dict[str, Any]:
    labels = list(range(len(FIT_LABELS)))
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=labels, average=None, zero_division=0)
    out = {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "precisionMacro": round(float(np.mean(p)), 4),
        "recallMacro": round(float(np.mean(r)), 4),
        "f1Macro": round(float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0)), 4),
        "f1Weighted": round(float(f1_score(y_true, y_pred, labels=labels, average="weighted", zero_division=0)), 4),
        "perClass": {
            FIT_LABELS[i]: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4),
                            "f1": round(float(f[i]), 4), "support": int(s[i])}
            for i in labels
        },
        "confusionMatrix": {"labels": FIT_LABELS,
                            "matrix": confusion_matrix(y_true, y_pred, labels=labels).astype(int).tolist()},
    }
    if proba is not None:
        out["logLoss"] = round(float(log_loss(y_true, proba, labels=labels)), 4)
        out["meanConfidence"] = round(float(np.max(proba, axis=1).mean()), 4)
    return out


# ---- training --------------------------------------------------------------------------------------------------

def load_training_frame(source: str, samples: Optional[int] = None, seed: int = 7) -> tuple[pd.DataFrame, dict]:
    if source == "synthetic":
        from .synthetic import generate

        return prepare_training_frame(generate(samples or 4000, seed=seed))
    from .dataset import load_frame

    return load_frame()


def train(source: str = "production", samples: Optional[int] = None, activate: Optional[bool] = None,
          algorithm: Optional[str] = None, frame: Optional[pd.DataFrame] = None, seed: int = 7) -> dict[str, Any]:
    """Train, evaluate, save and register a model. activate: None = promotion gate decides; True = activate
    unless rejected / synthetic-not-allowed (skips the sample-size gates); False = never activate."""
    started = time.time()
    if source not in ("production", "synthetic"):
        raise TrainingError("source must be production or synthetic")
    if frame is not None:
        df, drops = prepare_training_frame(frame)
    else:
        df, drops = load_training_frame(source, samples, seed)
    if len(df) > settings.max_train_rows:
        over = len(df) - settings.max_train_rows
        # Bound memory: keep the most recent rows (or a fixed sample when there is no timestamp).
        if "created_at" in df.columns:
            df = df.sort_values("created_at").tail(settings.max_train_rows)
        else:
            df = df.sample(settings.max_train_rows, random_state=RANDOM_STATE)
        drops = {**dict(drops), "overMaxTrainRows": int(over)}
    n = len(df)
    counts = {k: int((df["label"] == k).sum()) for k in FIT_LABELS} if n else {k: 0 for k in FIT_LABELS}
    if n < MIN_ROWS_TO_TRAIN:
        raise TrainingError(f"Only {n} usable labelled samples; need at least {MIN_ROWS_TO_TRAIN} to train.")
    if min(counts.values()) < 2:
        raise TrainingError(f"Every class needs examples to train (have {counts}).")

    algo = pick_algorithm(algorithm)
    y = encode_labels(df["label"])
    train_df, test_df, y_train, y_test = train_test_split(df, y, test_size=TEST_SIZE, random_state=RANDOM_STATE,
                                                          stratify=y)
    pipeline = FeaturePipeline().fit(train_df)
    X_train = pipeline.transform(train_df)
    X_test = pipeline.transform(test_df)
    model = make_model(algo, len(train_df))
    model.fit(X_train, y_train, sample_weight=compute_sample_weight("balanced", y_train))
    del X_train  # free the training matrix before evaluation
    proba = np.asarray(model.predict_proba(X_test), dtype=float)
    proba = proba / proba.sum(axis=1, keepdims=True)
    y_pred = proba.argmax(axis=1)
    metrics = evaluate(y_test, y_pred, proba)
    metrics["trainThreads"] = settings.train_threads
    metrics["device"] = "cpu"

    base_pred = np.array([LABEL_INDEX[rules_label(r)] for _, r in test_df.iterrows()])
    base = evaluate(y_test, base_pred)
    metrics["baselineRulesAccuracy"] = base["accuracy"]
    metrics["baselineRulesF1Macro"] = base["f1Macro"]
    metrics["classDistribution"] = counts
    metrics["droppedRows"] = drops
    metrics["trainSeconds"] = round(time.time() - started, 2)
    importances = getattr(model, "feature_importances_", None)
    if importances is not None:
        order = np.argsort(importances)[::-1][:12]
        total = float(np.sum(importances)) or 1.0
        metrics["topFeatures"] = [{"feature": pipeline.columns[i], "importance": round(float(importances[i]) / total, 4)}
                                  for i in order if importances[i] > 0]

    version = registry.next_version()
    settings.model_dir.mkdir(parents=True, exist_ok=True)
    filename = f"fit-{version}-{algo}.joblib"
    joblib.dump({"model": model, "pipeline": pipeline, "algorithm": algo, "version": version, "classes": FIT_LABELS,
                 "trainedAt": datetime.now(timezone.utc).isoformat(), "dataSource": source},
                settings.model_dir / filename)

    status, notes = gate(source, n, counts, metrics, activate)
    record = {"version": version, "algorithm": algo, "dataSource": source, "trainSamples": int(len(train_df)),
              "testSamples": int(len(test_df)), "metrics": metrics, "featureSchema": pipeline.schema(),
              "artifactPath": filename, "notes": notes}
    registry.insert(record)
    if status == "active":
        registry.activate(version, check=False)
    elif status == "rejected":
        registry.set_status(version, "rejected")
    log.info("trained %s (%s, %s rows): f1Macro=%.3f baseline=%.3f -> %s", version, algo, n, metrics["f1Macro"],
             metrics["baselineRulesF1Macro"], status)
    return registry.public(registry.get(version))


def gate(source: str, n: int, counts: dict[str, int], metrics: dict, activate: Optional[bool]) -> tuple[str, str]:
    """Decide the new version's status. Returns (status, notes)."""
    notes: list[str] = []
    rejected = False
    f1 = metrics["f1Macro"]
    if f1 < settings.min_f1:
        notes.append(f"f1Macro {f1:.3f} is below the minimum {settings.min_f1:.2f}.")
        rejected = True
    if f1 <= metrics["baselineRulesF1Macro"]:
        notes.append(f"Not better than the rules engine on the same test set (f1Macro {metrics['baselineRulesF1Macro']:.3f}).")
        rejected = True
    if rejected:
        return "rejected", " ".join(notes)

    blockers: list[str] = []
    if source == "synthetic" and not settings.allow_synthetic_activation:
        blockers.append("Trained on synthetic data: kept as a candidate (set FIT_ALLOW_SYNTHETIC_ACTIVATION=true to allow activation).")
    if activate is False:
        blockers.append("Activation not requested.")
    if activate is None:
        if n < settings.min_train_samples:
            blockers.append(f"Only {n} samples; automatic activation needs {settings.min_train_samples}.")
        small = [k for k, c in counts.items() if c < settings.min_class_samples]
        if small:
            blockers.append(f"Too few samples for {', '.join(small)} (need {settings.min_class_samples} per class).")
        current = registry.active()
        cur_f1 = (current or {}).get("metrics", {}).get("f1Macro") if current else None
        if isinstance(cur_f1, (int, float)) and f1 < cur_f1:
            blockers.append(f"f1Macro {f1:.3f} is worse than the active model {current['version']} ({cur_f1:.3f}).")
    if blockers:
        return "candidate", " ".join(blockers)
    return "active", "Passed the promotion gate." if activate is None else "Activated on request."


# ---- CLI -------------------------------------------------------------------------------------------------------

def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Train a fit model and register it in fit_model_versions.")
    parser.add_argument("--source", choices=["production", "synthetic"], default="production")
    parser.add_argument("--samples", type=int, default=None, help="synthetic rows (default 4000)")
    parser.add_argument("--algorithm", choices=["lightgbm", "xgboost"], default=None)
    parser.add_argument("--activate", action="store_true", help="activate unless rejected (skips sample-size gates)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    from .runner import run_locked

    try:
        result = run_locked(lambda: train(args.source, args.samples, True if args.activate else None, args.algorithm))
    except TrainingError as exc:
        print(f"Training skipped: {exc}", file=sys.stderr)
        return 2
    if result is None:
        print("Another training run holds the lock; try again later.", file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
