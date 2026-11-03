"""Build the bundled world countries layer (src/kobo_dash/world.json) from Natural Earth.

    uv run python scripts/build_world.py

Natural Earth's 1:50m admin-0 countries (public domain), one area per ISO 3166-1 code,
with its alpha-2 and alpha-3 codes and name. Lines are simplified (Douglas-Peucker,
TOLERANCE degrees) and rounded to 3 places (about 100 m), so the layer is small enough
to send to every viewer of a world map. Antarctica is left out: it would stretch a
Web Mercator world map to the pole. Run online, then commit the file.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx

SOURCE = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
    "ne_50m_admin_0_countries.geojson"
)
OUT = Path(__file__).parents[1] / "src" / "kobo_dash" / "world.json"
TOLERANCE = 0.05
# Areas without an ISO code, folded into the country they belong to (or left out).
FOLD = {"Somaliland": "SO", "N. Cyprus": "CY"}
SKIP = {"Antarctica", "Siachen Glacier"}
# Kosovo has an alpha-2 user code (XK) but no alpha-3 in Natural Earth.
ALPHA3 = {"XK": "XKX"}


def _dp(points: list[list[float]], tol: float) -> list[list[float]]:
    """Douglas-Peucker on an open line, keeping its ends."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a][:2], points[b][:2]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5
        far, at = 0.0, -1
        for i in range(a + 1, b):
            x, y = points[i][:2]
            if norm:
                d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
            else:
                d = ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
            if d > far:
                far, at = d, i
        if far > tol:
            keep[at] = True
            stack += [(a, at), (at, b)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def _ring(ring: list[list[float]]) -> list[list[float]] | None:
    """A closed ring simplified and rounded, or None if it collapses (a speck)."""
    # Split at the point farthest from the start, so both halves have fixed ends.
    x0, y0 = ring[0][:2]
    far = max(range(len(ring)), key=lambda i: (ring[i][0] - x0) ** 2 + (ring[i][1] - y0) ** 2)
    line = _dp(ring[: far + 1], TOLERANCE)[:-1] + _dp(ring[far:], TOLERANCE)
    out: list[list[float]] = []
    for x, y in ((round(p[0], 3), round(p[1], 3)) for p in line):
        if not out or out[-1] != [x, y]:
            out.append([x, y])
    return out if len(out) >= 4 else None


def _polygons(geometry: dict[str, Any]) -> list[list[list[list[float]]]]:
    polys = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    out = []
    for poly in polys:
        rings = [_ring(r) for r in poly]
        if rings[0] is None:  # an island smaller than the tolerance: keep it as it was
            rings[0] = [[round(x, 3), round(y, 3)] for x, y, *_ in poly[0]]
        out.append([r for r in rings if r is not None])
    return out


def build(source: dict[str, Any]) -> dict[str, Any]:
    parts: dict[str, list] = defaultdict(list)
    names: dict[str, tuple[int, str]] = {}
    alpha3: dict[str, str] = {}
    for f in source["features"]:
        p = f["properties"]
        name, code = p["NAME"], p["ISO_A2_EH"]
        if name in SKIP:
            continue
        if name in FOLD:
            code = FOLD[name]
        elif code == "-99":
            sys.exit(f"{name} has no ISO code: add it to FOLD or SKIP")
        else:
            size = len(json.dumps(f["geometry"]["coordinates"]))
            if size > names.get(code, (-1, ""))[0]:  # the largest part names the country
                names[code] = (size, name)
            a3 = p["ISO_A3_EH"] if p["ISO_A3_EH"] != "-99" else ALPHA3[code]
            alpha3[code] = a3
        parts[code] += _polygons(f["geometry"])
    features = []
    for code in sorted(parts):
        polys = parts[code]
        geometry = (
            {"type": "Polygon", "coordinates": polys[0]}
            if len(polys) == 1
            else {"type": "MultiPolygon", "coordinates": polys}
        )
        features.append(
            {"iso2": code, "iso3": alpha3[code], "name": names[code][1], "geometry": geometry}
        )
    return {
        "source": "Natural Earth 1:50m admin-0 countries v5.1.2 (public domain)",
        "features": features,
    }


def main() -> None:
    resp = httpx.get(SOURCE, follow_redirects=True, timeout=60)
    resp.raise_for_status()
    world = build(resp.json())
    OUT.write_text(json.dumps(world, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"{OUT.name}: {len(world['features'])} countries, {OUT.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
