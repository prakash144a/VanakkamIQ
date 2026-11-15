"""Text messages to callers (order confirmed, order ready, message received) and staff
(new orders, transfers, callback requests).

All texts go out from one VanakkamIQ number (SMS_FROM, a verified toll-free number) for every
business; each text starts with the business's name. Customer texts are kept to ONE SMS segment
(160 plain characters): anything outside plain ASCII is converted, since a single accented letter
or curly quote would switch the whole text to a 70-character encoding.

Each business switches the order texts on or off (sms_order_confirmed / sms_order_ready / sms_order_cancelled).
SMS never blocks or breaks a call: failures are logged. Logs never contain message text or full
phone numbers, since both are customer data.
"""

import logging
import re
import unicodedata
from collections import deque

from app.db.models import Business, Order
from app.money import format_money
from app.telephony.telnyx import TelnyxClient

log = logging.getLogger(__name__)

RECENT_SMS_KEPT = 100
SEGMENT = 160  # one SMS segment in the GSM-7 encoding
STOP_NOTE = " Reply STOP to opt out."
_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-",
                             "—": "-", "…": "...", " ": " ", "·": "-", "•": "-"})
# Plain ASCII that is also in the GSM-7 basic set (no [ ] { } \ ^ ~ | or backtick: those cost double).
_UNSAFE = re.compile(r"[^A-Za-z0-9 .,:;!?'\"#$%&()*+\-/=@_<>]")


def mask_phone(number: str) -> str:
    return f"***{number[-4:]}" if len(number) > 4 else "***"


def plain(text: str) -> str:
    """Text that stays in the 160-character encoding: accents dropped, typography straightened."""
    text = unicodedata.normalize("NFKD", text.translate(_TYPOGRAPHY))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", _UNSAFE.sub("", text)).strip()


def _fit(name: str, *options: str) -> str:
    """'<name>: <option>' in one segment. Options go from fullest to shortest: use the first that
    fits with the full name; otherwise shorten the name to make the last (essential) one fit."""
    name = plain(name) or "VanakkamIQ"
    options = tuple(plain(o) for o in options)
    for option in options:
        if len(f"{name}: {option}") <= SEGMENT:
            return f"{name}: {option}"
    rest = options[-1]
    room = SEGMENT - len(f"...: {rest}")
    return f"{name[:max(room, 8)].rstrip()}...: {rest}"[:SEGMENT]


def confirmation_text(business_name: str, number: int | None, link: str | None) -> str:
    track = f" Track it: {link}" if link else ""
    return _fit(business_name, f"order #{number} confirmed.{track}{STOP_NOTE}")


def ready_text(business_name: str, number: int | None, fulfillment: str, address: str | None) -> str:
    if fulfillment == "delivery":
        return _fit(business_name, f"your order #{number} is on its way!")
    with_address = (f"your order #{number} is ready for pickup at {address}.",) if address else ()
    return _fit(business_name, *with_address, f"your order #{number} is ready for pickup.")


class Notifier:
    def __init__(self, telnyx: TelnyxClient | None, public_base_url: str = "", sms_from: str = "",
                 whatsapp=None, opted_out=None, window_open=None, template: str = "",
                 template_language: str = "en_US") -> None:
        self._telnyx = telnyx
        self._whatsapp = whatsapp  # WhatsAppClient: updates for orders placed on WhatsApp go there
        self._opted_out = opted_out  # async (phone) -> bool: sent STOP on WhatsApp
        self._window_open = window_open  # async (phone) -> bool: wrote to us in the last 24 hours
        self._template, self._template_language = template, template_language
        self._base_url = public_base_url.rstrip("/")
        self._sms_from = sms_from  # the VanakkamIQ number every business texts from
        # Last few messages (to, text) for tests and debugging; bounded so it can't grow forever.
        self.sent: deque[tuple[str, str]] = deque(maxlen=RECENT_SMS_KEPT)

    def sender(self, business: Business) -> str | None:
        return self._sms_from or business.sms_from

    def can_text(self, business: Business) -> bool:
        return self._telnyx is not None and bool(self.sender(business))

    async def _send(self, business: Business, to: str | None, text: str) -> None:
        if not to:
            return
        self.sent.append((to, text))
        sender = self.sender(business)
        if self._telnyx is None or not sender:
            reason = "Telnyx not configured" if self._telnyx is None else "no SMS sender number"
            log.info("SMS to %s not sent (%s), %d characters", mask_phone(to), reason, len(text))
            return
        try:
            await self._telnyx.send_sms(sender, to, text)
        except Exception:
            log.exception("SMS to %s failed", mask_phone(to))

    def status_link(self, order: Order) -> str | None:
        """Public order-status page, or None when the app has no public address (local dev)."""
        if not order.public_token or not self._base_url or "localhost" in self._base_url:
            return None
        return f"{self._base_url}/o/{order.public_token}"

    async def order_confirmed(self, business: Business, order: Order) -> None:
        total = format_money(order.total_cents, business.currency)
        # Orders placed in a chat were confirmed in that chat (with the link); calls get a text.
        if business.sms_order_confirmed is not False and (order.channel or "call") == "call":
            await self._send(business, order.customer_phone,
                             confirmation_text(business.name, order.number, self.status_link(order)))
        items = ", ".join(f"{i.quantity} x {i.name}" for i in order.items)
        await self._send(
            business, business.notify_phone,
            f"New phone order #{order.number} ({order.fulfillment}) from {order.customer_name or 'caller'} "
            f"{order.customer_phone or ''}: {items}. Total {total}.",
        )

    async def order_ready(self, business: Business, order: Order) -> None:
        if business.sms_order_ready is not False:
            await self._to_customer(business, order,
                                    ready_text(business.name, order.number, order.fulfillment, business.address))

    async def order_cancelled(self, business: Business, order: Order) -> None:
        if business.sms_order_cancelled is not False:
            await self._to_customer(business, order, _fit(
                business.name, f"your order #{order.number} was cancelled. Questions? Just call us back."))

    async def _to_customer(self, business: Business, order: Order, text: str) -> None:
        """An order update: in WhatsApp for WhatsApp orders (unless they sent STOP), otherwise by text."""
        if order.channel == "whatsapp" and self._whatsapp is not None and order.customer_phone:
            if self._opted_out is not None and await self._opted_out(order.customer_phone):
                log.info("WhatsApp update to %s not sent: opted out", mask_phone(order.customer_phone))
                return
            self.sent.append((order.customer_phone, text))
            try:
                if self._window_open is None or await self._window_open(order.customer_phone):
                    await self._whatsapp.send_text(order.customer_phone, text)
                elif self._template:
                    status = text.split(": ", 1)[-1]
                    await self._whatsapp.send_template(order.customer_phone, self._template, self._template_language,
                                                       [business.name, f"#{order.number}", status])
                else:
                    log.info("WhatsApp update to %s not sent: outside 24 h and no template set",
                             mask_phone(order.customer_phone))
            except Exception:  # noqa: BLE001
                log.exception("WhatsApp update to %s failed", mask_phone(order.customer_phone))
            return
        await self._send(business, order.customer_phone, text)

    async def callback_received(self, business: Business, phone: str | None) -> None:
        await self._send(business, phone, _fit(business.name, "we got your message. A team member will call you back soon."))

    async def escalation(self, business: Business, caller_phone: str | None, reason: str) -> None:
        await self._send(business, business.notify_phone, f"VanakkamIQ is transferring a caller {caller_phone or ''} to you. Reason: {reason}")

    async def callback_requested(self, business: Business, name: str | None, phone: str | None, message: str) -> None:
        await self._send(
            business, business.notify_phone,
            f"Callback requested by {name or 'a caller'} {phone or ''}: {message}",
        )
