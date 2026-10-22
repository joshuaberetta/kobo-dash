"""A needs assessment for the homepage's shading screenshot (test_home_browser.py):
8 districts on a tiled layer, 5 sectors' severity on one scale (none ... extreme), and
96 submissions, 12 per district, drawn from a seeded generator so needs grow to the
east. Its numbers aren't worked out by hand; tests/test_shading.py's are."""

import random
from typing import Any

SCALE = [
    ("none", "None"),
    ("minor", "Minor"),
    ("moderate", "Moderate"),
    ("severe", "Severe"),
    ("extreme", "Extreme"),
]
DISTRICTS = [
    ("D1", "Amani"),
    ("D2", "Baraka"),
    ("D3", "Chui"),
    ("D4", "Duma"),
    ("D5", "Elimu"),
    ("D6", "Faraja"),
    ("D7", "Gari"),
    ("D8", "Huru"),
]
SECTORS = [
    ("shelter", "How damaged is housing?", 0.6),
    ("water", "How hard is it to get safe water?", 0.3),
    ("health", "How hard is it to reach health care?", 0.0),
    ("food", "How hard is it to get enough food?", 0.4),
    ("school", "How disrupted is schooling?", -0.4),
]

CONTENT: dict[str, Any] = {
    "schema": "1",
    "translations": [None],
    "survey": [
        {
            "type": "select_one",
            "name": "district",
            "$xpath": "district",
            "select_from_list_name": "ds",
            "label": ["District"],
        },
        *(
            {
                "type": "select_one",
                "name": n,
                "$xpath": n,
                "select_from_list_name": "sev",
                "label": [label],
            }
            for n, label, _ in SECTORS
        ),
    ],
    "choices": [
        *({"list_name": "sev", "name": n, "label": [label]} for n, label in SCALE),
        *({"list_name": "ds", "name": n, "label": [label]} for n, label in DISTRICTS),
    ],
}


def rows() -> list[dict[str, Any]]:
    rnd = random.Random(7)
    out = []
    for i, (code, _) in enumerate(DISTRICTS):
        east = (i % 4) / 3  # 0 in the west column to 1 in the east
        for _ in range(12):
            row: dict[str, Any] = {"_id": len(out) + 1, "district": code}
            for name, _, lean in SECTORS:
                level = 0.6 + 2.6 * east + lean + rnd.gauss(0, 0.8)
                row[name] = SCALE[min(4, max(0, round(level)))][0]
            out.append(row)
    return out


def _corner(i: int, j: int) -> list[float]:
    """A grid vertex, nudged (the same for every tile that shares it), so the tiles
    read as districts."""
    rnd = random.Random(i * 31 + j)
    edge = i in (0, 4) or j in (0, 2)
    dx, dy = (0.0, 0.0) if edge else (rnd.uniform(-0.12, 0.12), rnd.uniform(-0.12, 0.12))
    return [36.0 + i * 0.5 + dx * 0.5, -1.0 - j * 0.5 + dy * 0.5]


GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"pcode": code, "name": name},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        _corner(c, r),
                        _corner(c + 1, r),
                        _corner(c + 1, r + 1),
                        _corner(c, r + 1),
                        _corner(c, r),
                    ]
                ],
            },
        }
        for idx, (code, name) in enumerate(DISTRICTS)
        for c, r in [(idx % 4, idx // 4)]
    ],
}

SPEC = {
    "schema": 1,
    "title": "Needs by district",
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {
                            "id": "shelter_map",
                            "type": "choropleth",
                            "title": "Housing damage",
                            "subtitle": "Worst in the east",
                            "field": "district",
                            "boundary": "districts",
                            "measure": {"op": "ordinal_mean", "field": "shelter"},
                        },
                        {
                            "id": "sectors",
                            "type": "heatmap",
                            "title": "Severity by sector and district",
                            "subtitle": "Average level, none (1) to extreme (5)",
                            "fields": [n for n, _, _ in SECTORS],
                            "by": "district",
                            "measure": {"op": "ordinal_mean"},
                            "options": {"sort": "value", "total": True},
                        },
                    ]
                }
            ],
        }
    ],
}
