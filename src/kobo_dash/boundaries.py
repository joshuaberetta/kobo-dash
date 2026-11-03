"""Map layers owners upload for choropleths and map outlines (plan, "Widgets by
question type": joined on code, never name).

An upload is a GeoJSON FeatureCollection of polygons. Only what the map needs is
kept: each feature's code (from the property the owner names), an optional name, and
its geometry with coordinates rounded to 5 places (about 1 m), so unrelated properties
never reach viewers.
"""

import contextlib
import functools
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash.config import get_settings
from kobo_dash.models import Boundary, Dashboard

MAX_BYTES = 3_000_000
MAX_FEATURES = 5000
KEY = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
NAME_PROPERTIES = (
    "name",
    "NAME",
    "Name",
    "label",
    "shapeName",
    "admin1Name_en",
    "ADM1_EN",
    "ADM2_EN",
)
# geoBoundaries (CC BY 4.0 / open licences, per country): its API, and the GitHub hosts
# its files are served from. A fetch sends only the country code and level.
GB_API = "https://www.geoboundaries.org/api/current/gbOpen/{iso}/{level}/"
GB_HOSTS = {
    "www.geoboundaries.org",
    "github.com",
    "raw.githubusercontent.com",
    "media.githubusercontent.com",
    "objects.githubusercontent.com",
}
MAX_DOWNLOAD = 25_000_000
MAX_COUNTRIES = 10
ISO3 = re.compile(r"^[A-Z]{3}$")
LEVELS = ("ADM0", "ADM1", "ADM2", "ADM3", "ADM4")
# The world's countries (ADM0), bundled (scripts/build_world.py), so a world map needs
# no fetch: countries ["WORLD"], with codes as ISO 3166-1 alpha-3 or alpha-2.
WORLD = "WORLD"
WORLD_FILE = Path(__file__).with_name("world.json")
WORLD_CODES = {"iso3": "ISO 3166-1 alpha-3", "iso2": "ISO 3166-1 alpha-2"}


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
    return _features(data, code_property)


def _features(data: Any, code_property: str) -> dict[str, Any]:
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
    return await _store(s, d, key, parse(raw, code_property), code_property)


async def _store(
    s: AsyncSession, d: Dashboard, key: str, parsed: dict[str, Any], code_property: str
) -> Boundary:
    # A new row each time, so its id names this version (views caches indexes by it).
    await s.execute(delete(Boundary).where(Boundary.dashboard_id == d.id, Boundary.key == key))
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


async def codes(s: AsyncSession, d: Dashboard, key: str) -> set[str] | None:
    """A layer's area codes, or None if there is no such layer."""
    geojson = await geometry(s, d, key)
    if geojson is None:
        return None
    return {str(f.get("code")) for f in geojson.get("features", []) if isinstance(f, dict)}


async def remove(s: AsyncSession, d: Dashboard, key: str) -> bool:
    result = await s.execute(
        delete(Boundary).where(Boundary.dashboard_id == d.id, Boundary.key == key)
    )
    return bool(result.rowcount)


async def geometry(s: AsyncSession, d: Dashboard, key: str) -> dict[str, Any] | None:
    return await s.scalar(
        select(Boundary.geojson).where(Boundary.dashboard_id == d.id, Boundary.key == key)
    )


# -- fetching from geoBoundaries ----------------------------------------------------


async def _allowed(request: httpx.Request) -> None:
    if request.url.scheme != "https" or request.url.host not in GB_HOSTS:
        raise BoundaryProblem("geoBoundaries sent us somewhere unexpected; try again later.")


async def _get(client: httpx.AsyncClient, url: str) -> bytes:
    async with client.stream("GET", url) as resp:
        if resp.status_code == 404:
            raise BoundaryProblem("geoBoundaries has no such layer.")
        if resp.status_code != 200:
            raise BoundaryProblem(f"geoBoundaries answered {resp.status_code}; try again later.")
        body = bytearray()
        async for chunk in resp.aiter_bytes():
            body += chunk
            if len(body) > MAX_DOWNLOAD:
                raise BoundaryProblem("That layer is too large; choose a coarser level.")
        return bytes(body)


def _code_property(features: list[dict[str, Any]]) -> str:
    """ISO 3166-2 codes where every area has a distinct one, else geoBoundaries' ids."""
    isos = [(f.get("properties") or {}).get("shapeISO") for f in features]
    return "shapeISO" if all(isos) and len(set(isos)) == len(isos) else "shapeID"


def check_request(countries: list[str], level: str, codes: str | None = None) -> list[str]:
    countries = list(dict.fromkeys(c.strip().upper() for c in countries if c.strip()))
    if WORLD in countries:
        if countries != [WORLD] or level != "ADM0":
            raise BoundaryProblem(f"{WORLD} is the countries of the world alone, at ADM0.")
        if (codes or "iso3") not in WORLD_CODES:
            raise BoundaryProblem("The world's codes are iso3 (KEN) or iso2 (KE).")
        return countries
    if codes is not None:
        raise BoundaryProblem(f"codes is for the {WORLD} layer; geoBoundaries sets its own.")
    if not countries or len(countries) > MAX_COUNTRIES:
        raise BoundaryProblem(f"Name 1 to {MAX_COUNTRIES} countries.")
    bad = [c for c in countries if not ISO3.match(c)]
    if bad:
        raise BoundaryProblem(f"Use three-letter country codes (KEN, UGA): not {', '.join(bad)}.")
    if level not in LEVELS:
        raise BoundaryProblem("Choose a level from ADM0 (country) to ADM4.")
    return countries


def geoboundaries_client() -> httpx.AsyncClient:
    """A client that may only reach geoBoundaries and its GitHub hosts, over https."""
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(30.0, connect=10.0),
        event_hooks={"request": [_allowed]},
    )


async def fetch_layer(c: httpx.AsyncClient, iso: str, level: str) -> tuple[bytes, dict]:
    """One country's simplified layer from geoBoundaries: (GeoJSON bytes, its metadata)."""
    try:
        meta = json.loads(await _get(c, GB_API.format(iso=iso, level=level)))
        url = meta.get("simplifiedGeometryGeoJSON") if isinstance(meta, dict) else None
        if not isinstance(url, str) or urlsplit(url).hostname not in GB_HOSTS:
            raise BoundaryProblem(f"geoBoundaries has no {level} layer for {iso}.")
        return await _get(c, url), meta
    except httpx.HTTPError:
        raise BoundaryProblem("geoBoundaries can't be reached; try again later.") from None
    except ValueError:
        raise BoundaryProblem(f"geoBoundaries sent something unreadable for {iso}.") from None


def _local_layer(directory: str, iso: str, level: str) -> tuple[bytes, dict]:
    """One country's layer from BOUNDARIES_DIR (scripts/fetch_boundaries.py wrote it)."""
    base = Path(directory) / f"{iso}_{level}"
    geojson = base.with_suffix(".geojson")
    if not geojson.is_file():
        raise BoundaryProblem(
            f"This server has no {level} layer for {iso}. Its boundaries are pre-loaded; "
            "upload a GeoJSON file instead, or ask the operator to add the country."
        )
    if geojson.stat().st_size > MAX_DOWNLOAD:
        raise BoundaryProblem("That layer is too large; choose a coarser level.")
    try:
        meta = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    return geojson.read_bytes(), meta if isinstance(meta, dict) else {}


@functools.cache
def _world_file() -> dict[str, Any]:
    return json.loads(WORLD_FILE.read_text(encoding="utf-8"))


def world(codes: str = "iso3") -> dict[str, Any]:
    """The bundled world layer, coded by ISO 3166-1 alpha-3 (iso3) or alpha-2 (iso2)."""
    data = _world_file()
    features = [
        {"code": f[codes], "name": f["name"], "geometry": f["geometry"]} for f in data["features"]
    ]
    return {
        "features": features,
        "skipped": 0,
        "code_property": WORLD_CODES[codes],
        "source": data["source"],
    }


async def download(countries: list[str], level: str, codes: str | None = None) -> dict[str, Any]:
    """Simplified admin boundaries for the countries (ISO 3166-1 alpha-3) at a level,
    as one layer: {features, code_property, source}. ["WORLD"] is the bundled world
    layer (nothing is fetched). Otherwise from BOUNDARIES_DIR when that's set (an
    offline box; nothing is fetched), else from geoBoundaries."""
    countries = check_request(countries, level, codes)
    if countries == [WORLD]:
        return world(codes or "iso3")
    directory = get_settings().boundaries_dir
    features: list[dict[str, Any]] = []
    sources = []
    async with contextlib.AsyncExitStack() as stack:
        c = None if directory else await stack.enter_async_context(geoboundaries_client())
        for iso in countries:
            if directory:
                raw, meta = _local_layer(directory, iso, level)
            else:
                raw, meta = await fetch_layer(c, iso, level)
            try:
                data = json.loads(raw)
            except ValueError:
                raise BoundaryProblem(f"The {level} layer for {iso} is unreadable.") from None
            got = data.get("features") if isinstance(data, dict) else None
            if not isinstance(got, list) or not got:
                raise BoundaryProblem(f"The {level} layer for {iso} has no areas.")
            features += got
            sources.append(
                f"{meta.get('boundaryName', iso)} {level}: {meta.get('boundarySource', '')}"
            )
    prop = _code_property(features)
    parsed = _features({"type": "FeatureCollection", "features": features}, prop)
    return {**parsed, "code_property": prop, "source": "; ".join(sources)}


async def fetch(
    s: AsyncSession,
    d: Dashboard,
    key: str,
    countries: list[str],
    level: str,
    codes: str | None = None,
) -> Boundary:
    """Fetch geoBoundaries' layer (or the bundled world layer) and save it under `key`."""
    if not KEY.match(key):
        raise BoundaryProblem("The layer's key is letters, numbers, - and _ (e.g. counties).")
    got = await download(countries, level, codes)
    return await _store(s, d, key, got, got["code_property"])
