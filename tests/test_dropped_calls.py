"""Calls cut off (bad signal, phone out of range) before the caller heard their order number:
marked "dropped", put in Return calls, and picked up by the AI if they call again."""

import httpx
import respx
from sqlalchemy import select

from app.db.models import Business, Conversation, Handoff, Order
from app.voice.base import CallerTranscript
from tests.test_call_flow import ACCEPT, end_call, heard_order_number, start_call
from tests.test_dashboard import client, csrf_from, get, sign_in  # noqa: F401 - client is a fixture
from tests.test_onboarding import valid_form

PHONE = "+15551230000"


async def add_dosa(conn) -> None:
    found = await conn.call_tool("search_catalog", query="masala dosa")
    await conn.call_tool("add_to_order", item_id=found["matches"][0]["item_id"], quantity=1)


async def statuses(services) -> list[str]:
    async with services.session_factory() as db:
        return [c.status for c in await db.scalars(select(Conversation).order_by(Conversation.id))]


async def open_drops(services) -> list[Handoff]:
    async with services.session_factory() as db:
        return list(await db.scalars(select(Handoff).where(Handoff.kind == "dropped", Handoff.resolved_at.is_(None))))


@respx.mock
async def test_cut_off_mid_order_goes_to_return_calls(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    _, task, conn = await start_call(services, "rtc_drop", PHONE)
    await add_dosa(conn)
    await end_call(conn, task)  # the line just went dead
    assert await statuses(services) == ["dropped"]
    [drop] = await open_drops(services)
    assert drop.outcome == "callback_requested" and drop.callback_phone == PHONE
    assert "before the order was confirmed" in drop.message and "1 x Masala Dosa" in drop.message
    async with services.session_factory() as db:
        assert (await db.scalar(select(Order))).status == "cancelled"
        assert "cut off" in (await db.scalar(select(Conversation))).summary


@respx.mock
async def test_cut_off_before_hearing_the_order_number(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    _, task, conn = await start_call(services, "rtc_drop2", PHONE)
    await add_dosa(conn)
    await conn.call_tool("confirm_order", customer_name="Priya", fulfillment="pickup", caller_confirmed_readback=True)
    await end_call(conn, task)  # dropped before the AI could say the number
    assert await statuses(services) == ["dropped"]
    [drop] = await open_drops(services)
    assert "Order #1001 is confirmed" in drop.message and drop.callback_name == "Priya"
    async with services.session_factory() as db:
        assert (await db.scalar(select(Order))).status == "confirmed"  # the order still goes ahead


@respx.mock
async def test_heard_the_number_then_hung_up_is_a_normal_call(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    _, task, conn = await start_call(services, "rtc_ok", PHONE)
    await add_dosa(conn)
    await conn.call_tool("confirm_order", customer_name="Priya", fulfillment="pickup", caller_confirmed_readback=True)
    await heard_order_number(conn)
    await end_call(conn, task)
    assert await statuses(services) == ["completed"]
    assert await open_drops(services) == []


@respx.mock
async def test_switched_off_marks_the_call_but_adds_no_return_call(services):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    async with services.session_factory() as db:
        (await db.scalar(select(Business))).callback_on_drop = False
        await db.commit()
    _, task, conn = await start_call(services, "rtc_off", PHONE)
    await add_dosa(conn)
    await end_call(conn, task)
    assert await statuses(services) == ["dropped"]
    assert await open_drops(services) == []


@respx.mock
async def test_calling_again_the_ai_picks_it_up(services):
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    _, task, conn = await start_call(services, "rtc_1", PHONE)
    await add_dosa(conn)
    await end_call(conn, task)

    # A call where nobody says anything doesn't settle it.
    _, task, conn = await start_call(services, "rtc_2", PHONE)
    await end_call(conn, task)
    assert len(await open_drops(services)) == 1

    _, task, conn = await start_call(services, "rtc_3", PHONE)
    instructions = accept.calls.last.request.content.decode()
    assert "Their last call was cut off" in instructions and "1 x Masala Dosa" in instructions
    assert "cut off" in conn.responses[0] and "same again" not in conn.responses[0]
    await conn.push(CallerTranscript("Yes, we got cut off. Same order please."))
    await end_call(conn, task)
    assert await open_drops(services) == []
    async with services.session_factory() as db:
        drop = await db.scalar(select(Handoff).where(Handoff.kind == "dropped"))
    assert drop.resolved_by == "Caller called back"


def test_owner_switch_in_settings(client):
    sign_in(client)
    page = client.get("/app/settings")
    assert 'name="callback_on_drop" checked' in page.text
    form = {**valid_form(), "csrf": csrf_from(page.text)}
    form.pop("callback_on_drop", None)
    client.post("/app/settings", data=form)
    assert get(client, Business, client.ids["shop"]).callback_on_drop is False

