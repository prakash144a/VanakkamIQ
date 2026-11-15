"""Who is asking: one restaurant, or the VanakkamIQ platform. Every core read takes a Scope."""

from dataclasses import dataclass

RESTAURANT_LINE = "restaurant_line"  # an order taken on a restaurant's own number (the add-on)
VANAKKAMIQ = "vanakkamiq"  # an order taken through the VanakkamIQ common number
SOURCES = (RESTAURANT_LINE, VANAKKAMIQ)
CHANNELS = ("call", "sms", "whatsapp", "whatsapp_call")

SOURCE_LABELS = {RESTAURANT_LINE: "Your line", VANAKKAMIQ: "VanakkamIQ"}
CHANNEL_LABELS = {"call": "Call", "sms": "SMS", "whatsapp": "WhatsApp", "whatsapp_call": "WhatsApp call"}


@dataclass(frozen=True)
class Scope:
    """`restaurant` sees that business's own records plus VanakkamIQ orders placed with it.
    `platform` sees VanakkamIQ's own records (VanakkamIQ orders anywhere) and never a restaurant's
    own-line orders, staff notes or call transcripts. Both see the person's name."""

    kind: str
    business_id: int | None = None

    @classmethod
    def restaurant(cls, business_id: int) -> "Scope":
        return cls("restaurant", business_id)

    @classmethod
    def platform(cls) -> "Scope":
        return cls("platform")

    @property
    def is_platform(self) -> bool:
        return self.kind == "platform"


def order_badge(source: str | None, channel: str | None) -> str:
    """What the orders board shows: "Your line · Call", "VanakkamIQ · WhatsApp"."""
    return f"{SOURCE_LABELS.get(source or RESTAURANT_LINE, source)} · {CHANNEL_LABELS.get(channel or 'call', channel)}"
