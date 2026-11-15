"""A restaurant's own ordering links for the VanakkamIQ number: a WhatsApp link and QR code, and an SMS link.

The pre-filled message carries "(ref: <slug>)", so the chat starts with that restaurant already chosen.
"""

from urllib.parse import quote

import qrcode
import qrcode.image.svg

from app.config import Settings
from app.core.platform import platform_numbers
from app.db.models import Business


def chat_number(settings: Settings) -> str:
    return settings.whatsapp_number or next(iter(sorted(platform_numbers(settings))), "")


def opening_message(business: Business) -> str:
    return f"Hi! I'd like to order from {business.name} (ref: {business.slug})"


def whatsapp_link(settings: Settings, business: Business) -> str | None:
    number = chat_number(settings)
    return f"https://wa.me/{number.lstrip('+')}?text={quote(opening_message(business))}" if number else None


def sms_link(settings: Settings, business: Business) -> str | None:
    number = next(iter(sorted(platform_numbers(settings))), "")
    return f"sms:{number}?&body={quote(opening_message(business))}" if number else None


def qr_svg(data: str) -> str:
    """An inline SVG QR code (no image files)."""
    image = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    svg = image.to_string(encoding="unicode")
    return svg[svg.find("<svg"):]
