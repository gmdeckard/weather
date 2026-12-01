"""Display-time unit conversion and formatting.

Measurements are held in metric throughout the app so that switching units is
instant and never needs another network request.
"""
from __future__ import annotations

from datetime import datetime

COMPASS = (
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
)

TEMPERATURE_LABELS = {"celsius": "°C", "fahrenheit": "°F"}
WIND_LABELS = {"kmh": "km/h", "mph": "mph", "ms": "m/s", "kn": "kn"}
PRESSURE_LABELS = {"hpa": "hPa", "inhg": "inHg", "mmhg": "mmHg"}
PRECIPITATION_LABELS = {"mm": "mm", "inch": "in"}


# -- temperature -------------------------------------------------------------

def temperature(celsius: float, unit: str) -> float:
    if unit == "fahrenheit":
        return celsius * 9.0 / 5.0 + 32.0
    return celsius


def temperature_text(celsius: float, unit: str, *, degree: bool = True) -> str:
    value = round(temperature(celsius, unit))
    return f"{value}°" if degree else f"{value}"


def temperature_full(celsius: float, unit: str) -> str:
    return f"{round(temperature(celsius, unit))}{TEMPERATURE_LABELS.get(unit, '°C')}"


# -- wind --------------------------------------------------------------------

def wind(kmh: float, unit: str) -> float:
    if unit == "mph":
        return kmh * 0.621371
    if unit == "ms":
        return kmh / 3.6
    if unit == "kn":
        return kmh * 0.539957
    return kmh


def wind_text(kmh: float, unit: str) -> str:
    return f"{wind(kmh, unit):.0f} {WIND_LABELS.get(unit, 'km/h')}"


def bearing_text(degrees: float) -> str:
    index = int((degrees % 360) / 22.5 + 0.5) % 16
    return COMPASS[index]


# -- pressure ----------------------------------------------------------------

def pressure(hpa: float, unit: str) -> float:
    if unit == "inhg":
        return hpa * 0.02953
    if unit == "mmhg":
        return hpa * 0.750062
    return hpa


def pressure_text(hpa: float, unit: str) -> str:
    value = pressure(hpa, unit)
    decimals = 2 if unit == "inhg" else 0
    return f"{value:.{decimals}f} {PRESSURE_LABELS.get(unit, 'hPa')}"


# -- precipitation -----------------------------------------------------------

def precipitation(mm: float, unit: str) -> float:
    return mm / 25.4 if unit == "inch" else mm


def precipitation_text(mm: float, unit: str) -> str:
    value = precipitation(mm, unit)
    decimals = 2 if unit == "inch" else 1
    return f"{value:.{decimals}f} {PRECIPITATION_LABELS.get(unit, 'mm')}"


# -- time --------------------------------------------------------------------

def clock_text(moment: datetime, clock_24h: bool) -> str:
    if clock_24h:
        return moment.strftime("%H:%M")
    return moment.strftime("%-I:%M %p")


def hour_text(moment: datetime, clock_24h: bool) -> str:
    if clock_24h:
        return moment.strftime("%H")
    return moment.strftime("%-I%p").lower()


def uv_text(index: float) -> str:
    if index < 3:
        band = "Low"
    elif index < 6:
        band = "Moderate"
    elif index < 8:
        band = "High"
    elif index < 11:
        band = "Very high"
    else:
        band = "Extreme"
    return f"{index:.0f} · {band}"
