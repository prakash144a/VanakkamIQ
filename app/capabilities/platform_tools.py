"""Tools for the VanakkamIQ common number: choose a restaurant, then order with the usual tools.

Until a restaurant is chosen the ordering tools refuse; once chosen, they work on that restaurant
(the cart's source is "vanakkamiq"). Messages go to that restaurant's Return calls, or to
VanakkamIQ's own inbox when no restaurant is involved.
"""

from app.agent.tools import Tool, ToolContext, schema
from app.business_hours import hours_text, is_open
from app.capabilities.ordering.catalog import catalog_prompt_text, load_catalog
from app.capabilities.ordering.tools import ordering_tools
from app.core import geo
from app.core.discovery import find_dishes, nearby_restaurants
from app.core.people import save_location, saved_location
from app.core.platform import find_restaurants, fulfillment_modes
from app.db.models import Business, CatalogItem, Conversation, Handoff, Order
from app.handoff.service import request_callback as restaurant_callback
from app.voice.sip_headers import normalize_e164

MAX_MENU_CHARS = 6000


async def find_restaurant(ctx: ToolContext, args: dict) -> dict:
    async with ctx.session_factory() as db:
        matches = await find_restaurants(db, args.get("name", ""))
    if not matches:
        return {"ok": True, "restaurants": [], "note": "No participating restaurant by that name. Say so, and ask them "
                "to spell it or name another. Don't guess."}
    return {"ok": True, "restaurants": [{
        "restaurant_id": m.business.id, "name": m.business.name, "address": m.business.address or "",
        "open_now": is_open(m.business), "taking_orders": m.accepting,
    } for m in matches], "note": "If more than one fits, ask which one (name and area) before select_restaurant."}


async def _near(ctx: ToolContext) -> tuple[float, float] | None:
    if ctx.state.get("location"):
        return tuple(ctx.state["location"])
    if ctx.caller_phone:
        async with ctx.session_factory() as db:
            saved = await saved_location(db, ctx.caller_phone)
        if saved:
            return saved[0]
    return None


async def find_dish(ctx: ToolContext, args: dict) -> dict:
    """A dish or a craving, across every restaurant: open ones taking orders first, then nearest."""
    near = await _near(ctx)
    async with ctx.session_factory() as db:
        matches = await find_dishes(db, args.get("query", ""), near, geo.radius_miles() if near else None)
    if not matches:
        return {"ok": True, "dishes": [], "note": "Nothing matches. Ask what else they'd like, or which restaurant."}
    dishes = [{
        "dish": m.item.name, "price": f"{m.item.price_cents / 100:.2f}", "description": m.item.description or "",
        "restaurant_id": m.business.id, "restaurant": m.business.name, "taking_orders": m.accepting,
        **({"miles": round(m.miles, 1)} if m.miles is not None else {}),
    } for m in matches]
    note = ("Offer the best few (dish, restaurant and, when known, distance); if they pick one, call "
            "select_restaurant with its restaurant_id, then add it to the order.")
    if near is None:
        note += " You don't know where they are: offer to find places near them (ask for their location or ZIP code)."
    return {"ok": True, "dishes": dishes, "note": note}


async def nearby(ctx: ToolContext, args: dict) -> dict:
    near = await _near(ctx)
    if near is None:
        return {"ok": False, "error": "You don't know where they are yet: ask for their location or ZIP code, then call set_location."}
    async with ctx.session_factory() as db:
        found = await nearby_restaurants(db, near, geo.radius_miles())
    return {"ok": True, "restaurants": [{
        "restaurant_id": b.id, "name": b.name, "miles": round(m, 1), "open_now": is_open(b),
        "taking_orders": is_open(b) and b.orders_paused_at is None} for b, m in found],
        **({} if found else {"note": "No participating restaurants near them yet."})}


async def set_location(ctx: ToolContext, args: dict) -> dict:
    """An address, area or ZIP code they gave: remembered on their profile for later orders."""
    place = await geo.geocoder().find(args.get("place", ""))
    if place is None:
        if not geo.geocoder().configured:
            return {"ok": False, "error": "Places can't be looked up right now. Ask which restaurant they'd like instead."}
        return {"ok": False, "error": "Couldn't find that place. Ask for a ZIP code or a fuller address."}
    ctx.state["location"] = [place.latitude, place.longitude]
    if ctx.caller_phone:
        async with ctx.session_factory() as db:
            await save_location(db, ctx.caller_phone, place.latitude, place.longitude, place.label)
            await db.commit()
    return {"ok": True, "place": place.label, "instruction": "Briefly confirm the place, then continue."}


async def dish_photo(ctx: ToolContext, args: dict) -> dict:
    """Send a dish's photo with the next reply (chat)."""
    async with ctx.session_factory() as db:
        item = await db.get(CatalogItem, int(args["item_id"]))
        photos = list(item.photos) if item is not None else []
    if item is None or not photos:
        return {"ok": False, "error": "No photo of that dish yet. Describe it instead."}
    if ctx.channel == "call":
        return {"ok": False, "error": "Photos can only be sent in a chat. Describe it instead."}
    ctx.state["photo_to_send"] = photos[0].key
    return {"ok": True, "dish": item.name, "instruction": "The photo goes out with your reply; mention it briefly."}


async def select_restaurant(ctx: ToolContext, args: dict) -> dict:
    async with ctx.session_factory() as db:
        business = await db.get(Business, int(args["restaurant_id"]))
        if business is None or not (business.is_active and business.listed and business.takes_orders):
            return {"ok": False, "error": "That restaurant isn't taking orders through VanakkamIQ. Use find_restaurant."}
        previous = ctx.state.get("order_id")
        if previous and ctx.business_id not in (None, business.id):
            old = await db.get(Order, previous)
            if old is not None and old.status == "draft":
                old.status = "cancelled"  # a cart at another restaurant doesn't carry over
            ctx.state.pop("order_id", None)
        items = await load_catalog(db, business.id)
        await db.commit()
    ctx.business_id = business.id
    ctx.customer_id = None
    ctx.state["restaurant_id"] = business.id
    modes = fulfillment_modes(business)
    result = {"ok": True, "restaurant_id": business.id, "name": business.name, "address": business.address or "",
              "fulfillment": modes, "payment": "at the restaurant", "ready_in_minutes": business.prep_minutes or 20}
    if not modes:
        result.update(taking_orders=False, instruction=f"{business.name} only delivers, and orders through VanakkamIQ "
                                                       "are pickup only for now: say so and offer another restaurant.")
    elif not is_open(business):
        result.update(open_now=False, hours=hours_text(business),
                      instruction=f"{business.name} is closed right now: say so, share the hours, and offer another restaurant.")
    elif business.orders_paused_at is not None:
        result.update(open_now=True, taking_orders=False,
                      instruction=f"{business.name} isn't taking orders right now: say so kindly and offer another restaurant.")
    else:
        menu = catalog_prompt_text(items, business.currency)
        result.update(open_now=True, taking_orders=True, menu=menu[:MAX_MENU_CHARS],
                      instruction=f"Tell the caller you can take their order from {business.name}. "
                                  "Use search_catalog for each thing they ask for.")
    return result


async def request_callback(ctx: ToolContext, args: dict) -> dict:
    """A restaurant's matter (an order, a late or wrong order, a change) goes to that restaurant;
    anything else goes to VanakkamIQ."""
    restaurant_id = args.get("restaurant_id") or ctx.business_id
    message = args.get("message") or ""
    if restaurant_id:
        saved = ctx.business_id
        ctx.business_id = int(restaurant_id)
        try:
            return await restaurant_callback(ctx, args.get("name"), args.get("phone"), f"Via VanakkamIQ: {message}")
        finally:
            ctx.business_id = saved
    phone = normalize_e164(args["phone"]) if args.get("phone") else ctx.caller_phone
    async with ctx.session_factory() as db:
        convo = await db.get(Conversation, ctx.conversation_id)
        convo.status = "escalated"
        db.add(Handoff(business_id=None, conversation_id=ctx.conversation_id, reason=message,
                       outcome="callback_requested", callback_name=args.get("name"), callback_phone=phone, message=message))
        await db.commit()
    ctx.state["escalated"] = True
    if args.get("name"):
        ctx.state.setdefault("customer_name", args["name"])
    return {"ok": True, "instruction": "Confirm someone from VanakkamIQ will call them back soon, then ask if there's "
                                       "anything else."}


def _needs_restaurant(tool: Tool) -> Tool:
    async def guarded(ctx: ToolContext, args: dict) -> dict:
        if ctx.business_id is None:
            return {"ok": False, "error": "Ask which restaurant they'd like to order from first: find_restaurant, "
                                          "then select_restaurant."}
        return await tool.handler(ctx, args)
    return Tool(tool.name, tool.description, tool.parameters, guarded)


def platform_tools() -> list[Tool]:
    from app.capabilities.core import answer_faq, end_call
    return [
        Tool("find_restaurant", "Find a participating restaurant by the name the caller says.",
             schema({"name": {"type": "string", "description": "The restaurant's name as the caller said it"}}, ["name"]),
             find_restaurant),
        Tool("find_dish", "Find a dish across every restaurant, by name or by a craving in words (\"something "
             "crispy and tangy\"). Nearby restaurants taking orders come first.",
             schema({"query": {"type": "string", "description": "The dish or craving, in the customer's words"}}, ["query"]),
             find_dish),
        Tool("nearby_restaurants", "Restaurants near the customer (needs their location).", schema({}), nearby),
        Tool("set_location", "Remember where the customer is, from an address, area or ZIP code they gave.",
             schema({"place": {"type": "string"}}, ["place"]), set_location),
        Tool("select_restaurant", "Choose the restaurant to order from (from find_restaurant). Returns its menu, "
             "whether it's open, pickup or delivery, and preparation time.",
             schema({"restaurant_id": {"type": "integer"}}, ["restaurant_id"]), select_restaurant),
        *[_needs_restaurant(t) for t in ordering_tools(None)],
        _needs_restaurant(Tool("answer_faq", "Look up the chosen restaurant's saved answer to a question.",
                               schema({"question": {"type": "string"}}, ["question"]), answer_faq)),
        Tool("request_callback", "Leave a message so someone calls the caller back: the restaurant (pass its "
             "restaurant_id) for anything about its orders or food, otherwise VanakkamIQ.",
             schema({
                 "name": {"type": "string"},
                 "phone": {"type": "string", "description": "Only if different from the number they're calling from"},
                 "message": {"type": "string", "description": "What it's about, in a sentence or two"},
                 "restaurant_id": {"type": "integer", "description": "The restaurant it's about, if any"},
             }, ["message"]), request_callback),
        Tool("end_call", "End the call after the caller is done and you've said goodbye.", schema({}), end_call),
    ]

