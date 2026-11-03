"""Offline geocoding: the point-in-polygon index (geo.py), area calculated fields, and
fetching boundaries from geoBoundaries (mocked; boundaries.download)."""

import json

import httpx
import pytest

from kobo_dash import boundaries, calc, engine, geo
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests.conftest import sign
from tests.sample2 import CONTENT, GEOJSON, rows, square


def layer() -> list[dict]:
    return boundaries.parse(json.dumps(GEOJSON).encode(), "pcode")["features"]


def test_the_index_finds_areas_and_respects_holes():
    idx = geo.Index(layer())
    assert idx.find(-1.2921, 36.8219) == "N1" and idx.find(-1.26, 36.80) == "S1"
    assert idx.find(10, 10) is None
    assert list(idx.names) == ["N1", "S1"] and idx.names["S1"] == "South"
    donut = square("D", "Donut", 0, 0, 10)
    donut["geometry"]["coordinates"].append([[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]])
    multi = square("M", "Multi", 20, 20, 1)
    multi["geometry"] = {
        "type": "MultiPolygon",
        "coordinates": [
            multi["geometry"]["coordinates"],
            square("x", "x", 30, 30, 1)["geometry"]["coordinates"],
        ],
    }
    idx = geo.Index(
        boundaries._features({"type": "FeatureCollection", "features": [donut, multi]}, "pcode")[
            "features"
        ]
    )
    assert idx.find(1, 1) == "D" and idx.find(5, 5) is None  # in the hole
    assert idx.find(30.5, 30.5) == "M"


AREA = {"id": "where", "kind": "area", "label": "Area", "field": "loc", "boundary": "areas"}


def compute(widget: dict, **extra):
    s = specs.parse(
        {"calculated": [AREA], "pages": [{"id": "p", "rows": [{"widgets": [widget]}]}], **extra}
    )
    areas = {"areas": geo.Index(layer())}
    f = calc.form(s, forms.build(CONTENT), areas)
    data = calc.rows(s, f, rows(), areas)
    return s, f, engine.compute(s.pages[0].rows[0].widgets[0], data, s, f)


def test_an_area_field_counts_by_area_and_joins_a_choropleth():
    _, f, bar = compute(
        {"id": "w", "type": "bar", "field": "calc:where", "options": {"missing_label": "Unknown"}}
    )
    assert f.get("calc:where").choices == {"N1": "North", "S1": "South"}
    assert [(c["label"], c["count"]) for c in bar["categories"]] == [
        ("North", 2),
        ("South", 1),
        ("Unknown", 3),  # unset fix, garbled, unanswered
    ]
    _, _, choro = compute(
        {"id": "w", "type": "choropleth", "field": "calc:where", "boundary": "areas"}
    )
    assert {a["code"]: a["count"] for a in choro["areas"]} == {"N1": 2, "S1": 1}


def test_check_needs_the_layer_and_a_location():
    s = specs.parse(
        {
            "calculated": [AREA, {**AREA, "id": "bad", "field": "q1", "boundary": "nope"}],
            "pages": [{"id": "p"}],
        }
    )
    problems = specs.check(s, forms.build(CONTENT), {"areas": set()})
    assert any("calculated bad" in p and "'nope'" in p for p in problems)
    assert any("calculated bad" in p and "'q1'" in p for p in problems)
    assert not any("calculated where" in p for p in problems)


GB = "https://www.geoboundaries.org/api/current/gbOpen/KEN/ADM1/"
FILE = "https://github.com/wmgeolab/geoBoundaries/raw/x/KEN-ADM1_simplified.geojson"


def gb_feature(iso, name, lon):
    f = square(iso, name, lon, 0)
    f["properties"] = {"shapeName": name, "shapeISO": iso, "shapeID": f"id-{iso}"}
    return f


async def test_download_from_geoboundaries(respx_mock):
    respx_mock.get(GB).mock(
        return_value=httpx.Response(
            200, json={"boundaryName": "Kenya", "simplifiedGeometryGeoJSON": FILE}
        )
    )
    respx_mock.get(FILE).mock(
        return_value=httpx.Response(
            302, headers={"location": "https://media.githubusercontent.com/media/k.geojson"}
        )
    )
    respx_mock.get("https://media.githubusercontent.com/media/k.geojson").mock(
        return_value=httpx.Response(
            200,
            json={
                "type": "FeatureCollection",
                "features": [
                    gb_feature("KE-01", "Mombasa", 39),
                    gb_feature("KE-30", "Nairobi", 36),
                ],
            },
        )
    )
    got = await boundaries.download(["ken"], "ADM1")
    assert got["code_property"] == "shapeISO"
    assert [(f["code"], f["name"]) for f in got["features"]] == [
        ("KE-01", "Mombasa"),
        ("KE-30", "Nairobi"),
    ]
    assert set(got["features"][0]) == {"code", "name", "geometry"}  # nothing else kept


async def test_download_refuses_other_hosts_and_bad_arguments(respx_mock):
    respx_mock.get(GB).mock(
        return_value=httpx.Response(
            200, json={"simplifiedGeometryGeoJSON": "https://evil.example/x.geojson"}
        )
    )
    with pytest.raises(boundaries.BoundaryProblem, match="no ADM1 layer"):
        await boundaries.download(["KEN"], "ADM1")
    respx_mock.get(GB).mock(
        return_value=httpx.Response(302, headers={"location": "https://evil.example/"})
    )
    with pytest.raises(boundaries.BoundaryProblem, match="unexpected"):
        await boundaries.download(["KEN"], "ADM1")
    with pytest.raises(boundaries.BoundaryProblem, match="three-letter"):
        await boundaries.download(["Kenya"], "ADM1")
    with pytest.raises(boundaries.BoundaryProblem, match="level"):
        await boundaries.download(["KEN"], "ADM9")


async def test_the_world_layer_is_bundled_and_coded_either_way(respx_mock):
    online = respx_mock.route().mock(return_value=httpx.Response(500))
    two = await boundaries.download(["world"], "ADM0", "iso2")
    three = await boundaries.download(["WORLD"], "ADM0")  # iso3 by default
    assert not online.called  # nothing is fetched, so it works offline too
    assert two["code_property"] == "ISO 3166-1 alpha-2"
    assert three["code_property"] == "ISO 3166-1 alpha-3"
    codes = [f["code"] for f in two["features"]]
    assert len(codes) == len(set(codes)) > 230
    assert "AQ" not in codes  # Antarctica would stretch the map to the pole
    names = {f["code"]: f["name"] for f in three["features"]}
    assert names["SOM"] == "Somalia" and names["XKX"] == "Kosovo" and names["AUS"] == "Australia"
    # Somaliland has no ISO code, so it is shaded as part of Somalia: Hargeisa is in SO.
    assert geo.Index(two["features"]).find(9.56, 44.06) == "SO"
    assert geo.Index(three["features"]).find(-1.29, 36.82) == "KEN"  # Nairobi


async def test_the_world_layer_refuses_other_requests():
    with pytest.raises(boundaries.BoundaryProblem, match="world alone, at ADM0"):
        await boundaries.download(["WORLD", "KEN"], "ADM0")
    with pytest.raises(boundaries.BoundaryProblem, match="world alone, at ADM0"):
        await boundaries.download(["WORLD"], "ADM1")
    with pytest.raises(boundaries.BoundaryProblem, match="iso3.*iso2"):
        await boundaries.download(["WORLD"], "ADM0", "names")
    with pytest.raises(boundaries.BoundaryProblem, match="codes is for the WORLD layer"):
        await boundaries.download(["KEN"], "ADM0", "iso2")


@pytest.fixture
def boundaries_dir(tmp_path, monkeypatch):
    """A pre-loaded BOUNDARIES_DIR, as scripts/fetch_boundaries.py writes it."""
    from kobo_dash.config import get_settings

    layer = {
        "type": "FeatureCollection",
        "features": [gb_feature("KE-01", "Mombasa", 39), gb_feature("KE-30", "Nairobi", 36)],
    }
    (tmp_path / "KEN_ADM1.geojson").write_text(json.dumps(layer))
    (tmp_path / "KEN_ADM1.json").write_text(
        json.dumps({"boundaryName": "Kenya", "boundarySource": "IEBC"})
    )
    monkeypatch.setenv("BOUNDARIES_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


async def test_download_reads_boundaries_dir_without_fetching(boundaries_dir, respx_mock):
    online = respx_mock.get(GB).mock(return_value=httpx.Response(500))
    got = await boundaries.download(["ken"], "ADM1")
    assert not online.called
    assert got["code_property"] == "shapeISO"
    assert [f["code"] for f in got["features"]] == ["KE-01", "KE-30"]
    assert got["source"] == "Kenya ADM1: IEBC"


async def test_boundaries_dir_says_what_is_missing(boundaries_dir):
    with pytest.raises(boundaries.BoundaryProblem, match="no ADM2 layer for KEN.*pre-loaded"):
        await boundaries.download(["KEN"], "ADM2")
    with pytest.raises(boundaries.BoundaryProblem, match="no ADM1 layer for UGA"):
        await boundaries.download(["KEN", "UGA"], "ADM1")
    (boundaries_dir / "KEN_ADM0.geojson").write_text("not json")
    with pytest.raises(boundaries.BoundaryProblem, match="unreadable"):
        await boundaries.download(["KEN"], "ADM0")


async def test_the_owner_api_fetches_a_layer(client, kobo, monkeypatch):
    from tests import helpers

    o = await helpers.owner("alice")
    d, _ = await helpers.dashboard(o)

    async def fake(countries, level, codes):
        assert countries == ["KEN"] and level == "ADM1" and codes is None
        parsed = boundaries._features(
            {"type": "FeatureCollection", "features": [gb_feature("KE-30", "Nairobi", 36)]},
            "shapeISO",
        )
        return {**parsed, "code_property": "shapeISO", "source": "test"}

    monkeypatch.setattr(boundaries, "download", fake)
    resp = await client.post(
        f"/api/dashboards/{d.slug}/boundaries",
        json={"countries": ["KEN"], "level": "ADM1", "key": "counties"},
        headers={"Authorization": f"Bearer {sign()}"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "key": "counties",
        "areas": 1,
        "code_property": "shapeISO",
        "examples": ["Nairobi"],
    }


async def test_the_owner_api_adds_the_world_layer(client, kobo):
    from tests import helpers

    o = await helpers.owner("alice")
    d, _ = await helpers.dashboard(o)
    resp = await client.post(
        f"/api/dashboards/{d.slug}/boundaries",
        json={"countries": ["WORLD"], "level": "ADM0", "key": "world", "codes": "iso2"},
        headers={"Authorization": f"Bearer {sign()}"},
    )
    assert resp.status_code == 200, resp.text
    got = resp.json()
    assert got["code_property"] == "ISO 3166-1 alpha-2" and got["areas"] > 230
    bad = await client.post(
        f"/api/dashboards/{d.slug}/boundaries",
        json={"countries": ["WORLD"], "level": "ADM0", "key": "world", "codes": 2},
        headers={"Authorization": f"Bearer {sign()}"},
    )
    assert bad.status_code == 400
