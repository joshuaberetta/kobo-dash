"""Tooltips (plans/tooltips-plan.md): the spec, each mark's extra values from its own
submissions, min_n, and exposure. Numbers from tests/sample.py and tests/sample2.py."""

import copy
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from kobo_dash import access, db, engine, poller, settings, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.models import Dashboard
from tests import helpers, sample, sample2

FORM = forms.build(sample.CONTENT)
FORM2 = forms.build(sample2.CONTENT)
MEAN_HOURS = {"id": "hrs", "label": "Average hours", "measure": {"op": "mean", "field": "hours"}}
NORTH = {
    "id": "north",
    "label": "In the north",
    "measure": {"op": "pct_of_respondents", "field": "region", "value": "north"},
}
SWIM = {
    "id": "swim",
    "label": "Swim first",
    "measure": {"op": "pct_of_respondents", "field": "first", "value": "swim"},
}


def _spec(widget: dict, **extra) -> specs.Spec:
    return specs.parse({"pages": [{"id": "p", "rows": [{"widgets": [widget]}]}], **extra})


def run(widget: dict, form=FORM, data=sample.rows, cross=None, filters=None, **extra):
    spec = _spec(widget, **extra)
    return engine.compute(spec.widgets()[0], data(), spec, form, filters, cross=cross)


def tips(marks, key="name"):
    return {m[key]: m.get("tip") for m in marks}


# -- the spec -------------------------------------------------------------------------


def test_a_full_tooltip_parses_and_round_trips():
    w = {
        "id": "b",
        "type": "bar",
        "field": "g/sport",
        "tooltip": {
            "show": ["pct", "count"],
            "labels": {"count": {"English (en)": "people", "Español (es)": "personas"}},
            "extra": [MEAN_HOURS, NORTH],
            "caption": "Click to filter",
        },
    }
    spec = _spec(w)
    assert specs.parse(spec.dump()).dump() == spec.dump()
    assert specs.check(spec, FORM) == []


BAR = {"id": "b", "type": "bar", "field": "g/sport"}


@pytest.mark.parametrize(
    ("widget", "message"),
    [
        ({**BAR, "tooltip": {"show": ["coords"]}}, "a bar tooltip has no coords"),
        ({**BAR, "tooltip": {"labels": {"points": "x"}}}, "has no points"),
        ({**BAR, "tooltip": {"show": ["count", "count"]}}, "listed twice"),
        ({**BAR, "tooltip": {"extra": [MEAN_HOURS] * 2}}, "unique"),
        ({**BAR, "tooltip": {"extra": [{**MEAN_HOURS, "id": f"x{i}"} for i in range(5)]}}, "4"),
        ({**BAR, "tooltip": {"caption": "x" * 121}}, "120"),
        ({**BAR, "tooltip": {"colour": "red"}}, "Extra inputs"),
        ({**BAR, "tooltip": {"extra": [{"id": "x", "measure": {"op": "count"}}]}}, "label"),
        (
            {**BAR, "tooltip": {"extra": [{**NORTH, "measure": {"op": "pct_of_respondents"}}]}},
            "needs a field",
        ),
        ({"id": "k", "type": "kpi", "tooltip": {}}, "Extra inputs"),
        ({"id": "t", "type": "table", "columns": ["hours"], "tooltip": {}}, "Extra inputs"),
        (
            {
                "id": "r",
                "type": "ranking",
                "fields": ["g/sport"],
                "tooltip": {"extra": [MEAN_HOURS]},
            },
            "take no extra",
        ),
    ],
)
def test_bad_tooltips_are_refused(widget, message):
    with pytest.raises(ValidationError, match=message):
        _spec(widget)


def test_check_reports_extras_that_do_not_fit():
    bad = copy.deepcopy(BAR)
    bad["tooltip"] = {
        "extra": [
            {"id": "a", "label": "A", "measure": {"op": "mean", "field": "nope"}},
            {"id": "b", "label": "B", "measure": {"op": "mean", "field": "region"}},
        ]
    }
    assert specs.check(_spec(bad), FORM) == [
        "widget b (tooltip a): 'nope' isn't in the deployed form.",
        "widget b (tooltip b): 'region' is select_one, which doesn't fit here.",
    ]


# -- the payload ----------------------------------------------------------------------


def test_no_tooltip_no_new_keys():
    p = run(BAR)
    assert "tooltip" not in p
    assert all("tip" not in c for c in p["categories"])


def test_the_tooltip_reaches_the_viewer_in_its_language():
    w = {
        **BAR,
        "tooltip": {
            "show": ["count"],
            "labels": {"count": {"English (en)": "people", "Español (es)": "personas"}},
            "extra": [{**NORTH, "label": {"English (en)": "North", "Español (es)": "Norte"}}],
            "caption": {"English (en)": "Hi", "Español (es)": "Hola"},
            "off": True,
        },
    }
    spec = _spec(w)
    p = engine.compute(spec.widgets()[0], sample.rows(), spec, FORM, language="Español (es)")
    assert p["tooltip"] == {
        "show": ["count"],
        "labels": {"count": "personas"},
        "extra": [{"id": "north", "label": "Norte", "decimals": 1, "percent": True}],
        "caption": "Hola",
        "off": True,
    }
    # Only show or caption: no extras, so no per-mark values.
    plain = run({**BAR, "tooltip": {"show": ["pct"]}})
    assert plain["tooltip"] == {"show": ["pct"]} and "tip" not in plain["categories"][0]


def test_bar_extras_per_answer():
    p = run({**BAR, "tooltip": {"extra": [MEAN_HOURS, NORTH]}})
    # swim: rows 1 3 5 8 10, hours 2 1 4 10 3, three in the north.
    assert tips(p["categories"]) == {
        "swim": {"hrs": 4.0, "north": 60.0},
        "golf": {"hrs": 3.5, "north": 50.0},
        "tennis": {"hrs": 3.0, "north": 50.0},  # row 9's hours are "x"
    }


def test_select_multiple_counts_each_row_that_includes_the_answer():
    p = run({"id": "b", "type": "bar", "field": "g/played", "tooltip": {"extra": [MEAN_HOURS]}})
    assert tips(p["categories"]) == {
        "swim": {"hrs": 3.6},  # rows 1 3 4 7 8
        "golf": {"hrs": 3.0},  # rows 1 2 6 7 10; row 6 has no hours
        "tennis": {"hrs": 2.5},  # rows 4 6 7
    }


def test_the_no_answer_category_gets_the_unanswered_rows():
    mode = {"id": "rg", "label": "Region", "measure": {"op": "mode", "field": "region"}}
    p = run({**BAR, "options": {"missing_label": "None"}, "tooltip": {"extra": [mode]}})
    assert tips(p["categories"])[engine.MISSING] == {"rg": "South"}  # row 6, by its label


def test_by_gives_each_segment_its_own_values():
    p = run({**BAR, "by": "region", "tooltip": {"extra": [MEAN_HOURS]}})
    swim = next(c for c in p["categories"] if c["name"] == "swim")
    assert [(g["name"], g["tip"]) for g in swim["segments"]] == [
        ("north", {"hrs": 2.3333}),
        ("south", {"hrs": 6.5}),
    ]


def test_min_n_hides_small_groups_and_thin_extras():
    p = run({**BAR, "min_n": 2, "tooltip": {"extra": [MEAN_HOURS, NORTH]}})
    tennis = next(c for c in p["categories"] if c["name"] == "tennis")
    # Two chose tennis, but only one gave a number of hours.
    assert tennis["tip"] == {"hrs": None, "north": 50.0} and tennis["tip_hidden"] == ["hrs"]
    small = run({**BAR, "min_n": 3, "tooltip": {"extra": [NORTH]}})
    golf = next(c for c in small["categories"] if c["name"] == "golf")
    assert golf["suppressed"] and golf["tip"] == {"north": None} and golf["tip_hidden"] == ["north"]


def test_extras_follow_filters_and_cross_filters():
    w = {**BAR, "tooltip": {"extra": [MEAN_HOURS]}}
    regions = {"id": "r", "type": "bar", "field": "region"}
    spec = specs.parse(
        {
            "filters": [{"id": "f", "field": "region", "kind": "select"}],
            "pages": [{"id": "p", "rows": [{"widgets": [w, regions]}]}],
        }
    )
    south = engine.compute(spec.widgets()[0], sample.rows(), spec, FORM, {"f": ["south"]})
    assert tips(south["categories"])["swim"] == {"hrs": 6.5}  # rows 8 and 10
    cross = engine.cross_conditions(spec, FORM, [{"field": "region", "value": "north"}])
    north = engine.compute(spec.widgets()[0], sample.rows(), spec, FORM, cross=cross)
    assert tips(north["categories"])["swim"] == {"hrs": 2.3333}  # rows 1, 3 and 5


def test_histogram_bins():
    p = run({"id": "h", "type": "histogram", "field": "hours", "tooltip": {"extra": [NORTH]}})
    by_value = {b["from"]: b["tip"]["north"] for b in p["bins"] if b["count"]}
    # hours 2: rows 1 and 7, both north; 3: rows 4 and 10, both south.
    assert by_value[2] == 100.0 and by_value[3] == 0.0 and by_value[10] == 0.0


def test_timeline_periods_never_cumulate():
    w = {
        "id": "t",
        "type": "timeline",
        "options": {"cumulative": True},
        "tooltip": {"extra": [MEAN_HOURS]},
    }
    points = {pt["start"]: pt for pt in run(w)["points"]}
    assert points["2026-10-01"]["tip"] == {"hrs": 3.5}  # rows 1 and 2
    assert points["2026-10-02"]["tip"] == {"hrs": 1.0}  # row 3 alone
    assert points["2026-10-03"]["tip"] == {"hrs": None}  # nobody: no value, not hidden
    assert "tip_hidden" not in points["2026-10-03"]


def test_matrix_segments():
    w = {
        "id": "m",
        "type": "matrix",
        "fields": ["q1", "q2"],
        "options": {"order": ["sd", "d", "n", "a", "sa"]},
        "tooltip": {"extra": [SWIM]},
    }
    q1, q2 = run(w, form=FORM2, data=sample2.rows)["rows"]
    assert tips(q1["segments"])["sa"] == {"swim": 100.0}  # rows 1 and 5
    assert tips(q2["segments"])["a"] == {"swim": 50.0}  # rows 1, 2 and 6 (no first)


def test_map_cells_and_choropleth_areas():
    m = run(
        {"id": "m", "type": "map", "field": "loc", "tooltip": {"extra": [SWIM]}},
        form=FORM2,
        data=sample2.rows,
    )
    assert {(x["lat"], x["lon"]): x["tip"] for x in m["points"]} == {
        (-1.29, 36.82): {"swim": 50.0},  # rows 1 and 2
        (-1.26, 36.8): {"swim": 100.0},
    }
    c = run(
        {
            "id": "c",
            "type": "choropleth",
            "field": "area",
            "boundary": "areas",
            "tooltip": {"extra": [SWIM]},
        },
        form=FORM2,
        data=sample2.rows,
    )
    assert tips(c["areas"], "code") == {
        "N1": {"swim": 66.7},
        "S1": {"swim": 50.0},
        "XX": {"swim": None},
    }


def test_kpi_is_unchanged_by_the_shared_measure():
    k = run({"id": "k", "type": "kpi", "measure": {"op": "mean", "field": "hours"}, "target": 5})
    assert (k["value"], k["n"], k["target"]) == (3.75, 8, 5)
    # The count of every submission isn't hidden by min_n: it's the dashboard's size.
    n = run({"id": "k", "type": "kpi"}, min_n=50)
    assert n["value"] == 10 and "suppressed" not in n


# -- exposure -------------------------------------------------------------------------


def test_exposure_lists_map_extras_and_free_text_modes():
    swim_map = {"id": "m", "type": "map", "field": "loc", "tooltip": {"extra": [SWIM]}}
    [e] = settings.exposure(_spec(swim_map), FORM2)
    assert (e.field, e.sensitive) == ("first", False)
    fine = {**swim_map, "options": {"precision": 4}}
    found = {x.field: x.sensitive for x in settings.exposure(_spec(fine), FORM2)}
    assert found == {"loc": True, "first": True}
    note = {"id": "n", "label": "Most said", "measure": {"op": "mode", "field": "note"}}
    bar = {"id": "b", "type": "bar", "field": "first", "tooltip": {"extra": [note, SWIM]}}
    [e] = settings.exposure(_spec(bar), FORM2)
    assert (e.field, e.where, e.sensitive) == ("note", "tooltip on b", True)


# -- through the page API -------------------------------------------------------------


async def test_the_page_and_custom_frames_carry_tip_values(client, kobo):
    views.clear_caches()
    kobo.load(sample.CONTENT, sample.rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    bar = {**BAR, "tooltip": {"extra": [MEAN_HOURS]}}
    own = {"id": "own", "type": "custom", "html": "<p>hi</p>", "uses": ["b"]}
    spec = {"pages": [{"id": "p", "rows": [{"widgets": [bar]}, {"widgets": [own]}]}]}
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    page = (await client.get(f"/api/d/{d.slug}/page")).json()
    [shown], [frame] = page["rows"]
    assert shown["tooltip"]["extra"][0]["label"] == "Average hours"
    assert tips(shown["categories"])["swim"] == {"hrs": 4.0}
    assert tips(frame["data"]["b"]["categories"])["swim"] == {"hrs": 4.0}


def test_the_editor_offers_the_same_rows():
    """frontend/src/editor/spec.ts's TIP_ROWS names, type by type, in spec.py's order."""
    ts = (Path(__file__).parents[1] / "frontend/src/editor/spec.ts").read_text()
    block = ts[ts.index("export const TIP_ROWS") :]
    block = block[: block.index("};")]
    editor = {
        kind: tuple(re.findall(r'\["(\w+)", "', rows))
        for kind, rows in re.findall(r"^  (\w+): (\[.*\]),$", block, re.M)
    }
    assert editor == specs.TIP_ROWS
