"""Offline geocoding (plan, "Area from location"): which area of a boundary layer a
point lies in, by point-in-polygon on the server. No location leaves it.

An index is built once per layer version: each area's bounding box, bucketed on a grid,
so a point is tested against the few areas whose boxes hold it.
"""

from collections import defaultdict
from typing import Any

GRID = 64  # cells along the layer's longer side


def _rings(geometry: dict[str, Any]) -> list[list[list[list[float]]]]:
    """A geometry's polygons, each [outer ring, holes...], coordinates [lon, lat]."""
    coords = geometry.get("coordinates") or []
    return [coords] if geometry.get("type") == "Polygon" else list(coords)


def _inside(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Ray casting: does a horizontal ray from the point cross the ring an odd number
    of times."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


class Index:
    def __init__(self, features: list[dict[str, Any]]) -> None:
        self.areas: list[tuple[str, list[Any], tuple[float, float, float, float]]] = []
        # code -> name, in name order: the categories of an area field.
        named = {f["code"]: f.get("name") or f["code"] for f in features}
        self.names = dict(sorted(named.items(), key=lambda kv: str(kv[1]).casefold()))
        for f in features:
            polygons = _rings(f.get("geometry") or {})
            points = [p for poly in polygons for ring in poly[:1] for p in ring]
            if not points:
                continue
            lons = [p[0] for p in points]
            lats = [p[1] for p in points]
            self.areas.append((f["code"], polygons, (min(lons), min(lats), max(lons), max(lats))))
        if not self.areas:
            self.cell, self.origin, self.grid = 1.0, (0.0, 0.0), {}
            return
        west = min(b[0] for _, _, b in self.areas)
        south = min(b[1] for _, _, b in self.areas)
        east = max(b[2] for _, _, b in self.areas)
        north = max(b[3] for _, _, b in self.areas)
        self.cell = max(east - west, north - south, 1e-6) / GRID
        self.origin = (west, south)
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        for n, (_, _, (w, s, e, nn)) in enumerate(self.areas):
            for x in range(self._x(w), self._x(e) + 1):
                for y in range(self._y(s), self._y(nn) + 1):
                    self.grid[(x, y)].append(n)

    def _x(self, lon: float) -> int:
        return int((lon - self.origin[0]) // self.cell)

    def _y(self, lat: float) -> int:
        return int((lat - self.origin[1]) // self.cell)

    def find(self, lat: float, lon: float) -> str | None:
        """The code of the area holding the point; the first one, on a shared border."""
        for n in self.grid.get((self._x(lon), self._y(lat)), ()):
            code, polygons, (w, s, e, nn) = self.areas[n]
            if not (w <= lon <= e and s <= lat <= nn):
                continue
            for poly in polygons:
                if _inside(lon, lat, poly[0]) and not any(_inside(lon, lat, h) for h in poly[1:]):
                    return code
        return None
