"""One chat agent for every messaging channel: the same restaurant choice, ordering, order status and
messages as the VanakkamIQ phone line, as short chat messages with tap options.

A customer's chat is one conversation (no business: it belongs to VanakkamIQ) that carries its
state between messages: the chosen restaurant, the cart, the options offered last. A cart left
idle for CHAT_CART_MINUTES is cleared. HELP, STOP, START and DELETE MY DATA are handled here,
before the AI.
"""

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.platform_assistant import _orders_text, load_platform_caller
from app.agent.tools import ToolContext, ToolRegistry
from app.business_hours import local_now
from app.capabilities.ordering import orders as order_rules
from app.capabilities.platform_tools import platform_tools
from app.channels.render import Reply, chosen_option
from app.chat.llm import ChatModel
from app.config import Settings
from app.core import referrals
from app.core.people import forget_person, note_person, person_for, save_location, saved_location, set_opt_out
from app.core.platform import platform_business
from app.core.scope import VANAKKAMIQ
from app.db.models import Business, Conversation, ConversationEvent, Order

log = logging.getLogger(__name__)

THREAD_HOURS = 24  # a chat quiet for longer starts fresh
MAX_STEPS = 8  # model turns per customer message (tool calls included)
HISTORY_MESSAGES = 20
REF = re.compile(r"\(\s*ref:\s*([a-z0-9-]{2,100})\s*\)", re.IGNORECASE)
INVITE = re.compile(r"\(\s*invite:\s*([A-Z0-9]{4,12})\s*\)", re.IGNORECASE)
STOP_WORDS = {"STOP", "UNSUBSCRIBE", "OPT OUT", "OPTOUT", "CANCEL MESSAGES", "END", "QUIT"}
START_WORDS = {"START", "UNSTOP", "SUBSCRIBE"}
CHANNEL_NAMES = {"whatsapp": "WhatsApp", "sms": "text message"}


class _NoCall:
    """Chats have no live call to transfer or hang up."""

    def request_transfer(self, target_uri: str) -> None:
        pass

    def request_hangup(self) -> None:
        pass


def chat_tools(registry_tools=None):
    from app.agent.tools import Tool, schema
    from app.capabilities.platform_tools import dish_photo
    tools = [t for t in (registry_tools or platform_tools()) if t.name != "end_call"]
    return tools + [Tool("dish_photo", "Send the photo of a dish (item_id from search_catalog or find_dish).",
                         schema({"item_id": {"type": "integer"}}, ["item_id"]), dish_photo)]


class ChatEngine:
    def __init__(self, settings: Settings, session_factory: async_sessionmaker, model: ChatModel, notifier, bus) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.model = model
        self.notifier = notifier
        self.bus = bus
        self.registry = ToolRegistry(chat_tools())
        self._locks: dict[str, asyncio.Lock] = {}

    async def handle(self, channel: str, phone: str, text: str, *, profile_name: str | None = None,
                     location: tuple[float, float] | None = None) -> Reply | None:
        """The reply to one incoming message (None: send nothing). One message at a time per customer."""
        lock = self._locks.setdefault(f"{channel}:{phone}", asyncio.Lock())
        async with lock:
            return await self._handle(channel, phone, (text or "").strip()[:2000], profile_name, location)

    async def _thread(self, db, channel: str, phone: str, now: datetime) -> Conversation:
        convo = await db.scalar(select(Conversation).where(
            Conversation.business_id.is_(None), Conversation.caller_phone == phone, Conversation.channel == channel,
            Conversation.status == "active").order_by(Conversation.id.desc()))
        if convo is not None and convo.last_message_at is not None:
            last = convo.last_message_at.replace(tzinfo=timezone.utc) if convo.last_message_at.tzinfo is None else convo.last_message_at
            if now - last <= timedelta(hours=THREAD_HOURS):
                return convo
            convo.status, convo.ended_at = "completed", last
        convo = Conversation(business_id=None, source=VANAKKAMIQ, channel=channel, provider=self.model.model,
                             caller_phone=phone, status="active", state={}, last_message_at=now)
        db.add(convo)
        await db.flush()
        return convo

    async def _handle(self, channel, phone, text, profile_name, location) -> Reply | None:
        now = datetime.now(timezone.utc)
        notes: list[str] = []
        async with self.session_factory() as db:
            convo = await self._thread(db, channel, phone, now)
            state = dict(convo.state or {})
            text = chosen_option(text, state.get("last_options") or [])
            command = " ".join(text.upper().split())

            # --- commands, before the AI ---------------------------------------------------------
            if command in STOP_WORDS:
                await set_opt_out(db, phone, True)
                await db.commit()
                # On SMS the carrier confirms STOP itself (and blocks further replies).
                return None if channel == "sms" else Reply(
                    f"You won't get any more messages from {self.settings.platform_name}. Send START to turn them back on.")
            if command in START_WORDS:
                await set_opt_out(db, phone, False)
                await db.commit()
                return Reply(f"Messages from {self.settings.platform_name} are back on. What would you like to order?")
            if command in ("CREDITS", "MY CREDITS", "BALANCE") and referrals.enabled():
                await db.commit()
                return await credits_reply(db, self.settings, phone)
            if command == "HELP":
                await db.commit()
                return Reply(f"{self.settings.platform_name}: order from local restaurants by message. Send STOP to opt "
                             "out, START to opt back in, DELETE MY DATA to remove your profile.")
            if command in ("DELETE MY DATA", "DELETE MY PROFILE"):
                confirm = Reply("This removes your VanakkamIQ profile and chats (restaurants keep their own records "
                                "of orders you placed with them). Delete it?", ["YES DELETE", "Cancel"])
                state["pending_delete"], state["last_options"] = True, confirm.options
                convo.state, convo.last_message_at = state, now
                await db.commit()
                return confirm
            if command == "YES DELETE" and state.get("pending_delete"):
                await forget_person(db, phone)
                await db.commit()
                return Reply(f"Done: your {self.settings.platform_name} profile and chats are deleted.")
            state.pop("pending_delete", None)

            # --- what the AI needs to know ----------------------------------------------------------
            if state.get("order_id") and convo.last_message_at is not None:
                last = convo.last_message_at.replace(tzinfo=timezone.utc) if convo.last_message_at.tzinfo is None else convo.last_message_at
                if now - last > timedelta(minutes=self.settings.chat_cart_minutes):
                    draft = await db.get(Order, state["order_id"])
                    if draft is not None and draft.status == "draft":
                        draft.status = "cancelled"
                        notes.append("Their earlier cart expired after a long pause and is now empty; mention it briefly.")
                    state.pop("order_id", None)
            if match := REF.search(text):
                linked = await db.scalar(select(Business).where(
                    Business.slug == match.group(1).lower(), Business.is_active.is_(True), Business.listed.is_(True),
                    Business.takes_orders.is_(True)))
                if linked is not None:
                    state["restaurant_id"] = linked.id
                    notes.append(f"They came from {linked.name}'s link, so that restaurant is already chosen "
                                 f"(restaurant_id {linked.id}). Don't ask which restaurant; call select_restaurant first.")
            if location:
                state["location"] = list(location)
                await save_location(db, phone, location[0], location[1], "Shared location")
                notes.append("They just shared their location: use it to find places near them.")
            elif "location" not in state:
                saved = await saved_location(db, phone)
                if saved:
                    state["location"] = list(saved[0])
                    notes.append(f"Their saved location is {saved[1] or 'on file'}. Before searching nearby, "
                                 "confirm it with a yes/no (options).")
                elif state.get("restaurant_id"):
                    hint = await db.get(Business, state["restaurant_id"])
                    if hint is not None and hint.latitude is not None:
                        state["location"] = [hint.latitude, hint.longitude]
                        notes.append(f"Location hint: they came from {hint.name}'s link, so they're likely nearby.")
            new_customer = await person_for(db, phone) is None
            person = await note_person(db, phone)
            if (invite := INVITE.search(text)) and await referrals.join_with_invite(db, person, invite.group(1)):
                notes.append(f"They joined with a friend's invite: tell them a ${self.settings.referral_signup_cents / 100:.0f} "
                             "credit is waiting for them after their first order.")
            caller = await load_platform_caller(db, phone, profile_name)
            history = list(await db.scalars(select(ConversationEvent).where(
                ConversationEvent.conversation_id == convo.id, ConversationEvent.role.in_(("caller", "agent")))
                .order_by(ConversationEvent.id.desc()).limit(HISTORY_MESSAGES)))[::-1]
            restaurant = await db.get(Business, state["restaurant_id"]) if state.get("restaurant_id") else None
            cart = await db.get(Order, state["order_id"]) if state.get("order_id") else None
            cart_view = order_rules.order_view(cart, restaurant.currency) if cart is not None and restaurant else None
            db.add(ConversationEvent(conversation_id=convo.id, role="caller", text=text))
            convo.state, convo.last_message_at = state, now
            await db.commit()
            convo_id = convo.id

        system = chat_instructions(self.settings, channel, caller, restaurant, cart_view, notes, new_customer, profile_name)
        messages = [{"role": "system", "content": system}]
        messages += [{"role": "user" if e.role == "caller" else "assistant", "content": e.text or ""} for e in history]
        messages.append({"role": "user", "content": text})
        ctx = ToolContext(session_factory=self.session_factory, business_id=state.get("restaurant_id"),
                          conversation_id=convo_id, caller_phone=phone, customer_id=None, call=_NoCall(),
                          notifier=self.notifier, bus=self.bus, state=state, source=VANAKKAMIQ, channel=channel)
        reply = await self._run(messages, ctx, convo_id)

        photo = ctx.state.pop("photo_to_send", None)
        if photo:
            base = f"https://{self.settings.site_host}" if self.settings.site_host else self.settings.public_base_url
            reply.image_url = f"{base.rstrip('/')}/media/{photo}"
        async with self.session_factory() as db:
            convo = await db.get(Conversation, convo_id)
            if convo is not None:
                convo.state = {**ctx.state, "restaurant_id": ctx.business_id, "last_options": reply.options}
                convo.last_message_at = datetime.now(timezone.utc)
                shown = reply.text + (f"\n[Options: {' | '.join(reply.options)}]" if reply.options else "")
                db.add(ConversationEvent(conversation_id=convo_id, role="agent", text=shown))
                await db.commit()
        return reply

    async def _run(self, messages: list[dict], ctx: ToolContext, convo_id: int) -> Reply:
        sorry = Reply("Sorry, something went wrong on our side. Please try again in a minute.")
        if not self.model.configured:
            log.error("Chat model not configured (OPENAI_API_KEY / OPENAI_CHAT_MODEL)")
            return sorry
        for _ in range(MAX_STEPS):
            try:
                turn = await self.model.turn(messages, self.registry.definitions())
            except Exception:  # noqa: BLE001 - the customer still gets an answer
                log.exception("Chat model call failed (conversation %s)", convo_id)
                return sorry
            if turn.reply is not None:
                return Reply(turn.reply["text"] or "Sorry, could you say that again?", turn.reply["options"],
                             turn.reply.get("ask_location", False) and ctx.channel == "whatsapp")
            messages.append(turn.message)
            for call in turn.tool_calls:
                result = await self.registry.run(call.name, ctx, call.arguments)
                async with self.session_factory() as db:
                    db.add(ConversationEvent(conversation_id=convo_id, role="tool", tool_name=call.name,
                                             data={"args": call.arguments, "result": result}))
                    await db.commit()
                messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)[:8000]})
        log.warning("Chat conversation %s used every step without replying", convo_id)
        return sorry


def chat_instructions(settings: Settings, channel: str, caller, restaurant: Business | None, cart_view: dict | None,
                      notes: list[str], new_customer: bool, profile_name: str | None) -> str:
    name = settings.platform_name
    vq = platform_business(settings)
    sms = channel == "sms"
    who = (f"The customer's name, from their {name} profile, is {caller.name}. Use it."
           if caller.name else "We don't have the customer's name yet; ask for it when you need it (an order or a message).")
    if profile_name and not caller.name:
        who += f' Their {CHANNEL_NAMES.get(channel, channel)} profile says "{profile_name}" (unverified: confirm before using it).'
    sections = [
        f"You are {name}'s ordering assistant, chatting by {CHANNEL_NAMES.get(channel, channel)}. Customers message "
        f"{name} to order pickup or delivery from participating restaurants: help them choose the restaurant, take the "
        f"order, and answer questions about their {name} orders. If asked, say you're {name}'s virtual assistant.",
        "# Style\nShort chat messages: one to three short sentences, no markdown. Make every step answerable with a tap: "
        "put the choices in `options` (yes/no, pickup/delivery, the dishes found, \"That's all\"). Up to 3 options of "
        "20 characters or less show as buttons; up to 10 show as a list. Ask for free text only for things like "
        "allergies, special instructions, names and addresses."
        + (" This is SMS and every message costs money: keep each reply under 250 characters and offer at most 5 "
           "options (the customer answers with a number)." if sms else ""),
        f"# Right now\n{local_now(vq).strftime('%A %B %d, %I:%M %p')} ({vq.timezone}).",
        f"# The customer\n{who} You can only see orders placed through {name}; for an order placed directly with a "
        "restaurant, suggest contacting the restaurant."
        + (f" This is their first message to {name}: at the end of your first reply, suggest saving this number as "
           f"\"{name}\" so they can order again easily." if new_customer else ""),
        _orders_text(caller),
        ("# Notes for this message\n" + "\n".join(f"- {n}" for n in notes)) if notes else "",
        "# Chosen restaurant\n" + (f"{restaurant.name} (restaurant_id {restaurant.id})." if restaurant else "None yet."),
        "# Current cart\n" + (json.dumps(cart_view) if cart_view else "Empty."),
        """# Choosing the restaurant
1. If no restaurant is chosen, ask what they'd like: a restaurant, or a dish or craving. A restaurant name: find_restaurant. A dish or a craving ("something spicy", a photo's description): find_dish, and offer the best few as options (dish · restaurant · miles). "Near me": nearby_restaurants.
2. To know where they are: on WhatsApp set ask_location true (a one-tap location button); otherwise ask for a ZIP code or address and call set_location. If a saved location is noted, confirm it first. If more than one restaurant fits, offer them as options. Never guess.
3. Call select_restaurant with its restaurant_id (also when a restaurant is already chosen but you haven't loaded its menu in this chat). If it's closed or not taking orders, say so and offer another restaurant.""",
        """# Taking the order
1. For each thing they ask for, call search_catalog and use the item_id from the results; offer the matches as options when there are several. Never invent items, prices or options.
2. Ask about required options (as tap options) before add_to_order. After adding, confirm it in a few words and offer options such as "Add more" and "That's all".
3. When they're done, get only what's missing: their name. Orders through VanakkamIQ are pickup only for now (delivery is coming): if they ask for delivery, say so kindly.
4. Call review_order and show a short summary: the restaurant, the items with their options, pickup, their name and the total (paid at the restaurant). Offer the options "Confirm order" and "Change something".
5. Only after they confirm, call confirm_order with caller_confirmed_readback=true, then send what its result tells you (order number, ready time, link).
6. Payment is at the restaurant when they pick up; paying in the chat isn't available yet.""",
        """# Order status, problems and messages
Give the status and approximate ready time of their open orders. For anything about a restaurant's food or an order (a problem, a change, a cancellation, a late order) call request_callback with that restaurant_id: the restaurant calls them back. Never change or cancel an order yourself. For anything else, request_callback without a restaurant_id: VanakkamIQ gets back to them. Confirm the callback number first.""",
        """# Rules
- Facts, prices and policies only come from this page or tool results. If you don't know something, say so and offer a message. Never guess.
- Allergies and food safety: never promise an item is safe; offer a message to the restaurant.
- When they ask what a dish looks like, call dish_photo (it sends the photo with your reply).
- Customers can send HELP, STOP, START, CREDITS or DELETE MY DATA at any time; those are handled automatically.""",
    ]
    return "\n\n".join(s for s in sections if s) + "\n"


async def credits_reply(db, settings: Settings, phone: str) -> Reply:
    from app.channels.links import chat_number
    person = await person_for(db, phone)
    if person is None:
        return Reply("You don't have any credit yet. Order once to get your invite link.")
    available, pending = await referrals.balance(db, person.id)
    code = await referrals.code_for(db, person)
    await db.commit()
    number = chat_number(settings).lstrip("+")
    link = f"https://wa.me/{number}?text=Hi!%20I%20was%20invited%20to%20VanakkamIQ%20(invite:%20{code})" if number else code
    terms = f" Terms: {settings.referral_terms_url}" if settings.referral_terms_url else ""
    return Reply(f"Your credit: ${available / 100:.2f}" + (f" (+${pending / 100:.2f} after your first order)" if pending else "")
                 + f". Invite friends with this link: {link}. You earn ${settings.referral_direct_cents / 100:.0f} when a "
                 f"friend's first order is picked up.{terms} Credit can be used once paying in the chat is available.")
