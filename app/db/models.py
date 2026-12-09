"""Database models. Every business-owned table carries business_id (multi-tenant).

Some table and column names predate support for every business type (menu_items, vertical);
they are kept so existing databases need no renames. The Python names are the general ones.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, true
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON}


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    # restaurant | retail | services | other: wording and defaults only (see app/business_types.py)
    business_type: Mapped[str] = mapped_column("vertical", String(40), default="restaurant")
    description: Mapped[str | None] = mapped_column(Text)  # what the business does, in its own words
    timezone: Mapped[str] = mapped_column(String(64), default="America/New_York")
    address: Mapped[str | None] = mapped_column(String(300))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    # {"mon": [["11:00", "22:00"]], "tue": [...], ...}; missing day = closed
    hours: Mapped[dict] = mapped_column(default=dict)
    # [{"date": "2026-12-25", "note": "Christmas Day"}]: closed all day
    closures: Mapped[list] = mapped_column(default=list, server_default="[]")
    persona: Mapped[str | None] = mapped_column(Text)  # tone / personality notes for the AI
    greeting: Mapped[str | None] = mapped_column(Text)  # optional custom opening line
    # Said at the start of every call (callers are told it's an AI and the call is transcribed).
    # Businesses may reword it; empty means the standard wording. It can't be switched off.
    call_notice: Mapped[str | None] = mapped_column(Text)
    # Staff paused taking orders (busy kitchen, out of stock); None = taking orders
    orders_paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When a platform admin let the business's logins into the owner portal (None = not yet: nobody can sign in).
    # Admin onboarding creates businesses without it; the default only covers the demo seed and tests.
    portal_access_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utcnow)
    # The dedicated phone line add-on: none | requested | setting_up | active | paused | cancelled.
    # Only "active" lines answer calls; a business without one is listed on VanakkamIQ only.
    phone_line: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    # Takes orders through the VanakkamIQ common number (calls now; WhatsApp and SMS later)
    listed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    latitude: Mapped[float | None] = mapped_column(Float)  # for "near me" (from the address, or set by hand)
    longitude: Mapped[float | None] = mapped_column(Float)
    language: Mapped[str] = mapped_column(String(20), default="en-US")
    voice: Mapped[str] = mapped_column(String(40), default="marin")
    model: Mapped[str | None] = mapped_column(String(80))  # per-business model override
    voice_path: Mapped[str] = mapped_column(String(20), default="openai_sip")  # later: media_stream
    handoff_phone: Mapped[str | None] = mapped_column(String(20))  # staff number for live transfer
    # Off (or no handoff_phone): the AI never transfers; it promises a call back and logs a return call.
    transfers_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    notify_phone: Mapped[str | None] = mapped_column(String(20))  # staff number for SMS alerts
    sms_from: Mapped[str | None] = mapped_column(String(20))  # Telnyx number SMS is sent from
    # Ordering module: catalog, cart, order confirmation, orders board
    takes_orders: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    offers_pickup: Mapped[bool] = mapped_column(Boolean, default=True)
    offers_delivery: Mapped[bool] = mapped_column(Boolean, default=False)
    # Customer texts (sent from VanakkamIQ's shared number); each can be switched off per business
    sms_order_confirmed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    sms_order_ready: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    sms_order_cancelled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Approximate minutes from order confirmation to ready; sets each order's ready_by
    prep_minutes: Mapped[int] = mapped_column(Integer, default=20, server_default="20")
    # A call cut off before the caller heard their order number goes to Return calls
    callback_on_drop: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0)  # 887 = 8.87%
    large_order_cents: Mapped[int | None] = mapped_column(Integer)  # above this, involve staff
    transcript_retention_days: Mapped[int | None] = mapped_column(Integer)  # None = keep
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlatformAdmin(Base):
    """VanakkamIQ operators: can see and onboard every business."""

    __tablename__ = "platform_admins"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DemoRequest(Base):
    """"Book a demo" or "Ask for a custom price" from the website. Platform admins follow up and onboard the
    business by hand."""

    __tablename__ = "demo_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    business_name: Mapped[str] = mapped_column(String(200))
    business_type: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20), default="demo", server_default="demo")  # demo | pricing (custom price)
    monthly_calls: Mapped[str | None] = mapped_column(String(40))  # custom price: about how many calls a month
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)  # new | contacted | onboarded | closed
    email_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OtpChallenge(Base):
    """A pending sign-in code. Only its SHA-256 hash is stored; the code itself exists only
    in the email. One per (email, audience); a new request replaces the old one."""

    __tablename__ = "otp_challenges"
    __table_args__ = (UniqueConstraint("email", "audience"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    audience: Mapped[str] = mapped_column(String(20))  # platform | staff
    code_sha256: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PhoneNumber(Base):
    __tablename__ = "phone_numbers"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    e164: Mapped[str] = mapped_column(String(20), unique=True)
    carrier: Mapped[str] = mapped_column(String(20), default="telnyx")


class StaffUser(Base):
    __tablename__ = "staff_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), default="owner")  # owner | staff
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CatalogCategory(Base):
    """A section of the menu / product list / service list."""

    __tablename__ = "menu_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class CatalogItem(Base):
    """Something callers can order: a dish, a product, a service."""

    __tablename__ = "menu_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("menu_categories.id", ondelete="SET NULL"))
    external_id: Mapped[str | None] = mapped_column(String(80))  # the business's own code (POS number, SKU)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    price_cents: Mapped[int] = mapped_column(Integer)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)
    aliases: Mapped[list] = mapped_column(default=list)  # other ways callers say it
    tags: Mapped[list] = mapped_column(default=list)  # e.g. ["vegetarian", "spicy"]
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    category: Mapped[CatalogCategory | None] = relationship(lazy="selectin")
    modifier_groups: Mapped[list["ModifierGroup"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="ModifierGroup.id"
    )
    photos: Mapped[list["CatalogItemPhoto"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="CatalogItemPhoto.position"
    )


class CatalogItemPhoto(Base):
    """A photo of a catalog item, stored in blob storage (app/media.py). One per item for now."""

    __tablename__ = "menu_item_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("menu_items.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(200))  # full size, up to 1200 px
    thumb_key: Mapped[str] = mapped_column(String(200))  # 320 px
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer, default=0)
    credit: Mapped[str | None] = mapped_column(String(300))  # licence credit, or "AI-generated image"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ModifierGroup(Base):
    __tablename__ = "modifier_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    menu_item_id: Mapped[int] = mapped_column(ForeignKey("menu_items.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))  # e.g. "Spice level"
    min_select: Mapped[int] = mapped_column(Integer, default=0)  # 1 = required
    max_select: Mapped[int] = mapped_column(Integer, default=1)

    modifiers: Mapped[list["Modifier"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="Modifier.id"
    )


class Modifier(Base):
    __tablename__ = "modifiers"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("modifier_groups.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    price_delta_cents: Mapped[int] = mapped_column(Integer, default=0)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)


class Faq(Base):
    __tablename__ = "faqs"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)


class Person(Base):
    """A caller across VanakkamIQ: one per phone number. Only the name is shared between a restaurant's
    own line and the VanakkamIQ platform (app/core/people.py)."""

    __tablename__ = "people"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str | None] = mapped_column(String(120))  # the latest name they confirmed, anywhere
    name_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    preferred_language: Mapped[str | None] = mapped_column(String(20))
    # Sent STOP on WhatsApp or SMS: no messages outside a conversation they start
    messaging_opt_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Where they order from (shared on WhatsApp or given as an address / ZIP); confirmed on later orders
    address: Mapped[str | None] = mapped_column(String(300))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    # Referrals (Phase 6): their own invite code, and who invited them
    referral_code: Mapped[str | None] = mapped_column(String(12), unique=True)
    referred_by_id: Mapped[int | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CreditEntry(Base):
    """VanakkamIQ order credit, as a ledger: earned (+) and spent (-) amounts (app/core/referrals.py)."""

    __tablename__ = "credit_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))  # signup | referral | referral_2 | redeemed
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | released | void
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"))
    source_person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))  # whose order earned it
    note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InboundMessage(Base):
    """Every WhatsApp / SMS message id seen once: a webhook delivered twice is handled once."""

    __tablename__ = "inbound_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(200), unique=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("business_id", "phone"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    phone: Mapped[str] = mapped_column(String(20))
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"), index=True)
    name: Mapped[str | None] = mapped_column(String(120))
    preferred_language: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    order_count: Mapped[int] = mapped_column(Integer, default=0)
    last_order_id: Mapped[int | None] = mapped_column(Integer)
    last_call_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    # None: a call to the VanakkamIQ common number. Its transcript stays with VanakkamIQ even after
    # the caller orders from a restaurant (the order carries the restaurant).
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20), default="restaurant_line", server_default="restaurant_line")
    # Chats (WhatsApp, SMS): what carries over between messages, and when the last one came
    state: Mapped[dict | None] = mapped_column(JSON)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"))
    channel: Mapped[str] = mapped_column(String(20), default="voice")
    provider: Mapped[str] = mapped_column(String(40), default="openai_realtime")
    provider_call_id: Mapped[str | None] = mapped_column(String(120), index=True)
    caller_phone: Mapped[str | None] = mapped_column(String(20))
    # How the call was matched to this business: the SIP header that held the dialed number,
    # or "only active business" when no header carried it (see CallManager.route_call).
    dialed_number: Mapped[str | None] = mapped_column(String(20))
    routed_by: Mapped[str | None] = mapped_column(String(40))
    # active | completed | escalated | abandoned (AI ended it, order unfinished) | dropped (cut off
    # before the caller heard their order number) | failed
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    summary: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    events: Mapped[list["ConversationEvent"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="ConversationEvent.id"
    )


class ConversationEvent(Base):
    __tablename__ = "conversation_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # caller | agent | tool | system
    text: Mapped[str | None] = mapped_column(Text)
    tool_name: Mapped[str | None] = mapped_column(String(80))
    data: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("business_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"))
    number: Mapped[int | None] = mapped_column(Integer)  # assigned on confirm
    # Where it came from: restaurant_line (its own number) | vanakkamiq (the common number); and how
    source: Mapped[str] = mapped_column(String(20), default="restaurant_line", server_default="restaurant_line")
    channel: Mapped[str] = mapped_column(String(20), default="call", server_default="call")  # call | sms | whatsapp | whatsapp_call
    # draft | confirmed | in_progress | ready | completed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    status_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ready_by: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # confirmed_at + prep time
    # Unguessable id for the caller's order-status link
    public_token: Mapped[str | None] = mapped_column(String(40), index=True, unique=True)
    fulfillment: Mapped[str] = mapped_column(String(20), default="pickup")  # pickup | delivery
    customer_name: Mapped[str | None] = mapped_column(String(120))
    customer_phone: Mapped[str | None] = mapped_column(String(20))
    delivery_address: Mapped[str | None] = mapped_column(String(300))
    requested_time: Mapped[str | None] = mapped_column(String(60))
    notes: Mapped[str | None] = mapped_column(Text)
    subtotal_cents: Mapped[int] = mapped_column(Integer, default=0)
    tax_cents: Mapped[int] = mapped_column(Integer, default=0)
    total_cents: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list["OrderItem"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="OrderItem.id"
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    menu_item_id: Mapped[int | None] = mapped_column(ForeignKey("menu_items.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(160))  # snapshot at order time
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price_cents: Mapped[int] = mapped_column(Integer)  # base + modifiers
    modifiers: Mapped[list] = mapped_column(default=list)  # [{"name", "price_delta_cents"}]
    special_instructions: Mapped[str | None] = mapped_column(Text)
    line_total_cents: Mapped[int] = mapped_column(Integer)


class Handoff(Base):
    __tablename__ = "handoffs"

    id: Mapped[int] = mapped_column(primary_key=True)
    # None: a message for VanakkamIQ itself (from the common number, about no particular restaurant)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(Text)
    # transferring | callback_requested | failed
    outcome: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str | None] = mapped_column(String(20))  # "dropped": the call was cut off mid-order
    target: Mapped[str | None] = mapped_column(String(60))
    callback_name: Mapped[str | None] = mapped_column(String(120))
    callback_phone: Mapped[str | None] = mapped_column(String(20))
    message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # staff marked it done
    resolved_by: Mapped[str | None] = mapped_column(String(254))
