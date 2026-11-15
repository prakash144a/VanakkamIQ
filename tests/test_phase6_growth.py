"""Phase 6: referrals and credits, WhatsApp templates outside 24 hours, dish photos in and out, reports."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from sqlalchemy import select

from app.core import referrals
from app.core.people import chat_window_open, note_person
from app.db.models import CatalogItem, CatalogItemPhoto, Conversation, CreditEntry, Order, Person
from app.notify.sms import Notifier
from app.db.models import Business
from tests.test_dashboard import client  # noqa: F401 - client is a fixture
from tests.test_phase3_chat import CHAT, say, sent_messages, use

A, B, C, D, Z = "+15550000001", "+15550000002", "+15550000003", "+15550000004", "+15550000009"


@pytest.fixture
def program(services):
    s = services.settings
    s.referrals_enabled = True
    s.referral_signup_cents, s.referral_direct_cents, s.referral_second_cents = 1000, 500, 200
    s.referral_levels, s.referral_min_order_cents, s.referral_monthly_cap_cents = 2, 1500, 5000
    referrals.configure(s)
    yield s
    s.referrals_enabled = False


async def _completed(db, business_id: int, phone: str, cents: int, number: int) -> Order:
    order = Order(business_id=business_id, number=number, status="completed", source="vanakkamiq", channel="whatsapp",
                  customer_phone=phone, fulfillment="pickup", total_cents=cents, confirmed_at=datetime.now(timezone.utc),
                  items=[])
    db.add(order)
    await db.flush()
    return order


async def _credits(db, phone) -> dict:
    person = await db.scalar(select(Person).where(Person.phone == phone))
    return {(e.kind, e.status): e.amount_cents for e in await db.scalars(select(CreditEntry).where(CreditEntry.person_id == person.id))}


@respx.mock
async def test_invite_sign_up_credit_and_two_level_rewards(services, program):
    model = respx.post(CHAT).mock(return_value=say("Welcome!"))
    async with services.session_factory() as db:
        z = await note_person(db, Z, "Zara")
        a = await note_person(db, A, "Arun")
        a.referred_by_id = z.id
        code = await referrals.code_for(db, a)
        business_id = (await db.scalar(select(Business))).id
        await db.commit()
    await services.chat.handle("whatsapp", B, f"Hi! I was invited to VanakkamIQ (invite: {code.lower()})")
    assert "a $10 credit is waiting" in sent_messages(model)[0][0]["content"]
    async with services.session_factory() as db:
        b = await db.scalar(select(Person).where(Person.phone == B))
        assert b.referred_by_id == a.id and await _credits(db, B) == {("signup", "pending"): 1000}
        small = await _completed(db, business_id, B, 900, 2001)
        assert await referrals.on_order_completed(db, small) == []  # under the minimum
        first = await _completed(db, business_id, B, 2000, 2002)
        await referrals.on_order_completed(db, first)
        await referrals.on_order_completed(db, await _completed(db, business_id, B, 2500, 2003))  # pays once
        await db.commit()
        assert await _credits(db, B) == {("signup", "released"): 1000}
        assert await _credits(db, A) == {("referral", "released"): 500}
        assert await _credits(db, Z) == {("referral_2", "released"): 200}
        assert await referrals.balance(db, a.id) == (500, 0)


async def test_caps_shared_addresses_and_switched_off(services, program):
    async with services.session_factory() as db:
        a = await note_person(db, A, "Arun")
        code = await referrals.code_for(db, a)
        business_id = (await db.scalar(select(Business))).id
        for phone in (B, C, D):
            person = await note_person(db, phone)
            person.address = "12 Elm St" if phone in (B, D) else None
            assert await referrals.join_with_invite(db, person, code)
        assert not await referrals.join_with_invite(db, a, code)  # can't invite yourself
        program.referral_monthly_cap_cents = 600
        for n, phone in enumerate((B, C, D)):
            await referrals.on_order_completed(db, await _completed(db, business_id, phone, 2000, 3000 + n))
        await db.commit()
        earned = [e.amount_cents for e in await db.scalars(select(CreditEntry).where(CreditEntry.person_id == a.id))]
        assert sorted(earned) == [100, 500]  # the monthly cap stops at $6
        assert await _credits(db, D) == {("signup", "void"): 1000}  # same address as B
        program.referrals_enabled = False
        newcomer = await note_person(db, "+15550000005")
        assert not await referrals.join_with_invite(db, newcomer, code)


async def test_credits_command(services, program):
    services.settings.whatsapp_number = "+18885550100"
    async with services.session_factory() as db:
        await note_person(db, A, "Arun")
        await db.commit()
    reply = await services.chat.handle("whatsapp", A, "credits")
    assert reply.text.startswith("Your credit: $0.00") and "invite:%20" in reply.text and "wa.me/18885550100" in reply.text


async def test_whatsapp_updates_outside_24_hours_use_the_template():
    class FakeWhatsApp:
        def __init__(self):
            self.texts, self.templates = [], []

        async def send_text(self, to, text):
            self.texts.append(to)

        async def send_template(self, to, name, language, params):
            self.templates.append((to, name, language, params))

    wa, window = FakeWhatsApp(), {"open": False}

    async def window_open(phone):
        return window["open"]

    business = Business(name="Demo Kitchen", sms_order_ready=True, currency="USD")
    order = Order(number=1001, customer_phone=B, fulfillment="pickup", channel="whatsapp", total_cents=500, items=[])
    await Notifier(None, whatsapp=wa, window_open=window_open, template="order_update").order_ready(business, order)
    assert wa.templates == [(B, "order_update", "en_US", ["Demo Kitchen", "#1001", "your order #1001 is ready for pickup."])]
    await Notifier(None, whatsapp=wa, window_open=window_open).order_ready(business, order)  # no template: nothing
    window["open"] = True
    await Notifier(None, whatsapp=wa, window_open=window_open, template="order_update").order_ready(business, order)
    assert wa.texts == [B] and len(wa.templates) == 1


async def test_the_24_hour_window(services):
    async with services.session_factory() as db:
        assert not await chat_window_open(db, B)
        db.add(Conversation(business_id=None, source="vanakkamiq", channel="whatsapp", caller_phone=B,
                            last_message_at=datetime.now(timezone.utc) - timedelta(hours=2)))
        await db.commit()
        assert await chat_window_open(db, B)
        assert not await chat_window_open(db, B, hours=1)


@respx.mock
def test_a_photo_from_the_customer_becomes_a_search(client):
    import hashlib
    import hmac

    from app.channels.whatsapp import WhatsAppClient
    services = client.app.state.services
    services.settings.whatsapp_app_secret = "app-secret"
    services.whatsapp = WhatsAppClient(services.http, "PNID", "token")
    respx.get("https://graph.facebook.com/v21.0/MEDIA1").mock(return_value=httpx.Response(
        200, json={"url": "https://lookaside.example/photo", "mime_type": "image/jpeg"}))
    respx.get("https://lookaside.example/photo").mock(return_value=httpx.Response(200, content=b"\xff\xd8jpeg"))
    model = respx.post(CHAT).mock(side_effect=[
        httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "crispy masala dosa"}}]}),
        say("That looks like a masala dosa! Want one?", ["Yes", "No"])])
    respx.post(url__regex=r"https://graph\.facebook\.com/v21\.0/PNID/messages").mock(
        return_value=httpx.Response(200, json={}))
    raw = json.dumps({"entry": [{"changes": [{"value": {"messages": [{"id": "wamid.P", "from": "15550000002",
                                                                       "type": "image", "image": {"id": "MEDIA1"}}]}}]}]}).encode()
    sig = "sha256=" + hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()
    assert client.post("/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": sig}).status_code == 200
    vision = json.loads(model.calls[0].request.content)["messages"][0]["content"]
    assert vision[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert sent_messages(model)[1][-1]["content"] == "[Sent a photo of: crispy masala dosa]"


@respx.mock
async def test_sending_a_dish_photo(services):
    async with services.session_factory() as db:
        dosa = await db.scalar(select(CatalogItem).where(CatalogItem.name == "Masala Dosa"))
        db.add(CatalogItemPhoto(business_id=dosa.business_id, item_id=dosa.id, key="items/1/AbCdEfGhIjKl.jpg",
                                thumb_key="items/1/AbCdEfGhIjKl-thumb.jpg", width=1200, height=800, position=0))
        await db.commit()
    services.settings.site_host = "vanakkamiq.example.com"
    respx.post(CHAT).mock(side_effect=[use("dish_photo", item_id=dosa.id), say("Here it is!")])
    reply = await services.chat.handle("whatsapp", B, "What does the masala dosa look like?")
    assert reply.image_url == "https://vanakkamiq.example.com/media/items/1/AbCdEfGhIjKl.jpg"
