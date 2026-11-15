"""Finding food across every restaurant on VanakkamIQ (Phase 5): by dish, by a craving in words, and by
distance. Only listed, active restaurants; open ones that are taking orders come first."""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.matching import text_score
from app.business_hours import is_open
from app.core.geo import miles_between
from app.db.models import Business, CatalogItem

STOP_WORDS = {"a", "an", "and", "the", "some", "something", "with", "of", "for", "me", "i", "want", "like", "would",
              "please", "any", "kind", "really", "very", "that", "is", "to", "in", "on", "get", "have", "dish", "food"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", (text or "").lower()) if w not in STOP_WORDS and len(w) > 1}


def dish_score(query: str, item: CatalogItem) -> float:
    """Name or alias match (spoken variants), or the words of a craving found in the description and tags."""
    names = [item.name, *(item.aliases or [])]
    best = max(text_score(query, n) for n in names)
    wanted = _words(query)
    if wanted:
        described = _words(" ".join([item.name, item.description or "", " ".join(item.tags or []),
                                     item.category.name if item.category is not None else ""]))
        best = max(best, 0.85 * len(wanted & described) / len(wanted))
    return best


@dataclass
class DishMatch:
    item: CatalogItem
    business: Business
    score: float
    miles: float | None

    @property
    def accepting(self) -> bool:
        return is_open(self.business) and self.business.orders_paused_at is None


def _miles(business: Business, near: tuple[float, float] | None) -> float | None:
    if near is None or business.latitude is None or business.longitude is None:
        return None
    return miles_between(near, (business.latitude, business.longitude))


async def find_dishes(db: AsyncSession, query: str, near: tuple[float, float] | None = None,
                      radius_miles: float | None = None, limit: int = 8, min_score: float = 0.5) -> list[DishMatch]:
    rows = await db.execute(select(CatalogItem, Business).join(Business, Business.id == CatalogItem.business_id).where(
        Business.is_active.is_(True), Business.listed.is_(True), Business.takes_orders.is_(True),
        CatalogItem.is_available.is_(True)))
    found = []
    for item, business in rows:
        miles = _miles(business, near)
        if radius_miles is not None and miles is not None and miles > radius_miles:
            continue
        score = dish_score(query, item)
        if score >= min_score:
            found.append(DishMatch(item, business, score, miles))
    # Taking orders first, then the best match, then the nearest.
    found.sort(key=lambda m: (not m.accepting, -round(m.score, 2), m.miles if m.miles is not None else 1e9))
    return found[:limit]


async def nearby_restaurants(db: AsyncSession, near: tuple[float, float], radius_miles: float,
                             limit: int = 8) -> list[tuple[Business, float]]:
    found = []
    for business in await db.scalars(select(Business).where(
            Business.is_active.is_(True), Business.listed.is_(True), Business.takes_orders.is_(True))):
        miles = _miles(business, near)
        if miles is not None and miles <= radius_miles:
            found.append((business, miles))
    found.sort(key=lambda pair: (not (is_open(pair[0]) and pair[0].orders_paused_at is None), pair[1]))
    return found[:limit]
