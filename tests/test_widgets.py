"""Step 6's widgets and measures on tests/sample2.py (numbers worked out there)."""

import json

import pytest
from pydantic import ValidationError

from kobo_dash import boundaries, engine, settings
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests.sample2 import CONTENT, GEOJSON, SPEC, rows

FORM = forms.build(CONTENT)
ORDER = ["sd", "d", "n", "a", "sa"]


def run(widget: dict, **spec_extra):
    spec = specs.parse({"pages": [{"id": "p", "rows": [{"widgets": [widget]}]}], **spec_extra})
    return engine.compute(spec.widgets()[0], rows(), spec, FORM)


def test_the_example_spec_fits_the_form():
    spec = specs.parse(SPEC)
    assert specs.check(spec, FORM, {"areas": {"pcode"}}) == []
    assert specs.check(spec, FORM, {}) == [
        "widget where: there is no boundary layer 'areas'; upload it first.",
        "widget areas: there is no boundary layer 'areas'; upload it first.",
    ]


def test_ordinal_bar_keeps_scale_order():
    p = run({"id": "b", "type": "bar", "field": "q1", "options": {"ordinal": True, "order": ORDER}})
    assert [(c["name"], c["count"]) for c in p["categories"]] == [
        ("sd", 0),
        ("d", 1),
        ("n", 1),
        ("a", 1),
        ("sa", 2),
    ]
    assert p["levels"] == 5


def test_ordinal_mean_mode_and_pct_of_answers():
    m = run(
        {"id": "k", "type": "kpi", "measure": {"op": "ordinal_mean", "field": "q1", "order": ORDER}}
    )
    assert (m["value"], m["nearest"], m["levels"], m["n"]) == (3.8, "Agree", 5, 5)
    mode = run({"id": "k", "type": "kpi", "measure": {"op": "mode", "field": "q2"}})
    assert (mode["value"], mode["mode_count"]) == ("Agree", 3)
    share = run(
        {
            "id": "k",
            "type": "kpi",
            "measure": {"op": "pct_of_answers", "field": "first", "value": "swim"},
        }
    )
    assert share["value"] == 60.0 and share["denominator"] == {"kind": "answers", "value": 5}


def test_matrix():
    p = run({"id": "m", "type": "matrix", "fields": ["q1", "q2"], "options": {"order": ORDER}})
    assert [s["name"] for s in p["scale"]] == ORDER
    q1, q2 = p["rows"]
    assert q1["n"] == 5 and [s["pct"] for s in q1["segments"]] == [0.0, 20.0, 20.0, 20.0, 40.0]
    assert q2["n"] == 6 and [s["pct"] for s in q2["segments"]] == [16.7, 16.7, 16.7, 50.0, 0.0]
    assert q1["label"] == "Sport is good for me"


def test_ranking():
    p = run({"id": "r", "type": "ranking", "fields": ["first", "second", "third"]})
    assert [(i["name"], i["score"], i["first"]) for i in p["items"]] == [
        ("swim", 11, 3),
        ("golf", 8, 1),
        ("tennis", 6, 1),
    ]
    assert p["weights"] == [3.0, 2.0, 1.0] and p["n"] == 5
    weighted = run({"id": "r", "type": "ranking", "fields": ["first", "second"], "weights": [1, 1]})
    # first + second only, equal weights: swim 3+1 = 4, golf 1+2 = 3, tennis 1+1 = 2.
    assert [(i["name"], i["score"]) for i in weighted["items"]] == [
        ("swim", 4),
        ("golf", 3),
        ("tennis", 2),
    ]
    with pytest.raises(ValidationError):
        specs.parse(
            {
                "pages": [
                    {
                        "id": "p",
                        "rows": [
                            {
                                "widgets": [
                                    {
                                        "id": "r",
                                        "type": "ranking",
                                        "fields": ["first"],
                                        "weights": [1, 2],
                                    }
                                ]
                            }
                        ],
                    }
                ]
            }
        )


def test_map_groups_points_and_drops_bad_ones():
    p = run({"id": "m", "type": "map", "field": "loc"})
    got = sorted((x["lat"], x["lon"], x["count"]) for x in p["points"])
    assert got == [(-1.29, 36.82, 2), (-1.26, 36.8, 1)]
    assert (p["n"], p["invalid"]) == (3, 2)
    assert p["bounds"] == {"south": -1.29, "west": 36.8, "north": -1.26, "east": 36.82}
    exact = run({"id": "m", "type": "map", "field": "loc", "options": {"precision": 4}})
    assert len(exact["points"]) == 3
    hidden = run({"id": "m", "type": "map", "field": "loc", "min_n": 2})
    assert [x["count"] for x in hidden["points"]] == [2] and hidden["hidden"] == 1
    # _geolocation is a [lat, lon] list.
    assert engine.point([1.25, "2.5"]) == (1.25, 2.5)


def test_choropleth():
    p = run({"id": "c", "type": "choropleth", "field": "area", "boundary": "areas"})
    assert sorted((a["code"], a["count"]) for a in p["areas"]) == [("N1", 3), ("S1", 2), ("XX", 1)]
    assert p["boundary"] == "areas" and p["n"] == 6


def test_custom_uses_must_exist():
    with pytest.raises(ValidationError):
        specs.parse(
            {
                "pages": [
                    {
                        "id": "p",
                        "rows": [
                            {
                                "widgets": [
                                    {
                                        "id": "c",
                                        "type": "custom",
                                        "html": "<p>hi</p>",
                                        "uses": ["nope"],
                                    }
                                ]
                            }
                        ],
                    }
                ]
            }
        )


def test_boundary_parsing_keeps_only_what_the_map_needs():
    parsed = boundaries.parse(json.dumps(GEOJSON).encode(), "pcode")
    assert [f["code"] for f in parsed["features"]] == ["N1", "S1"]
    assert parsed["features"][0]["name"] == "North"
    assert "secret" not in json.dumps(parsed)
    for bad, message in (
        (b"not json", "isn't JSON"),
        (json.dumps({"type": "Feature"}).encode(), "FeatureCollection"),
        (json.dumps(GEOJSON).encode(), "No polygon has a"),
    ):
        with pytest.raises(boundaries.BoundaryProblem, match=message):
            boundaries.parse(bad, "pcode" if message != "No polygon has a" else "missing")


def test_exposure_flags_fine_maps():
    spec = specs.parse(
        {
            "pages": [
                {
                    "id": "p",
                    "rows": [
                        {
                            "widgets": [
                                {
                                    "id": "m",
                                    "type": "map",
                                    "field": "loc",
                                    "options": {"precision": 5},
                                }
                            ]
                        }
                    ],
                }
            ]
        }
    )
    [e] = settings.exposure(spec, FORM)
    assert e.field == "loc" and e.sensitive
    coarse = specs.parse(
        {
            "pages": [
                {"id": "p", "rows": [{"widgets": [{"id": "m", "type": "map", "field": "loc"}]}]}
            ]
        }
    )
    assert settings.exposure(coarse, FORM) == []
