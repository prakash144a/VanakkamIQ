"""Phase 2: the VanakkamIQ common number answers calls, finds the restaurant, and orders through the core."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import respx
from sqlalchemy import select

from app.core.people import note_person
from app.db.models import Business, Conversation, Customer, Handoff, Order, Person
from tests.test_call_flow import ACCEPT, end_call, heard_order_number

PLATFORM = "+18885550100"
CALLER = "+15553330101"


def router_headers(caller: str = CALLER) -> list[dict]:
    """A call through the Telnyx router to the common number (6b headers)."""
    return [{"name": "From", "value": f"<sip:{caller}@sip.telnyx.com>"},
            {"name": "To", "value": "<sip:proj_TestProject123@sip.api.openai.com>"},
            {"name": "X-Called-Number", "value": PLATFORM}, {"name": "X-Caller-Number", "value": caller}]


async def start(services, call_id: str, caller: str = CALLER):
    services.settings.platform_numbers = f"{PLATFORM}, +1 (888) 555-0199"
    session = await services.call_manager.handle_incoming(call_id, router_headers(caller))
    assert session is not None
    conn = services.connections[-1]
    await conn.wait_until_greeted()
    return conn, services.call_manager.active[call_id]


async def demo(services) -> Business:
    async with services.session_factory() as db:
        return await db.scalar(select(Business))


@respx.mock
async def test_order_from_a_restaurant_through_the_common_number(services):
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    conn, task = await start(services, "rtc_vq_1")
    body = json.loads(accept.calls.last.request.content)
    names = {t["name"] for t in body["tools"]}
    assert "ordering assistant for VanakkamIQ" in body["instructions"]
    assert {"find_restaurant", "select_restaurant", "search_catalog", "confirm_order"} <= names
    assert "transfer_to_human" not in names
    assert "calling VanakkamIQ" in conn.responses[0] and "Which restaurant" in conn.responses[0].replace("which", "Which")
    assert "VanakkamIQ's AI assistant" in conn.responses[0]

    early = await conn.call_tool("search_catalog", query="mango lassi")
    assert early["ok"] is False and "find_restaurant" in early["error"]
    found = await conn.call_tool("find_restaurant", name="demo kitchen")
    [match] = found["restaurants"]
    assert match["name"] == "VanakkamIQ Demo Kitchen" and match["taking_orders"] is True
    chosen = await conn.call_tool("select_restaurant", restaurant_id=match["restaurant_id"])
    assert chosen["ok"] is True and chosen["taking_orders"] is True and "Mango Lassi" in chosen["menu"]
    item = (await conn.call_tool("search_catalog", query="mango lassi"))["matches"][0]
    await conn.call_tool("add_to_order", item_id=item["item_id"], quantity=2)
    placed = await conn.call_tool("confirm_order", customer_name="Priya", fulfillment="pickup",
                                  caller_confirmed_readback=True)
    assert placed["ok"] is True and placed["order_number"] == 1001
    await heard_order_number(conn)
    await end_call(conn, task)

    async with services.session_factory() as db:
        order = await db.scalar(select(Order).where(Order.status == "confirmed"))
        convo = await db.scalar(select(Conversation))
        customer = await db.scalar(select(Customer).where(Customer.phone == CALLER))
        person = await db.scalar(select(Person).where(Person.phone == CALLER))
        restaurant_calls = list(await db.scalars(select(Conversation).where(Conversation.business_id == match["restaurant_id"])))
    assert (order.source, order.channel, order.business_id) == ("vanakkamiq", "call", match["restaurant_id"])
    assert convo.business_id is None and convo.source == "vanakkamiq" and convo.status == "completed"
    assert restaurant_calls == []  # the transcript stays with VanakkamIQ
    assert customer is not None and customer.business_id == match["restaurant_id"]  # in the restaurant's history
    assert person.name == "Priya" and customer.person_id == person.id


@respx.mock
async def test_only_listed_restaurants_taking_orders(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    kitchen = await demo(services)
    async with services.session_factory() as db:
        (await db.get(Business, kitchen.id)).listed = False
        await db.commit()
    conn, task = await start(services, "rtc_vq_2")
    assert (await conn.call_tool("find_restaurant", name="demo kitchen"))["restaurants"] == []
    refused = await conn.call_tool("select_restaurant", restaurant_id=kitchen.id)
    assert refused["ok"] is False
    async with services.session_factory() as db:
        business = await db.get(Business, kitchen.id)
        business.listed, business.orders_paused_at = True, datetime.now(timezone.utc)
        await db.commit()
    paused = await conn.call_tool("select_restaurant", restaurant_id=kitchen.id)
    assert paused["ok"] is True and paused["taking_orders"] is False and "isn't taking orders" in paused["instruction"]
    await end_call(conn, task)


@respx.mock
async def test_messages_go_to_the_restaurant_or_to_vanakkamiq(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    kitchen = await demo(services)
    conn, task = await start(services, "rtc_vq_3")
    general = await conn.call_tool("request_callback", name="Arun", message="How do I list my restaurant?")
    about = await conn.call_tool("request_callback", name="Arun", message="Is the biryani nut-free?",
                                 restaurant_id=kitchen.id)
    assert general["ok"] and about["ok"]
    await end_call(conn, task)
    async with services.session_factory() as db:
        handoffs = {h.business_id: h for h in await db.scalars(select(Handoff))}
    assert handoffs[None].message == "How do I list my restaurant?"
    assert handoffs[kitchen.id].message.startswith("Via VanakkamIQ: Is the biryani")


@respx.mock
async def test_cut_off_mid_order_goes_to_that_restaurant(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    kitchen = await demo(services)
    conn, task = await start(services, "rtc_vq_4")
    await conn.call_tool("select_restaurant", restaurant_id=kitchen.id)
    item = (await conn.call_tool("search_catalog", query="masala dosa"))["matches"][0]
    await conn.call_tool("add_to_order", item_id=item["item_id"], quantity=1)
    await end_call(conn, task)  # line went dead
    async with services.session_factory() as db:
        drop = await db.scalar(select(Handoff).where(Handoff.kind == "dropped"))
        convo = await db.scalar(select(Conversation))
    assert drop.business_id == kitchen.id and drop.message.startswith("Via VanakkamIQ: Call cut off")
    assert convo.status == "dropped"


@respx.mock
async def test_the_common_number_sees_only_vanakkamiq_orders(services):
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    kitchen = await demo(services)
    now = datetime.now(timezone.utc)
    async with services.session_factory() as db:
        await note_person(db, CALLER, "Meena")
        for number, source in ((1101, "restaurant_line"), (1102, "vanakkamiq")):
            db.add(Order(business_id=kitchen.id, number=number, status="in_progress", customer_phone=CALLER,
                         source=source, channel="call", fulfillment="pickup", confirmed_at=now,
                         ready_by=now + timedelta(minutes=15), items=[]))
        await db.commit()
    conn, task = await start(services, "rtc_vq_5")
    instructions = json.loads(accept.calls.last.request.content)["instructions"]
    assert "Vanakkam, Meena!" in conn.responses[0]
    assert "Order #1102 from VanakkamIQ Demo Kitchen" in instructions and "#1101" not in instructions
    await end_call(conn, task)
