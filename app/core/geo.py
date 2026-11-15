"""Places: distances, and turning an address or ZIP code into coordinates (Azure Maps, when configured)."""

import logging
import math
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)


@dataclass
class Place:
    latitude: float
    longitude: float
    label: str  # the address as the geocoder understood it


def miles_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


class Geocoder:
    """Azure Maps Search (address or ZIP code to coordinates). Without a key, nothing is looked up."""

    def __init__(self, http: httpx.AsyncClient | None, key: str, country: str = "US",
                 base_url: str = "https://atlas.microsoft.com") -> None:
        self._http, self._key, self._country = http, key, country
        self._url = f"{base_url.rstrip('/')}/search/address/json"

    @property
    def configured(self) -> bool:
        return bool(self._http is not None and self._key)

    async def find(self, query: str) -> Place | None:
        if not self.configured or not query.strip():
            return None
        try:
            resp = await self._http.get(self._url, timeout=10.0, params={
                "api-version": "1.0", "subscription-key": self._key, "query": query.strip()[:200],
                "countrySet": self._country, "limit": 1})
            resp.raise_for_status()
            results = resp.json().get("results") or []
        except Exception:  # noqa: BLE001 - a lookup failure only means no distances
            log.warning("Address lookup failed", exc_info=True)
            return None
        if not results:
            return None
        pos, address = results[0].get("position") or {}, results[0].get("address") or {}
        if "lat" not in pos or "lon" not in pos:
            return None
        return Place(float(pos["lat"]), float(pos["lon"]), address.get("freeformAddress") or query.strip())


_geocoder = Geocoder(None, "")
_radius = 15.0


def set_geocoder(geocoder: Geocoder, radius_miles: float | None = None) -> None:
    """Set once at startup (and by tests): the address lookup, and how far "near me" reaches."""
    global _geocoder, _radius
    _geocoder = geocoder
    if radius_miles is not None:
        _radius = radius_miles


def geocoder() -> Geocoder:
    return _geocoder


def radius_miles() -> float:
    return _radius
