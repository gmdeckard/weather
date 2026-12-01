"""Weather and radar clients.

This is the ONLY module in the application that performs network I/O.
Audit it and you have audited every byte that leaves the machine.

Three hosts are contacted, all without an account, API key or cookie:

    open-meteo.com                  forecasts and place-name search
    mapservices.weather.noaa.gov    radar imagery inside the United States
    api.rainviewer.com              radar imagery everywhere else

What is sent:  a rounded latitude/longitude, a list of requested variables,
and for radar the map area being viewed.
What is NOT sent: any identifier, cookie, account, device info, referrer,
installation id, telemetry, or IP-based lookup. Coordinates are rounded to
three decimal places (~100 m) before transmission. The opener is rebuilt per
request with no cookie processor, so nothing persists between calls.

Radar imagery is held in memory only and never written to disk.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from . import config
from .models import Current, Day, Hour, Location, Report

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Radar. NOAA is a government service with the better imagery but covers only
# the United States, so everywhere else falls back to RainViewer.
RADAR_WMS_URL = (
    "https://mapservices.weather.noaa.gov/eventdriven/services/radar/"
    "radar_base_reflectivity_time/ImageServer/WMSServer"
)
RADAR_WMS_LAYER = "radar_base_reflectivity_time"
RAINVIEWER_INDEX_URL = "https://api.rainviewer.com/public/weather-maps.json"
RAINVIEWER_COLOUR = 4      # colour scheme id; 4 reads closest to NOAA's
RAINVIEWER_OPTIONS = "1_1"  # smoothed, snow shown separately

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


# --- Radar -----------------------------------------------------------------
#
# Two sources, one picked per location. Both are keyless and neither sets a
# cookie. Frames are cached in memory for a few minutes and never written to
# disk: radar imagery ages out in minutes, and keeping it in RAM means there
# is nothing on the filesystem recording which maps were looked at.

RADAR_TIMEOUT = 25
_RADAR_IMAGE_CACHE: dict = {}
_RADAR_META_CACHE: dict = {}
RADAR_IMAGE_TTL = 300      # seconds a fetched frame stays usable
RADAR_META_TTL = 120       # seconds before the frame list is re-checked
RADAR_CACHE_LIMIT = 120    # frames held before the oldest are dropped

# Where NOAA's radar actually reaches: the lower 48, Alaska, Hawaii and
# Puerto Rico. Used only when a place carries no country code.
US_BOXES = (
    (24.0, 50.0, -125.0, -66.0),
    (51.0, 72.0, -170.0, -129.0),
    (18.0, 23.0, -161.0, -154.0),
    (17.0, 19.0, -68.0, -64.0),
)
US_CODES = {"US", "PR", "VI", "GU", "AS", "MP"}


def radar_source_for(location: Location) -> str:
    """Return "noaa" or "rainviewer" for a place. Performs no network I/O."""
    code = (location.country_code or "").upper()
    if code:
        return "noaa" if code in US_CODES else "rainviewer"
    for south, north, west, east in US_BOXES:
        if south <= location.latitude <= north and west <= location.longitude <= east:
            return "noaa"
    return "rainviewer"


def _request_bytes(url: str, params: dict | None, *, accept: str) -> bytes:
    full = f"{url}?{urllib.parse.urlencode(params)}" if params else url
    req = urllib.request.Request(
        full,
        headers={"User-Agent": USER_AGENT, "Accept": accept, "Referer": ""},
    )
    opener = urllib.request.build_opener()
    try:
        with opener.open(req, timeout=RADAR_TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise NetworkError(f"Radar service returned HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise NetworkError(f"Could not reach the radar service: {exc.reason}") from exc
    except (TimeoutError, OSError) as exc:
        raise NetworkError(f"Network error: {exc}") from exc


def _meta(key: str):
    entry = _RADAR_META_CACHE.get(key)
    if entry and time.time() - entry[0] < RADAR_META_TTL:
        return entry[1]
    return None


def _remember_meta(key: str, value) -> None:
    _RADAR_META_CACHE[key] = (time.time(), value)


def radar_frames(source: str, count: int = 8) -> list[datetime]:
    """Timestamps available for animation, oldest first, in UTC."""
    count = max(1, min(count, 24))
    cached = _meta(f"{source}:{count}")
    if cached is not None:
        return cached
    if source == "noaa":
        frames = _noaa_frames(count)
    else:
        frames = [stamp for stamp, _ in _rainviewer_index()][-count:]
    _remember_meta(f"{source}:{count}", frames)
    return frames


def _noaa_frames(count: int) -> list[datetime]:
    """Read the time dimension out of GetCapabilities and sample it evenly.

    NOAA advertises a continuous window (start/end/PT1S) rather than a list
    of scans, so the frames are evenly spaced across whatever it offers.
    """
    raw = _request_bytes(
        RADAR_WMS_URL,
        {"service": "WMS", "version": "1.3.0", "request": "GetCapabilities"},
        accept="text/xml",
    ).decode("utf-8", "replace")
    match = re.search(
        r'<Dimension[^>]*name="time"[^>]*>\s*([0-9T:.Z/-]+)', raw
    )
    if not match:
        raise NetworkError("Radar service did not advertise a time range.")
    parts = match.group(1).split("/")
    if len(parts) < 2:
        raise NetworkError("Radar service sent an unreadable time range.")
    start, end = _parse_utc(parts[0]), _parse_utc(parts[1])
    if start is None or end is None or end <= start:
        raise NetworkError("Radar service sent an unreadable time range.")
    if count == 1:
        return [end]
    step = (end - start) / (count - 1)
    return [start + step * i for i in range(count)]


def _parse_utc(value: str) -> datetime | None:
    text = value.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _rainviewer_index() -> list[tuple[datetime, str]]:
    """(timestamp, path) for every frame RainViewer currently serves."""
    cached = _meta("rainviewer:index")
    if cached is not None:
        return cached
    raw = _request_bytes(RAINVIEWER_INDEX_URL, None, accept="application/json")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NetworkError("Radar service sent a malformed response.") from exc
    host = data.get("host") or ""
    frames = []
    for entry in (data.get("radar") or {}).get("past") or []:
        try:
            stamp = datetime.fromtimestamp(int(entry["time"]), tz=timezone.utc)
        except (KeyError, TypeError, ValueError, OSError):
            continue
        path = entry.get("path")
        if path:
            frames.append((stamp, host + path))
    if not frames:
        raise NetworkError("Radar service listed no frames.")
    _remember_meta("rainviewer:index", frames)
    return frames


def _cache_image(key: tuple, data: bytes) -> bytes:
    if len(_RADAR_IMAGE_CACHE) >= RADAR_CACHE_LIMIT:
        for stale in sorted(_RADAR_IMAGE_CACHE, key=lambda k: _RADAR_IMAGE_CACHE[k][0])[:20]:
            _RADAR_IMAGE_CACHE.pop(stale, None)
    _RADAR_IMAGE_CACHE[key] = (time.time(), data)
    return data


def _cached_image(key: tuple) -> bytes | None:
    entry = _RADAR_IMAGE_CACHE.get(key)
    if entry and time.time() - entry[0] < RADAR_IMAGE_TTL:
        return entry[1]
    return None


def radar_image(bbox: tuple, width: int, height: int, when: datetime) -> bytes:
    """One composited radar PNG for an EPSG:3857 bbox. NOAA, United States.

    `bbox` is (min_x, min_y, max_x, max_y) in Mercator metres, which is what
    the map is already drawn in, so the image lands pixel-aligned.
    """
    key = ("noaa", tuple(round(v) for v in bbox), width, height,
           when.replace(microsecond=0).isoformat())
    hit = _cached_image(key)
    if hit is not None:
        return hit
    params = {
        "service": "WMS",
        "version": "1.3.0",
        "request": "GetMap",
        "layers": RADAR_WMS_LAYER,
        "styles": "",
        "crs": "EPSG:3857",
        "bbox": ",".join(f"{v:.1f}" for v in bbox),
        "width": width,
        "height": height,
        "format": "image/png",
        "transparent": "true",
        "time": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    data = _request_bytes(RADAR_WMS_URL, params, accept="image/png")
    if not data.startswith(b"\x89PNG"):
        raise NetworkError("Radar service sent something that is not an image.")
    return _cache_image(key, data)


def radar_tile(when: datetime, zoom: int, x: int, y: int, size: int = 256) -> bytes:
    """One radar tile for the standard XYZ scheme. RainViewer, worldwide."""
    key = ("rainviewer", when.timestamp(), zoom, x, y, size)
    hit = _cached_image(key)
    if hit is not None:
        return hit
    path = None
    for stamp, candidate in _rainviewer_index():
        if stamp == when:
            path = candidate
            break
    if path is None:
        raise NetworkError("That radar frame is no longer available.")
    url = (f"{path}/{size}/{zoom}/{x}/{y}/"
           f"{RAINVIEWER_COLOUR}/{RAINVIEWER_OPTIONS}.png")
    data = _request_bytes(url, None, accept="image/png")
    if not data.startswith(b"\x89PNG"):
        raise NetworkError("Radar service sent something that is not an image.")
    return _cache_image(key, data)


def forget_radar() -> None:
    """Drop every radar frame and frame list held in memory."""
    _RADAR_IMAGE_CACHE.clear()
    _RADAR_META_CACHE.clear()
