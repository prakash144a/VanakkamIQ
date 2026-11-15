"""Ordering tools for the voice agent: thin wrappers over the common ordering core (app/core/ordering.py).

The core decides; these turn its results and refusals into what the AI should say on a call.
"""

from app.agent.tools import Tool, ToolContext, schema
from app.business_hours import clock_time
from app.business_types import get_type
from app.capabilities.ordering import orders
from app.capabilities.ordering.catalog import item_view
from app.core import ordering as core
from app.core.ordering import MAX_QUANTITY, Cart, OrderingError
from app.db.models import Business
from app.money import format_money

PAUSED = ("The restaurant just paused taking orders. Apologize, say they're not taking orders right now, offer to "
          "take a message, and suggest calling back a little later.")

# What the AI is told when the core refuses something.
SAY = {
    "closed": "We're closed, so orders can't be taken now. Share the opening hours.",
    "paused": PAUSED,
    "quantity": f"Quantity must be between 1 and {MAX_QUANTITY}.",
    "unknown_item": "Unknown item_id. Use search_catalog first.",
    "no_open_order": "There is no open order.",
    "unknown_line": "Unknown line_id. Call review_order to see the lines.",
    "bad_fulfillment": "fulfillment must be pickup or delivery.",
    "needs_address": "Ask for the delivery address first.",
    "needs_name": "Ask for the caller's name first.",
    "no_delivery": "We don't deliver. Offer pickup instead.",
    "no_pickup": "We only deliver. Ask for the delivery address.",
    "pickup_only": "Orders through VanakkamIQ are pickup only for now. Offer pickup.",
}


def _refused(exc: OrderingError) -> dict:
    if exc.code == "needs_options":
        return {"ok": False, "needs": exc.detail}
    if exc.code == "unavailable":
        return {"ok": False, "error": f"{exc.detail} is unavailable today. Suggest something similar."}
    return {"ok": False, "error": SAY.get(exc.code, exc.code)}


def cart_for(ctx: ToolContext) -> Cart:
    """The caller's cart on this call: a restaurant's own line, by phone."""
    return Cart(business_id=ctx.business_id, source=ctx.source, channel=ctx.channel,
                conversation_id=ctx.conversation_id, customer_phone=ctx.caller_phone,
                customer_id=ctx.customer_id, order_id=ctx.state.get("order_id"))


async def search_catalog(ctx: ToolContext, args: dict) -> dict:
    async with ctx.session_factory() as db:
        business = await db.get(Business, ctx.business_id)
        matches = await core.search(db, ctx.business_id, args.get("query", ""))
    if not matches:
        return {"ok": True, "matches": [], "note": "Nothing matches. Say so and suggest close alternatives."}
    return {"ok": True, "matches": [item_view(item, business.currency) for item in matches]}


async def add_to_order(ctx: ToolContext, args: dict) -> dict:
    cart = cart_for(ctx)
    async with ctx.session_factory() as db:
        business = await db.get(Business, ctx.business_id)
        try:
            quantity = int(args.get("quantity") or 1)
            order, item = await core.add_item(db, cart, business, int(args["item_id"]), quantity,
                                              args.get("options") or [], args.get("special_instructions"))
        except OrderingError as exc:
            return _refused(exc)
        view = orders.order_view(order, business.currency)
        large = business.large_order_cents and order.total_cents > business.large_order_cents
        await db.commit()
    ctx.state["order_id"] = cart.order_id
    result = {"ok": True, "added": f"{quantity} x {item.name}", "order": view}
    if large:
        result["note"] = "This is now a large order. After reviewing it, offer a team member to confirm it (as your rules for bringing in a person say)."
    return result


async def update_order_item(ctx: ToolContext, args: dict) -> dict:
    async with ctx.session_factory() as db:
        business = await db.get(Business, ctx.business_id)
        quantity = args.get("quantity")
        try:
            order = await core.change_line(db, cart_for(ctx), business, int(args["line_id"]),
                                           quantity=int(quantity) if quantity is not None else None,
                                           instructions=args.get("special_instructions"))
        except OrderingError as exc:
            return _refused(exc)
        view = orders.order_view(order, business.currency)
        await db.commit()
    return {"ok": True, "order": view}


async def remove_from_order(ctx: ToolContext, args: dict) -> dict:
    return await update_order_item(ctx, {"line_id": args["line_id"], "quantity": 0})


async def review_order(ctx: ToolContext, args: dict) -> dict:
    async with ctx.session_factory() as db:
        business = await db.get(Business, ctx.business_id)
        order = await core.current(db, cart_for(ctx))
        if order is None or not order.items:
            return {"ok": True, "order": None, "note": "The order is empty."}
        return {"ok": True, "order": orders.order_view(order, business.currency),
                "read_back": "One short sentence: the items with their options, then the total. "
                             "No line prices, subtotal or tax unless the caller asks."}


async def confirm_order(ctx: ToolContext, args: dict) -> dict:
    if not args.get("caller_confirmed_readback"):
        return {"ok": False, "error": "First read back every item and the total, and get a clear yes from the caller."}
    fulfillment = args.get("fulfillment", "pickup")
    name = (args.get("customer_name") or "").strip()
    async with ctx.session_factory() as db:
        business = await db.get(Business, ctx.business_id)
        try:
            order = await core.place(db, cart_for(ctx), business, customer_name=name, fulfillment=fulfillment,
                                     delivery_address=args.get("delivery_address"),
                                     requested_time=args.get("requested_time"), notes=args.get("notes"))
        except OrderingError as exc:
            if exc.code == "no_open_order":
                return {"ok": False, "error": "There is no open order to confirm."}
            return _refused(exc)
        await db.commit()

    ctx.state["customer_name"] = name
    ctx.state["confirmed_order_id"] = order.id
    await core.announce(order, business, ctx.notifier, ctx.bus)
    ready_around = clock_time(order.ready_by, business)
    texting = (ctx.channel == "call" and order.customer_phone and business.sms_order_confirmed is not False
               and ctx.notifier.can_text(business))
    when = "out for delivery" if fulfillment == "delivery" else "ready"
    say = f"You're all set, {name}! Order {order.number}, {when} around {ready_around}."
    if texting:
        say += " We'll text you a link to follow it."
    elif ctx.channel != "call" and (link := ctx.notifier.status_link(order)):
        say += f" Follow it here: {link}"
    return {
        "ok": True,
        "order_number": order.number,
        "total": format_money(order.total_cents, business.currency),
        "ready_in_minutes": business.prep_minutes or 20,
        "ready_around": ready_around,
        "instruction": (f'Say this, naturally, and nothing more: "{say} Anything else?" Don\'t repeat the items or '
                        "the total. If they asked for a later time, say that time instead. Then wait for their answer."),
    }


def ordering_tools(business: Business | None) -> list[Tool]:
    """business=None: the VanakkamIQ common number, before a restaurant is chosen (generic wording)."""
    if business is None:
        noun, modes = "item", ["pickup", "delivery"]
    else:
        noun = get_type(business.business_type).item
        modes = [m for m, on in (("pickup", business.offers_pickup), ("delivery", business.offers_delivery)) if on] or ["pickup"]
    return [
        Tool("search_catalog", f"Find a {noun} by what the caller said. Use before adding anything to the order.",
             schema({"query": {"type": "string", "description": f"The {noun} as the caller said it"}}, ["query"]),
             search_catalog),
        Tool("add_to_order", f"Add a {noun} to the caller's order.",
             schema({
                 "item_id": {"type": "integer", "description": "item_id from search_catalog"},
                 "quantity": {"type": "integer", "minimum": 1},
                 "options": {"type": "array", "items": {"type": "string"}, "description": "Chosen option names"},
                 "special_instructions": {"type": "string"},
             }, ["item_id", "quantity"]),
             add_to_order),
        Tool("update_order_item", "Change the quantity (0 removes it) or special instructions of an order line.",
             schema({
                 "line_id": {"type": "integer"},
                 "quantity": {"type": "integer", "minimum": 0},
                 "special_instructions": {"type": "string"},
             }, ["line_id"]),
             update_order_item),
        Tool("remove_from_order", "Remove a line from the order.",
             schema({"line_id": {"type": "integer"}}, ["line_id"]), remove_from_order),
        Tool("review_order", "Get the current order with line ids, prices and total.", schema({}), review_order),
        Tool("confirm_order", "Place the order after reading it back and getting the caller's yes.",
             schema({
                 "customer_name": {"type": "string"},
                 "fulfillment": {"type": "string", "enum": modes},
                 "delivery_address": {"type": "string"},
                 "requested_time": {"type": "string", "description": "e.g. 'ASAP' or '7:15 PM'"},
                 "notes": {"type": "string"},
                 "caller_confirmed_readback": {"type": "boolean", "description": "True only after the caller said yes to the read-back"},
             }, ["customer_name", "fulfillment", "caller_confirmed_readback"]),
             confirm_order),
    ]
