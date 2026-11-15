"""Who is calling? Look up a returning customer so the AI can greet them personally."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business_hours import clock_time
from app.core.people import profile_for
from app.core.scope import Scope
from app.db.models import Business, Handoff, Order


@dataclass
class CallerContext:
    phone: str | None
    customer_id: int | None = None
    name: str | None = None
    display_name: str | None = None  # from caller ID, unverified
    order_count: int = 0
    last_order_items: list[str] = field(default_factory=list)
    preferred_language: str | None = None
    notes: str | None = None
    # Orders placed in the last 24 hours that aren't picked up, delivered or cancelled yet
    open_orders: list["OpenOrder"] = field(default_factory=list)
    # Their earlier calls that were cut off mid-order, still waiting for a call back
    dropped_calls: list["DroppedCall"] = field(default_factory=list)

    @property
    def is_returning(self) -> bool:
        return self.customer_id is not None


@dataclass
class OpenOrder:
    number: int | None
    status: str  # confirmed | in_progress | ready
    fulfillment: str
    items: str
    ready_around: str  # "7:15 PM" in the business's timezone
    late: bool  # past its ready time and not ready yet
    restaurant: str | None = None  # VanakkamIQ common number: which restaurant
    restaurant_id: int | None = None


@dataclass
class DroppedCall:
    handoff_id: int
    when: str  # "1:42 PM"
    message: str


async def load_dropped_calls(db: AsyncSession, business: Business, phone: str,
                             now: datetime | None = None) -> list[DroppedCall]:
    now = now or datetime.now(timezone.utc)
    rows = await db.scalars(select(Handoff).where(
        Handoff.business_id == business.id, Handoff.kind == "dropped", Handoff.callback_phone == phone,
        Handoff.resolved_at.is_(None), Handoff.created_at >= now - timedelta(hours=24)).order_by(Handoff.id))
    return [DroppedCall(h.id, clock_time(_utc(h.created_at), business), h.message or "") for h in rows]


STATUS_WORDS = {"confirmed": "received, not started yet", "in_progress": "being prepared"}


def status_words(order: OpenOrder) -> str:
    if order.status == "ready":
        return "on its way" if order.fulfillment == "delivery" else "ready for pickup"
    return STATUS_WORDS.get(order.status, order.status)


def _utc(moment: datetime | None) -> datetime | None:
    return moment.replace(tzinfo=timezone.utc) if moment is not None and moment.tzinfo is None else moment


async def load_open_orders(db: AsyncSession, business: Business, phone: str, now: datetime | None = None) -> list[OpenOrder]:
    now = now or datetime.now(timezone.utc)
    rows = await db.scalars(select(Order).where(
        Order.business_id == business.id, Order.customer_phone == phone,
        Order.status.in_(("confirmed", "in_progress", "ready")),
        Order.confirmed_at >= now - timedelta(hours=24)).order_by(Order.confirmed_at))
    found = []
    for o in rows:
        ready_by = _utc(o.ready_by)
        found.append(OpenOrder(
            number=o.number, status=o.status, fulfillment=o.fulfillment,
            items=", ".join(f"{i.quantity} x {i.name}" for i in o.items),
            ready_around=clock_time(ready_by, business),
            late=o.status != "ready" and ready_by is not None and ready_by < now,
        ))
    return found


async def load_caller_context(
    db: AsyncSession, business_id: int, phone: str | None, display_name: str | None = None,
    business: Business | None = None,
) -> CallerContext:
    ctx = CallerContext(phone=phone, display_name=display_name)
    if not phone:
        return ctx
    if business is not None and business.takes_orders:
        ctx.open_orders = await load_open_orders(db, business, phone)
    if business is not None:
        ctx.dropped_calls = await load_dropped_calls(db, business, phone)
    # This restaurant's view of the caller: its own records, plus the name from their VanakkamIQ profile.
    profile = await profile_for(db, Scope.restaurant(business_id), phone)
    ctx.name, ctx.preferred_language = profile.name, profile.preferred_language
    ctx.customer_id, ctx.notes, ctx.order_count = profile.customer_id, profile.notes, profile.order_count
    last = next((o for o in profile.orders if o.status != "cancelled"), None)
    if last is not None:
        ctx.last_order_items = [f"{i.quantity} x {i.name}" for i in last.items]
    return ctx


def caller_context_text(ctx: CallerContext) -> str:
    if ctx.customer_id is None and ctx.name:
        return (f"First call to this business. Their name, from their VanakkamIQ profile, is {ctx.name}: use it, "
                "and confirm it when you take an order or a message.")
    if ctx.customer_id is None:
        hint = f' Caller ID shows the name "{ctx.display_name}" (unverified).' if ctx.display_name else ""
        return f"This appears to be a new caller.{hint} Ask for their name when it's needed (an order or a message)."
    parts = [f"Returning caller: {ctx.name or 'name not on file'}."]
    if ctx.order_count:
        parts.append(f"They have ordered {ctx.order_count} time(s) before.")
    if ctx.last_order_items:
        parts.append("Their last order was: " + ", ".join(ctx.last_order_items) + ".")
    if ctx.preferred_language:
        parts.append(f"Preferred language: {ctx.preferred_language}.")
    if ctx.notes:
        parts.append(f"Staff notes: {ctx.notes}")
    return " ".join(parts)
