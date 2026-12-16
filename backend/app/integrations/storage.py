"""Media storage: local disk for development, S3-compatible object storage for staging/production."""

from __future__ import annotations

import asyncio
import io
import mimetypes
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from app.core.config import settings
from app.core.exceptions import BadRequest

# Keys under these prefixes hold private data (KYC documents, try-on person photos). They are written to a
# separate private location (local dir outside the /media mount, or a private S3 bucket) and never get a
# public URL; services stream them to authorised users via read_bytes().
PRIVATE_PREFIXES = ("verification-docs/", "private/")

IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
VIDEO_TYPES = {"video/mp4": "mp4", "video/quicktime": "mov", "video/webm": "webm"}


@dataclass
class StoredFile:
    key: str
    url: str
    content_type: str
    size: int
    width: int | None = None
    height: int | None = None


def is_private(key: str) -> bool:
    return key.startswith(PRIVATE_PREFIXES)


def _local_root(key: str) -> Path:
    return Path(settings.STORAGE_LOCAL_PRIVATE_DIR if is_private(key) else settings.STORAGE_LOCAL_DIR)


def _bucket(key: str) -> str:
    return settings.STORAGE_PRIVATE_BUCKET if is_private(key) else settings.STORAGE_BUCKET


def public_url(key: str) -> str:
    if is_private(key):
        return ""  # private objects are never publicly addressable
    if settings.CDN_BASE_URL:
        return f"{settings.CDN_BASE_URL.rstrip('/')}/{key}"
    if settings.STORAGE_PROVIDER == "s3":
        endpoint = settings.STORAGE_ENDPOINT.rstrip("/") or f"https://s3.{settings.STORAGE_REGION}.amazonaws.com"
        return f"{endpoint}/{settings.STORAGE_BUCKET}/{key}"
    return f"{settings.PUBLIC_BASE_URL.rstrip('/')}/media/{key}"


async def _put(key: str, data: bytes, content_type: str) -> None:
    if settings.STORAGE_PROVIDER == "s3":
        import boto3

        def _upload() -> None:
            client = boto3.client(
                "s3",
                endpoint_url=settings.STORAGE_ENDPOINT or None,
                region_name=settings.STORAGE_REGION,
                aws_access_key_id=settings.STORAGE_ACCESS_KEY or None,
                aws_secret_access_key=settings.STORAGE_SECRET_KEY or None,
            )
            cache = "private, no-store" if is_private(key) else "public, max-age=31536000, immutable"
            client.put_object(Bucket=_bucket(key), Key=key, Body=data, ContentType=content_type, CacheControl=cache)

        await asyncio.to_thread(_upload)
    else:
        path = _local_root(key) / key
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)


async def read_bytes(key: str) -> bytes:
    if settings.STORAGE_PROVIDER == "s3":
        import boto3

        def _get() -> bytes:
            client = boto3.client(
                "s3", endpoint_url=settings.STORAGE_ENDPOINT or None, region_name=settings.STORAGE_REGION,
                aws_access_key_id=settings.STORAGE_ACCESS_KEY or None,
                aws_secret_access_key=settings.STORAGE_SECRET_KEY or None,
            )
            return client.get_object(Bucket=_bucket(key), Key=key)["Body"].read()

        return await asyncio.to_thread(_get)
    return await asyncio.to_thread((_local_root(key) / key).read_bytes)


async def delete(key: str) -> None:
    if settings.STORAGE_PROVIDER == "s3":
        import boto3

        def _del() -> None:
            boto3.client(
                "s3", endpoint_url=settings.STORAGE_ENDPOINT or None, region_name=settings.STORAGE_REGION,
                aws_access_key_id=settings.STORAGE_ACCESS_KEY or None,
                aws_secret_access_key=settings.STORAGE_SECRET_KEY or None,
            ).delete_object(Bucket=_bucket(key), Key=key)

        await asyncio.to_thread(_del)
    else:
        (_local_root(key) / key).unlink(missing_ok=True)


async def _read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise BadRequest(f"File too large (max {max_bytes // (1024 * 1024)} MB)", code="file_too_large")
    if not data:
        raise BadRequest("Empty file")
    return data


def _sanitise_image(data: bytes) -> tuple[bytes, str, int, int]:
    """Validate by decoding, strip EXIF/GPS metadata, and re-encode. Returns (bytes, mime, w, h)."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise BadRequest("File is not a valid image", code="invalid_image") from exc
    fmt = (img.format or "").upper()
    if fmt not in ("JPEG", "PNG", "WEBP"):
        raise BadRequest("Only JPEG, PNG and WEBP images are allowed", code="invalid_image")
    if max(img.size) > 6000:
        img.thumbnail((6000, 6000))
    out = io.BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
        mime = "image/jpeg"
    elif fmt == "PNG":
        img.save(out, "PNG", optimize=True)
        mime = "image/png"
    else:
        img.save(out, "WEBP", quality=90)
        mime = "image/webp"
    return out.getvalue(), mime, img.width, img.height


async def save_image(upload: UploadFile, *, folder: str, owner_id: int) -> StoredFile:
    raw = await _read_limited(upload, settings.MAX_UPLOAD_BYTES)
    data, mime, w, h = await asyncio.to_thread(_sanitise_image, raw)
    key = f"{folder}/{owner_id}/{uuid.uuid4().hex}.{IMAGE_TYPES[mime]}"
    await _put(key, data, mime)
    return StoredFile(key=key, url=public_url(key), content_type=mime, size=len(data), width=w, height=h)


async def save_bytes_image(data: bytes, *, folder: str, owner_id: int) -> StoredFile:
    clean, mime, w, h = await asyncio.to_thread(_sanitise_image, data)
    key = f"{folder}/{owner_id}/{uuid.uuid4().hex}.{IMAGE_TYPES[mime]}"
    await _put(key, clean, mime)
    return StoredFile(key=key, url=public_url(key), content_type=mime, size=len(clean), width=w, height=h)


_VIDEO_SIGNATURES = (b"ftyp", b"\x1a\x45\xdf\xa3")


async def save_video(upload: UploadFile, *, folder: str, owner_id: int) -> StoredFile:
    content_type = upload.content_type or mimetypes.guess_type(upload.filename or "")[0] or ""
    if content_type not in VIDEO_TYPES:
        raise BadRequest("Only MP4, MOV and WEBM videos are allowed", code="invalid_video")
    data = await _read_limited(upload, settings.MAX_VIDEO_UPLOAD_BYTES)
    if not any(sig in data[:64] for sig in _VIDEO_SIGNATURES):
        raise BadRequest("File is not a valid video", code="invalid_video")
    key = f"{folder}/{owner_id}/{uuid.uuid4().hex}.{VIDEO_TYPES[content_type]}"
    await _put(key, data, content_type)
    return StoredFile(key=key, url=public_url(key), content_type=content_type, size=len(data))


async def save_upload(upload: UploadFile, *, folder: str, owner_id: int) -> StoredFile:
    ct = upload.content_type or ""
    if ct.startswith("video/"):
        return await save_video(upload, folder=folder, owner_id=owner_id)
    return await save_image(upload, folder=folder, owner_id=owner_id)
