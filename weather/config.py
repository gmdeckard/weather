"""Settings and saved locations, stored as plain JSON under XDG paths.

Nothing is written outside these two directories, and nothing in them is
ever transmitted. Delete the config directory and the app is factory-fresh.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

APP_DIR_NAME = "privacy-weather"


def _xdg(var: str, default: Path) -> Path:
    value = os.environ.get(var)
    return Path(value) if value else default


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", Path.home() / ".config") / APP_DIR_NAME
CACHE_DIR = _xdg("XDG_CACHE_HOME", Path.home() / ".cache") / APP_DIR_NAME
CONFIG_FILE = CONFIG_DIR / "settings.json"

DEFAULTS: dict = {
    "locations": [],
    "selected": 0,
    # US customary out of the box; every one of these is changed in
    # Preferences > Units and switching never costs a download, because
    # readings are stored metric and converted at display time.
    "temperature_unit": "fahrenheit",   # celsius | fahrenheit
    "wind_unit": "mph",                 # kmh | mph | ms | kn
    "pressure_unit": "inhg",            # hpa | inhg | mmhg
    "precipitation_unit": "inch",       # mm | inch
    "clock_24h": False,
    # The radar tab is the only thing that contacts a host other than
    # Open-Meteo, and it does so only once the tab is opened.
    "radar_enabled": True,
    "auto_refresh_minutes": 30,         # 0 disables background refresh
    "window": {"width": 1000, "height": 760, "maximized": False},
}


class Config:
    def __init__(self) -> None:
        self._data = copy.deepcopy(DEFAULTS)
        self.load()

    # -- persistence ---------------------------------------------------------

    def load(self) -> None:
        try:
            stored = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(stored, dict):
            for key, value in stored.items():
                if key in DEFAULTS:
                    self._data[key] = value

    def save(self) -> None:
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            tmp = CONFIG_FILE.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self._data, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            tmp.replace(CONFIG_FILE)
        except OSError:
            pass

    # -- generic access ------------------------------------------------------

    def get(self, key: str, default=None):
        return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value) -> None:
        self._data[key] = value
        self.save()

    # -- locations -----------------------------------------------------------

    @property
    def locations(self) -> list[dict]:
        value = self._data.get("locations")
        return value if isinstance(value, list) else []

    def add_location(self, location) -> int:
        """Append a location unless an equivalent one exists. Returns its index."""
        entries = self.locations
        for index, existing in enumerate(entries):
            if (
                round(float(existing.get("latitude", 0)), 3) == round(location.latitude, 3)
                and round(float(existing.get("longitude", 0)), 3) == round(location.longitude, 3)
            ):
                return index
        entries.append(location.to_dict())
        self._data["locations"] = entries
        self.save()
        return len(entries) - 1

    def remove_location(self, index: int) -> None:
        entries = self.locations
        if 0 <= index < len(entries):
            entries.pop(index)
            self._data["locations"] = entries
            if self.selected >= len(entries):
                self._data["selected"] = max(0, len(entries) - 1)
            self.save()

    def move_location(self, index: int, offset: int) -> int:
        entries = self.locations
        target = index + offset
        if 0 <= index < len(entries) and 0 <= target < len(entries):
            entries[index], entries[target] = entries[target], entries[index]
            self._data["locations"] = entries
            self.save()
            return target
        return index

    @property
    def selected(self) -> int:
        try:
            return max(0, int(self._data.get("selected", 0)))
        except (TypeError, ValueError):
            return 0

    @selected.setter
    def selected(self, index: int) -> None:
        self._data["selected"] = max(0, int(index))
        self.save()

    def reset(self) -> None:
        self._data = copy.deepcopy(DEFAULTS)
        self.save()
