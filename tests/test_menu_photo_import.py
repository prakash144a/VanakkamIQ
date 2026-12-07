"""Menu photos through the JSON file: a link to a freely licensed photo (with its credit), or a prompt for
an AI-generated image. Both are resized and stored like any upload."""

import asyncio
import base64
import io
import json

import httpx
import respx
from PIL import Image
from sqlalchemy import select

from app.db.models import CatalogItem
from app.onboarding.catalog_json import parse_catalog_json
from tests.test_dashboard import _all, client, csrf_from, sign_in  # noqa: F401 - client is a fixture

PHOTO = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a4/Masala_Dosa.jpg/1200px-Masala_Dosa.jpg"


def jpeg(size=(1600, 1200)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (190, 120, 50)).save(out, "JPEG")
    return out.getvalue()


def test_photo_fields_are_checked():
    good = {"sections": [{"name": "Dosa", "items": [
        {"name": "Masala Dosa", "price": 12, "photo": PHOTO, "photo_credit": "Photo: A. Cook / CC BY 4.0"},
        {"name": "Rava Dosa", "price": 12, "photo_prompt": "a crisp rava dosa with coconut chutney"}]}]}
    catalog, problems = parse_catalog_json(json.dumps(good))
    assert problems == []
    first, second = catalog[0].items
    assert (first.photo_url, first.photo_credit, second.photo_prompt) == (PHOTO, "Photo: A. Cook / CC BY 4.0",
                                                                          "a crisp rava dosa with coconut chutney")
    bad = {"sections": [{"name": "Dosa", "items": [{"name": "Masala Dosa", "price": 12, "photo": "http://x/y.jpg"}]}]}
    assert any("https://" in p for p in parse_catalog_json(json.dumps(bad))[1])


@respx.mock
def test_photos_from_the_menu_file(client):
    sign_in(client)
    respx.get(PHOTO).mock(return_value=httpx.Response(200, content=jpeg()))
    made = respx.post("https://api.openai.com/v1/images/generations").mock(return_value=httpx.Response(
        200, json={"data": [{"b64_json": base64.b64encode(jpeg((1024, 1024))).decode()}]}))
    menu = client.get("/app/catalog/export.json").json()
    menu["sections"][0]["items"].append({"name": "Rava Kesari", "price": 5, "photo_prompt": "rava kesari in a small bowl"})
    items = [i for s in menu["sections"] for i in s["items"]]
    items[0].update(photo=PHOTO, photo_credit="Photo: A. Cook / Wikimedia Commons, CC BY 4.0")

    page = client.get("/app/catalog/upload")
    preview = client.post("/app/catalog/upload", data={"csrf": csrf_from(page.text)},
                          files={"file": ("menu.json", json.dumps(menu).encode(), "application/json")})
    assert "Photos to add" in preview.text
    text = json.dumps(menu)
    done = client.post("/app/catalog/upload/confirm", data={"csrf": csrf_from(preview.text), "catalog_json": text},
                       follow_redirects=False)
    assert done.status_code == 303 and "photos=2" in done.headers["location"]
    assert "Adding 2 photos" in client.get(done.headers["location"]).text
    assert "realistic, appetizing" in json.loads(made.calls.last.request.content)["prompt"]

    stored = {i.name: i for i in asyncio.run(_all(client.db_url, select(CatalogItem)))}
    first, second = stored[items[0]["name"]], stored["Rava Kesari"]
    assert first.photos[0].credit.startswith("Photo: A. Cook") and second.photos[0].credit == "AI-generated image"
    assert first.photos[0].width == 1200 and second.photos[0].width == 1024  # resized like any upload
    assert client.get(f"/media/{first.photos[0].thumb_key}").status_code == 200

    credits = client.get("/photo-credits").text
    assert "A. Cook / Wikimedia Commons" in credits and "AI-generated image" in credits

    again = client.get("/app/catalog/export.json").json()
    linked = [i for s in again["sections"] for i in s["items"] if i["name"] == items[0]["name"]][0]
    assert linked["photo"].endswith(first.photos[0].key) and linked["photo_credit"].startswith("Photo: A. Cook")
    page = client.get("/app/catalog/upload")
    preview = client.post("/app/catalog/upload", data={"csrf": csrf_from(page.text)},
                          files={"file": ("menu.json", json.dumps(again).encode(), "application/json")})
    assert "Photos to add" not in preview.text  # our own photos are already in place
