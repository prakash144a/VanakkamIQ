"""Menu photos from the menu JSON file: "photo" (a link to a freely licensed image, with "photo_credit")
or "photo_prompt" (an AI-generated image). After the owner confirms the upload, each one is downloaded
or generated in the background, checked and resized like any upload (app/media.py: 1200 px + 320 px,
metadata removed) and attached to its item. A failure skips that item; the rest carry on.
"""

import asyncio
import base64
import logging
from dataclasses import dataclass

import httpx
from sqlalchemy import func, select

from app.db.models import CatalogItem, CatalogItemPhoto
from app.media import MAX_UPLOAD_BYTES, PhotoError, delete_quietly, new_keys, process_photo
from app.onboarding.menu_import import ParsedCategory

log = logging.getLogger(__name__)

AI_CREDIT = "AI-generated image"
USER_AGENT = "VanakkamIQ-menu-photos/1.0 (+https://vanakkamiq.nativemindsai.com)"


@dataclass
class PhotoJob:
    name: str
    external_id: str | None
    url: str | None
    credit: str | None
    prompt: str | None


def photo_jobs(catalog: list[ParsedCategory], own_media: str) -> list[PhotoJob]:
    """Photos to fetch or make. A link to one of our own photos (from a downloaded file) is already in place."""
    jobs = []
    for section in catalog:
        for item in section.items:
            url = item.photo_url if item.photo_url and not (own_media and item.photo_url.startswith(own_media)) else None
            if url or (item.photo_prompt and not item.photo_url):
                jobs.append(PhotoJob(item.name, item.external_id, url, item.photo_credit, item.photo_prompt))
    return jobs


async def _download(http: httpx.AsyncClient, url: str) -> bytes:
    async with http.stream("GET", url, follow_redirects=True, timeout=30.0, headers={"User-Agent": USER_AGENT}) as resp:
        resp.raise_for_status()
        data = bytearray()
        async for chunk in resp.aiter_bytes():
            data.extend(chunk)
            if len(data) > MAX_UPLOAD_BYTES:
                raise PhotoError("over 10 MB")
    return bytes(data)


async def _generate(http: httpx.AsyncClient, settings, prompt: str) -> bytes:
    resp = await http.post(f"{settings.openai_base_url.rstrip('/')}/images/generations", timeout=120.0,
                           headers={"Authorization": f"Bearer {settings.openai_api_key}"}, json={
        "model": settings.openai_image_model, "n": 1, "size": "1024x1024", "quality": settings.openai_image_quality,
        "output_format": "jpeg", "output_compression": 85,
        "prompt": (f"A realistic, appetizing restaurant food photograph of {prompt}. Plated simply, natural light, "
                   "plain background, no text, no people, no logos."),
    })
    if resp.status_code >= 300:
        try:
            reason = resp.json().get("error", {}).get("message", "")
        except ValueError:
            reason = resp.text[:200]
        raise PhotoError(f"image generation refused ({resp.status_code}): {reason}")
    return base64.b64decode(resp.json()["data"][0]["b64_json"])


async def run_photo_jobs(services, business_id: int, jobs: list[PhotoJob]) -> dict:
    """Fetch or make each photo and attach it. Returns counts for the log (and tests)."""
    done = {"added": 0, "failed": 0}
    store, http, settings = services.media, services.http, services.settings
    for job in jobs:
        try:
            raw = await _download(http, job.url) if job.url else await _generate(http, settings, job.prompt)
            photo = process_photo(raw)
            key, thumb_key = new_keys(business_id)
            await store.put(key, photo.full, "image/jpeg")
            await store.put(thumb_key, photo.thumb, "image/jpeg")
        except PhotoError as exc:
            log.warning("Menu photo for %r not added: %s", job.name, exc)
            done["failed"] += 1
            continue
        except Exception:  # noqa: BLE001 - one bad photo never stops the others
            log.warning("Menu photo for %r not added", job.name, exc_info=True)
            done["failed"] += 1
            continue
        async with services.session_factory() as db:
            query = select(CatalogItem).where(CatalogItem.business_id == business_id)
            item = None
            if job.external_id:
                item = await db.scalar(query.where(CatalogItem.external_id == job.external_id))
            item = item or await db.scalar(query.where(func.lower(CatalogItem.name) == job.name.lower()))
            if item is None:
                await delete_quietly(store, [key, thumb_key])
                done["failed"] += 1
                continue
            old = [k for p in item.photos for k in (p.key, p.thumb_key)]
            item.photos = [CatalogItemPhoto(business_id=business_id, key=key, thumb_key=thumb_key, width=photo.width,
                                            height=photo.height, position=0,
                                            credit=(job.credit or (AI_CREDIT if job.prompt and not job.url else None)))]
            await db.commit()
        await delete_quietly(store, old)
        done["added"] += 1
    log.info("Menu photos for business %s: %s added, %s failed", business_id, done["added"], done["failed"])
    return done


def start_photo_jobs(app, services, business_id: int, jobs: list[PhotoJob]) -> None:
    """In the background, so the owner isn't kept waiting (AI images take a few seconds each)."""
    tasks = app.state.__dict__.setdefault("photo_tasks", set())
    task = asyncio.create_task(run_photo_jobs(services, business_id, jobs))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
