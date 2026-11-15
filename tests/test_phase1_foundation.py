"""Phase 1: the common core, VanakkamIQ person profiles, the privacy wall, order sources, and
restaurants without a dedicated phone line."""

import asyncio
import sqlite3
from datetime import datetime, timezone

import httpx
import respx
from sqlalchemy import select

from app.core.people import note_person, person_for, profile_for
from app.core.scope import Scope, order_badge
from app.db.models import Business, Customer, Order, PhoneNumber
from app.onboarding.service import create_business, parse_form, setup_checklist
from tests.conftest import DEMO_NUMBER
from tests.test_call_flow import ACCEPT, REJECT, end_call, heard_order_number, start_call
from tests.test_dashboard import client, sign_in  # noqa: F401 - client is a fixture
from tests.test_onboarding import valid_form

PHONE = "+15557770123"
NOW = datetime.now(timezone.utc)


def _order(business_id: int, number: int, source: str, channel: str, phone: str = PHONE) -> Order:
    return Order(business_id=business_id, number=number, status="confirmed", confirmed_at=NOW, customer_phone=phone,
                 source=source, channel=channel, fulfillment="pickup", items=[])


async def test_the_privacy_wall(services):
    async with services.session_factory() as db:
        x = await db.scalar(select(Business))
        y = Business(name="Second Kitchen", slug="second", hours=x.hours, is_active=True)
        db.add(y)
        await db.flush()
        await note_person(db, PHONE, "Priya")
        db.add(Customer(business_id=x.id, phone=PHONE, name="Priya", notes="Allergic to cashews", order_count=2))
        x_line, x_viq, y_viq = (_order(x.id, 1001, "restaurant_line", "call"), _order(x.id, 1002, "vanakkamiq", "whatsapp"),
                                _order(y.id, 1001, "vanakkamiq", "sms"))
        db.add_all([x_line, x_viq, y_viq, _order(x.id, 1003, "restaurant_line", "call", phone="+15550000000")])
        await db.commit()

        platform = await profile_for(db, Scope.platform(), PHONE)
        at_x = await profile_for(db, Scope.restaurant(x.id), PHONE)
        at_y = await profile_for(db, Scope.restaurant(y.id), PHONE)

    # VanakkamIQ: the name and its own orders anywhere; never a restaurant's own-line order or notes.
    assert platform.name == "Priya" and {o.id for o in platform.orders} == {x_viq.id, y_viq.id}
    assert platform.notes is None and platform.customer_id is None
    # Restaurant X: its own line plus VanakkamIQ orders placed with it, and its staff notes.
    assert {o.id for o in at_x.orders} == {x_line.id, x_viq.id} and at_x.notes == "Allergic to cashews"
    # Restaurant Y: only what was ordered with Y; the name crosses, nothing else does.
    assert {o.id for o in at_y.orders} == {y_viq.id} and at_y.notes is None and at_y.name == "Priya"
    assert not at_y.known_here


@respx.mock
async def test_name_crosses_both_ways(services):
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    async with services.session_factory() as db:
        await note_person(db, PHONE, "Meena")  # as if she'd ordered through VanakkamIQ on WhatsApp
        await db.commit()

    _, task, conn = await start_call(services, "rtc_meena", PHONE)
    assert "Vanakkam, Meena!" in conn.responses[0] and "again" not in conn.responses[0]
    assert "First call to this business" in accept.calls.last.request.content.decode()
    found = await conn.call_tool("search_catalog", query="mango lassi")
    await conn.call_tool("add_to_order", item_id=found["matches"][0]["item_id"], quantity=1)
    await conn.call_tool("confirm_order", customer_name="Meena Raj", fulfillment="pickup", caller_confirmed_readback=True)
    await heard_order_number(conn)
    await end_call(conn, task)

    async with services.session_factory() as db:
        person = await person_for(db, PHONE)
        customer = await db.scalar(select(Customer).where(Customer.phone == PHONE))
        order = await db.scalar(select(Order).where(Order.customer_phone == PHONE))
        platform = await profile_for(db, Scope.platform(), PHONE)
    assert person.name == "Meena Raj" and customer.person_id == person.id and customer.name == "Meena Raj"
    assert (order.source, order.channel) == ("restaurant_line", "call")
    assert platform.name == "Meena Raj" and platform.orders == []  # her own-line order stays with the restaurant


def test_orders_show_where_they_came_from(client):
    async def add():
        from app.db.session import make_engine, make_session_factory
        engine = make_engine(client.db_url)
        async with make_session_factory(engine)() as db:
            db.add(_order(client.ids["shop"], 1050, "vanakkamiq", "whatsapp"))
            await db.commit()
        await engine.dispose()
    asyncio.run(add())
    sign_in(client)
    board = client.get("/app/orders/board").text
    assert "Your line · Call" in board and "VanakkamIQ · WhatsApp" in board
    assert order_badge("vanakkamiq", "whatsapp_call") == "VanakkamIQ · WhatsApp call"


async def test_a_business_without_a_dedicated_line(services):
    data, errors = parse_form(valid_form(phone_line="none", phone_number="", owner_email="noline@example.com"))
    assert errors == [] and data.phone_number is None
    _, errors = parse_form(valid_form(phone_line="active", phone_number=""))
    assert any("phone number is required" in e for e in errors)
    async with services.session_factory() as db:
        created = await create_business(db, data)
        numbers = list(await db.scalars(select(PhoneNumber).where(PhoneNumber.business_id == created.business.id)))
        checks = {c.label: c for c in await setup_checklist(db, created.business)}
    assert numbers == [] and created.business.phone_line == "none"
    assert "VanakkamIQ only" in checks["Dedicated phone line"].detail


@respx.mock
async def test_only_an_active_line_answers(services):
    reject = respx.post(url__regex=REJECT).mock(return_value=httpx.Response(200))
    async with services.session_factory() as db:
        (await db.scalar(select(Business))).phone_line = "paused"
        await db.commit()
    session = await services.call_manager.handle_incoming("rtc_paused_line", [
        {"name": "From", "value": f"<sip:{PHONE}@sip.telnyx.com>"},
        {"name": "To", "value": f"<sip:{DEMO_NUMBER}@sip.api.openai.com>"}])
    assert session is None and reject.called


def test_migration_gives_existing_customers_a_profile(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    db_file = (tmp_path / "upgrade.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("DATABASE_SCHEMA", "")
    get_settings.cache_clear()
    try:
        command.upgrade(Config("alembic.ini"), "0008")
        with sqlite3.connect(db_file) as conn:
            conn.executemany(
                "INSERT INTO customers (business_id, phone, name, order_count, created_at, last_call_at) VALUES (?,?,?,?,?,?)",
                [(1, PHONE, "Old name", 1, "2026-01-01", "2026-01-02"), (2, PHONE, "Priya", 3, "2026-02-01", "2026-03-01"),
                 (1, "+15550000000", None, 0, "2026-01-05", None)])
        command.upgrade(Config("alembic.ini"), "head")
    finally:
        get_settings.cache_clear()
    with sqlite3.connect(db_file) as conn:
        people = dict(conn.execute("SELECT phone, name FROM people").fetchall())
        links = conn.execute("SELECT COUNT(DISTINCT person_id), COUNT(*) FROM customers WHERE phone = ?", (PHONE,)).fetchone()
        sources = conn.execute("SELECT COUNT(*) FROM pragma_table_info('orders') WHERE name IN ('source','channel')").fetchone()
    assert people == {PHONE: "Priya", "+15550000000": None}  # the most recent name wins
    assert links == (1, 2) and sources == (2,)
