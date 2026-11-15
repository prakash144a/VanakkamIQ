"""Turning a chat reply into each channel's message, and a typed "2" back into the option it means."""

from dataclasses import dataclass, field

BUTTON_TITLE = 20  # WhatsApp reply button title limit
ROW_TITLE = 24  # WhatsApp list row title limit
MAX_BUTTONS = 3
MAX_ROWS = 10
SMS_OPTIONS = 5
SMS_LIMIT = 306  # two GSM-7 segments: keep SMS replies short (each segment is charged)


@dataclass
class Reply:
    text: str
    options: list[str] = field(default_factory=list)
    ask_location: bool = False  # WhatsApp: a "Send location" button
    image_url: str | None = None  # a dish photo to send first


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def whatsapp_payload(to: str, reply: Reply) -> dict:
    """Buttons for up to three short options, a list for up to ten, otherwise numbered text."""
    to = to.lstrip("+")
    body = _short(reply.text, 1024) or "…"
    if reply.ask_location:
        return {"messaging_product": "whatsapp", "to": to, "type": "interactive", "interactive": {
            "type": "location_request_message", "body": {"text": body}, "action": {"name": "send_location"}}}
    options = [o for o in reply.options if o.strip()]
    if options and len(options) <= MAX_BUTTONS and all(len(o) <= BUTTON_TITLE for o in options):
        return {"messaging_product": "whatsapp", "to": to, "type": "interactive", "interactive": {
            "type": "button", "body": {"text": body},
            "action": {"buttons": [{"type": "reply", "reply": {"id": f"opt{i}", "title": o}}
                                   for i, o in enumerate(options, 1)]}}}
    if options and len(options) <= MAX_ROWS:
        return {"messaging_product": "whatsapp", "to": to, "type": "interactive", "interactive": {
            "type": "list", "body": {"text": body},
            "action": {"button": "Choose", "sections": [{"title": "Options", "rows": [
                {"id": f"opt{i}", "title": _short(o, ROW_TITLE), **({"description": _short(o, 72)} if len(o) > ROW_TITLE else {})}
                for i, o in enumerate(options, 1)]}]}}}
    return {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": numbered(reply, 4096)}}


def numbered(reply: Reply, limit: int = SMS_LIMIT, max_options: int = SMS_OPTIONS) -> str:
    """Plain text with options as "1) Yes  2) No": one keystroke to answer."""
    options = [o for o in reply.options if o.strip()][:max_options]
    tail = ("\n" + "  ".join(f"{i}) {o}" for i, o in enumerate(options, 1))) if options else ""
    room = max(40, limit - len(tail))
    return _short(reply.text, room) + tail


def chosen_option(text: str, last_options: list[str]) -> str:
    """A bare "2" (or "2.") picks the second option offered last; anything else is kept as typed."""
    t = text.strip().rstrip(".)")
    if t.isdigit() and 1 <= int(t) <= len(last_options):
        return last_options[int(t) - 1]
    return text
