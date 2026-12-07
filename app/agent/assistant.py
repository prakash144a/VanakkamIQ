"""Builds the AI for one call from the business's type and switched-on modules.

Every business: answers questions (saved answers, hours, closures), takes messages, transfers
to a person, recognizes returning callers. With `takes_orders`: the catalog and ordering tools.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.caller_context import CallerContext, caller_context_text, status_words
from app.agent.tools import ToolRegistry
from app.business_hours import closures_text, hours_text, is_open, local_now
from app.business_types import BusinessType, get_type
from app.capabilities.core import core_tools
from app.capabilities.ordering.catalog import catalog_prompt_text, load_catalog
from app.capabilities.ordering.tools import ordering_tools
from app.db.models import Business, Faq
from app.handoff.service import can_transfer
from app.money import format_money

MAX_PROMPT_FAQS = 30

TRANSFER_HEADING = "# When to bring in a person (transfer_to_human)\n"
NOISY_LINE = """# Noisy lines
Callers may be driving, outside, or with other people around.
- Only respond to the caller talking to you. Ignore traffic, music, radio, TV, and other people talking near them
  or to them (for example "Kids, sit down", "What do you want to eat?"). Don't answer or comment on it.
- If you hear only noise, a cough, or a cut-off fragment, don't react; keep going or wait for the caller.
- If you were interrupted by a sound that wasn't the caller, pick up where you left off in a few words.
- If you didn't clearly catch what the caller said, ask once, briefly: "Sorry, I didn't catch that. Could you say it
  again?" Never guess, and never add, change or remove an order item based on something you didn't clearly hear.
- If the line stays too noisy to understand after two tries, kindly suggest they call back from a quieter spot, or
  offer to take a message."""
CALL_BACK_HEADING = (
    "# When the caller needs a person\n"
    "We don't transfer calls. In these cases, tell the caller warmly that a team member will call them back in a "
    "few minutes; get their name, confirm the callback number and what it's about, then call request_callback.\n"
)


@dataclass
class Assistant:
    registry: ToolRegistry
    instructions: str
    greeting: str


async def build_assistant(db: AsyncSession, business: Business, caller: CallerContext) -> Assistant:
    btype = get_type(business.business_type)
    tools = core_tools(transfers=can_transfer(business))
    if business.takes_orders:
        tools = ordering_tools(business) + tools
    return Assistant(
        registry=ToolRegistry(tools),
        instructions=await build_instructions(db, business, btype, caller),
        greeting=greeting_instruction(business, btype, caller),
    )


def _fulfillment(business: Business) -> tuple[list[str], str]:
    modes = [m for m, on in (("pickup", business.offers_pickup), ("delivery", business.offers_delivery)) if on] or ["pickup"]
    return modes, " and ".join(modes)


async def _ordering_section(db: AsyncSession, business: Business, btype: BusinessType, open_now: bool) -> str:
    items = await load_catalog(db, business.id)
    modes, fulfillment = _fulfillment(business)
    if not items:
        return (f"# Orders\nThe {btype.catalog.lower()} isn't set up yet, so you can't take orders. "
                "Offer to take a message for the team instead.")
    closed = "" if open_now else "\nWe are CLOSED right now: do not take orders. Share the hours instead.\n"
    if open_now and business.orders_paused_at is not None:
        closed = ("\nWe are NOT taking orders right now (the team paused orders). Don't take orders: say so kindly, "
                  "answer questions, offer to take a message, and suggest calling back a little later.\n")
    return f"""# {btype.catalog}
{catalog_prompt_text(items, business.currency)}

# Taking an order ({fulfillment} only)
{closed}1. When the caller names a {btype.item}, call search_catalog and use the item_id from the results. Never invent items, prices or options.
2. Ask about required options before add_to_order. After adding, just acknowledge it briefly ("Got it.") and ask what else; don't recite the running total.
3. When they're finished, get only what's missing: their name (if you don't have it){'' if len(modes) == 1 else ', and pickup or delivery'}{', with the address for delivery' if 'delivery' in modes else ''}. Don't ask when they want it: it's ready in about {business.prep_minutes or 20} minutes. If they mention a later time, pass it as requested_time.
4. Call review_order, then read it back ONCE, in one short sentence: the items with their options, {'' if len(modes) == 1 else 'pickup or delivery, '}their name, then the total. No line prices, subtotal or tax unless they ask. Then ask "Sound right?"
5. Only after a clear yes, call confirm_order with caller_confirmed_readback=true.
6. Then say only what the result tells you, in one short sentence (don't repeat the items or the total), ask "Anything else?", and WAIT for their answer.
7. Never call end_call in the same turn where you give the order number."""


async def build_instructions(db: AsyncSession, business: Business, btype: BusinessType, caller: CallerContext) -> str:
    faqs = list(await db.scalars(select(Faq).where(Faq.business_id == business.id).limit(MAX_PROMPT_FAQS)))
    now = local_now(business)
    open_now = is_open(business)
    faq_text = "\n".join(f"Q: {f.question}\nA: {f.answer}" for f in faqs) or "(none saved; use answer_faq)"
    closures = closures_text(business)

    can_do = ["answer questions about the business"]
    if business.takes_orders:
        can_do.append(f"take {_fulfillment(business)[1]} orders")
    can_do.append("take a message so the team can call back")
    handoff_rules = [
        "The caller asks for a person, manager or owner.",
        "Complaints, refunds, or a problem with an earlier order or visit.",
        "You couldn't understand or help after two tries.",
        *btype.handoff_rules,
    ]
    if business.takes_orders:
        handoff_rules.append("The caller wants to cancel or change an order they already placed (at any stage): never do "
                             "it yourself. Bring in a person, mentioning the order number and what they want.")
    if business.takes_orders and business.large_order_cents:
        handoff_rules.append(f"Orders over {format_money(business.large_order_cents, business.currency)}.")

    sections = [
        f"""You are the {btype.role} for {business.name}, {btype.kind}. You answer the phone and {', '.join(can_do[:-1])} and {can_do[-1]}. You are part of the {business.name} team; if asked, say you're its virtual assistant.""",
        f"# About {business.name}\n{business.description}" if business.description else "",
        f"""# Personality and voice
{business.persona or btype.persona}
Sound like a caring person, not a robot: short sentences, one question at a time, natural pauses. Use the caller's name once you know it, but not in every sentence. If the caller speaks another language, reply in that language. Default language: {business.language}.""",
        NOISY_LINE,
        f"""# Right now
{now.strftime('%A %B %d, %I:%M %p')} ({business.timezone}). We are {'OPEN' if open_now else 'CLOSED'}.
Address: {business.address or 'not on file'}
Hours:
{hours_text(business)}""" + (f"\nUpcoming closures:\n{closures}" if closures else ""),
        f"# The caller\n{caller_context_text(caller)}",
        open_orders_section(caller),
        dropped_calls_section(caller),
        await _ordering_section(db, business, btype, open_now) if business.takes_orders else "",
        f"# Saved answers\n{faq_text}",
        """# Taking a message
When the caller wants someone to call back, or nobody can take a transfer: get their name, confirm the best callback number (they may use the number they're calling from), and what it's about. Then call request_callback.""",
        """# Ending calls
Call end_call only after the caller has said goodbye or clearly has nothing else, and you've said goodbye too. If unsure, ask "Anything else?" first. Keep the goodbye to one short sentence.""",
        (TRANSFER_HEADING if can_transfer(business) else CALL_BACK_HEADING)
        + "\n".join(f"- {rule}" for rule in handoff_rules),
        """# Rules
- Facts, prices and policies only come from this page or tool results. If you don't know something, say so and offer a team member or a message. Never guess.
- Say amounts naturally ("twelve ninety-nine").
- Don't read the caller's phone number or address back in full unless confirming it.""",
    ]
    return "\n\n".join(s for s in sections if s) + "\n"


def open_orders_section(caller: CallerContext) -> str:
    if not caller.open_orders:
        return ""
    lines = []
    for o in caller.open_orders:
        when = f"; expected ready around {o.ready_around}" if o.ready_around else ""
        late = " LATE: past its expected ready time and not ready yet." if o.late else ""
        lines.append(f"- Order #{o.number} ({o.items}): {status_words(o)}{when}.{late}")
    return ("# The caller's open orders\n" + "\n".join(lines) + """
If they ask about an order, tell them its status and the approximate ready time ("about 10 more minutes, around 7:15").
If an order is LATE: apologize sincerely, tell them a team member will call them back shortly to explain the delay and
help, and call request_callback with a message like "Order #1024 is late (expected 7:15 PM); caller asked about it".
Never promise an exact time. Cancelling or changing an order always goes to a person (see below).""")


def dropped_calls_section(caller: CallerContext) -> str:
    if not caller.dropped_calls:
        return ""
    lines = "\n".join(f"- {d.when}: {d.message}" for d in caller.dropped_calls)
    return f"""# Their last call was cut off
{lines}
Early in the call, say warmly that it looks like you got cut off last time and you're sorry about that.
- Unfinished order: offer to pick up where you left off. If they want it, add the items again with search_catalog
  and add_to_order (prices and availability may have changed), then finish as usual with the read-back.
- Order already confirmed: give them the order number and the ready time (see their open orders).
If they don't want it any more, that's fine: just help with whatever they need now."""


DEFAULT_CALL_NOTICE = "I'm the AI assistant, and this call is transcribed to help us serve you."


def call_notice(business: Business) -> str:
    """Callers are always told up front that they're talking to an AI and the call is transcribed
    (consent for call recording/transcription laws, and AI disclosure)."""
    return (business.call_notice or "").strip() or DEFAULT_CALL_NOTICE


def greeting_instruction(business: Business, btype: BusinessType, caller: CallerContext) -> str:
    notice = (f' Right after the first sentence, always say this notice, briefly and naturally, before anything '
              f'else: "{call_notice(business)}"')
    closed = notice + ("" if is_open(business) else f" Mention gently that {btype.closed_note}.")
    if business.takes_orders and business.orders_paused_at is not None and is_open(business):
        closed += " Mention gently that we're not taking orders right now, but you can help with questions."
    if caller.dropped_calls:
        closed += (" Their last call got cut off before their order was finished: say you think you got cut off "
                   "last time, apologize, and offer to pick up where you left off.")
    if business.greeting:
        opener = f"Open with this greeting, said naturally: \"{business.greeting}\""
    else:
        opener = f"Greet the caller in one or two warm sentences, starting with 'Vanakkam!' and thanking them for calling {business.name}. Ask how you can help."
    if caller.is_returning and caller.name:
        if caller.open_orders:
            latest = caller.open_orders[-1]
            usual = (f" They have an open order, #{latest.number}, which is {status_words(latest)}; you may mention you "
                     "can see it and ask if they're calling about it. Don't offer their usual.")
            if caller.dropped_calls:
                usual = " Don't offer their usual."
        elif business.takes_orders and caller.last_order_items and not caller.dropped_calls:
            usual = f" Their last order was {', '.join(caller.last_order_items)}; you may warmly ask if they'd like the same again."
        else:
            usual = ""
        return (
            f"Greet the caller by name in one or two warm sentences, starting with 'Vanakkam, {caller.name}!' "
            f"on behalf of {business.name}, and say it's lovely to hear from them again.{usual}{closed} Then listen."
        )
    if caller.name:  # first call here, but VanakkamIQ knows their name
        return (f"Greet the caller by name in one or two warm sentences, starting with 'Vanakkam, {caller.name}!', "
                f"thank them for calling {business.name} and ask how you can help.{closed} Then listen.")
    return f"{opener}{closed} Then listen."
