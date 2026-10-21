"""Scrolly rows (plans/story-plan.md, step 2): a sticky graphic and the steps that
scroll past it; what the spec accepts, the soft problems, the typed-number lint, and
the payload with each step's marks worked out from the data."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from kobo_dash import db, poller, views
from kobo_dash import spec as specs
from kobo_dash.form import build
from kobo_dash.models import DashboardSource
from tests.sample import CONTENT
from tests.test_story import _dashboard

ROOT = Path(__file__).parent.parent
STORY = json.loads((ROOT / "examples/sports-story.json").read_text())
FORM = build(CONTENT, None)


def _tour(spec):
    return spec["pages"][1]["rows"][0]


def _with(change) -> dict:
    spec = copy.deepcopy(STORY)
    change(_tour(spec)["scrolly"])
    return spec


def text(i: str, markdown: str = "Words.") -> dict:
    return {"id": i, "type": "text", "markdown": markdown}


def test_the_example_tour():
    spec = specs.parse(STORY)
    row = spec.pages[1].rows[0]
    assert row.widgets is None and row.scrolly.side == "right"
    ids = [w.id for w in row.all_widgets()]
    assert ids == ["played", "main_sport", "tour_hours", "t_most", "t_others", "t_main", "t_hours"]
    assert spec.widget("t_main").type == "text" and spec.widget("tour_hours").type == "histogram"
    assert isinstance(row.scrolly.steps[0].highlight, specs.Top)
    assert row.scrolly.steps[3].highlight.from_ == 1
    assert specs.parse(spec.dump()).dump() == spec.dump()
    assert specs.check(spec, FORM) == []


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda sc: sc["steps"][0].update(show="nope"), "isn't in the graphic"),
        (
            lambda sc: sc["graphic"].append({"id": "tb", "type": "table", "columns": ["region"]}),
            "a table can't be a scrolly graphic",
        ),
        (lambda sc: sc["graphic"].append(text("tx")), "a text can't be a scrolly graphic"),
        (lambda sc: sc["steps"][3].update(highlight=["a"]), "a histogram has no answers"),
        (lambda sc: sc["steps"][3].update(highlight={"top": 1}), "`top` highlights"),
        (lambda sc: sc["steps"][0].update(highlight={"from": 1, "to": 2}), "from/to highlights"),
        (
            lambda sc: sc["steps"][3].update(highlight={"from": "2026-01", "to": "2026-02"}),
            "spans numbers",
        ),
        (lambda sc: sc["steps"][3].update(highlight={"from": 3, "to": 1}), "comes before"),
        (lambda sc: sc["steps"][3].update(highlight={"from": 1, "to": "2026-02"}), "both"),
        (lambda sc: sc["steps"][0].update(text={"id": "k", "type": "kpi"}), "text"),
        (lambda sc: sc["steps"][1].update(id="most"), "step ids must be unique"),
        (lambda sc: sc["steps"][1].update(id="who"), "step ids must be unique"),
        (lambda sc: sc.update(steps=[]), "at least 1"),
        (lambda sc: sc["steps"][0].update(focus={"area": "x"}), "focus"),
    ],
)
def test_refusals(change, message):
    with pytest.raises(ValidationError, match=message):
        specs.parse(_with(change))


def test_a_row_has_widgets_or_a_scrolly_and_a_scrolly_has_an_id():
    spec = copy.deepcopy(STORY)
    _tour(spec)["widgets"] = [text("x")]
    with pytest.raises(ValidationError, match="either widgets or a scrolly"):
        specs.parse(spec)
    spec = copy.deepcopy(STORY)
    del _tour(spec)["scrolly"]
    with pytest.raises(ValidationError, match="either widgets or a scrolly"):
        specs.parse(spec)
    spec = copy.deepcopy(STORY)
    del _tour(spec)["id"]
    with pytest.raises(ValidationError, match="needs an id"):
        specs.parse(spec)


def test_a_timeline_spans_dates():
    def change(sc):
        sc["graphic"].append({"id": "tl", "type": "timeline", "field": "joined"})
        sc["steps"].append(
            {
                "id": "when",
                "show": "tl",
                "text": text("t_when"),
                "highlight": {"from": "2026-10-01", "to": "2026-10-08"},
            }
        )

    spec = specs.parse(_with(change))
    assert spec.pages[1].rows[0].scrolly.steps[-1].highlight.to == "2026-10-08"


def test_highlights_the_form_doesnt_have_are_problems():
    def change(sc):
        sc["steps"][1]["highlight"] = ["golf", "rugby"]
        sc["graphic"].append({"id": "mx", "type": "matrix", "fields": ["g/sport", "region"]})
        sc["steps"].append(
            {"id": "m", "show": "mx", "text": text("t_m"), "highlight": ["region", "x"]}
        )

    problems = specs.check(specs.parse(_with(change)), FORM)
    assert "step others: played has no 'rugby' to highlight." in problems
    assert "step m: mx has no 'x' to highlight." in problems
    # No answer, as a category, is always there to highlight.
    ok = _with(lambda sc: sc["steps"][1].update(highlight=["golf", "__missing__"]))
    assert specs.check(specs.parse(ok), FORM) == []


def test_links_to_steps():
    spec = copy.deepcopy(STORY)
    spec["pages"][0]["rows"][0]["widgets"][0]["markdown"] = "See [the main sport](#main)."
    assert specs.story_problems(specs.parse(spec)) == []


def test_typed_numbers_in_a_story():
    spec = copy.deepcopy(STORY)
    _tour(spec)["scrolly"]["steps"][1]["text"]["markdown"] = (
        "In 2026, 1,200 members ([ADM1](#who)) and 40% of them. VE14 isn't a number.\n\n"
        "1. a list item"
    )
    spec["pages"][2]["rows"][0]["widgets"][0]["subtitle"] = "Up 12 points"
    problems = specs.story_problems(specs.parse(spec))
    assert problems == [
        "widget t_others: 1,200, 40 typed into the text won't follow the data; say it in "
        "words, or let the chart beside it show the number.",
        "widget hours_hist: 12 typed into the text won't follow the data; say it in words, "
        "or let the chart beside it show the number.",
    ]
    # A dashboard's text is the owner's business, as before.
    assert specs.story_problems(specs.parse(spec | {"format": "dashboard"})) == [
        "page explore: `explore` works in a story only; a dashboard ignores it."
    ]


async def test_the_payload_marks_follow_the_data(kobo):
    d = await _dashboard(kobo, STORY)
    async with db.session() as s:
        story = await views.story(s, d)
    play = story["chapters"][1]
    assert play["row_options"][0] == {"id": "tour"}
    (tour,) = play["rows"][0]
    assert tour["type"] == "scrolly" and tour["id"] == "tour" and tour["side"] == "right"
    assert [g["id"] for g in tour["graphic"]] == ["played", "main_sport", "tour_hours"]
    most, others, main, hours = tour["steps"]
    assert most["show"] == "played" and others["show"] == "played"
    assert most["text"]["markdown"].startswith("Most members")
    # Played: swim 5, golf 5, tennis 3 (tests/sample.py).
    assert sorted(most["marks"]) == ["golf", "swim"]
    assert others["marks"] == ["golf", "tennis"]
    assert others["alt"] == "Sports people play now: Golf, Tennis highlighted."
    # Main sport: swim 5, golf 2, tennis 2.
    assert main["show"] == "main_sport" and main["marks"] == ["swim"]
    assert main["alt"] == "Main sport: Swimming highlighted."
    assert hours["span"] == {"from": 1, "to": 3} and "marks" not in hours
    assert hours["alt"] == "Hours a week: one to three hours highlighted."
    # Four new tennis players: tennis is now the main sport most name, and the step
    # that highlights the top one follows it.
    for _ in range(4):
        kobo.add(**{"g/sport": "tennis", "region": "north"})
    async with db.session() as s:
        source = await s.scalar(select(DashboardSource).where(DashboardSource.dashboard_id == d.id))
    await poller.poll(source.project_id)
    async with db.session() as s:
        story = await views.story(s, await s.get(type(d), d.id))
    main = story["chapters"][1]["rows"][0][0]["steps"][2]
    assert main["marks"] == ["tennis"]


async def test_a_dashboard_carries_the_same_payload(kobo):
    spec = copy.deepcopy(STORY) | {"format": "dashboard"}
    for p in spec["pages"]:
        p.pop("explore", None)
    d = await _dashboard(kobo, spec)
    async with db.session() as s:
        page = await views.page(s, d, "play")
    assert page["rows"][0][0]["type"] == "scrolly"
    assert len(page["rows"][0][0]["steps"]) == 4
