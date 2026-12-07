"""The AI on the VanakkamIQ common number: helps the caller choose a restaurant, then takes the order.

It works "as VanakkamIQ" (Scope.platform): it knows the caller's name and their VanakkamIQ orders,
never what they ordered on a restaurant's own line.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.assistant import NOISY_LINE, Assistant
from app.agent.caller_context import CallerContext, OpenOrder, status_words
from app.agent.tools import ToolRegistry
from app.business_hours import clock_time, local_now
from app.capabilities.platform_tools import platform_tools
from app.config import Settings
from app.core.people import profile_for
from app.core.platform import listed_restaurants, platform_business
from app.core.scope import VANAKKAMIQ, Scope
from app.db.models import Business, Order

DEFAULT_NOTICE = "I'm VanakkamIQ's AI assistant, and this call is transcribed to help us serve you."


async def load_platform_caller(db: AsyncSession, phone: str | None, display_name: str | None = None,
                               now: datetime | None = None) -> CallerContext:
    ctx = CallerContext(phone=phone, display_name=display_name)
    if not phone:
        return ctx
    profile = await profile_for(db, Scope.platform(), phone)
    ctx.name, ctx.preferred_language = profile.name, profile.preferred_language
    now = now or datetime.now(timezone.utc)
    rows = await db.execute(select(Order, Business).join(Business, Business.id == Order.business_id).where(
        Order.customer_phone == phone, Order.source == VANAKKAMIQ,
        Order.status.in_(("confirmed", "in_progress", "ready")),
        Order.confirmed_at >= now - timedelta(hours=24)).order_by(Order.confirmed_at))
    for order, business in rows:
        ready_by = order.ready_by.replace(tzinfo=timezone.utc) if order.ready_by and order.ready_by.tzinfo is None else order.ready_by
        ctx.open_orders.append(OpenOrder(
            number=order.number, status=order.status, fulfillment=order.fulfillment,
            items=", ".join(f"{i.quantity} x {i.name}" for i in order.items),
            ready_around=clock_time(ready_by, business),
            late=order.status != "ready" and ready_by is not None and ready_by < now,
            restaurant=business.name, restaurant_id=business.id))
    return ctx


def _caller_text(caller: CallerContext) -> str:
    if caller.name:
        return (f"The caller's name, from their VanakkamIQ profile, is {caller.name}. Use it, and confirm it when you "
                "take an order or a message.")
    return "A new caller, or one whose name we don't have. Ask for their name when you need it (an order or a message)."


def _orders_text(caller: CallerContext) -> str:
    if not caller.open_orders:
        return ""
    lines = "\n".join(
        f"- Order #{o.number} from {o.restaurant} (restaurant_id {o.restaurant_id}; {o.items}): {status_words(o)}"
        f"{'; expected ready around ' + o.ready_around if o.ready_around else ''}."
        f"{' LATE: past its expected ready time and not ready yet.' if o.late else ''}" for o in caller.open_orders)
    return f"""# Their open VanakkamIQ orders
{lines}
If they ask about one, give its status and approximate ready time. If one is LATE: apologize sincerely, say the
restaurant will call them back shortly, and call request_callback with that restaurant_id and a message like
"Order #1024 is late; caller asked about it". Cancelling or changing an order: never do it yourself; call
request_callback with that restaurant_id."""


async def build_platform_assistant(db: AsyncSession, settings: Settings, caller: CallerContext) -> Assistant:
    vq = platform_business(settings)
    now = local_now(vq)
    count = len(await listed_restaurants(db))
    sections = [
        f"""You are the ordering assistant for {settings.platform_name}. People call {settings.platform_name} to order pickup or delivery from participating restaurants: you help them choose the restaurant, take the order, and answer questions about their {settings.platform_name} orders. If asked, say you're {settings.platform_name}'s virtual assistant.""",
        f"""# Personality and voice
Warm, quick and clear: short sentences, one question at a time, natural pauses. Use the caller's name once you know it, but not in every sentence. If the caller speaks another language, reply in that language. Default language: {settings.platform_language}.""",
        NOISY_LINE,
        f"# Right now\n{now.strftime('%A %B %d, %I:%M %p')} ({vq.timezone}). {count} restaurant(s) take orders through {settings.platform_name}.",
        f"# The caller\n{_caller_text(caller)} You can only see orders placed through {settings.platform_name}; for an order placed directly with a restaurant, suggest calling the restaurant.",
        _orders_text(caller),
        """# Choosing the restaurant
1. Ask which restaurant they'd like to order from. If they name a dish or a craving instead, call find_dish and offer the best two or three (dish, restaurant, distance when known). For "near me", ask their ZIP code, call set_location, then nearby_restaurants.
2. Call find_restaurant with the name they say. If more than one fits, ask which one (read the name and area). Never guess.
3. Call select_restaurant with its restaurant_id. Follow its instruction: if it's closed or not taking orders, say so and offer another restaurant.
4. To switch restaurants, call select_restaurant again; the cart starts over.""",
        """# Taking the order
1. For each thing they ask for, call search_catalog and use the item_id from the results. Never invent items, prices or options.
2. Ask about required options before add_to_order. After adding, just acknowledge it briefly ("Got it.") and ask what else.
3. When they're finished, get only what's missing: their name. Orders through VanakkamIQ are pickup only for now, paid at the restaurant; if they ask for delivery, say kindly that it's coming soon.
4. Call review_order, then read it back ONCE, in one short sentence: the restaurant, the items with their options, pickup, their name, then the total (paid at the restaurant). Then ask "Sound right?"
5. Only after a clear yes, call confirm_order with caller_confirmed_readback=true, then say only what its result tells you, ask "Anything else?" and WAIT.
6. Never call end_call in the same turn where you give the order number.""",
        """# Taking a message
For anything about a restaurant's food or orders (a problem, a change, a cancellation, a late order): call request_callback with that restaurant_id; the restaurant calls them back. For anything else, call request_callback without a restaurant_id; VanakkamIQ calls them back. Get their name and confirm the callback number first.""",
        """# Ending calls
Call end_call only after the caller has said goodbye or clearly has nothing else, and you've said goodbye too. If unsure, ask "Anything else?" first. Keep the goodbye to one short sentence.""",
        """# Rules
- Facts, prices and policies only come from this page or tool results. If you don't know something, say so and offer a message. Never guess.
- Say amounts naturally ("twelve ninety-nine").
- Don't read the caller's phone number or address back in full unless confirming it.
- Allergies and food safety: never promise an item is safe; offer a message to the restaurant.""",
    ]
    return Assistant(registry=ToolRegistry(platform_tools()), instructions="\n\n".join(s for s in sections if s) + "\n",
                     greeting=platform_greeting(settings, caller))


def platform_greeting(settings: Settings, caller: CallerContext) -> str:
    notice = (f' Right after the first sentence, always say this notice, briefly and naturally, before anything else: '
              f'"{(settings.platform_call_notice or "").strip() or DEFAULT_NOTICE}"')
    if caller.name:
        opener = (f"Greet the caller by name in one or two warm sentences, starting with 'Vanakkam, {caller.name}!' and "
                  f"thanking them for calling {settings.platform_name}.")
    elif settings.platform_greeting:
        opener = f"Open with this greeting, said naturally: \"{settings.platform_greeting}\""
    else:
        opener = (f"Greet the caller in one or two warm sentences, starting with 'Vanakkam!' and thanking them for "
                  f"calling {settings.platform_name}.")
    ask = (f" They have an open order (#{caller.open_orders[-1].number} from {caller.open_orders[-1].restaurant}); you "
           "may mention you can see it and ask if they're calling about it." if caller.open_orders else
           " Ask which restaurant they'd like to order from today.")
    return f"{opener}{notice}{ask} Then listen."
