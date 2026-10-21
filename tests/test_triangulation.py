"""Triangulation on charts (secondary-evidence-plan.md step 5): reference markers that
put a cited finding's figure beside a KPI, a bar or a tile, findings in a choropleth's
areas, and the author's assessment as a kind of narrative."""

import json
import re
from pathlib import Path

import pytest

from kobo_dash import boundaries, db, publishing, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.models import Dashboard
from tests.sample import CONTENT
from tests.test_evidence import HNO, PIN, finding
from tests.test_publishing import (  # noqa: F401  (the dash fixture)
    dash,
    h,
    public_page,
    save,
    story,
)
from tests.validate_palette import contrast

FORM = forms.build(CONTENT)
SWIM = finding(
    key="swim_share",
    claim="60% of adults in the north swim weekly.",
    quote="El 60% de los adultos del norte nada cada semana.",
    value=60,
    unit="pct",
    area={"code": "north", "name": "North"},
    themes=["sport"],
)
WIDGETS = [
    {
        "id": "share",
        "type": "kpi",
        "measure": {"op": "pct_of_respondents", "field": "g/sport", "value": "swim"},
        "reference": [{"finding": "swim_share"}],
    },
    {
        "id": "sport",
        "type": "bar",
        "field": "g/sport",
        "reference": [{"finding": "swim_share", "choice": "swim", "label": "Survey of adults"}],
    },
    {
        "id": "areas",
        "type": "choropleth",
        "field": "region",
        "boundary": "regions",
        "reference": [{"finding": "swim_share"}],
    },
]


def spec_with(*widgets, story_body=None):
    rows = [{"widgets": list(widgets)}]
    if story_body:
        rows.append(
            {
                "widgets": [
                    {"id": "n1", "type": "narrative", "body": story_body},
                    {"id": "refs", "type": "references"},
                ]
            }
        )
    return {"title": "Sports", "pages": [{"id": "p1", "rows": rows}]}


# -- the spec and its checks ----------------------------------------------------------


def static(*widgets):
    return [p for p in specs.check(specs.parse(spec_with(*widgets)), FORM) if "reference" in p]


def test_static_checks():
    assert static(*WIDGETS) == []
    bar = {**WIDGETS[1], "reference": [{"finding": "swim_share"}]}
    assert static(bar) == [
        "widget sport (reference): [[swim_share]] needs the `choice` it compares with."
    ]
    bar = {**WIDGETS[1], "reference": [{"finding": "swim_share", "choice": "cricket"}]}
    assert static(bar) == ["widget sport (reference): 'cricket' isn't a choice of 'g/sport'."]
    kpi = {**WIDGETS[0], "reference": [{"finding": "swim_share", "choice": "swim"}]}
    assert static(kpi) == ["widget share (reference): a kpi takes no `choice`; drop it."]
    with pytest.raises(ValueError):
        specs.parse(spec_with({**WIDGETS[0], "reference": [{"finding": "Bad Key"}]}))
    with pytest.raises(ValueError, match="only an assessment"):
        specs.parse(spec_with({"id": "n", "type": "narrative", "body": "x", "verdict": "partly"}))


def lib(**changes):
    f = {"value": 60.0, "unit": "pct", "citable": True, "area": {"code": "north"}, **changes}
    return {"swim_share": f}


def evidence_problems(widgets, library, codes=None):
    from kobo_dash import narrative

    return narrative.reference_problems(specs.parse(spec_with(*widgets)), library, codes)


def test_evidence_checks():
    assert evidence_problems(WIDGETS, lib(), {"regions": {"north", "south"}}) == []
    count = {
        "id": "n",
        "type": "kpi",
        "measure": {"op": "count"},
        "reference": [{"finding": "swim_share"}],
    }
    (p,) = evidence_problems([count], lib())
    assert "is in pct, and this widget shows not a share" in p
    (p,) = evidence_problems([WIDGETS[1]], lib(unit="people", value=12400))
    assert "is in people, and this widget shows a share (%)" in p
    (p,) = evidence_problems([WIDGETS[0]], lib(value=None, unit=None))
    assert "has no value to show" in p
    (p,) = evidence_problems([WIDGETS[0]], lib(citable=False))
    assert "is archived" in p
    (p,) = evidence_problems([WIDGETS[0]], {})
    assert "isn't in the evidence library" in p
    (p,) = evidence_problems([WIDGETS[2]], lib(area=None))
    assert "has no area code" in p
    (p,) = evidence_problems([WIDGETS[2]], lib(), {"regions": {"south"}})
    assert "'north' isn't in the regions layer" in p


# -- through the API --------------------------------------------------------------------

LAYER = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"code": code, "name": code.title()},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]],
            },
        }
        for x, code in ((0, "north"), (1, "south"))
    ],
}


async def setup(client, slug, spec):
    async with db.session() as s:
        d = await s.scalar(__import__("sqlalchemy").select(Dashboard).where(Dashboard.slug == slug))
        await boundaries.save(s, d, "regions", json.dumps(LAYER).encode(), "code")
    resp = await client.put(
        "/api/evidence", json={"sources": [HNO], "findings": [PIN, SWIM]}, headers=h()
    )
    assert resp.status_code == 200, resp.text
    resp = await client.put(f"/api/dashboards/{slug}/spec", json={"spec": spec}, headers=h())
    assert resp.status_code == 200, resp.text
    return resp.json()


def by_id(page):
    return {w["id"]: w for r in page["rows"] for w in r}


async def test_markers_on_the_page(client, dash):  # noqa: F811
    slug, _ = dash
    body = "Nationally, 4.1 million people need WASH assistance [[hno_wash_pin]]."
    saved = await setup(client, slug, spec_with(*WIDGETS, story_body=body))
    assert [p for p in saved["problems"] if "reference" in p] == []
    views.clear_caches()
    page = by_id(await public_page(client, slug))
    (kpi,) = page["share"]["reference"]
    assert kpi == {
        "finding": "swim_share",
        "n": 1,
        "choice": None,
        "label": "OCHA 2026",
        "value": 60.0,
        "unit": "pct",
        "claim": SWIM["claim"],
        "area": "north",
        "citable": True,
    }
    (bar,) = page["sport"]["reference"]
    assert (bar["n"], bar["choice"], bar["label"]) == (1, "swim", "Survey of adults")
    assert page["areas"]["reference"][0]["area"] == "north"
    # The narrative's citation comes after the markers' on the page; the block has both.
    assert story(await public_page(client, slug)) is None  # still a draft
    owner = by_id((await client.get(f"/api/dashboards/{slug}/widgets", headers=h())).json())
    assert owner["n1"]["citations"][0]["n"] == 2
    refs = page["refs"]["sources"]
    assert [f["key"] for s in refs for f in s["findings"]] == ["swim_share"]
    owner_refs = owner["refs"]["sources"]
    assert [f["n"] for s in owner_refs for f in s["findings"]] == [1, 2]


async def test_viewers_lose_a_marker_whose_finding_is_archived(client, dash):  # noqa: F811
    slug, _ = dash
    await setup(client, slug, spec_with(*WIDGETS))
    await client.post("/api/evidence/archive", json={"findings": ["swim_share"]}, headers=h())
    views.clear_caches()
    assert by_id(await public_page(client, slug))["sport"]["reference"] == []
    owner = by_id((await client.get(f"/api/dashboards/{slug}/widgets", headers=h())).json())
    assert owner["sport"]["reference"][0]["citable"] is False
    got = (await client.get(f"/api/dashboards/{slug}", headers=h())).json()
    assert any("[[swim_share]] is archived" in p for p in got["problems"])


async def test_a_unit_mismatch_is_a_problem(client, dash):  # noqa: F811
    slug, _ = dash
    count = {
        "id": "total",
        "type": "kpi",
        "measure": {"op": "count"},
        "reference": [{"finding": "hno_wash_pin"}],
    }
    wrong = {
        "id": "sport",
        "type": "bar",
        "field": "g/sport",
        "reference": [{"finding": "hno_wash_pin", "choice": "swim"}],
    }
    saved = await setup(client, slug, spec_with(count, wrong))
    assert [p for p in saved["problems"] if "reference" in p] == [
        "widget sport (reference): [[hno_wash_pin]] is in people, and this widget shows a "
        "share (%); compare like with like."
    ]


async def test_an_assessment_publishes_like_a_narrative(client, dash):  # noqa: F811
    slug, _ = dash
    judged = {
        "id": "a1",
        "type": "narrative",
        "kind": "assessment",
        "verdict": "partly",
        "title": "Do they agree?",
        "body": "The survey's {{sport.pct:swim}} is close to the 60% reported for the "
        "north [[swim_share]], though the survey covers both regions.",
    }
    saved = await setup(client, slug, spec_with(WIDGETS[1], judged))
    assert saved["problems"] == []
    async with db.session() as s:
        d = await s.scalar(__import__("sqlalchemy").select(Dashboard).where(Dashboard.slug == slug))
        await publishing.publish(s, d, ["a1"], saved["revision"], "mcp")
    views.clear_caches()
    a = by_id(await public_page(client, slug))["a1"]
    assert (a["kind"], a["verdict"]) == ("assessment", "partly")
    assert a["citations"][0]["key"] == "swim_share"


# -- the look ---------------------------------------------------------------------------


def _var(css: str, block: str, name: str) -> str:
    return re.search(rf"{block}\s*\{{[^}}]*--{name}:\s*(#[0-9a-fA-F]{{6}})", css, re.S).group(1)


def test_the_tick_stands_out_in_both_modes():
    css = (Path(__file__).parents[1] / "frontend/src/theme.css").read_text()
    for block in (r"\.viz-root", r"\.viz-dark"):
        ink, bar, card = (_var(css, block, n) for n in ("text-primary", "series-1", "surface-1"))
        # On the bar it crosses, and on the card past a bar's end: 3:1 for a graphic.
        assert contrast(ink, bar) >= 3 and contrast(ink, card) >= 3, (block, ink, bar, card)
