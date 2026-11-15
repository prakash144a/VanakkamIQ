"""Phase 5: find food across restaurants by dish, craving and distance; customers' locations."""

import json

import httpx
import pytest
import respx
from sqlalchemy import select

from app.agent.tools import ToolContext
from app.capabilities.platform_tools import find_dish, nearby, platform_tools, set_location
from app.channels.render import Reply, whatsapp_payload
from app.core import geo
from app.core.discovery import find_dishes
from app.core.geo import Geocoder, miles_between
from app.db.models import Business, CatalogItem, Person
from tests.conftest import ALWAYS_OPEN
from tests.test_phase3_chat import CHAT, say, sent_messages

SEATTLE, BELLEVUE, PORTLAND = (47.6062, -122.3321), (47.6101, -122.2015), (45.5152, -122.6784)
PHONE = "+15556660123"
MAPS = "https://atlas.microsoft.com/search/address/json"


@pytest.fixture
def no_geocoder():
    saved = (geo._geocoder, geo._radius)
    yield
    geo._geocoder, geo._radius = saved


async def three_kitchens(services) -> dict[str, int]:
    """The demo kitchen in Seattle, a dosa place in Bellevue (8 mi), and one in Portland (145 mi)."""
    async with services.session_factory() as db:
        demo = await db.scalar(select(Business))
        demo.latitude, demo.longitude = SEATTLE
        ids = {"demo": demo.id}
        for slug, place, item in (("bellevue-dosa", BELLEVUE, ("Crispy Onion Dosa", "Crispy rice crepe with tangy tamarind chutney", ["crispy", "tangy"])),
                                  ("portland-dosa", PORTLAND, ("Masala Dosa", "Potato filled crepe", ["vegetarian"]))):
            b = Business(name=slug.replace("-", " ").title(), slug=slug, hours=ALWAYS_OPEN, latitude=place[0],
                         longitude=place[1], is_active=True, listed=True, takes_orders=True)
            db.add(b)
            await db.flush()
            db.add(CatalogItem(business_id=b.id, name=item[0], description=item[1], tags=item[2], price_cents=1199,
                               is_available=True, aliases=[], sort_order=0))
            ids[slug] = b.id
        await db.commit()
    return ids


def ctx_for(services, **state) -> ToolContext:
    return ToolContext(session_factory=services.session_factory, business_id=None, conversation_id=0,
                       caller_phone=PHONE, customer_id=None, call=None, notifier=services.notifier,
                       bus=services.bus, state=state, source="vanakkamiq", channel="whatsapp")


async def test_dishes_near_me_by_name_and_by_craving(services):
    ids = await three_kitchens(services)
    async with services.session_factory() as db:
        near = await find_dishes(db, "masala dosa", SEATTLE, radius_miles=15)
        anywhere = await find_dishes(db, "masala dosa")
        craving = await find_dishes(db, "something crispy and tangy", SEATTLE, radius_miles=15)
    assert {m.business.id for m in near} <= {ids["demo"], ids["bellevue-dosa"]} and near[0].business.id == ids["demo"]
    assert ids["portland-dosa"] in {m.business.id for m in anywhere}  # no location: no distance limit
    assert craving[0].item.name == "Crispy Onion Dosa" and round(craving[0].miles) == 6
    assert 140 < miles_between(SEATTLE, PORTLAND) < 150


async def test_find_dish_and_nearby_tools(services):
    ids = await three_kitchens(services)
    found = await find_dish(ctx_for(services, location=list(SEATTLE)), {"query": "dosa"})
    assert found["ok"] and all(d["restaurant_id"] != ids["portland-dosa"] for d in found["dishes"])
    assert "miles" in found["dishes"][0]
    no_location = await find_dish(ctx_for(services), {"query": "dosa"})
    assert "ZIP code" in no_location["note"]
    close = await nearby(ctx_for(services, location=list(BELLEVUE)), {})
    assert [r["restaurant_id"] for r in close["restaurants"]][:1] == [ids["bellevue-dosa"]]
    assert not (await nearby(ctx_for(services), {}))["ok"]
    names = {t.name for t in platform_tools()}
    assert {"find_dish", "nearby_restaurants", "set_location"} <= names


@respx.mock
async def test_set_location_from_a_zip_code(services, no_geocoder):
    maps = respx.get(MAPS).mock(return_value=httpx.Response(200, json={"results": [
        {"position": {"lat": 47.6101, "lon": -122.2015}, "address": {"freeformAddress": "Bellevue, WA 98004"}}]}))
    geo.set_geocoder(Geocoder(services.http, "maps-key"), 15)
    ctx = ctx_for(services)
    done = await set_location(ctx, {"place": "98004"})
    assert done == {"ok": True, "place": "Bellevue, WA 98004", "instruction": "Briefly confirm the place, then continue."}
    assert maps.calls.last.request.url.params["subscription-key"] == "maps-key"
    async with services.session_factory() as db:
        person = await db.scalar(select(Person).where(Person.phone == PHONE))
    assert (person.latitude, person.longitude, person.address) == (47.6101, -122.2015, "Bellevue, WA 98004")
    assert ctx.state["location"] == [47.6101, -122.2015]
    respx.get(MAPS).mock(return_value=httpx.Response(200, json={"results": []}))
    assert "ZIP code" in (await set_location(ctx, {"place": "nowhere"}))["error"]


async def test_set_location_without_maps(services, no_geocoder):
    geo.set_geocoder(Geocoder(None, ""))
    refused = await set_location(ctx_for(services), {"place": "98004"})
    assert refused["ok"] is False and "can't be looked up" in refused["error"]


@respx.mock
async def test_a_shared_location_is_remembered(services):
    model = respx.post(CHAT).mock(side_effect=[say("Thanks! What are you craving?"), say("Hi again!")])
    await services.chat.handle("whatsapp", PHONE, "[Shared their location]", location=BELLEVUE)
    assert "just shared their location" in sent_messages(model)[0][0]["content"]
    await services.chat.handle("sms", PHONE, "hi")  # another chat later
    assert "saved location" in sent_messages(model)[1][0]["content"]


@respx.mock
async def test_location_button_on_whatsapp_only(services):
    asks = httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": json.dumps(
        {"text": "Share your location?", "options": [], "ask_location": True})}}]})
    respx.post(CHAT).mock(side_effect=[asks, asks])
    assert (await services.chat.handle("whatsapp", PHONE, "near me")).ask_location is True
    assert (await services.chat.handle("sms", PHONE, "near me")).ask_location is False
    payload = whatsapp_payload(PHONE, Reply("Share your location?", ask_location=True))
    assert payload["interactive"]["type"] == "location_request_message"
