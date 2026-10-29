"""Pre-fetch geoBoundaries layers for a server without internet (BOUNDARIES_DIR).

    uv run python scripts/fetch_boundaries.py OUT_DIR KEN UGA --levels ADM0,ADM1,ADM2

Run online, then ship OUT_DIR with the box and set BOUNDARIES_DIR to it. Writes each
country's simplified layer as <ISO>_<LEVEL>.geojson and its credit line (name, source,
licence) as <ISO>_<LEVEL>.json, fetched the same way as the settings page does.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from kobo_dash import boundaries

META = ("boundaryName", "boundaryISO", "boundaryType", "boundarySource", "boundaryLicense")


async def fetch(countries: list[str], levels: list[str]) -> list[tuple[str, bytes, dict]]:
    """(file stem, GeoJSON, credit line) for each layer geoBoundaries has."""
    got = []
    async with boundaries.geoboundaries_client() as c:
        for level in levels:
            for iso in boundaries.check_request(countries, level):
                try:
                    raw, meta = await boundaries.fetch_layer(c, iso, level)
                except boundaries.BoundaryProblem as e:
                    print(f"skip {iso} {level}: {e}")
                    continue
                got.append((f"{iso}_{level}", raw, {k: meta[k] for k in META if k in meta}))
    return got


def main(out: Path, countries: list[str], levels: list[str]) -> None:
    try:
        for level in levels:
            boundaries.check_request(countries, level)
    except boundaries.BoundaryProblem as e:
        sys.exit(str(e))
    out.mkdir(parents=True, exist_ok=True)
    for stem, raw, credit in asyncio.run(fetch(countries, levels)):
        (out / f"{stem}.geojson").write_bytes(raw)
        (out / f"{stem}.json").write_text(json.dumps(credit, indent=2))
        print(f"{stem}: {len(raw) / 1e6:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("countries", nargs="+", help="ISO 3166-1 alpha-3 codes, e.g. KEN")
    ap.add_argument("--levels", default="ADM0,ADM1,ADM2")
    args = ap.parse_args()
    main(args.out, args.countries, args.levels.split(","))
