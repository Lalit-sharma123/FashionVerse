"""Settings, read from the environment once at import time (see README for the full table)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _cpu_count() -> int:
    try:
        return max(1, len(os.sched_getaffinity(0)))  # respects container CPU pinning
    except AttributeError:  # not Linux
        return max(1, os.cpu_count() or 1)


def _threads(name: str, default: int) -> int:
    """A thread count between 1 and the number of CPUs available to this process."""
    return max(1, min(_int(name, default), _cpu_count()))


def _choice(name: str, allowed: tuple[str, ...], default: str) -> str:
    value = (os.environ.get(name) or default).strip().lower()
    return value if value in allowed else default


@dataclass
class Settings:
    database_url: str = field(
        default_factory=lambda: os.environ.get(
            "DATABASE_URL", "postgres://fashionverse:fashionverse@localhost:5432/fashionverse_web"
        )
    )
    token: str = field(default_factory=lambda: os.environ.get("FIT_ENGINE_TOKEN", ""))
    model_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get("FIT_MODEL_DIR", str(Path(__file__).resolve().parent.parent / "models"))
        )
    )
    db_pool_max: int = field(default_factory=lambda: _int("FIT_DB_POOL_MAX", 5))

    # Training and promotion
    algorithm: str = field(default_factory=lambda: os.environ.get("FIT_ALGORITHM", "lightgbm").lower())
    min_train_samples: int = field(default_factory=lambda: _int("FIT_MIN_TRAIN_SAMPLES", 300))
    min_class_samples: int = field(default_factory=lambda: _int("FIT_MIN_CLASS_SAMPLES", 20))
    min_f1: float = field(default_factory=lambda: _float("FIT_MIN_F1", 0.6))
    include_unverified: bool = field(default_factory=lambda: _bool("FIT_TRAIN_INCLUDE_UNVERIFIED", False))
    allow_synthetic_activation: bool = field(
        default_factory=lambda: _bool("FIT_ALLOW_SYNTHETIC_ACTIVATION", False)
    )

    # Periodic retraining
    retrain_enabled: bool = field(default_factory=lambda: _bool("FIT_RETRAIN_ENABLED", True))
    retrain_interval_hours: float = field(default_factory=lambda: _float("FIT_RETRAIN_INTERVAL_HOURS", 24))
    retrain_min_new: int = field(default_factory=lambda: _int("FIT_RETRAIN_MIN_NEW", 50))

    # CPU execution. Everything runs on the CPU (no GPU code paths). Training uses FIT_TRAIN_THREADS
    # (default 4; 4-8 is the intended range), capped at the machine's CPU count. Each prediction uses
    # FIT_PREDICT_THREADS (default 1) so many concurrent requests do not oversubscribe the CPU.
    train_threads: int = field(default_factory=lambda: _threads("FIT_TRAIN_THREADS", 4))
    predict_threads: int = field(default_factory=lambda: _threads("FIT_PREDICT_THREADS", 1))
    # Memory: at most this many (most recent) labelled rows are used for one training run.
    max_train_rows: int = field(default_factory=lambda: max(1000, _int("FIT_MAX_TRAIN_ROWS", 200_000)))

    # Background jobs. "celery" (default, used in Docker): training and scheduled retraining run in a Celery
    # worker via Redis, never in the API process. "thread": in-process background thread, for local development
    # and tests without Redis.
    task_backend: str = field(default_factory=lambda: _choice("FIT_TASK_BACKEND", ("celery", "thread"), "celery"))
    broker_url: str = field(default_factory=lambda: os.environ.get("FIT_CELERY_BROKER_URL", "redis://localhost:6379/5"))
    train_time_limit: int = field(default_factory=lambda: max(60, _int("FIT_TRAIN_TIME_LIMIT", 3600)))

    # Serving
    model_refresh_seconds: float = field(default_factory=lambda: _float("FIT_MODEL_REFRESH_SECONDS", 15))
    low_confidence: float = field(default_factory=lambda: _float("FIT_LOW_CONFIDENCE", 0.5))


settings = Settings()
