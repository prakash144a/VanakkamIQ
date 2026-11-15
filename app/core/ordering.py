"""Ordering, the same for every channel: search the catalog, build a cart, place the order.

Channels (the voice agent today; WhatsApp and SMS later) hold a `Cart` and call these functions.
They turn the results and `OrderingError` codes into their own words; nothing here speaks to a caller.
"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.business_hours import is_open
from app.capabilities.ordering import orders
from app.capabilities.ordering.catalog import load_catalog, resolve_modifiers, search_items
from app.core.people import link_customer, note_person
from app.core import platform
from app.core.scope import CHANNELS, RESTAURANT_LINE, SOURCES, VANAKKAMIQ
from app.db.models import Business, CatalogItem, Customer, Order, OrderItem

MAX_QUANTITY = 50


class OrderingError(Exception):
    """A request the core refused. `code` says why; `detail` carries specifics (e.g. missing options)."""

    def __init__(self, code: str, detail=None) -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


@dataclass
class Cart:
    """One customer's order in progress at one business, on one channel."""

    business_id: int
    source: str = RESTAURANT_LINE
    channel: str = "call"
    conversation_id: int | None = None
    customer_phone: str | None = None
    customer_id: int | None = None
    order_id: int | None = None  # the draft, once something is added

    def __post_init__(self) -> None:
        if self.source not in SOURCES or self.channel not in CHANNELS:
            raise ValueError(f"Unknown order source or channel: {self.source}/{self.channel}")


def check_accepting(business: Business) -> None:
    if not is_open(business):
        raise OrderingError("closed")
    if business.orders_paused_at is not None:
        raise OrderingError("paused")


async def search(db: AsyncSession, business_id: int, query: str) -> list[CatalogItem]:
    return [item for item, _score in search_items(await load_catalog(db, business_id), query)]


async def current(db: AsyncSession, cart: Cart) -> Order | None:
    return await db.get(Order, cart.order_id) if cart.order_id else None


async def _draft(db: AsyncSession, cart: Cart) -> Order:
    order = await current(db, cart)
    if order is not None and order.status == "draft":
        return order
    order = Order(business_id=cart.business_id, conversation_id=cart.conversation_id, customer_id=cart.customer_id,
                  customer_phone=cart.customer_phone, source=cart.source, channel=cart.channel, items=[])
    db.add(order)
    await db.flush()
    cart.order_id = order.id
    return order


async def add_item(db: AsyncSession, cart: Cart, business: Business, item_id: int, quantity: int,
                   options: list[str] | None = None, instructions: str | None = None) -> tuple[Order, CatalogItem]:
    if not 1 <= quantity <= MAX_QUANTITY:
        raise OrderingError("quantity")
    check_accepting(business)
    item = await db.get(CatalogItem, item_id)
    if item is None or item.business_id != cart.business_id:
        raise OrderingError("unknown_item")
    if not item.is_available:
        raise OrderingError("unavailable", item.name)
    modifiers, problems = resolve_modifiers(item, options or [])
    if problems:
        raise OrderingError("needs_options", problems)
    order = await _draft(db, cart)
    orders.add_line(order, item, quantity, modifiers, instructions)
    orders.recalc(order, business.tax_rate_bps)
    await db.flush()
    return order, item


async def change_line(db: AsyncSession, cart: Cart, business: Business, line_id: int, *,
                      quantity: int | None = None, instructions: str | None = None) -> Order:
    """Set a line's quantity (0 removes it) and/or its special instructions."""
    order = await current(db, cart)
    if order is None or order.status != "draft":
        raise OrderingError("no_open_order")
    line: OrderItem | None = next((li for li in order.items if li.id == line_id), None)
    if line is None:
        raise OrderingError("unknown_line")
    if quantity is not None:
        if quantity <= 0:
            order.items.remove(line)
        elif quantity > MAX_QUANTITY:
            raise OrderingError("quantity")
        else:
            orders.set_quantity(line, quantity)
    if instructions is not None and line in order.items:
        line.special_instructions = instructions or None
    orders.recalc(order, business.tax_rate_bps)
    await db.flush()
    return order


async def place(db: AsyncSession, cart: Cart, business: Business, *, customer_name: str, fulfillment: str,
                delivery_address: str | None = None, requested_time: str | None = None,
                notes: str | None = None) -> Order:
    """Confirm the cart as an order: number, ready time, customer record and VanakkamIQ profile."""
    name = (customer_name or "").strip()
    if fulfillment not in ("pickup", "delivery"):
        raise OrderingError("bad_fulfillment")
    if fulfillment == "delivery" and not delivery_address:
        raise OrderingError("needs_address")
    if not name:
        raise OrderingError("needs_name")
    if fulfillment == "delivery" and not business.offers_delivery:
        raise OrderingError("no_delivery")
    if fulfillment == "delivery" and cart.source == VANAKKAMIQ and not platform.delivery_enabled():
        raise OrderingError("pickup_only")
    if fulfillment == "pickup" and not business.offers_pickup:
        raise OrderingError("no_pickup")
    if business.orders_paused_at is not None:
        raise OrderingError("paused")
    order = await current(db, cart)
    if order is None or order.status != "draft" or not order.items:
        raise OrderingError("no_open_order")
    await orders.confirm(db, order, customer_name=name, fulfillment=fulfillment, delivery_address=delivery_address,
                         requested_time=requested_time, notes=notes, prep_minutes=business.prep_minutes or 20)
    if order.customer_id is not None:
        customer = await db.get(Customer, order.customer_id)
        await link_customer(db, customer, name)  # the name they just confirmed is their name everywhere
    elif order.customer_phone:
        await note_person(db, order.customer_phone, name)
    return order


async def announce(order: Order, business: Business, notifier, bus) -> None:
    """After an order is placed: texts (customer and staff) and the live orders board."""
    await notifier.order_confirmed(business, order)
    bus.publish(business.id, {
        "type": "order.confirmed", "order_id": order.id, "number": order.number,
        "conversation_id": order.conversation_id, "total": orders.order_view(order, business.currency)["total"],
    })
