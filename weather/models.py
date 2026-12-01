"""Plain data containers. No behaviour, no I/O."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime


@dataclass
class Location:
    name: str
    latitude: float
    longitude: float
    admin1: str = ""
    country: str = ""
    country_code: str = ""
    timezone: str = "auto"

    @property
    def subtitle(self) -> str:
        parts = [p for p in (self.admin1, self.country) if p]
        return ", ".join(parts)

    @property
    def key(self) -> str:
        return f"{self.latitude:.3f},{self.longitude:.3f}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Location":
        return cls(
            name=d.get("name", "Unknown"),
            latitude=float(d["latitude"]),
            longitude=float(d["longitude"]),
            admin1=d.get("admin1", ""),
            country=d.get("country", ""),
            country_code=d.get("country_code", ""),
            timezone=d.get("timezone", "auto"),
        )


@dataclass
class Current:
    """Everything is stored in metric; conversion happens at display time."""
    time: datetime
    temperature_c: float
    apparent_c: float
    humidity: float
    precipitation_mm: float
    weather_code: int
    cloud_cover: float
    pressure_hpa: float
    wind_kmh: float
    wind_gust_kmh: float
    wind_direction: float
    is_day: bool


@dataclass
class Hour:
    time: datetime
    temperature_c: float
    weather_code: int
    precipitation_probability: float
    precipitation_mm: float
    is_day: bool


@dataclass
class Day:
    date: datetime
    weather_code: int
    high_c: float
    low_c: float
    sunrise: datetime | None
    sunset: datetime | None
    precipitation_probability: float
    precipitation_mm: float
    wind_max_kmh: float
    uv_index_max: float


@dataclass
class Report:
    location: Location
    current: Current
    hourly: list[Hour] = field(default_factory=list)
    daily: list[Day] = field(default_factory=list)
    utc_offset_seconds: int = 0
    timezone: str = ""
    fetched_at: float = 0.0
    from_cache: bool = False
