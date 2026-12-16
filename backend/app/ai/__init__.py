"""AI platform building blocks: remote model clients with graceful fallbacks, the rule-based stylist,
image heuristics, embeddings and vector search.

Shared helpers for reading tables owned by other (optional) modules and for loading/validating images.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

import httpx
from fastapi import UploadFile
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequest
from app.integrations import storage

MAX_REMOTE_IMAGE_BYTES = 15 * 1024 * 1024


async def table_exists(session: AsyncSession, table: str) -> bool:
    """True if `public.<table>` exists. Cross-module features degrade gracefully when it does not."""
    return (await session.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{table}"})).scalar_one()


async def columns_of(session: AsyncSession, table: str) -> set[str]:
    rows = await session.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = :t"),
        {"t": table},
    )
    return {r[0] for r in rows}


def validate_image_bytes(data: bytes) -> bytes:
    """Decode-validate (JPEG/PNG/WEBP), strip metadata and re-encode. Raises BadRequest."""
    clean, _mime, _w, _h = storage._sanitise_image(data)
    return clean


async def read_upload_image(upload: UploadFile) -> bytes:
    """Read an uploaded image with the platform size limit and validate it by decoding."""
    raw = await storage._read_limited(upload, settings.MAX_UPLOAD_BYTES)
    return await asyncio.to_thread(validate_image_bytes, raw)


def _storage_key_from_url(url: str) -> str | None:
    base = storage.public_url("").rstrip("/") + "/"
    return url[len(base):] if url.startswith(base) else None


def _is_public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast:
            return False
    return True


async def load_image(*, key: str | None = None, url: str | None = None) -> bytes | None:
    """Image bytes from our storage (by key, or by a URL pointing at our storage) or a public http(s) URL.

    Remote fetches refuse private/loopback hosts (SSRF), do not follow redirects and are size-capped.
    Returns None when the image cannot be obtained.
    """
    try:
        if key:
            return await storage.read_bytes(key)
        if not url:
            return None
        own_key = _storage_key_from_url(url)
        if own_key:
            return await storage.read_bytes(own_key)
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None
        if not await asyncio.to_thread(_is_public_host, parsed.hostname):
            return None
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            async with client.stream("GET", url) as resp:
                if resp.status_code != 200:
                    return None
                chunks: list[bytes] = []
                size = 0
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_REMOTE_IMAGE_BYTES:
                        return None
                    chunks.append(chunk)
                return b"".join(chunks)
    except (OSError, httpx.HTTPError, BadRequest):
        return None
    except Exception:  # storage backends raise provider-specific errors (e.g. botocore)
        return None
