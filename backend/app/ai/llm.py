"""Chat client for self-hosted open-source LLMs.

Two backends, chosen by configuration:
  * OpenAI-compatible `/chat/completions` (vLLM, SGLang, llama.cpp, Ollama /v1, ...) when LLM_BASE_URL is set,
    e.g. gpt-oss-120b or Qwen on your own GPU server;
  * otherwise Ollama's native `/api/chat` when OLLAMA_BASE_URL is set.
Returns None when nothing is configured, the server is down, times out, or answers with something unusable;
callers then fall back to the rule-based stylist.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.ai.client import CircuitBreaker, build_client
from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

breaker = CircuitBreaker("ollama")
MAX_REPLY_CHARS = 6000


@dataclass
class LLMReply:
    content: str
    model: str
    latency_ms: int


def _openai_compatible() -> bool:
    return bool(settings.LLM_BASE_URL and settings.LLM_MODEL)


def provider_name() -> str:
    """Value recorded in ai_requests.provider for replies from this client."""
    return "llm" if _openai_compatible() else "ollama"


def is_configured() -> bool:
    return _openai_compatible() or bool(settings.OLLAMA_BASE_URL and settings.OLLAMA_MODEL)


async def _chat_openai(messages: list[dict[str, str]], *, temperature: float, max_tokens: int, json_mode: bool,
                       timeout_s: float | None) -> LLMReply | None:
    payload: dict[str, Any] = {
        "model": settings.LLM_MODEL,
        "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        "temperature": temperature,
        # Reasoning models (gpt-oss) spend tokens thinking before they answer; leave room for both.
        "max_tokens": max_tokens * 4 if settings.LLM_REASONING_EFFORT else max_tokens,
    }
    if settings.LLM_REASONING_EFFORT:
        payload["reasoning_effort"] = settings.LLM_REASONING_EFFORT
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {settings.LLM_API_KEY}"} if settings.LLM_API_KEY else None
    started = time.perf_counter()
    try:
        async with build_client(settings.LLM_BASE_URL.rstrip("/") + "/",
                                timeout_s or max(settings.AI_SERVICE_TIMEOUT_SECONDS, 60.0), headers) as client:
            resp = await client.post("chat/completions", json=payload)
            if resp.status_code in (400, 422) and json_mode:  # server without JSON mode: ask in the prompt instead
                payload.pop("response_format")
                payload["messages"][0]["content"] += "\n\nRespond with a single JSON object only."
                resp = await client.post("chat/completions", json=payload)
    except (httpx.HTTPError, OSError) as exc:
        log.warning("llm_unreachable", error=type(exc).__name__)
        await breaker.record_failure()
        return None
    if resp.status_code >= 500:
        await breaker.record_failure()
        return None
    await breaker.record_success()
    if resp.status_code != 200:
        log.info("llm_rejected", status=resp.status_code, body=resp.text[:300])
        return None
    try:
        body = resp.json()
        content = body["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    if not isinstance(content, str) or not content.strip():
        return None
    return LLMReply(content=content.strip()[:MAX_REPLY_CHARS], model=str(body.get("model") or settings.LLM_MODEL),
                    latency_ms=int((time.perf_counter() - started) * 1000))


async def chat(messages: list[dict[str, str]], *, temperature: float = 0.5, max_tokens: int = 700,
               json_mode: bool = False, timeout_s: float | None = None) -> LLMReply | None:
    if not is_configured() or await breaker.is_open():
        return None
    if _openai_compatible():
        return await _chat_openai(messages, temperature=temperature, max_tokens=max_tokens, json_mode=json_mode,
                                  timeout_s=timeout_s)
    payload: dict[str, Any] = {
        "model": settings.OLLAMA_MODEL,
        "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        "stream": False,
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }
    if json_mode:
        payload["format"] = "json"
    started = time.perf_counter()
    try:
        async with build_client(settings.OLLAMA_BASE_URL, timeout_s or max(settings.AI_SERVICE_TIMEOUT_SECONDS, 60.0)
                                ) as client:
            resp = await client.post("/api/chat", json=payload)
    except (httpx.HTTPError, OSError) as exc:
        log.warning("ollama_unreachable", error=type(exc).__name__)
        await breaker.record_failure()
        return None
    if resp.status_code >= 500:
        await breaker.record_failure()
        return None
    await breaker.record_success()
    if resp.status_code != 200:
        log.info("ollama_rejected", status=resp.status_code, body=resp.text[:300])
        return None
    try:
        body = resp.json()
    except ValueError:
        return None
    message = body.get("message") if isinstance(body, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        return None
    return LLMReply(content=content.strip()[:MAX_REPLY_CHARS], model=str(body.get("model") or settings.OLLAMA_MODEL),
                    latency_ms=int((time.perf_counter() - started) * 1000))


async def chat_json(messages: list[dict[str, str]], **kwargs: Any) -> tuple[dict[str, Any], LLMReply] | None:
    """Chat in JSON mode and parse the object; None if unavailable or the reply is not a JSON object."""
    reply = await chat(messages, json_mode=True, **kwargs)
    if reply is None:
        return None
    text = reply.content.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        data = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        try:
            data = json.loads(text[start:end + 1]) if 0 <= start < end else None
        except ValueError:
            data = None
        if data is None:
            log.info("llm_bad_json")
            return None
    return (data, reply) if isinstance(data, dict) else None
