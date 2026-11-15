"""The VanakkamIQ common number: which restaurants it can order from, and VanakkamIQ's own settings."""

from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business_hours import is_open
from app.config import Settings
from app.db.models import Business
from app.voice.sip_headers import normalize_e164


_delivery = False


def configure(settings: Settings) -> None:
    global _delivery
    _delivery = settings.platform_delivery_enabled


def delivery_enabled() -> bool:
    """Delivery on VanakkamIQ orders (pending: pickup only for now)."""
    return _delivery


def fulfillment_modes(business: Business) -> list[str]:
    """What a VanakkamIQ customer can choose at this restaurant."""
    modes = ["pickup"] if business.offers_pickup else []
    if business.offers_delivery and delivery_enabled():
        modes.append("delivery")
    return modes


def platform_numbers(settings: Settings) -> set[str]:
    """PLATFORM_NUMBERS: the VanakkamIQ number(s), comma-separated, any format."""
    return {normalize_e164(n) for n in settings.platform_numbers.split(",") if n.strip()}


def platform_business(settings: Settings) -> Business:
    """VanakkamIQ as a stand-in business (never saved): its name, time zone and texts' sender name."""
    return Business(id=None, name=settings.platform_name, slug="vanakkamiq", timezone=settings.platform_timezone,
                    currency="USD", language=settings.platform_language, voice=settings.platform_voice, hours={},
                    closures=[], sms_order_confirmed=True, sms_order_ready=True, sms_order_cancelled=True)


@dataclass
class RestaurantMatch:
    business: Business
    score: float

    @property
    def accepting(self) -> bool:
        return is_open(self.business) and self.business.orders_paused_at is None


def _simplify(text: str) -> str:
    return " ".join("".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).split())


def _score(query: str, name: str) -> float:
    q, n = _simplify(query), _simplify(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    if q in n or n in q:
        return 0.9
    words = n.split()
    # "spice house" vs "Chennai Spice House": best of the whole name and any run of its words
    runs = [" ".join(words[i:j]) for i in range(len(words)) for j in range(i + 1, len(words) + 1)]
    return max(SequenceMatcher(None, q, r).ratio() for r in [n, *runs])


async def listed_restaurants(db: AsyncSession) -> list[Business]:
    """Businesses taking orders through VanakkamIQ."""
    return list(await db.scalars(select(Business).where(
        Business.is_active.is_(True), Business.listed.is_(True), Business.takes_orders.is_(True))
        .order_by(Business.name)))


async def find_restaurants(db: AsyncSession, query: str, limit: int = 5, min_score: float = 0.6) -> list[RestaurantMatch]:
    found = [RestaurantMatch(b, _score(query, b.name)) for b in await listed_restaurants(db)]
    found = [m for m in found if m.score >= min_score]
    return sorted(found, key=lambda m: -m.score)[:limit]
