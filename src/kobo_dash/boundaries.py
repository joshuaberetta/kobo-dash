"""Map layers owners upload for choropleths and map outlines (plan, "Widgets by
question type": joined on code, never name).

An upload is a GeoJSON FeatureCollection of polygons. Only what the map needs is
kept: each feature's code (from the property the owner names), an optional name, and
its geometry with coordinates rounded to 5 places (about 1 m), so unrelated properties
never reach viewers.
"""

import json
import re
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash.models import Boundary, Dashboard

MAX_BYTES = 3_000_000
MAX_FEATURES = 5000
KEY = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
NAME_PROPERTIES = ("name", "NAME", "Name", "label", "admin1Name_en", "ADM1_EN", "ADM2_EN")


class BoundaryProblem(Exception):
    """An upload that can't be used; the message is safe to show."""


def _round(coords: Any) -> Any:
    if isinstance(coords, list):
        return [_round(c) for c in coords]
    if isinstance(coords, int | float) and not isinstance(coords, bool):
        return round(float(coords), 5)
    raise BoundaryProblem("A geometry has coordinates that aren't numbers.")


def parse(raw: bytes, code_property: str) -> dict[str, Any]:
    if len(raw) > MAX_BYTES:
        raise BoundaryProblem(f"The file must be under {MAX_BYTES // 1_000_000} MB.")
    try:
        data = json.loads(raw)
    except ValueError:
        raise BoundaryProblem("The file isn't JSON. Upload GeoJSON.") from None
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise BoundaryProblem("Upload a GeoJSON FeatureCollection.")
    features = data.get("features")
    if not isinstance(features, list) or not features:
        raise BoundaryProblem("The file has no features.")
    if len(features) > MAX_FEATURES:
        raise BoundaryProblem(f"At most {MAX_FEATURES} features; simplify the layer first.")
    out = []
    missing = 0
    for f in features:
        if not isinstance(f, dict):
            continue
        geom = f.get("geometry") or {}
        if not isinstance(geom, dict) or geom.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        props = f.get("properties") or {}
        code = props.get(code_property) if isinstance(props, dict) else None
        if code in (None, ""):
            missing += 1
            continue
        name = next((props[k] for k in NAME_PROPERTIES if isinstance(props.get(k), str)), None)
        out.append(
            {
                "code": str(code),
                "name": name,
                "geometry": {"type": geom["type"], "coordinates": _round(geom["coordinates"])},
            }
        )
    if not out:
        raise BoundaryProblem(
            f"No polygon has a {code_property!r} property. Name the property that holds "
            "the codes your form's choices use (e.g. a P-code)."
        )
    return {"features": out, "skipped": missing}


async def save(s: AsyncSession, d: Dashboard, key: str, raw: bytes, code_property: str) -> Boundary:
    if not KEY.match(key):
        raise BoundaryProblem("The layer's key is letters, numbers, - and _ (e.g. districts).")
    code_property = code_property.strip()
    if not code_property:
        raise BoundaryProblem("Name the property that holds the codes.")
    parsed = parse(raw, code_property)
    layer = await s.scalar(
        select(Boundary).where(Boundary.dashboard_id == d.id, Boundary.key == key)
    )
    if layer is None:
        layer = Boundary(dashboard_id=d.id, key=key)
        s.add(layer)
    layer.code_property = code_property
    layer.features = len(parsed["features"])
    layer.geojson = {"features": parsed["features"]}
    await s.flush()
    return layer


async def layers(s: AsyncSession, d: Dashboard) -> list[Boundary]:
    return list(
        await s.scalars(
            select(Boundary).where(Boundary.dashboard_id == d.id).order_by(Boundary.key)
        )
    )


async def keys(s: AsyncSession, d: Dashboard) -> dict[str, set[str]]:
    return {b.key: {b.code_property} for b in await layers(s, d)}


async def remove(s: AsyncSession, d: Dashboard, key: str) -> bool:
    result = await s.execute(
        delete(Boundary).where(Boundary.dashboard_id == d.id, Boundary.key == key)
    )
    return bool(result.rowcount)


async def geometry(s: AsyncSession, d: Dashboard, key: str) -> dict[str, Any] | None:
    return await s.scalar(
        select(Boundary.geojson).where(Boundary.dashboard_id == d.id, Boundary.key == key)
    )
