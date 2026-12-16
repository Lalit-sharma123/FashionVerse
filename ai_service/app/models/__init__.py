"""Lazily-loaded model wrappers. Each raises `ModelUnavailable` when its optional dependencies, weights or
configuration are missing, so only that endpoint answers 503 while the rest of the service keeps working."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class ModelUnavailable(RuntimeError):
    """The model cannot be used (missing package, weights, configuration or out of memory)."""


class NotConfigured(ModelUnavailable):
    """The feature needs explicit configuration (e.g. a try-on backend) — the API answers 501."""


def device() -> str:
    """`AI_DEVICE` (cpu / cuda / cuda:1 / mps) or the best available."""
    wanted = os.environ.get("AI_DEVICE", "").strip()
    if wanted:
        return wanted
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            return "mps"
    except ImportError:
        pass
    return "cpu"


class LazyModel(Generic[T]):
    """Thread-safe load-once holder. A failed load is remembered (with its reason) and retried only
    after `retry_after_failures` calls, so a missing dependency doesn't cost a load attempt per request."""

    def __init__(self, name: str, loader: Callable[[], T], retry_every: int = 50) -> None:
        self.name = name
        self._loader = loader
        self._lock = threading.Lock()
        self._value: T | None = None
        self._error: str | None = None
        self._calls_since_failure = 0
        self._retry_every = retry_every

    @property
    def loaded(self) -> bool:
        return self._value is not None

    @property
    def error(self) -> str | None:
        return self._error

    def get(self) -> T:
        if self._value is not None:
            return self._value
        with self._lock:
            if self._value is not None:
                return self._value
            if self._error is not None:
                self._calls_since_failure += 1
                if self._calls_since_failure < self._retry_every:
                    raise ModelUnavailable(self._error)
            try:
                self._value = self._loader()
                self._error = None
            except NotConfigured:
                raise
            except ModelUnavailable as exc:
                self._error, self._calls_since_failure = str(exc), 0
                raise
            except ImportError as exc:
                self._error, self._calls_since_failure = f"{self.name}: missing dependency ({exc.name})", 0
                raise ModelUnavailable(self._error) from exc
            except Exception as exc:  # weights download/load failures, OOM...
                self._error, self._calls_since_failure = f"{self.name}: failed to load ({type(exc).__name__}: {exc})", 0
                raise ModelUnavailable(self._error) from exc
            return self._value

    def status(self) -> dict[str, Any]:
        return {"loaded": self.loaded, "error": self._error}
