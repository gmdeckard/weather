"""WMO 4677 weather code interpretation.

Maps the numeric code Open-Meteo returns to a human label and an Adwaita
symbolic icon, with separate night variants for the clear/cloudy cases.
"""
from __future__ import annotations

# code -> (label, day icon, night icon)
_CODES: dict[int, tuple[str, str, str]] = {
    0:  ("Clear",              "weather-clear-symbolic",             "weather-clear-night-symbolic"),
    1:  ("Mainly clear",       "weather-few-clouds-symbolic",        "weather-few-clouds-night-symbolic"),
    2:  ("Partly cloudy",      "weather-few-clouds-symbolic",        "weather-few-clouds-night-symbolic"),
    3:  ("Overcast",           "weather-overcast-symbolic",          "weather-overcast-symbolic"),
    45: ("Fog",                "weather-fog-symbolic",               "weather-fog-symbolic"),
    48: ("Freezing fog",       "weather-fog-symbolic",               "weather-fog-symbolic"),
    51: ("Light drizzle",      "weather-showers-scattered-symbolic", "weather-showers-scattered-symbolic"),
    53: ("Drizzle",            "weather-showers-scattered-symbolic", "weather-showers-scattered-symbolic"),
    55: ("Heavy drizzle",      "weather-showers-scattered-symbolic", "weather-showers-scattered-symbolic"),
    56: ("Freezing drizzle",   "weather-showers-scattered-symbolic", "weather-showers-scattered-symbolic"),
    57: ("Freezing drizzle",   "weather-showers-scattered-symbolic", "weather-showers-scattered-symbolic"),
    61: ("Light rain",         "weather-showers-scattered-symbolic", "weather-showers-scattered-symbolic"),
    63: ("Rain",               "weather-showers-symbolic",           "weather-showers-symbolic"),
    65: ("Heavy rain",         "weather-showers-symbolic",           "weather-showers-symbolic"),
    66: ("Freezing rain",      "weather-showers-symbolic",           "weather-showers-symbolic"),
    67: ("Freezing rain",      "weather-showers-symbolic",           "weather-showers-symbolic"),
    71: ("Light snow",         "weather-snow-symbolic",              "weather-snow-symbolic"),
    73: ("Snow",               "weather-snow-symbolic",              "weather-snow-symbolic"),
    75: ("Heavy snow",         "weather-snow-symbolic",              "weather-snow-symbolic"),
    77: ("Snow grains",        "weather-snow-symbolic",              "weather-snow-symbolic"),
    80: ("Light showers",      "weather-showers-scattered-symbolic", "weather-showers-scattered-symbolic"),
    81: ("Showers",            "weather-showers-symbolic",           "weather-showers-symbolic"),
    82: ("Violent showers",    "weather-showers-symbolic",           "weather-showers-symbolic"),
    85: ("Snow showers",       "weather-snow-symbolic",              "weather-snow-symbolic"),
    86: ("Heavy snow showers", "weather-snow-symbolic",              "weather-snow-symbolic"),
    95: ("Thunderstorm",       "weather-storm-symbolic",             "weather-storm-symbolic"),
    96: ("Thunderstorm, hail", "weather-storm-symbolic",             "weather-storm-symbolic"),
    99: ("Thunderstorm, hail", "weather-storm-symbolic",             "weather-storm-symbolic"),
}

_FALLBACK = ("Unknown", "weather-severe-alert-symbolic", "weather-severe-alert-symbolic")


def label(code: int) -> str:
    return _CODES.get(code, _FALLBACK)[0]


def icon_name(code: int, is_day: bool = True) -> str:
    entry = _CODES.get(code, _FALLBACK)
    return entry[1] if is_day else entry[2]


def is_wet(code: int) -> bool:
    """True when the code involves falling water in some form."""
    return code >= 51


def is_severe(code: int) -> bool:
    return code in (65, 67, 75, 82, 86, 95, 96, 99)
