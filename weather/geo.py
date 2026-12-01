"""Web Mercator projection and the bundled vector basemap.

The coastlines, country borders and state lines under the radar are drawn
from a file that ships with the app, not fetched from a tile server. That
keeps panning and zooming free of network requests and keeps the map free of
any third party. Nothing here performs network I/O; the only file read is
the bundled basemap.

Built from public-domain Natural Earth data by tools/build_basemap.py.
"""
from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

EARTH_RADIUS_M = 6378137.0
# Latitude where Mercator y runs to infinity. Every tile scheme cuts here.
MAX_LATITUDE = 85.05112878

DATA_FILE = Path(__file__).resolve().parent / "data" / "basemap.json.gz"

# Layer -> (line width in px, alpha). Drawn in this order, back to front.
LAYER_STYLE = {
    "coast": (1.1, 0.55),
    "country": (0.9, 0.40),
    "state": (0.7, 0.28),
}


def clamp_latitude(latitude: float) -> float:
    return max(-MAX_LATITUDE, min(MAX_LATITUDE, latitude))


def project(longitude: float, latitude: float) -> tuple[float, float]:
    """Longitude/latitude to Web Mercator unit square, (0,0) at the top left."""
    phi = math.radians(clamp_latitude(latitude))
    x = (longitude + 180.0) / 360.0
    y = (1.0 - math.log(math.tan(phi) + 1.0 / math.cos(phi)) / math.pi) / 2.0
    return x, y


def unproject(x: float, y: float) -> tuple[float, float]:
    """Inverse of `project`."""
    longitude = x * 360.0 - 180.0
    latitude = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y))))
    return longitude, latitude


def to_mercator_metres(longitude: float, latitude: float) -> tuple[float, float]:
    """Longitude/latitude to EPSG:3857 metres, which is what WMS wants."""
    phi = math.radians(clamp_latitude(latitude))
    x = EARTH_RADIUS_M * math.radians(longitude)
    y = EARTH_RADIUS_M * math.log(math.tan(math.pi / 4.0 + phi / 2.0))
    return x, y


class Basemap:
    """Polylines in Mercator unit coordinates, with a bbox each for culling."""

    _instance: "Basemap | None" = None

    def __init__(self, layers: dict) -> None:
        self.layers = layers

    @classmethod
    def load(cls) -> "Basemap":
        """Read and project the bundled file once, then reuse it."""
        if cls._instance is not None:
            return cls._instance
        try:
            with gzip.open(DATA_FILE, "rb") as handle:
                raw = json.loads(handle.read().decode("utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            cls._instance = cls({})
            return cls._instance

        quantum = float(raw.get("q") or 1000)
        layers: dict[str, list] = {}
        for name, lines in (raw.get("layers") or {}).items():
            built = []
            for packed in lines:
                points = cls._decode(packed, quantum)
                if len(points) >= 2:
                    built.append(points)
            layers[name] = built
        cls._instance = cls(layers)
        return cls._instance

    @staticmethod
    def _decode(packed: list, quantum: float):
        """Delta-decode one polyline and project it, returning (points, bbox)."""
        points = []
        x = y = 0
        for index in range(0, len(packed) - 1, 2):
            if index == 0:
                x, y = packed[0], packed[1]
            else:
                x += packed[index]
                y += packed[index + 1]
            points.append(project(x / quantum, y / quantum))
        if not points:
            return ()
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return (points, (min(xs), min(ys), max(xs), max(ys)))

    def visible(self, name: str, view: tuple[float, float, float, float]):
        """Polylines of `name` whose bbox meets the view box, in unit coords."""
        left, top, right, bottom = view
        for points, (x0, y0, x1, y1) in self.layers.get(name, ()):
            if x1 < left or x0 > right or y1 < top or y0 > bottom:
                continue
            yield points
