#!/usr/bin/env python3
"""Turn Natural Earth GeoJSON into the compact basemap the app ships.

The app draws its own coastlines and borders from this file so that panning
the radar map costs zero network requests and involves no tile server. Run
this only when the basemap needs regenerating; the output is committed.

    python3 tools/build_basemap.py path/to/natural_earth_geojson_dir

Source: Natural Earth (naturalearthdata.com), public domain.

Output format (gzipped JSON, integers only):
    {"q": 1000, "layers": {"<name>": [[lon0, lat0, dlon, dlat, ...], ...]}}
Coordinates are degrees * q, stored as a start point followed by deltas,
which keeps the numbers small and compresses well.
"""
from __future__ import annotations

import gzip
import json
import math
import sys
from pathlib import Path

Q = 1000  # quantisation: 1/1000 degree, about 110 m of latitude

# layer name -> (source file stem, simplification tolerance in degrees)
LAYERS = {
    "coast": ("ne_50m_coastline", 0.02),
    "country": ("ne_50m_admin_0_boundary_lines_land", 0.02),
    "state": ("ne_50m_admin_1_states_provinces_lines", 0.02),
}


def _perpendicular_distance(point, start, end) -> float:
    (px, py), (sx, sy), (ex, ey) = point, start, end
    dx, dy = ex - sx, ey - sy
    if dx == 0 and dy == 0:
        return math.hypot(px - sx, py - sy)
    t = ((px - sx) * dx + (py - sy) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (sx + t * dx), py - (sy + t * dy))


def simplify(points: list, tolerance: float) -> list:
    """Douglas-Peucker, iterative so a long coastline cannot blow the stack."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        worst, index = 0.0, -1
        for i in range(first + 1, last):
            d = _perpendicular_distance(points[i], points[first], points[last])
            if d > worst:
                worst, index = d, i
        if index != -1 and worst > tolerance:
            keep[index] = True
            stack.append((first, index))
            stack.append((index, last))
    return [p for p, k in zip(points, keep) if k]


def _lines(geometry) -> list:
    kind = geometry.get("type")
    if kind == "LineString":
        return [geometry["coordinates"]]
    if kind == "MultiLineString":
        return list(geometry["coordinates"])
    if kind == "Polygon":
        return list(geometry["coordinates"])
    if kind == "MultiPolygon":
        return [ring for poly in geometry["coordinates"] for ring in poly]
    return []


def encode(points: list) -> list:
    """Quantise to integers and delta-encode, dropping repeated points."""
    out: list[int] = []
    previous = None
    for lon, lat in points:
        x, y = int(round(lon * Q)), int(round(lat * Q))
        if previous is None:
            out.extend((x, y))
        else:
            dx, dy = x - previous[0], y - previous[1]
            if dx == 0 and dy == 0:
                continue
            out.extend((dx, dy))
        previous = (x, y)
    return out if len(out) >= 4 else []


def main(source_dir: Path, destination: Path) -> int:
    layers: dict[str, list] = {}
    for name, (stem, tolerance) in LAYERS.items():
        path = source_dir / f"{stem}.geojson"
        if not path.exists():
            print(f"missing {path}", file=sys.stderr)
            return 1
        data = json.loads(path.read_text(encoding="utf-8"))
        encoded = []
        for feature in data.get("features", []):
            for line in _lines(feature.get("geometry") or {}):
                points = [(float(c[0]), float(c[1])) for c in line if len(c) >= 2]
                reduced = simplify(points, tolerance)
                packed = encode(reduced)
                if packed:
                    encoded.append(packed)
        layers[name] = encoded
        points_in = sum(len(_lines(f.get("geometry") or {})) for f in data.get("features", []))
        print(f"{name:8s} {len(encoded):5d} lines, "
              f"{sum(len(e) for e in encoded) // 2:6d} points (from {points_in} parts)")

    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"q": Q, "layers": layers}, separators=(",", ":"))
    with gzip.open(destination, "wb", compresslevel=9) as handle:
        handle.write(payload.encode("utf-8"))
    print(f"wrote {destination} ({destination.stat().st_size} bytes gzipped, "
          f"{len(payload)} raw)")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(2)
    root = Path(__file__).resolve().parent.parent
    raise SystemExit(main(Path(sys.argv[1]), root / "weather" / "data" / "basemap.json.gz"))
