"""HTTP client for the FashionVerse AI microservice (AI_SERVICE_URL).

Every call returns None when the service is not configured, unreachable, times out, answers with an
error, or its circuit is open — callers then use their fallback. A small circuit breaker (state in
Redis, so all API workers share it) stops hammering a dead service: after `FAILURE_THRESHOLD`
consecutive failures the circuit opens for an exponentially growing cool-down (capped).

Auth: when settings.AI_SERVICE_TOKEN is set it is sent as the `X-AI-Token` header.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.logging import get_logger
from app.core.redis import get_redis

log = get_logger(__name__)

FAILURE_THRESHOLD = 3
BASE_COOLDOWN_SECONDS = 15
MAX_COOLDOWN_SECONDS = 300

# Tests inject an httpx.MockTransport here; production uses the default network transport.
_transport: httpx.AsyncBaseTransport | None = None


def set_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    global _transport
    _transport = transport


def build_client(base_url: str, timeout: float, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(timeout, connect=min(5.0, timeout)),
                             headers=headers or {}, transport=_transport)


class CircuitBreaker:
    """Consecutive-failure circuit breaker with exponential cool-down, state shared via Redis.

    Redis problems never block calls (fail open)."""

    def __init__(self, name: str) -> None:
        self.name = name

    @property
    def _fail_key(self) -> str:
        return f"ai:cb:{self.name}:failures"

    @property
    def _open_key(self) -> str:
        return f"ai:cb:{self.name}:open_until"

    async def is_open(self) -> bool:
        try:
            until = await get_redis().get(self._open_key)
        except RedisError:
            return False
        return until is not None and float(until) > time.time()

    async def record_success(self) -> None:
        try:
            await get_redis().delete(self._fail_key, self._open_key)
        except RedisError:
            pass

    async def record_failure(self) -> None:
        try:
            r = get_redis()
            failures = int(await r.incr(self._fail_key))
            await r.expire(self._fail_key, MAX_COOLDOWN_SECONDS * 2)
            if failures >= FAILURE_THRESHOLD:
                cooldown = min(MAX_COOLDOWN_SECONDS, BASE_COOLDOWN_SECONDS * 2 ** (failures - FAILURE_THRESHOLD))
                await r.set(self._open_key, str(time.time() + cooldown), ex=int(cooldown) + 1)
                log.warning("ai_circuit_open", service=self.name, failures=failures, cooldown=cooldown)
        except RedisError:
            pass


breaker = CircuitBreaker("ai_service")


@dataclass
class AIResponse:
    status_code: int
    content: bytes
    content_type: str
    latency_ms: int

    def json(self) -> Any:
        import json

        return json.loads(self.content)


def is_configured() -> bool:
    return bool(settings.AI_SERVICE_URL)


def _headers() -> dict[str, str]:
    token = settings.AI_SERVICE_TOKEN
    return {"X-AI-Token": token} if token else {}


async def request(
    method: str, path: str, *, json: Any = None, files: dict[str, tuple[str, bytes, str]] | None = None,
    data: dict[str, str] | None = None, timeout_s: float | None = None,
) -> AIResponse | None:
    """Raw call. None on any unavailability; non-2xx responses also return None (logged).

    Only transport errors, timeouts and 5xx (other than 501/503 which mean "feature not available on
    the service") count towards opening the circuit."""
    if not is_configured() or await breaker.is_open():
        return None
    started = time.perf_counter()
    try:
        async with build_client(settings.AI_SERVICE_URL, timeout_s or settings.AI_SERVICE_TIMEOUT_SECONDS,
                                _headers()) as client:
            resp = await client.request(method, path, json=json, files=files, data=data)
    except (httpx.HTTPError, OSError) as exc:
        log.warning("ai_service_unreachable", path=path, error=type(exc).__name__)
        await breaker.record_failure()
        return None
    latency = int((time.perf_counter() - started) * 1000)
    if resp.status_code >= 500 and resp.status_code not in (501, 503):
        log.warning("ai_service_error", path=path, status=resp.status_code)
        await breaker.record_failure()
        return None
    await breaker.record_success()
    if resp.status_code >= 300:
        log.info("ai_service_rejected", path=path, status=resp.status_code, body=resp.text[:300])
        return None
    return AIResponse(resp.status_code, resp.content, resp.headers.get("content-type", ""), latency)


async def post_image(path: str, image: bytes, *, fields: dict[str, str] | None = None,
                     timeout_s: float | None = None) -> dict[str, Any] | None:
    """POST an image as multipart `file`, expect a JSON object back."""
    resp = await request("POST", path, files={"file": ("image", image, "application/octet-stream")}, data=fields,
                         timeout_s=timeout_s)
    if resp is None:
        return None
    try:
        body = resp.json()
    except ValueError:
        log.warning("ai_service_bad_json", path=path)
        return None
    if not isinstance(body, dict):
        return None
    body.setdefault("_latency_ms", resp.latency_ms)
    return body


async def post_json(path: str, payload: dict[str, Any], *, timeout_s: float | None = None) -> dict[str, Any] | None:
    resp = await request("POST", path, json=payload, timeout_s=timeout_s)
    if resp is None:
        return None
    try:
        body = resp.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


async def post_files_for_image(path: str, files: dict[str, tuple[str, bytes, str]], *,
                               fields: dict[str, str] | None = None, timeout_s: float | None = None) -> bytes | None:
    """POST multipart, expect image bytes back (e.g. background removal, try-on)."""
    resp = await request("POST", path, files=files, data=fields, timeout_s=timeout_s)
    if resp is None or not resp.content_type.startswith("image/") or not resp.content:
        return None
    return resp.content


async def health() -> dict[str, Any] | None:
    resp = await request("GET", "/health", timeout_s=5.0)
    if resp is None:
        return None
    try:
        body = resp.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None
