"""Customer texts: one shared VanakkamIQ number, one segment each, switchable per business."""

import asyncio
import re

from app.db.models import Business, Order, OrderItem
from app.notify.sms import SEGMENT, Notifier, confirmation_text, plain, ready_text
from tests.test_dashboard import client, csrf_from, get, sign_in  # noqa: F401 - client is a fixture
from tests.test_onboarding import valid_form

LINK = "https://vanakkamiq.nativemindsai.com/o/AbCdEfGhIjKl"
GSM_SAFE = re.compile(r"^[A-Za-z0-9 .,:;!?'\"#$%&()*+\-/=@_<>]*$")


class FakeTelnyx:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_sms(self, from_number: str, to_number: str, text: str) -> None:
        self.sent.append((from_number, to_number, text))


def order() -> Order:
    return Order(number=1024, customer_phone="+15551230000", customer_name="Dhivya", fulfillment="pickup",
                 total_cents=2266, public_token="AbCdEfGhIjKl",
                 items=[OrderItem(name="Chicken Biryani", quantity=1, unit_price_cents=1599, line_total_cents=1599)])


def test_every_text_is_one_plain_segment():
    names = ["Chennai Spice House", "Café Résumé’s “Best” Dosa & Grill",
             "The Extraordinarily Long Name Family Restaurant and Catering Company of Greater Chicagoland"]
    for name in names:
        texts = [confirmation_text(name, 1024, LINK),
                 ready_text(name, 1024, "pickup", "45 Elm Street, Suite 200, Naperville, IL 60540"),
                 ready_text(name, 1024, "delivery", None)]
        for text in texts:
            assert len(text) <= SEGMENT and GSM_SAFE.match(text), text
        assert LINK in texts[0] and "Reply STOP to opt out." in texts[0] and "#1024" in texts[0]
    assert plain("Café “Résumé” — Grill") == 'Cafe "Resume" - Grill'
    assert ready_text("Chennai Spice House", 7, "pickup", "45 Elm St") == \
        "Chennai Spice House: your order #7 is ready for pickup at 45 Elm St."


def test_all_texts_come_from_the_shared_number():
    telnyx = FakeTelnyx()
    notifier = Notifier(telnyx, "https://vanakkamiq.nativemindsai.com", sms_from="+18885550100")
    business = Business(name="Chennai Spice House", sms_from="+13125550142", notify_phone="+13125550199",
                        sms_order_confirmed=True, sms_order_ready=True, currency="USD")
    asyncio.run(notifier.order_confirmed(business, order()))
    asyncio.run(notifier.order_ready(business, order()))
    assert {f for f, _, _ in telnyx.sent} == {"+18885550100"}
    customer = [t for _, to, t in telnyx.sent if to == "+15551230000"]
    assert customer[0].startswith("Chennai Spice House: order #1024 confirmed. Track it: ")
    assert "$" not in customer[0]  # no price in the text
    assert customer[0].endswith("https://vanakkamiq.nativemindsai.com/o/AbCdEfGhIjKl Reply STOP to opt out.")
    assert customer[1] == "Chennai Spice House: your order #1024 is ready for pickup."
    assert any(to == "+13125550199" for _, to, _ in telnyx.sent)  # staff alert still goes out
    assert notifier.can_text(business)
    assert not Notifier(None, sms_from="+18885550100").can_text(business)


def test_switched_off_texts_are_not_sent():
    telnyx = FakeTelnyx()
    notifier = Notifier(telnyx, "https://owner.example.com", sms_from="+18885550100")
    business = Business(name="Quiet Cafe", sms_order_confirmed=False, sms_order_ready=False,
                        sms_order_cancelled=False, currency="USD")
    asyncio.run(notifier.order_confirmed(business, order()))
    asyncio.run(notifier.order_ready(business, order()))
    asyncio.run(notifier.order_cancelled(business, order()))
    assert telnyx.sent == []


def test_cancel_text_has_its_own_switch():
    telnyx = FakeTelnyx()
    notifier = Notifier(telnyx, "https://owner.example.com", sms_from="+18885550100")
    business = Business(name="Busy Cafe", sms_order_confirmed=False, sms_order_ready=False,
                        sms_order_cancelled=True, currency="USD")
    asyncio.run(notifier.order_cancelled(business, order()))
    assert [to for _, to, _ in telnyx.sent] == ["+15551230000"]


def test_owner_sets_preparation_time(client):
    sign_in(client)
    page = client.get("/app/settings")
    assert 'name="prep_minutes"' in page.text and 'name="sms_order_cancelled" checked' in page.text
    form = {**valid_form(), "csrf": csrf_from(page.text), "prep_minutes": "35"}
    form.pop("sms_order_cancelled", None)
    client.post("/app/settings", data=form)
    business = get(client, Business, client.ids["shop"])
    assert business.prep_minutes == 35 and business.sms_order_cancelled is False
    bad = client.post("/app/settings", data={**form, "prep_minutes": "500"})
    assert "between 1 and 240" in bad.text


def test_staff_nudge_preparation_time_from_the_board(client):
    sign_in(client)
    page = client.get("/app/orders")
    assert "Ready in <strong>20</strong> min" in page.text
    token = csrf_from(page.text)
    client.post("/app/orders/prep", data={"csrf": token, "change": "up"})
    client.post("/app/orders/prep", data={"csrf": token, "change": "up"})
    client.post("/app/orders/prep", data={"csrf": token, "change": "down"})
    assert get(client, Business, client.ids["shop"]).prep_minutes == 25
    assert "Ready in <strong>25</strong> min" in client.get("/app/orders").text
    assert client.post("/app/orders/prep", data={"change": "up"}).status_code in (400, 403)  # needs csrf


def test_owner_switches_texts_in_settings(client):
    sign_in(client)
    page = client.get("/app/settings")
    assert 'name="sms_order_confirmed" checked' in page.text and 'name="sms_order_ready" checked' in page.text
    form = {**valid_form(), "csrf": csrf_from(page.text)}
    form.pop("sms_order_ready")  # unticked: browsers send nothing
    client.post("/app/settings", data=form)
    business = get(client, Business, client.ids["shop"])
    assert business.sms_order_confirmed is True and business.sms_order_ready is False


def test_short_status_link_opens(client):
    async def add() -> None:
        from app.db.session import make_engine, make_session_factory
        engine = make_engine(client.db_url)
        async with make_session_factory(engine)() as db:
            first = await db.get(Order, client.ids["order"])
            first.public_token = "AbCdEfGhIjKl"
            await db.commit()
        await engine.dispose()
    asyncio.run(add())
    resp = client.get("/o/AbCdEfGhIjKl")
    assert resp.status_code == 200 and "Order #1001" in resp.text
