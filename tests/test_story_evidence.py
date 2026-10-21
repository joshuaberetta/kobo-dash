"""Evidence woven into stories (plans/story-plan.md, step 5): narratives as step texts,
drafts for the owner and publications for viewers (a step whose narrative isn't
published isn't shown), citations numbered across the whole story with one list of
sources, the number check on step texts, the publication listing, and a step that
highlights a source's figure on its chart."""

import copy

import pytest
from pydantic import ValidationError

from kobo_dash import spec as specs
from tests.test_evidence import HNO, PIN
from tests.test_publishing import dash as _dash  # noqa: F401  (a fixture: the sample, public)
from tests.test_publishing import h, publish, save
from tests.test_triangulation import SWIM

TOUR = {
    "id": "tour",
    "scrolly": {
        "graphic": [
            {
                "id": "sport",
                "type": "bar",
                "field": "g/sport",
                "reference": [
                    {"finding": "swim_share", "choice": "swim", "label": "Survey of adults"}
                ],
            }
        ],
        "steps": [
            {
                "id": "ours",
                "highlight": {"top": 1},
                "text": {
                    "id": "n_ours",
                    "type": "narrative",
                    "kind": "primary",
                    "body": "{{sport.pct:swim}} of the {{sport.n}} who answered swim.",
                },
            },
            {
                "id": "theirs",
                "highlight": {"reference": "swim_share"},
                "text": {
                    "id": "n_theirs",
                    "type": "narrative",
                    "kind": "secondary",
                    "body": "A survey of adults finds 60% swim weekly in the north [[swim_share]].",
                },
            },
            {"id": "plain", "text": {"id": "t_plain", "type": "text", "markdown": "And so on."}},
        ],
    },
}
STORY = {
    "format": "story",
    "title": "Sport and water",
    "pages": [
        {"id": "sport_ch", "title": "Sport", "rows": [TOUR]},
        {
            "id": "water_ch",
            "title": "Water",
            "rows": [
                {
                    "widgets": [
                        {
                            "id": "n_water",
                            "type": "narrative",
                            "kind": "secondary",
                            "body": "Nationally, 4.1 million people need WASH assistance "
                            "[[hno_wash_pin]]. Adults in the north swim weekly [[swim_share]].",
                        }
                    ]
                },
                {"widgets": [{"id": "refs", "type": "references"}]},
            ],
        },
    ],
}


@pytest.fixture
async def dash(client, _dash):  # noqa: F811
    slug, _ = _dash
    await client.put("/api/evidence", json={"sources": [HNO], "findings": [PIN, SWIM]}, headers=h())
    rev = await save(client, slug, STORY)
    return slug, rev


def tour(story):
    return story["chapters"][0]["rows"][0][0]


async def owner_story(client, slug):
    from sqlalchemy import select

    from kobo_dash import db, views
    from kobo_dash.models import Dashboard

    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        return await views.story(s, d, owner_view=True)


def test_a_step_takes_a_narrative():
    spec = specs.parse(STORY)
    step = spec.pages[0].rows[0].scrolly.steps[0]
    assert step.text.type == "narrative" and step.text.kind == "primary"
    assert {w.id for w in spec.widgets()} >= {"n_ours", "n_theirs", "t_plain", "n_water"}
    # Narratives are checked by their own number rule, not the typed-number lint.
    assert specs.story_problems(spec) == []


def test_a_reference_highlight_needs_the_marker():
    spec = copy.deepcopy(STORY)
    spec["pages"][0]["rows"][0]["scrolly"]["graphic"][0].pop("reference")
    with pytest.raises(ValidationError, match="no reference marker of 'swim_share'"):
        specs.parse(spec)


async def test_drafts_for_the_owner(client, dash):
    slug, _ = dash
    s = await owner_story(client, slug)
    ours, theirs, plain = tour(s)["steps"]
    assert ours["text"]["type"] == "narrative" and ours["text"]["draft"] is True
    assert ours["marks"] == ["swim"]
    # Citations, numbered across the whole story in reading order: the tour's first.
    assert [c["n"] for c in theirs["text"]["citations"]] == [1]
    water = s["chapters"][1]["rows"][0][0]
    assert [(c["key"], c["n"]) for c in water["citations"]] == [
        ("hno_wash_pin", 2),
        ("swim_share", 1),
    ]
    refs = s["chapters"][1]["rows"][1][0]
    assert sorted(x["source"]["key"] for x in refs["sources"]) == ["ocha_hno_ven_2026"]
    assert sum(len(x["findings"]) for x in refs["sources"]) == 2
    # The step that points at the source's figure: its marker and the answer it compares with.
    assert theirs["reference"] == "swim_share" and theirs["marks"] == ["swim"]
    assert "Survey of adults's figure beside it" in theirs["alt"]
    marker = tour(s)["graphic"][0]["reference"][0]
    assert marker["finding"] == "swim_share" and marker["n"] == 1
    assert plain["text"]["type"] == "text"


async def test_viewers_see_published_steps_only(client, dash):
    slug, rev = dash
    before = (await client.get(f"/api/d/{slug}/story")).json()
    assert [st["id"] for st in tour(before)["steps"]] == ["plain"]
    assert before["chapters"][1]["rows"][0][0]["type"] == "references"  # the water text: not yet
    resp = await publish(client, slug, rev)
    assert resp.status_code == 200, resp.text
    after = (await client.get(f"/api/d/{slug}/story")).json()
    ours, theirs, plain = tour(after)["steps"]
    assert ours["text"]["draft"] is False and "published_at" in ours["text"]
    # Swimming: 5 of the 9 who answered (tests/sample.py).
    assert ours["text"]["values"]["sport.pct:swim"]["value"] == 55.6
    assert [c["n"] for c in theirs["text"]["citations"]] == [1]
    water = after["chapters"][1]["rows"][0][0]
    assert [c["n"] for c in water["citations"]] == [2, 1]
    refs = after["chapters"][1]["rows"][1][0]
    assert sum(len(x["findings"]) for x in refs["sources"]) == 2


async def test_the_listing_and_publish_cover_step_texts(client, dash):
    slug, _ = dash
    listed = (await client.get(f"/api/dashboards/{slug}/narratives", headers=h())).json()
    assert {n["id"] for n in listed["narratives"]} == {"n_ours", "n_theirs", "n_water"}
    # The agent's context reads a story's step texts too.
    context = (await client.get(f"/api/dashboards/{slug}/narrative-context", headers=h())).json()
    assert {n["id"] for n in context["narratives"]} == {"n_ours", "n_theirs", "n_water"}


async def test_a_typed_figure_in_a_step_is_refused_at_publish(client, dash):
    slug, _ = dash
    spec = copy.deepcopy(STORY)
    spec["pages"][0]["rows"][0]["scrolly"]["steps"][0]["text"]["body"] = "Half of the 10 swim."
    rev = await save(client, slug, spec)
    resp = await publish(client, slug, rev)
    assert resp.status_code == 400
    assert "n_ours" in resp.text and "10" in resp.text
