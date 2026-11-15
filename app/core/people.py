"""VanakkamIQ person profiles: one per phone number, linked to each restaurant's customer record.

Only the name crosses between a restaurant's own line and the VanakkamIQ platform (latest name a
caller confirms wins). Everything else a restaurant knows (its own-line orders, staff notes, call
transcripts) stays with that restaurant, and `profile_for` enforces that by scope.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.scope import VANAKKAMIQ, Scope
from app.db.models import Conversation, ConversationEvent, Customer, Handoff, Order, Person


async def person_for(db: AsyncSession, phone: str) -> Person | None:
    return await db.scalar(select(Person).where(Person.phone == phone))


async def note_person(db: AsyncSession, phone: str, name: str | None = None) -> Person:
    """The person behind a phone number, created if new; a confirmed `name` becomes their name."""
    person = await person_for(db, phone)
    if person is None:
        person = Person(phone=phone)
        db.add(person)
    name = (name or "").strip()[:120]
    if name and name != person.name:
        person.name = name
        person.name_updated_at = datetime.now(timezone.utc)
    await db.flush()
    return person


async def link_customer(db: AsyncSession, customer: Customer, name: str | None = None) -> Person:
    """Tie a restaurant's customer record to the person. A name confirmed just now updates both
    (latest wins); otherwise the restaurant's name only fills a profile that has none."""
    person = await person_for(db, customer.phone)
    if person is None:
        person = Person(phone=customer.phone, name=customer.name)
        db.add(person)
        await db.flush()
    elif not person.name and customer.name:
        person.name = customer.name
    customer.person_id = person.id
    if name:
        person = await note_person(db, customer.phone, name)
        customer.name = person.name
    return person


@dataclass
class Profile:
    """What one scope may know about a phone number."""

    phone: str
    name: str | None = None
    preferred_language: str | None = None
    person_id: int | None = None
    customer_id: int | None = None  # restaurant scope only
    notes: str | None = None  # restaurant scope only: that restaurant's staff notes
    order_count: int = 0
    orders: list[Order] = field(default_factory=list)  # newest first; never drafts

    @property
    def known_here(self) -> bool:
        return self.customer_id is not None


async def profile_for(db: AsyncSession, scope: Scope, phone: str, *, order_limit: int = 20) -> Profile:
    person = await person_for(db, phone)
    profile = Profile(phone=phone, name=person.name if person else None, person_id=person.id if person else None,
                      preferred_language=person.preferred_language if person else None)
    query = select(Order).where(Order.customer_phone == phone, Order.status != "draft")
    if scope.is_platform:
        # VanakkamIQ's own orders, at any restaurant. Never a restaurant's own-line orders.
        query = query.where(Order.source == VANAKKAMIQ)
    else:
        customer = await db.scalar(select(Customer).where(
            Customer.business_id == scope.business_id, Customer.phone == phone))
        if customer is not None:
            profile.customer_id, profile.notes = customer.id, customer.notes
            profile.order_count = customer.order_count or 0
            profile.name = profile.name or customer.name
            profile.preferred_language = profile.preferred_language or customer.preferred_language
        # This restaurant's orders from either product; nothing from other restaurants.
        query = query.where(Order.business_id == scope.business_id)
    profile.orders = list(await db.scalars(
        query.order_by(Order.confirmed_at.desc(), Order.id.desc()).limit(order_limit)))
    if scope.is_platform:
        profile.order_count = len(profile.orders)
    return profile


async def set_opt_out(db: AsyncSession, phone: str, opted_out: bool) -> None:
    """STOP / START on WhatsApp or SMS: no messages from VanakkamIQ outside a conversation they start."""
    person = await note_person(db, phone)
    person.messaging_opt_out_at = datetime.now(timezone.utc) if opted_out else None


async def is_opted_out(db: AsyncSession, phone: str) -> bool:
    person = await person_for(db, phone)
    return person is not None and person.messaging_opt_out_at is not None


async def forget_person(db: AsyncSession, phone: str) -> None:
    """DELETE MY DATA: the VanakkamIQ profile and VanakkamIQ's own conversations and messages go.
    Restaurants keep their own records (orders placed with them, their customer notes), which follow
    each restaurant's retention."""
    chats = select(Conversation.id).where(Conversation.business_id.is_(None), Conversation.caller_phone == phone)
    await db.execute(update(Order).where(Order.conversation_id.in_(chats)).values(conversation_id=None))
    await db.execute(delete(ConversationEvent).where(ConversationEvent.conversation_id.in_(chats)))
    await db.execute(delete(Handoff).where(Handoff.conversation_id.in_(chats)))
    await db.execute(delete(Conversation).where(Conversation.business_id.is_(None), Conversation.caller_phone == phone))
    person = await person_for(db, phone)
    if person is not None:
        await db.execute(update(Customer).where(Customer.person_id == person.id).values(person_id=None))
        await db.delete(person)


async def save_location(db: AsyncSession, phone: str, latitude: float, longitude: float, address: str | None) -> None:
    person = await note_person(db, phone)
    person.latitude, person.longitude = latitude, longitude
    person.address = (address or person.address or "")[:300] or None


async def saved_location(db: AsyncSession, phone: str) -> tuple[tuple[float, float], str | None] | None:
    person = await person_for(db, phone)
    if person is None or person.latitude is None or person.longitude is None:
        return None
    return (person.latitude, person.longitude), person.address


async def chat_window_open(db: AsyncSession, phone: str, hours: int = 24) -> bool:
    """WhatsApp lets a business reply freely for 24 hours after the customer's last message."""
    from datetime import timedelta
    last = await db.scalar(select(Conversation.last_message_at).where(
        Conversation.business_id.is_(None), Conversation.caller_phone == phone, Conversation.channel == "whatsapp")
        .order_by(Conversation.last_message_at.desc()).limit(1))
    if last is None:
        return False
    last = last.replace(tzinfo=timezone.utc) if last.tzinfo is None else last
    return datetime.now(timezone.utc) - last < timedelta(hours=hours)
