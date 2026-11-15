"""One live call: greet, route tool calls, log the transcript, finish cleanly."""

import asyncio
import contextlib
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.tools import ToolContext, ToolRegistry
from app.config import Settings
from app.business_hours import clock_time
from app.core.people import link_customer, note_person
from app.db.models import Business, Conversation, ConversationEvent, Customer, Handoff, Order
from app.events import EventBus
from app.money import format_money
from app.notify.sms import Notifier
from app.voice.base import (
    AgentTranscript,
    CallerSpeechStarted,
    CallerTranscript,
    Closed,
    PlaybackFinished,
    ProviderError,
    ResponseDone,
    ToolCall,
    VoiceConnection,
)

log = logging.getLogger(__name__)


class CallSession:
    def __init__(
        self,
        *,
        connection: VoiceConnection,
        registry: ToolRegistry,
        session_factory: async_sessionmaker,
        bus: EventBus,
        notifier: Notifier,
        settings: Settings,
        business_id: int,
        conversation_id: int,
        caller_phone: str | None,
        customer_id: int | None,
        greeting_instruction: str,
        summarizer=None,
        telnyx=None,
        telnyx_leg: str | None = None,
        source: str = "restaurant_line",
    ) -> None:
        self.summarizer = summarizer
        # Calls routed through the app (6b) are transferred with the Telnyx Voice API; others via OpenAI.
        self.telnyx = telnyx
        self.telnyx_leg = telnyx_leg
        self.connection = connection
        self.registry = registry
        self.session_factory = session_factory
        self.bus = bus
        self.settings = settings
        self.business_id = business_id
        self.conversation_id = conversation_id
        self.greeting_instruction = greeting_instruction
        self.ctx = ToolContext(
            session_factory=session_factory,
            business_id=business_id,
            conversation_id=conversation_id,
            caller_phone=caller_phone,
            customer_id=customer_id,
            call=self,
            notifier=notifier,
            bus=bus,
            source=source,
        )
        self._pending: tuple[str, str | None] | None = None
        self._action_task: asyncio.Task | None = None
        self._last_agent_text = ""
        self._playback_done = asyncio.Event()
        # Did WE end the call (goodbye, transfer, time limit)? If not, the caller's side went away.
        self._ended_by_us = False
        self._spoke_after_confirm = False
        self._caller_spoke = False

    # --- CallControl (used by tools) ---------------------------------------------------
    def request_transfer(self, target_uri: str) -> None:
        self._pending = ("transfer", target_uri)

    def request_hangup(self) -> None:
        self._pending = ("hangup", None)

    # --- main loop ---------------------------------------------------------------------
    async def run(self) -> None:
        try:
            await self.connection.open()
            await self.connection.request_response(self.greeting_instruction)
            async with asyncio.timeout(self.settings.max_call_seconds):
                async for event in self.connection.events():
                    if isinstance(event, Closed):
                        break
                    await self._handle(event)
        except TimeoutError:
            self._ended_by_us = True
            log.warning("Conversation %s hit the max call length; hanging up", self.conversation_id)
            with contextlib.suppress(Exception):
                await self.connection.hangup()
        except Exception:
            log.exception("Conversation %s crashed", self.conversation_id)
            await self._record("system", "Call handling error; see server logs.")
        finally:
            if self._action_task is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(self._action_task, timeout=10)
            with contextlib.suppress(Exception):
                await self.connection.close()
            await self._finish()

    async def _handle(self, event) -> None:
        if isinstance(event, CallerTranscript):
            self._caller_spoke = True
            if self.ctx.state.get("confirmed_order_id") and self._spoke_after_confirm:
                self.ctx.state["order_number_heard"] = True  # they answered "Anything else?"
            await self._record("caller", event.text)
        elif isinstance(event, AgentTranscript):
            self._last_agent_text = event.text
            await self._record("agent", event.text)
        elif isinstance(event, PlaybackFinished):
            self._playback_done.set()
            if self.ctx.state.get("confirmed_order_id") and self._spoke_after_confirm:
                self.ctx.state["order_number_heard"] = True  # the order-number line finished playing
        elif isinstance(event, ToolCall):
            result = await self.registry.run(event.name, self.ctx, event.arguments)
            await self._record("tool", None, tool_name=event.name, data={"args": event.arguments, "result": result})
            await self.connection.send_tool_result(event.call_id, result)
        elif isinstance(event, ResponseDone):
            if not event.had_tool_calls and self.ctx.state.get("confirmed_order_id"):
                self._spoke_after_confirm = True
            if event.had_tool_calls:
                await self.connection.request_response()
            elif self._pending is not None and self._action_task is None:
                action, self._pending = self._pending, None
                self._playback_done.clear()  # wait for THIS goodbye to finish playing
                self._action_task = asyncio.create_task(self._run_action(*action))
        elif isinstance(event, CallerSpeechStarted):
            pass  # the provider handles barge-in itself on the SIP path
        elif isinstance(event, ProviderError):
            log.warning("Conversation %s provider error: %s", self.conversation_id, event.message)
            await self._record("system", f"Provider error: {event.message}")

    async def _wait_until_heard(self, minimum: float) -> None:
        """Wait until the caller has heard the agent's last words.

        The model finishes *generating* speech well before the caller finishes *hearing* it.
        Prefer the provider's playback-finished signal; otherwise wait for an estimate based
        on how long the last sentence takes to say.
        """
        fallback = max(minimum, speech_seconds(self._last_agent_text))
        try:
            await asyncio.wait_for(self._playback_done.wait(), timeout=fallback)
            await asyncio.sleep(min(0.8, minimum))  # short natural pause after the last word
        except TimeoutError:
            pass

    async def _run_action(self, action: str, target: str | None) -> None:
        self._ended_by_us = True
        if action == "hangup":
            await self._wait_until_heard(self.settings.hangup_delay_seconds)
            with contextlib.suppress(Exception):
                await self.connection.hangup()
            return
        await self._wait_until_heard(self.settings.transfer_delay_seconds)
        try:
            await self._transfer(target or "")
            await self._record("system", f"Call transferred to {target}.")
        except Exception:
            log.exception("Transfer failed for conversation %s", self.conversation_id)
            await self._record("system", f"Transfer to {target} failed.")
            async with self.session_factory() as db:
                handoff = await db.scalar(
                    select(Handoff).where(Handoff.conversation_id == self.conversation_id).order_by(Handoff.id.desc())
                )
                if handoff is not None:
                    handoff.outcome = "failed"
                    await db.commit()
            self._action_task = None
            self._ended_by_us = False
            await self.connection.inject_context(
                "The transfer to a team member did not go through. Apologize, and offer to take a message "
                "with the caller's name and callback number using request_callback."
            )
            await self.connection.request_response()

    async def _transfer(self, target: str) -> None:
        if self.telnyx is not None and self.telnyx_leg and target.startswith("tel:"):
            try:
                await self.telnyx.transfer_call(self.telnyx_leg, target.removeprefix("tel:"))
                return
            except Exception:  # noqa: BLE001 - fall back to OpenAI's REFER
                log.warning("Telnyx transfer failed for conversation %s; trying OpenAI", self.conversation_id)
        await self.connection.transfer(target)

    # --- persistence -------------------------------------------------------------------
    async def _record(self, role: str, text: str | None, tool_name: str | None = None, data: dict | None = None) -> None:
        async with self.session_factory() as db:
            db.add(ConversationEvent(
                conversation_id=self.conversation_id, role=role, text=text, tool_name=tool_name, data=data
            ))
            await db.commit()
        self.bus.publish(self.business_id, {
            "type": "conversation.event", "conversation_id": self.conversation_id,
            "role": role, "text": text, "tool_name": tool_name,
        })

    async def _finish(self) -> None:
        state = self.ctx.state
        async with self.session_factory() as db:
            convo = await db.get(Conversation, self.conversation_id)
            if convo is None:
                return
            draft = None
            if state.get("order_id"):
                draft = await db.get(Order, state["order_id"])
            unfinished = draft is not None and draft.status == "draft"
            cut_off = self._cut_off(draft)
            if unfinished:
                draft.status = "cancelled"
            if convo.status != "escalated":
                convo.status = "dropped" if cut_off else "abandoned" if unfinished and draft.items else "completed"
            convo.ended_at = datetime.now(timezone.utc)
            convo.summary = summarize(convo, draft)
            # The restaurant this call is about: the line's own business, or (on the VanakkamIQ number)
            # the one the caller ordered from.
            owner_id = draft.business_id if draft is not None else self.business_id
            business = await db.get(Business, owner_id) if owner_id is not None else None
            name = state.get("customer_name")
            drop_note = None
            if convo.status == "dropped" and business is not None:
                drop_note = drop_message(draft, business)
                convo.summary = f"{drop_note} {convo.summary}".strip()
                if business.callback_on_drop is not False and self.ctx.caller_phone:
                    via = "Via VanakkamIQ: " if self.business_id is None else ""
                    db.add(Handoff(
                        business_id=owner_id, conversation_id=self.conversation_id, kind="dropped",
                        reason="Call cut off mid-order", outcome="callback_requested", callback_name=name,
                        callback_phone=self.ctx.caller_phone, message=via + drop_note,
                    ))
                else:
                    drop_note = None
            elif self._caller_spoke:
                # They called back after an earlier call was cut off, and this call went fine:
                # the AI picked it up, so nobody needs to call them about the old one.
                for old_id in state.get("resumed_drop_ids", []):
                    old = await db.get(Handoff, old_id)
                    if old is not None and old.resolved_at is None:
                        old.resolved_at = convo.ended_at
                        old.resolved_by = "Caller called back"

            phone = self.ctx.caller_phone
            if phone and self.business_id is None:
                if name:  # the VanakkamIQ number: only the profile; the restaurant got its customer on the order
                    await note_person(db, phone, name)
            elif phone:
                customer = await db.scalar(
                    select(Customer).where(Customer.business_id == self.business_id, Customer.phone == phone)
                )
                if customer is None:
                    customer = Customer(business_id=self.business_id, phone=phone)
                    db.add(customer)
                customer.last_call_at = convo.ended_at
                await db.flush()
                # The VanakkamIQ profile: a name confirmed on this call is their name everywhere.
                await link_customer(db, customer, state.get("customer_name"))
                convo.customer_id = customer.id
            await db.commit()
            status, summary = convo.status, convo.summary
            events = list(convo.events)
            order_note = ""
            if draft is not None and draft.status not in ("draft", "cancelled"):
                order_note = f", order #{draft.number} ({len(draft.items)} line(s), {format_money(draft.total_cents)})"
            # No names, numbers or transcript text in logs: just the outcome.
            log.info("Conversation %s ended: %s%s, %d events", self.conversation_id, status, order_note, len(convo.events))
        if drop_note:
            await self.ctx.notifier.callback_requested(business, name, self.ctx.caller_phone, drop_note)
            self.bus.publish(self.business_id, {"type": "callback.requested", "conversation_id": self.conversation_id})
        if self.summarizer is not None:
            # The call is over, so this adds no delay for the caller; on any failure the basic summary stays.
            better = await self.summarizer.summarize(events, [f"Outcome: {status}", f"Basic summary: {summary}"])
            if better:
                async with self.session_factory() as db:
                    convo = await db.get(Conversation, self.conversation_id)
                    convo.summary = summary = better
                    await db.commit()
        self.bus.publish(self.business_id, {
            "type": "call.ended", "conversation_id": self.conversation_id, "status": status, "summary": summary,
        })


    def _cut_off(self, draft: Order | None) -> bool:
        """Cut off (network, phone out of range, caller gone) before hearing their order number?
        Only when we didn't end the call ourselves and nobody was handed to a person."""
        state = self.ctx.state
        if self._ended_by_us or state.get("escalated"):
            return False
        if draft is not None and draft.status == "draft" and draft.items:
            return True  # mid-order
        return bool(state.get("confirmed_order_id")) and not state.get("order_number_heard")


def drop_message(order: Order | None, business: Business) -> str:
    if order is None:
        return "Call cut off mid-order."
    items = ", ".join(f"{i.quantity} x {i.name}" for i in order.items)
    if order.status == "cancelled" or order.status == "draft":
        return (f"Call cut off before the order was confirmed. Unfinished order: {items} "
                f"({format_money(order.total_cents, business.currency)}). Call back to finish it.")
    ready = clock_time(order.ready_by, business)
    return (f"Call cut off before the caller heard their order number. Order #{order.number} is confirmed "
            f"({items}); call to give them the number{' and ready time (' + ready + ')' if ready else ''}.")


def speech_seconds(text: str) -> float:
    """Rough time to say `text` aloud (about 14 characters per second), plus a little slack."""
    if not text:
        return 0.0
    return min(30.0, len(text) / 14 + 1.0)


def summarize(convo: Conversation, order: Order | None) -> str:
    """Short, deterministic summary for the dashboard. (An LLM summary can replace this later.)"""
    parts: list[str] = []
    if order is not None and order.status not in ("draft", "cancelled"):
        items = ", ".join(f"{i.quantity} x {i.name}" for i in order.items)
        parts.append(f"Order #{order.number} {order.status}: {items}. Total {format_money(order.total_cents)}, {order.fulfillment}.")
    elif order is not None and order.items:
        parts.append("Caller started an order but did not confirm it.")
    if convo.status == "escalated":
        parts.append("Handed to staff.")
    caller_lines = [e.text for e in convo.events if e.role == "caller" and e.text]
    if not parts and caller_lines:
        first = caller_lines[0]
        parts.append(f'Caller said: "{first[:140]}{"..." if len(first) > 140 else ""}"')
    return " ".join(parts) or "No conversation captured."
