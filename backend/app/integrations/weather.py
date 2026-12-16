"""OpenWeather 5-day / 3-hour forecast, summarised per day and cached in Redis.

`get_forecast` never raises: it returns None when no API key is configured, the day is outside the
forecast window, or the provider/network fails, so callers can fall back to season-based logic.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.core.redis import get_redis

log = get_logger(__name__)

FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"
CACHE_TTL_SECONDS = 3 * 3600
_TIMEOUT = httpx.Timeout(5.0, connect=3.0)
_RAIN = {"Rain", "Drizzle", "Thunderstorm"}

COLD_BELOW_C = 15.0
HOT_ABOVE_C = 30.0


def _cache_key(city: str, day: date) -> str:
    return f"weather:{city.strip().lower()}:{day.isoformat()}"


def summarise(payload: dict[str, Any], day: date) -> dict[str, Any] | None:
    """Reduce an OpenWeather /forecast payload to one day's summary (times interpreted in the city's offset)."""
    offset = int((payload.get("city") or {}).get("timezone", 0))
    slots = []
    for entry in payload.get("list") or []:
        local = datetime.fromtimestamp(int(entry["dt"]) + offset, tz=UTC).date()
        if local == day:
            slots.append(entry)
    if not slots:
        return None
    temps_min = [float(s["main"]["temp_min"]) for s in slots]
    temps_max = [float(s["main"]["temp_max"]) for s in slots]
    conditions = Counter(w["main"] for s in slots for w in s.get("weather") or [])
    pop = max(float(s.get("pop", 0)) for s in slots)
    rain_mm = sum(float((s.get("rain") or {}).get("3h", 0)) for s in slots)
    condition = conditions.most_common(1)[0][0] if conditions else "Clear"
    temp_min, temp_max = min(temps_min), max(temps_max)
    return {
        "city": (payload.get("city") or {}).get("name"),
        "date": day.isoformat(),
        "temp_min_c": round(temp_min, 1),
        "temp_max_c": round(temp_max, 1),
        "condition": condition,
        "precipitation_probability": round(pop, 2),
        "rain_mm": round(rain_mm, 1),
        "is_rainy": bool(_RAIN & set(conditions)) or pop >= 0.5,
        "is_snowy": "Snow" in conditions,
        "is_cold": temp_min < COLD_BELOW_C,
        "is_hot": temp_max > HOT_ABOVE_C,
        "source": "openweather",
    }


async def get_forecast(city: str, day: date) -> dict | None:
    if not settings.OPENWEATHER_API_KEY or not city.strip():
        return None
    key = _cache_key(city, day)
    try:
        cached = await get_redis().get(key)
        if cached:
            return json.loads(cached)
    except Exception:
        log.debug("weather_cache_read_failed", key=key)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(FORECAST_URL, params={"q": city.strip(), "appid": settings.OPENWEATHER_API_KEY,
                                                          "units": "metric"})
        if resp.status_code != 200:
            log.info("weather_lookup_failed", status=resp.status_code, city=city)
            return None
        summary = summarise(resp.json(), day)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        log.warning("weather_lookup_error", city=city)
        return None
    if summary is not None:
        try:
            await get_redis().set(key, json.dumps(summary), ex=CACHE_TTL_SECONDS)
        except Exception:
            log.debug("weather_cache_write_failed", key=key)
    return summary
