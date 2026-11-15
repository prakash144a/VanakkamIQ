"""A caller ringing back about an order: status, approximate ready time, late apology, and
cancel/change requests always going to a person."""

from datetime import datetime, timedelta, timezone

import httpx
import respx
from sqlalchemy import select

from app.agent.caller_context import load_open_orders
from app.business_hours import clock_time
from app.db.models import Business, Order
from tests.test_call_flow import ACCEPT, end_call, heard_order_number, start_call

PHONE = "+15551230000"


async def place_order(services, prep_minutes: int = 25) -> None:
    async with services.session_factory() as db:
        (await db.scalar(select(Business))).prep_minutes = prep_minutes
        await db.commit()
    _, task, conn = await start_call(services, "rtc_order", PHONE)
    found = await conn.call_tool("search_catalog", query="mango lassi")
    await conn.call_tool("add_to_order", item_id=found["matches"][0]["item_id"], quantity=2)
    result = await conn.call_tool("confirm_order", customer_name="Priya", fulfillment="pickup", caller_confirmed_readback=True)
    assert result["ok"] is True and result["ready_in_minutes"] == prep_minutes
    assert result["ready_around"] and result["ready_around"] in result["instruction"]
    await heard_order_number(conn)
    await end_call(conn, task)


@respx.mock
async def test_ready_time_is_order_time_plus_preparation_time(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    await place_order(services, prep_minutes=25)
    async with services.session_factory() as db:
        order = await db.scalar(select(Order))
        assert (order.ready_by.replace(tzinfo=None) - order.confirmed_at.replace(tzinfo=None)) == timedelta(minutes=25)


@respx.mock
async def test_caller_hears_status_and_ready_time(services):
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    await place_order(services)
    async with services.session_factory() as db:
        order = await db.scalar(select(Order))
        order.status = "in_progress"
        business = await db.scalar(select(Business))
        around = clock_time(order.ready_by, business)
        await db.commit()

    _, task, conn = await start_call(services, "rtc_again", PHONE)
    instructions = accept.calls.last.request.content.decode()
    assert "The caller's open orders" in instructions
    assert f"Order #1001 (2 x Mango Lassi): being prepared; expected ready around {around}" in instructions
    assert "LATE" not in instructions.split("open orders")[1].split("If they ask")[0]
    assert "cancel or change an order they already placed" in instructions  # always a person
    assert "open order, #1001" in conn.responses[0] and "same again" not in conn.responses[0]
    await end_call(conn, task)


@respx.mock
async def test_late_order_gets_an_apology_and_a_callback(services):
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    await place_order(services)
    async with services.session_factory() as db:
        order = await db.scalar(select(Order))
        order.status = "in_progress"
        order.ready_by = datetime.now(timezone.utc) - timedelta(minutes=10)
        await db.commit()

    _, task, conn = await start_call(services, "rtc_late", PHONE)
    instructions = accept.calls.last.request.content.decode()
    assert "LATE: past its expected ready time" in instructions
    assert "apologize sincerely" in instructions and "request_callback" in instructions
    result = await conn.call_tool("request_callback", name="Priya", message="Order #1001 is late; caller asked about it")
    assert result["ok"] is True
    await end_call(conn, task)


async def test_only_recent_unfinished_orders_count(services):
    now = datetime.now(timezone.utc)
    async with services.session_factory() as db:
        business = await db.scalar(select(Business))
        business.takes_orders = True
        for number, status, age, ready_in in ((1, "ready", 1, -5), (2, "completed", 1, -5), (3, "cancelled", 1, 5),
                                               (4, "in_progress", 30, 5), (5, "confirmed", 0.2, 10)):
            confirmed = now - timedelta(hours=age)
            db.add(Order(business_id=business.id, number=number, status=status, customer_phone=PHONE,
                         fulfillment="pickup", confirmed_at=confirmed, ready_by=now + timedelta(minutes=ready_in)))
        await db.commit()
        found = await load_open_orders(db, business, PHONE, now)
    assert [o.number for o in found] == [1, 5]
    assert found[0].late is False  # ready orders are never late
    assert found[0].ready_around and not found[1].late
