"""Orders through the VanakkamIQ number are pickup only, paid at the restaurant, until delivery is switched on."""

import httpx
import pytest
import respx
from sqlalchemy import select

from app.core import platform
from app.db.models import Business
from tests.test_call_flow import ACCEPT, end_call
from tests.test_phase2_common_number import start


@pytest.fixture
def delivery_off(services):
    platform.configure(services.settings)  # default: off
    yield
    services.settings.platform_delivery_enabled = False
    platform.configure(services.settings)


@respx.mock
async def test_vanakkamiq_orders_are_pickup_only(services, delivery_off):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    async with services.session_factory() as db:
        kitchen = await db.scalar(select(Business))
        kitchen.offers_delivery = True
        await db.commit()
    conn, task = await start(services, "rtc_pickup")
    chosen = await conn.call_tool("select_restaurant", restaurant_id=kitchen.id)
    assert chosen["fulfillment"] == ["pickup"] and chosen["payment"] == "at the restaurant"
    item = (await conn.call_tool("search_catalog", query="mango lassi"))["matches"][0]
    await conn.call_tool("add_to_order", item_id=item["item_id"], quantity=1)
    refused = await conn.call_tool("confirm_order", customer_name="Priya", fulfillment="delivery",
                                   delivery_address="1 Main St", caller_confirmed_readback=True)
    assert refused["ok"] is False and "pickup only" in refused["error"]
    assert (await conn.call_tool("confirm_order", customer_name="Priya", fulfillment="pickup",
                                 caller_confirmed_readback=True))["ok"] is True
    await end_call(conn, task)

    services.settings.platform_delivery_enabled = True  # when courier delivery is ready
    platform.configure(services.settings)
    conn, task = await start(services, "rtc_delivery")
    assert (await conn.call_tool("select_restaurant", restaurant_id=kitchen.id))["fulfillment"] == ["pickup", "delivery"]
    await end_call(conn, task)


@respx.mock
async def test_a_delivery_only_restaurant_isnt_offered(services, delivery_off):
    respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    async with services.session_factory() as db:
        kitchen = await db.scalar(select(Business))
        kitchen.offers_pickup, kitchen.offers_delivery = False, True
        await db.commit()
    conn, task = await start(services, "rtc_delivery_only")
    chosen = await conn.call_tool("select_restaurant", restaurant_id=kitchen.id)
    assert chosen["taking_orders"] is False and "pickup only" in chosen["instruction"]
    await end_call(conn, task)
