"""Phases 3-4: ordering by WhatsApp and SMS on the VanakkamIQ number, with the same core as the phone."""

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import httpx
import respx
from sqlalchemy import select

from app.channels.render import Reply, chosen_option, numbered, whatsapp_payload
from app.channels.whatsapp import WhatsAppClient, parse_webhook
from app.db.models import Business, CatalogItem, Conversation, Order, Person
from app.notify.sms import Notifier
from app.seed import DEMO_SLUG
from app.telephony.telnyx import TelnyxClient
from tests.test_dashboard import client, sign_in  # noqa: F401 - client is a fixture
from tests.test_telnyx_routing import PUBLIC, signed

CHAT = "https://api.openai.com/v1/chat/completions"
GRAPH = r"https://graph\.facebook\.com/v21\.0/.+/messages"
PHONE = "+15554440123"


def say(text: str, options=()) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": json.dumps(
        {"text": text, "options": list(options)})}}]})


def use(tool: str, **args) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"call_{tool}", "type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}]}}]})


def sent_messages(route) -> list[list[dict]]:
    return [json.loads(c.request.content)["messages"] for c in route.calls]


async def kitchen_and_lassi(services) -> tuple[int, int]:
    async with services.session_factory() as db:
        business = await db.scalar(select(Business))
        lassi = await db.scalar(select(CatalogItem).where(CatalogItem.name == "Mango Lassi"))
        return business.id, lassi.id


@respx.mock
async def test_whatsapp_order_from_hello_to_order_number(services):
    restaurant_id, lassi_id = await kitchen_and_lassi(services)
    model = respx.post(CHAT).mock(side_effect=[
        say("Vanakkam! Which restaurant would you like to order from?", ["Demo Kitchen"]),
        use("find_restaurant", name="demo kitchen"), use("select_restaurant", restaurant_id=restaurant_id),
        say("Ordering from VanakkamIQ Demo Kitchen. What would you like?"),
        use("search_catalog", query="mango lassi"), use("add_to_order", item_id=lassi_id, quantity=2),
        say("Added 2 Mango Lassi.", ["Add more", "That's all"]),
        use("confirm_order", customer_name="Priya", fulfillment="pickup", caller_confirmed_readback=True),
        say("You're all set, Priya! Order 1001, ready around 7:15 PM."),
    ])
    chat = services.chat
    first = await chat.handle("whatsapp", PHONE, "Hi", profile_name="Priya S")
    assert first.text.startswith("Vanakkam") and first.options == ["Demo Kitchen"]
    system = sent_messages(model)[0][0]["content"]
    assert "suggest saving this number" in system and '"Priya S" (unverified' in system

    await chat.handle("whatsapp", PHONE, "Order from demo kitchen please")
    added = await chat.handle("whatsapp", PHONE, "2 mango lassi")
    assert added.options == ["Add more", "That's all"]
    done = await chat.handle("whatsapp", PHONE, "2")  # tapped / typed the second option
    assert "Order 1001" in done.text
    last_request = sent_messages(model)[-2]
    assert last_request[-1] == {"role": "user", "content": "That's all"}
    assert {"role": "user", "content": "Hi"} in last_request  # earlier messages are kept

    async with services.session_factory() as db:
        order = await db.scalar(select(Order).where(Order.status == "confirmed"))
        convo = await db.scalar(select(Conversation))
    assert (order.source, order.channel, order.business_id) == ("vanakkamiq", "whatsapp", restaurant_id)
    assert convo.business_id is None and convo.channel == "whatsapp" and convo.state["restaurant_id"] == restaurant_id
    assert not any(to == PHONE for to, _ in services.notifier.sent)  # confirmed in the chat, not by SMS


@respx.mock
async def test_restaurant_link_starts_with_the_restaurant_chosen(services):
    model = respx.post(CHAT).mock(side_effect=[say("Welcome! What would you like from VanakkamIQ Demo Kitchen?")])
    await services.chat.handle("whatsapp", PHONE, f"Hi! I'd like to order from VanakkamIQ Demo Kitchen (ref: {DEMO_SLUG})")
    assert "already chosen" in sent_messages(model)[0][0]["content"]
    async with services.session_factory() as db:
        convo = await db.scalar(select(Conversation))
        kitchen = await db.scalar(select(Business))
    assert convo.state["restaurant_id"] == kitchen.id


@respx.mock
async def test_an_idle_cart_is_cleared(services):
    restaurant_id, lassi_id = await kitchen_and_lassi(services)
    model = respx.post(CHAT).mock(side_effect=[
        use("select_restaurant", restaurant_id=restaurant_id), use("add_to_order", item_id=lassi_id, quantity=1),
        say("Added."), say("Your earlier cart expired. What would you like?")])
    await services.chat.handle("sms", PHONE, "One mango lassi from demo kitchen")
    async with services.session_factory() as db:
        convo = await db.scalar(select(Conversation))
        convo.last_message_at = datetime.now(timezone.utc) - timedelta(hours=3)
        await db.commit()
    await services.chat.handle("sms", PHONE, "Hello again")
    assert "cart expired" in sent_messages(model)[-1][0]["content"]
    async with services.session_factory() as db:
        assert (await db.scalar(select(Order))).status == "cancelled"


async def test_stop_start_and_delete_my_data(services):
    chat = services.chat
    stopped = await chat.handle("whatsapp", PHONE, "STOP")
    assert "won't get any more messages" in stopped.text
    async with services.session_factory() as db:
        assert (await db.scalar(select(Person).where(Person.phone == PHONE))).messaging_opt_out_at is not None
    assert await chat.handle("sms", PHONE, "stop") is None  # the carrier confirms STOP on SMS
    assert "back on" in (await chat.handle("whatsapp", PHONE, "START")).text
    assert "Send STOP" in (await chat.handle("whatsapp", PHONE, "help")).text

    asked = await chat.handle("whatsapp", PHONE, "Delete my data")
    assert asked.options == ["YES DELETE", "Cancel"]
    gone = await chat.handle("whatsapp", PHONE, "1")  # picks YES DELETE
    assert "deleted" in gone.text
    async with services.session_factory() as db:
        assert await db.scalar(select(Person).where(Person.phone == PHONE)) is None
        assert list(await db.scalars(select(Conversation).where(Conversation.channel == "whatsapp"))) == []


def test_reply_formats():
    buttons = whatsapp_payload("+15554440123", Reply("Pickup or delivery?", ["Pickup", "Delivery"]))
    assert buttons["to"] == "15554440123" and buttons["interactive"]["type"] == "button"
    assert [b["reply"]["title"] for b in buttons["interactive"]["action"]["buttons"]] == ["Pickup", "Delivery"]
    listed = whatsapp_payload("+1", Reply("Which one?", ["Chicken Biryani (Hyderabadi)", "Veg Biryani", "Egg Biryani", "Paneer"]))
    rows = listed["interactive"]["action"]["sections"][0]["rows"]
    assert listed["interactive"]["type"] == "list" and all(len(r["title"]) <= 24 for r in rows)
    assert whatsapp_payload("+1", Reply("Thanks!"))["type"] == "text"
    assert numbered(Reply("Pickup or delivery?", ["Pickup", "Delivery"])) == "Pickup or delivery?\n1) Pickup  2) Delivery"
    assert len(numbered(Reply("x" * 1000, ["A"]))) <= 306
    assert chosen_option("2", ["Pickup", "Delivery"]) == "Delivery" and chosen_option("2 lassi", ["A", "B"]) == "2 lassi"


def test_parse_whatsapp_webhook():
    body = {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": "15554440123", "profile": {"name": "Priya"}}],
        "messages": [
            {"id": "wamid.1", "from": "15554440123", "type": "text", "text": {"body": "Hi"}},
            {"id": "wamid.2", "from": "15554440123", "type": "interactive",
             "interactive": {"type": "button_reply", "button_reply": {"id": "opt1", "title": "Pickup"}}},
            {"id": "wamid.3", "from": "15554440123", "type": "location", "location": {"latitude": 47.61, "longitude": -122.2}},
        ]}}]}]}
    found = parse_webhook(body)
    assert [(m.phone, m.text) for m in found] == [("+15554440123", "Hi"), ("+15554440123", "Pickup"),
                                                  ("+15554440123", "[Shared their location]")]
    assert found[0].profile_name == "Priya" and found[2].location == (47.61, -122.2)
    assert parse_webhook({"entry": [{"changes": [{"value": {"statuses": [{"id": "x"}]}}]}]}) == []


def _whatsapp_body(message_id: str, text: str) -> bytes:
    return json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"id": message_id, "from": PHONE.lstrip("+"), "type": "text", "text": {"body": text}}]}}]}]}).encode()


@respx.mock
def test_whatsapp_webhook_replies_once_with_buttons(client):
    services = client.app.state.services
    services.settings.whatsapp_app_secret, services.settings.whatsapp_verify_token = "app-secret", "verify-me"
    services.whatsapp = WhatsAppClient(services.http, "PNID", "token")
    model = respx.post(CHAT).mock(return_value=say("Pickup or delivery?", ["Pickup", "Delivery"]))
    graph = respx.post(url__regex=GRAPH).mock(return_value=httpx.Response(200, json={"messages": [{"id": "out"}]}))

    check = client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert check.status_code == 200 and check.text == "42"
    assert client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope"}).status_code == 403

    raw = _whatsapp_body("wamid.A", "Hi")
    sig = "sha256=" + hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()
    assert client.post("/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": "sha256=bad"}).status_code == 403
    assert client.post("/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": sig}).status_code == 200
    assert client.post("/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": sig}).status_code == 200  # Meta retry
    assert model.call_count == 1 and graph.call_count == 1
    out = json.loads(graph.calls.last.request.content)
    assert out["to"] == PHONE.lstrip("+") and out["interactive"]["type"] == "button"
    assert graph.calls.last.request.headers["authorization"] == "Bearer token"


@respx.mock
def test_sms_to_the_common_number_gets_a_numbered_reply(client):
    services = client.app.state.services
    services.settings.telnyx_public_key, services.settings.platform_numbers = PUBLIC, "+18885550100"
    services.telnyx = TelnyxClient(services.http, "KEYtest")
    respx.post(CHAT).mock(return_value=say("Pickup or delivery?", ["Pickup", "Delivery"]))
    texts = respx.post("https://api.telnyx.com/v2/messages").mock(return_value=httpx.Response(200, json={"data": {}}))
    raw, headers = signed({"data": {"event_type": "message.received", "id": "evt1", "payload": {
        "id": "msg-1", "text": "Hi", "from": {"phone_number": PHONE}, "to": [{"phone_number": "+18885550100"}]}}})
    assert client.post("/sms/webhook", content=raw, headers=headers).json() == {"ok": True}
    sent = json.loads(texts.calls.last.request.content)
    assert sent == {"from": "+18885550100", "to": PHONE, "text": "Pickup or delivery?\n1) Pickup  2) Delivery"}
    other, other_headers = signed({"data": {"event_type": "message.received", "payload": {
        "id": "msg-2", "text": "Hi", "from": {"phone_number": PHONE}, "to": [{"phone_number": "+13125550142"}]}}})
    assert client.post("/sms/webhook", content=other, headers=other_headers).json()["ignored"]
    assert client.post("/sms/webhook", content=raw, headers={**headers, "telnyx-signature-ed25519": "AAAA"}).status_code == 400


async def test_whatsapp_orders_get_updates_in_whatsapp():
    class FakeWhatsApp:
        def __init__(self):
            self.sent = []

        async def send_text(self, to, text):
            self.sent.append((to, text))

    class FakeTelnyx:
        def __init__(self):
            self.sent = []

        async def send_sms(self, frm, to, text):
            self.sent.append((to, text))

    wa, sms = FakeWhatsApp(), FakeTelnyx()
    stopped: set[str] = set()

    async def opted_out(phone):
        return phone in stopped

    notifier = Notifier(sms, "https://vanakkamiq.nativemindsai.com", "+18885550100", whatsapp=wa, opted_out=opted_out)
    business = Business(name="Demo Kitchen", sms_order_ready=True, sms_order_confirmed=True, currency="USD")
    chat_order = Order(number=1001, customer_phone=PHONE, fulfillment="pickup", channel="whatsapp", total_cents=500, items=[])
    await notifier.order_ready(business, chat_order)
    await notifier.order_confirmed(business, chat_order)  # confirmed in the chat already: no text
    assert wa.sent == [(PHONE, "Demo Kitchen: your order #1001 is ready for pickup.")] and sms.sent == []
    stopped.add(PHONE)
    await notifier.order_ready(business, chat_order)
    assert len(wa.sent) == 1  # sent STOP: nothing more
    await notifier.order_ready(business, Order(number=1002, customer_phone=PHONE, fulfillment="pickup", channel="call", total_cents=500, items=[]))
    assert sms.sent and sms.sent[-1][1].endswith("ready for pickup.")


def test_order_links_page(client):
    client.app.state.services.settings.whatsapp_number = "+18885550100"
    client.app.state.services.settings.platform_numbers = "+18885550100"
    sign_in(client)
    page = client.get("/app/links").text
    assert "https://wa.me/18885550100?text=Hi%21%20I%27d%20like%20to%20order%20from" in page
    assert "<svg" in page and "sms:+18885550100" in page
