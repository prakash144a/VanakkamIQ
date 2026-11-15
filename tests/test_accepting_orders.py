"""The "Accepting orders" switch on the orders board."""

import json
from datetime import datetime, timezone

import httpx
import respx
from sqlalchemy import select

from app.db.models import Business
from tests.test_call_flow import ACCEPT, end_call, start_call
from tests.test_dashboard import client, csrf_from, get, sign_in  # noqa: F401 - client is a fixture


def test_staff_pause_and_resume_orders(client):
    sign_in(client)
    page = client.get("/app/orders")
    assert 'aria-label="Accepting orders"' in page.text and "Not accepting orders" not in page.text
    token = csrf_from(page.text)
    client.post("/app/orders/accepting", data={"csrf": token, "accepting": "0"})
    assert get(client, Business, client.ids["shop"]).orders_paused_at is not None
    paused = client.get("/app/orders").text
    assert "Not accepting orders" in paused and "Orders paused" in paused
    client.post("/app/orders/accepting", data={"csrf": token, "accepting": "1"})
    assert get(client, Business, client.ids["shop"]).orders_paused_at is None
    assert client.post("/app/orders/accepting", data={"accepting": "0"}).status_code == 403  # needs csrf


@respx.mock
async def test_paused_ai_takes_no_orders_but_still_helps(services):
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    async with services.session_factory() as db:
        (await db.scalar(select(Business))).orders_paused_at = datetime.now(timezone.utc)
        await db.commit()
    _, task, conn = await start_call(services, "rtc_paused", "+15551230000")
    instructions = json.loads(accept.calls.last.request.content)["instructions"]
    assert "NOT taking orders right now" in instructions
    assert "not taking orders right now" in conn.responses[0]
    found = await conn.call_tool("search_catalog", query="mango lassi")  # questions still work
    assert found["ok"] is True
    added = await conn.call_tool("add_to_order", item_id=found["matches"][0]["item_id"], quantity=1)
    assert added["ok"] is False and "paused" in added["error"]
    await end_call(conn, task)
