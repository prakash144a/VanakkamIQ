"""GET /media/<key>: menu photos, read from blob storage through the app (the container is private)."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from app.media import KEY_PATTERN

router = APIRouter()


@router.get("/media/{key:path}")
async def media(request: Request, key: str) -> Response:
    if not KEY_PATTERN.match(key):
        raise HTTPException(status_code=404)
    data = await request.app.state.services.media.get(key)
    if data is None:
        raise HTTPException(status_code=404)
    # Keys are never reused, so browsers and WhatsApp can keep a photo forever.
    return Response(data, media_type="image/jpeg", headers={
        "Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})
