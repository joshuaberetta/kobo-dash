"""Maps and frames in a story's steps (plans/story-plan.md, step 3): focus on a
choropleth's or a point map's areas or on a box, area highlights, the focus carried
from step to step, and the step messages a custom frame gets."""

import copy
import json

import pytest
from pydantic import ValidationError

from kobo_dash import access, boundaries, db, poller, views
from kobo_dash import spec as specs
from kobo_dash.form import build
from kobo_dash.models import Dashboard
from kobo_dash.viewer import FRAME_BRIDGE
from tests import helpers
from tests.sample2 import CONTENT, GEOJSON, rows


def text(i: str, markdown: str = "Words.") -> dict:
    return {"id": i, "type": "text", "markdown": markdown}


# Logs each step the parent page posts, for the browser test.
LOG_HTML = (
    "<p id='log'></p><script>addEventListener('dash:step', e => {"
    "document.getElementById('log').textContent += e.detail.step + ' ';"
    "});</script>"
)

TOUR = {
    "schema": 1,
    "format": "story",
    "title": "Where answers came from",
    "pages": [
        {
            "id": "intro",
            "title": "Before the tour",
            "rows": [{"width": "column", "widgets": [text("lede", "Scroll on for the map.")]}],
        },
        {
            "id": "map",
            "title": "The map",
            "rows": [
                {
                    "id": "tour",
                    "scrolly": {
                        "graphic": [
                            {
                                "id": "areas",
                                "type": "choropleth",
                                "title": "Answers by area",
                                "field": "area",
                                "boundary": "areas",
                            },
                            {
                                "id": "where",
                                "type": "map",
                                "title": "Where answers came from",
                                "field": "loc",
                                "options": {"boundary": "areas", "basemap": False},
                            },
                            {
                                "id": "own",
                                "type": "custom",
                                "title": "Made by hand",
                                "html": LOG_HTML,
                                "height": 120,
                            },
                        ],
                        "steps": [
                            {"id": "all", "text": text("t_all", "Answers came from two areas.")},
                            {
                                "id": "north",
                                "focus": {"area": "N1"},
                                "highlight": {"top": 1},
                                "text": text("t_north", "Most came from the north."),
                            },
                            {
                                "id": "south",
                                "focus": {"areas": ["S1"]},
                                "highlight": ["S1"],
                                "text": text("t_south", "Fewer came from the south."),
                            },
                            {
                                "id": "box",
                                "focus": {"bounds": [36.79, -1.30, 36.84, -1.27]},
                                "text": text("t_box", "Between them, the city centre."),
                            },
                            {
                                "id": "same",
                                "highlight": ["N1", "S1"],
                                "text": text("t_same", "Both areas, from the same view."),
                            },
                            {
                                "id": "back",
                                "focus": "all",
                                "text": text("t_back", "And the whole map again."),
                            },
                            {
                                "id": "points",
                                "show": "where",
                                "focus": {"area": "S1"},
                                "text": text("t_points", "The points, around the south."),
                            },
                            {
                                "id": "frame",
                                "show": "own",
                                "text": text("t_frame", "Made by hand."),
                            },
                            {"id": "frame2", "text": text("t_frame2", "Still made by hand.")},
                        ],
                    },
                }
            ],
        },
    ],
}
FORM = build(CONTENT, None)


def _with(change) -> dict:
    spec = copy.deepcopy(TOUR)
    change(spec["pages"][1]["rows"][0]["scrolly"])
    return spec


def test_the_tour_parses_and_fits():
    spec = specs.parse(TOUR)
    steps = spec.pages[1].rows[0].scrolly.steps
    assert isinstance(steps[1].focus, specs.AreaFocus) and steps[5].focus == "all"
    assert steps[3].focus.bounds == [36.79, -1.30, 36.84, -1.27]
    assert specs.check(spec, FORM, {"areas": {"pcode"}}) == []


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda sc: sc["steps"][7].update(focus="all"), "focus moves a map"),
        (lambda sc: sc["graphic"][1]["options"].pop("boundary"), "has none"),
        (lambda sc: sc["steps"][3].update(focus={"bounds": [37, -1.3, 36, -1.2]}), "west < east"),
        (lambda sc: sc["steps"][3].update(focus={"bounds": [1, 2, 3]}), "at least 4"),
        (lambda sc: sc["steps"][3].update(focus={"areas": []}), "at least 1"),
        (lambda sc: sc["steps"][3].update(focus="everywhere"), "focus"),
        (lambda sc: sc["steps"][3].update(highlight={"from": 1, "to": 2}), "from/to"),
    ],
)
def test_refusals(change, message):
    with pytest.raises(ValidationError, match=message):
        specs.parse(_with(change))


def test_area_codes_the_form_doesnt_have_are_problems():
    def change(sc):
        sc["steps"][1]["focus"] = {"area": "E9"}
        sc["steps"][2]["highlight"] = ["S1", "Z0"]

    problems = specs.check(specs.parse(_with(change)), FORM, {"areas": {"pcode"}})
    assert problems == [
        "step north: areas has no 'E9' to highlight.",
        "step south: areas has no 'Z0' to highlight.",
    ]


async def test_the_payload(kobo):
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await boundaries.save(s, d, "areas", json.dumps(GEOJSON).encode(), "pcode")
        _, problems = await views.save_spec(s, d, TOUR, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
        story = await views.story(s, d)
    (tour,) = story["chapters"][1]["rows"][0]
    steps = {st["id"]: st for st in tour["steps"]}
    assert "focus" not in steps["all"]
    # Areas: N1 3, S1 2 (tests/sample2.py), so the top area is the north.
    assert steps["north"]["focus"] == {"areas": ["N1"]} and steps["north"]["marks"] == ["N1"]
    assert steps["north"]["alt"] == "Answers by area: North highlighted; zoomed to North."
    assert steps["south"]["focus"] == {"areas": ["S1"]}
    assert steps["box"]["focus"] == {"bounds": [36.79, -1.3, 36.84, -1.27]}
    assert steps["box"]["alt"] == "Answers by area: zoomed in."
    # A step that doesn't move the map leaves it where the one before put it.
    assert steps["same"]["focus"] == steps["box"]["focus"]
    assert steps["back"]["focus"] == "all"
    assert steps["back"]["alt"] == "Answers by area: the whole map."
    # Each graphic keeps its own focus.
    assert steps["points"]["show"] == "where" and steps["points"]["focus"] == {"areas": ["S1"]}
    assert steps["frame"]["show"] == "own" and "focus" not in steps["frame"]
    assert steps["frame"]["alt"] == "Made by hand."


def test_the_frame_bridge_takes_steps():
    assert "dash:step" in FRAME_BRIDGE and "window.dash.step" in FRAME_BRIDGE
    assert "step: String(e.data.step)" in FRAME_BRIDGE
