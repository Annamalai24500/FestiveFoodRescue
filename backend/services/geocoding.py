"""Address geocoding through OpenStreetMap Nominatim.

Requests are user-triggered, cached in-process, and spaced at least one second
apart to comply with the public Nominatim usage policy.
"""

import asyncio
import time

import httpx

from backend.config import settings

USER_AGENT = "FestiveFoodRescue/1.0 (food rescue donation matching app)"
_cache: dict[str, tuple[float, float]] = {}
_request_lock = asyncio.Lock()
_last_request_at = 0.0


class AddressNotFound(Exception):
    """Nominatim returned no location for the supplied address."""


class GeocodingUnavailable(Exception):
    """Nominatim could not be reached or returned an unusable response."""


async def resolve_address(address: str, *, client: httpx.AsyncClient | None = None) -> tuple[float, float]:
    """Resolve an address to latitude and longitude, caching successful results."""
    normalized = " ".join(address.casefold().split())
    if normalized in _cache:
        return _cache[normalized]

    global _last_request_at
    async with _request_lock:
        # Recheck after acquiring the lock because another request may have filled it.
        if normalized in _cache:
            return _cache[normalized]
        delay = 1.0 - (time.monotonic() - _last_request_at)
        if _last_request_at and delay > 0:
            await asyncio.sleep(delay)
        _last_request_at = time.monotonic()

        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=10.0, headers={"User-Agent": USER_AGENT})
        try:
            response = await http.get(
                settings.geocoding_url,
                params={"q": address, "format": "jsonv2", "limit": 1},
                headers={"User-Agent": USER_AGENT},
            )
            response.raise_for_status()
            results = response.json()
            if not results:
                raise AddressNotFound(address)
            latitude, longitude = float(results[0]["lat"]), float(results[0]["lon"])
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise ValueError("Coordinates outside valid range")
        except AddressNotFound:
            raise
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise GeocodingUnavailable("Address lookup is temporarily unavailable. Please try again.") from exc
        finally:
            if owns_client:
                await http.aclose()

        _cache[normalized] = (latitude, longitude)
        return latitude, longitude


def clear_geocoding_cache() -> None:
    """Clear successful in-memory results; primarily useful for tests."""
    global _last_request_at
    _cache.clear()
    _last_request_at = 0.0
