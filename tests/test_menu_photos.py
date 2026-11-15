"""Menu photos: resized and cleaned, stored outside the database, one per item for now."""

import asyncio
import io

import httpx
import respx
from PIL import Image
from sqlalchemy import select

from app.db.models import CatalogItem, CatalogItemPhoto
from app.media import AzureBlobMediaStore, PhotoError, process_photo
from app.onboarding.menu_import import ParsedCategory, ParsedItem
from app.onboarding.service import replace_catalog
from tests.test_dashboard import _all, client, csrf_from, sign_in  # noqa: F401 - client is a fixture


def photo_bytes(fmt="JPEG", size=(2400, 1600), exif_make: str | None = None) -> bytes:
    out = io.BytesIO()
    img = Image.new("RGB", size, (200, 120, 40))
    if exif_make:
        exif = Image.Exif()
        exif[0x010F] = exif_make  # camera maker; stands in for GPS and other phone details
        img.save(out, fmt, exif=exif)
    else:
        img.save(out, fmt)
    return out.getvalue()


def test_photos_are_resized_and_cleaned():
    done = process_photo(photo_bytes(exif_make="PhoneCo"))
    full, thumb = Image.open(io.BytesIO(done.full)), Image.open(io.BytesIO(done.thumb))
    assert full.format == thumb.format == "JPEG"
    assert (done.width, done.height) == full.size == (1200, 800) and max(thumb.size) == 320
    assert dict(full.getexif()) == {}  # phone details gone
    assert process_photo(photo_bytes("PNG", (300, 200))).width == 300  # small photos aren't enlarged
    for bad, why in ((b"not a photo", "isn't a photo"), (photo_bytes("GIF", (50, 50)), "JPEG, PNG or WebP"),
                     (b"", "Choose a photo")):
        try:
            process_photo(bad)
            raise AssertionError("should have failed")
        except PhotoError as exc:
            assert why in str(exc)


def _item(client, name):
    [item] = asyncio.run(_all(client.db_url, select(CatalogItem).where(CatalogItem.name == name)))
    return item


def test_owner_adds_replaces_and_removes_a_photo(client):
    sign_in(client)
    page = client.get("/app/catalog/items/new")
    assert 'enctype="multipart/form-data"' in page.text and 'name="photo"' in page.text
    resp = client.post("/app/catalog/items", data={
        "csrf": csrf_from(page.text), "name": "Ghee Roast Dosa", "price": "13.49", "new_category": "Specials",
        "available": "on"}, files={"photo": ("dosa.jpg", photo_bytes(), "image/jpeg")}, follow_redirects=False)
    assert resp.status_code == 303
    item = _item(client, "Ghee Roast Dosa")
    [photo] = item.photos
    assert photo.key.startswith(f"items/{item.business_id}/") and photo.thumb_key.endswith("-thumb.jpg")

    catalog = client.get("/app/catalog").text
    assert f'src="/media/{photo.thumb_key}"' in catalog
    served = client.get(f"/media/{photo.key}")
    assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg"
    assert "immutable" in served.headers["cache-control"]

    edit = client.get(f"/app/catalog/items/{item.id}")
    assert "Replace the photo" in edit.text
    client.post(f"/app/catalog/items/{item.id}", data={
        "csrf": csrf_from(edit.text), "name": "Ghee Roast Dosa", "price": "13.49",
        "category_id": str(item.category_id), "available": "on"},
        files={"photo": ("new.png", photo_bytes("PNG", (800, 800)), "image/png")})
    [new_photo] = _item(client, "Ghee Roast Dosa").photos
    assert new_photo.key != photo.key and client.get(f"/media/{photo.key}").status_code == 404  # old one deleted

    client.post(f"/app/catalog/items/{item.id}", data={
        "csrf": csrf_from(edit.text), "name": "Ghee Roast Dosa", "price": "13.49",
        "category_id": str(item.category_id), "available": "on", "remove_photo": "on"})
    assert _item(client, "Ghee Roast Dosa").photos == []
    assert client.get(f"/media/{new_photo.thumb_key}").status_code == 404


def test_a_bad_photo_keeps_the_form(client):
    sign_in(client)
    page = client.get("/app/catalog/items/new")
    resp = client.post("/app/catalog/items", data={
        "csrf": csrf_from(page.text), "name": "Paneer Tikka", "price": "12.00", "available": "on"},
        files={"photo": ("notes.txt", b"hello", "text/plain")})
    assert resp.status_code == 422 and "isn&#39;t a photo we can read" in resp.text
    assert asyncio.run(_all(client.db_url, select(CatalogItem).where(CatalogItem.name == "Paneer Tikka"))) == []


def test_media_paths_are_checked(client):
    for path in ("/media/../app/config.py", "/media/items/1/x.jpg", "/media/items/abc/AbCdEfGhIjKl.jpg",
                 "/media/items/1/AbCdEfGhIjKl.png"):
        assert client.get(path).status_code == 404


async def test_replacing_the_whole_catalog_keeps_photos(services):
    async with services.session_factory() as db:
        dosa = await db.scalar(select(CatalogItem).where(CatalogItem.name == "Masala Dosa"))
        db.add(CatalogItemPhoto(business_id=dosa.business_id, item_id=dosa.id, key="items/1/AbCdEfGhIjKl.jpg",
                                thumb_key="items/1/AbCdEfGhIjKl-thumb.jpg", width=1200, height=800, position=0))
        await db.commit()
        business_id = dosa.business_id
    async with services.session_factory() as db:
        await replace_catalog(db, business_id, [ParsedCategory("Dosas", [
            ParsedItem("masala dosa", 1299), ParsedItem("Onion Dosa", 1199)])])
        await db.commit()
    async with services.session_factory() as db:
        photos = list(await db.scalars(select(CatalogItemPhoto)))
        kept = await db.get(CatalogItem, photos[0].item_id)
    assert len(photos) == 1 and kept.name == "masala dosa" and photos[0].key == "items/1/AbCdEfGhIjKl.jpg"


@respx.mock
async def test_blob_storage_uses_the_managed_identity():
    token = respx.get("http://identity.local/msi/token").mock(return_value=httpx.Response(
        200, json={"access_token": "tok-123", "expires_on": "9999999999"}))
    put = respx.put("https://acct.blob.core.windows.net/media/items/1/a.jpg").mock(return_value=httpx.Response(201))
    respx.get("https://acct.blob.core.windows.net/media/items/1/a.jpg").mock(return_value=httpx.Response(200, content=b"img"))
    respx.get("https://acct.blob.core.windows.net/media/items/1/gone.jpg").mock(return_value=httpx.Response(404))
    async with httpx.AsyncClient() as http:
        store = AzureBlobMediaStore(http, "https://acct.blob.core.windows.net/", "media", client_id="cid-1",
                                    identity_endpoint="http://identity.local/msi/token", identity_header="hdr")
        await store.put("items/1/a.jpg", b"img", "image/jpeg")
        assert await store.get("items/1/a.jpg") == b"img"
        assert await store.get("items/1/gone.jpg") is None
    sent = put.calls.last.request
    assert sent.headers["authorization"] == "Bearer tok-123" and sent.headers["x-ms-blob-type"] == "BlockBlob"
    assert token.call_count == 1  # the token is reused
    assert token.calls.last.request.url.params["client_id"] == "cid-1"
    assert token.calls.last.request.headers["x-identity-header"] == "hdr"
