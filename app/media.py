"""Menu photos: checked and resized here, stored in Azure Blob Storage (a local folder in dev and tests).

Photos never go in the database: it only records which stored photo belongs to which item
(CatalogItemPhoto). The blob container is private; the app reads and writes it with its managed
identity (no storage keys) and serves photos at /media/<key>. Keys are random, so they can't be guessed.
"""

import io
import logging
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
FULL_SIZE = 1200  # longest side, pixels: sharp on a phone, small enough for WhatsApp
THUMB_SIZE = 320
ACCEPTED_FORMATS = ("JPEG", "PNG", "WEBP")
KEY_PATTERN = re.compile(r"^items/\d+/[A-Za-z0-9_-]{8,40}(-thumb)?\.jpg$")
Image.MAX_IMAGE_PIXELS = 40_000_000  # refuse "decompression bomb" files


class PhotoError(ValueError):
    """A photo the owner should fix (wrong type, too big, unreadable)."""


@dataclass
class ProcessedPhoto:
    full: bytes
    thumb: bytes
    width: int
    height: int


def _resized(img: Image.Image, size: int) -> Image.Image:
    copy = img.copy()
    copy.thumbnail((size, size), Image.Resampling.LANCZOS)
    return copy


def _jpeg(img: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)  # no EXIF: location etc. dropped
    return out.getvalue()


def process_photo(data: bytes) -> ProcessedPhoto:
    """Upright, RGB, resized JPEGs with all metadata removed (phone photos carry GPS location)."""
    if not data:
        raise PhotoError("Choose a photo to upload.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise PhotoError("That photo is over 10 MB. Try a smaller one, or a screenshot of it.")
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.format not in ACCEPTED_FORMATS:
                raise PhotoError("Use a JPEG, PNG or WebP photo.")
            opened.load()
            img = ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise PhotoError("That file isn't a photo we can read. Use a JPEG, PNG or WebP photo.") from exc
    full = _resized(img, FULL_SIZE)
    return ProcessedPhoto(_jpeg(full, 82), _jpeg(_resized(img, THUMB_SIZE), 78), full.width, full.height)


def new_keys(business_id: int) -> tuple[str, str]:
    token = secrets.token_urlsafe(12)
    return f"items/{business_id}/{token}.jpg", f"items/{business_id}/{token}-thumb.jpg"


class MediaStore(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get(self, key: str) -> bytes | None: ...
    async def delete(self, key: str) -> None: ...


class LocalMediaStore:
    """A folder on disk: for local development and tests only (a container's disk doesn't last)."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / key

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async def get(self, key: str) -> bytes | None:
        path = self._path(key)
        return path.read_bytes() if path.is_file() else None

    async def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class AzureBlobMediaStore:
    """Azure Blob Storage over its REST API, signed in with the Container App's managed identity."""

    API_VERSION = "2023-11-03"
    RESOURCE = "https://storage.azure.com/"

    def __init__(self, http: httpx.AsyncClient, account_url: str, container: str, *, client_id: str = "",
                 identity_endpoint: str = "", identity_header: str = "") -> None:
        self._http = http
        self._base = f"{account_url.rstrip('/')}/{container}"
        self._client_id = client_id
        self._identity_endpoint = identity_endpoint
        self._identity_header = identity_header
        self._token = ""
        self._token_expires = 0.0

    async def _bearer(self) -> str:
        if self._token and time.time() < self._token_expires - 300:
            return self._token
        if not self._identity_endpoint:
            raise RuntimeError("No managed identity available for photo storage")
        params = {"resource": self.RESOURCE, "api-version": "2019-08-01"}
        if self._client_id:
            params["client_id"] = self._client_id
        resp = await self._http.get(self._identity_endpoint, params=params,
                                    headers={"X-IDENTITY-HEADER": self._identity_header}, timeout=10.0)
        resp.raise_for_status()
        body = resp.json()
        self._token = body["access_token"]
        self._token_expires = float(body.get("expires_on") or time.time() + 3600)
        return self._token

    async def _headers(self, extra: dict | None = None) -> dict:
        return {"Authorization": f"Bearer {await self._bearer()}", "x-ms-version": self.API_VERSION, **(extra or {})}

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        resp = await self._http.put(f"{self._base}/{key}", content=data, timeout=30.0, headers=await self._headers({
            "x-ms-blob-type": "BlockBlob", "Content-Type": content_type,
            "x-ms-blob-content-type": content_type,
            "x-ms-blob-cache-control": "public, max-age=31536000, immutable",
        }))
        if resp.status_code >= 300:
            log.error("Photo upload failed: %s %s", resp.status_code, resp.text[:200])
            resp.raise_for_status()

    async def get(self, key: str) -> bytes | None:
        resp = await self._http.get(f"{self._base}/{key}", headers=await self._headers(), timeout=30.0)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.content

    async def delete(self, key: str) -> None:
        resp = await self._http.delete(f"{self._base}/{key}", headers=await self._headers(), timeout=30.0)
        if resp.status_code not in (200, 202, 404):
            resp.raise_for_status()


def build_media_store(settings, http: httpx.AsyncClient) -> MediaStore:
    import os
    if settings.media_storage_url:
        return AzureBlobMediaStore(
            http, settings.media_storage_url, settings.media_container, client_id=settings.azure_client_id,
            identity_endpoint=os.environ.get("IDENTITY_ENDPOINT", ""),
            identity_header=os.environ.get("IDENTITY_HEADER", ""),
        )
    return LocalMediaStore(settings.media_dir)


async def delete_quietly(store: MediaStore, keys: list[str]) -> None:
    """Photos no longer used; a failure only leaves an unused file behind."""
    for key in keys:
        try:
            await store.delete(key)
        except Exception:  # noqa: BLE001
            log.warning("Couldn't delete an unused photo (%s)", key.rsplit("/", 1)[-1])
