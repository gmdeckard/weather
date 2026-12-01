"""Open-Meteo client.

This is the ONLY module in the application that performs network I/O.
Audit it and you have audited every byte that leaves the machine.

What is sent:  a rounded latitude/longitude and a list of requested variables.
What is NOT sent: any identifier, cookie, account, device info, referrer,
installation id, or IP-based lookup. Coordinates are rounded to three decimal
places (~100 m) before transmission.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from . import config
from .models import Current, Day, Hour, Location, Report

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Deliberately generic. Carries no user, machine or install identity.
USER_AGENT = "PrivacyWeather/1.0 (GTK4; https://open-meteo.com)"
TIMEOUT = 15

CURRENT_VARS = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,"
    "precipitation,weather_code,cloud_cover,pressure_msl,"
    "wind_speed_10m,wind_direction_10m,wind_gusts_10m"
)
HOURLY_VARS = (
    "temperature_2m,weather_code,precipitation_probability,precipitation,is_day"
)
DAILY_VARS = (
    "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,"
    "precipitation_probability_max,precipitation_sum,wind_speed_10m_max,uv_index_max"
)


class NetworkError(Exception):
    """Any failure to obtain fresh data, with a message fit for the UI."""


def _request(url: str, params: dict) -> dict:
    full = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        full,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            # Explicitly refuse to pass a referrer.
            "Referer": "",
        },
    )
    # build_opener with no HTTPCookieProcessor: no cookies are stored or sent.
    opener = urllib.request.build_opener()
    try:
        with opener.open(req, timeout=TIMEOUT) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise NetworkError(f"Weather service returned HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise NetworkError(f"Could not reach open-meteo.com: {exc.reason}") from exc
    except (TimeoutError, OSError) as exc:
        raise NetworkError(f"Network error: {exc}") from exc

    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        raise NetworkError("Weather service sent a malformed response.") from exc


def geocode(query: str, count: int = 12) -> list[Location]:
    """Resolve a place name to coordinates. Sends only the typed search text."""
    query = query.strip()
    if not query:
        return []
    data = _request(
        GEOCODE_URL,
        {"name": query, "count": count, "language": "en", "format": "json"},
    )
    results = []
    for item in data.get("results") or []:
        try:
            results.append(
                Location(
                    name=item["name"],
                    latitude=float(item["latitude"]),
                    longitude=float(item["longitude"]),
                    admin1=item.get("admin1") or "",
                    country=item.get("country") or "",
                    country_code=item.get("country_code") or "",
                    timezone=item.get("timezone") or "auto",
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return results


def _parse_time(value, fallback: datetime | None = None) -> datetime | None:
    if not value:
        return fallback
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return fallback


def _build_report(location: Location, data: dict, *, from_cache: bool,
                  fetched_at: float) -> Report:
    cur = data.get("current") or {}
    current = Current(
        time=_parse_time(cur.get("time"), datetime.now()) or datetime.now(),
        temperature_c=float(cur.get("temperature_2m") or 0.0),
        apparent_c=float(cur.get("apparent_temperature") or 0.0),
        humidity=float(cur.get("relative_humidity_2m") or 0.0),
        precipitation_mm=float(cur.get("precipitation") or 0.0),
        weather_code=int(cur.get("weather_code") or 0),
        cloud_cover=float(cur.get("cloud_cover") or 0.0),
        pressure_hpa=float(cur.get("pressure_msl") or 0.0),
        wind_kmh=float(cur.get("wind_speed_10m") or 0.0),
        wind_gust_kmh=float(cur.get("wind_gusts_10m") or 0.0),
        wind_direction=float(cur.get("wind_direction_10m") or 0.0),
        is_day=bool(cur.get("is_day", 1)),
    )

    hourly: list[Hour] = []
    h = data.get("hourly") or {}
    times = h.get("time") or []
    for i, stamp in enumerate(times):
        parsed = _parse_time(stamp)
        if parsed is None:
            continue

        def at(key, default=0.0):
            series = h.get(key) or []
            value = series[i] if i < len(series) else None
            return default if value is None else value

        hourly.append(
            Hour(
                time=parsed,
                temperature_c=float(at("temperature_2m")),
                weather_code=int(at("weather_code")),
                precipitation_probability=float(at("precipitation_probability")),
                precipitation_mm=float(at("precipitation")),
                is_day=bool(at("is_day", 1)),
            )
        )

    daily: list[Day] = []
    d = data.get("daily") or {}
    dates = d.get("time") or []
    for i, stamp in enumerate(dates):
        parsed = _parse_time(stamp)
        if parsed is None:
            continue

        def at(key, default=0.0):
            series = d.get(key) or []
            value = series[i] if i < len(series) else None
            return default if value is None else value

        daily.append(
            Day(
                date=parsed,
                weather_code=int(at("weather_code")),
                high_c=float(at("temperature_2m_max")),
                low_c=float(at("temperature_2m_min")),
                sunrise=_parse_time((d.get("sunrise") or [None] * (i + 1))[i]),
                sunset=_parse_time((d.get("sunset") or [None] * (i + 1))[i]),
                precipitation_probability=float(at("precipitation_probability_max")),
                precipitation_mm=float(at("precipitation_sum")),
                wind_max_kmh=float(at("wind_speed_10m_max")),
                uv_index_max=float(at("uv_index_max")),
            )
        )

    return Report(
        location=location,
        current=current,
        hourly=hourly,
        daily=daily,
        utc_offset_seconds=int(data.get("utc_offset_seconds") or 0),
        timezone=data.get("timezone") or location.timezone,
        fetched_at=fetched_at,
        from_cache=from_cache,
    )


def fetch(location: Location, *, use_cache_on_failure: bool = True) -> Report:
    """Fetch a full forecast. Falls back to the local cache when offline."""
    params = {
        # Rounded before transmission: ~100 m precision is ample for weather.
        "latitude": round(location.latitude, 3),
        "longitude": round(location.longitude, 3),
        "current": CURRENT_VARS,
        "hourly": HOURLY_VARS,
        "daily": DAILY_VARS,
        "timezone": "auto",
        "forecast_days": 7,
        "wind_speed_unit": "kmh",
        "temperature_unit": "celsius",
        "precipitation_unit": "mm",
    }
    try:
        data = _request(FORECAST_URL, params)
    except NetworkError:
        if use_cache_on_failure:
            cached = load_cache(location)
            if cached is not None:
                return cached
        raise

    now = time.time()
    save_cache(location, data, now)
    return _build_report(location, data, from_cache=False, fetched_at=now)


# --- Local cache: lets the app show something useful with no connection -----

def _cache_path(location: Location):
    safe = location.key.replace(",", "_").replace("-", "m").replace(".", "d")
    return config.CACHE_DIR / f"{safe}.json"


def save_cache(location: Location, data: dict, fetched_at: float) -> None:
    try:
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = _cache_path(location)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"fetched_at": fetched_at, "data": data}),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError:
        pass  # A cache miss is never worth failing a refresh over.


def load_cache(location: Location) -> Report | None:
    try:
        raw = json.loads(_cache_path(location).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    try:
        return _build_report(
            location,
            raw["data"],
            from_cache=True,
            fetched_at=float(raw.get("fetched_at") or 0.0),
        )
    except (KeyError, TypeError, ValueError):
        return None


def clear_cache() -> int:
    """Delete every cached forecast. Returns the number of files removed."""
    removed = 0
    try:
        for path in config.CACHE_DIR.glob("*.json"):
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    except OSError:
        pass
    return removed
