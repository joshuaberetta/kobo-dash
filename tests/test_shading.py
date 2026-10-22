"""Shading by a measure (plans/shading-plan.md): choropleths coloured by a measure over
each area's submissions, and heatmaps of questions across groups. On tests/sample2.py
(scale sd < d < n < a < sa, levels 1-5), by hand:

|    | N1 (rows 1, 2, 5)     | S1 (rows 3, 4)    | XX (row 6) | All      |
|----|-----------------------|-------------------|------------|----------|
| q1 | (5+4+5)/3 = 4.67, n 3 | (3+2)/2 = 2.5, n 2 | none, n 0  | 3.8, n 5 |
| q2 | (4+4+3)/3 = 3.67, n 3 | (2+1)/2 = 1.5, n 2 | 4.0, n 1   | 3.0, n 6 |

"Agree" (a): q1 N1 1 of 3 (33.3%), S1 0 of 2; q2 N1 2 of 3 (66.7%), S1 0 of 2, XX 1 of 1.
Sorted by value (mean place on the scale, 0 to 1): N1 (0.92 + 0.67) / 2 = 0.79, XX 0.75
(q2 only), S1 (0.38 + 0.13) / 2 = 0.25.
"""

import pytest
from pydantic import ValidationError

from kobo_dash import engine, narrative, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests import sample, sample2

FORM = forms.build(sample2.CONTENT)
MEAN_Q1 = {"op": "ordinal_mean", "field": "q1"}
SHADED = {"id": "m", "type": "choropleth", "field": "area", "boundary": "areas", "measure": MEAN_Q1}
GRID = {
    "id": "h",
    "type": "heatmap",
    "fields": ["q1", "q2"],
    "by": "area",
    "measure": {"op": "ordinal_mean"},
}


def _spec(*widgets: dict, **extra) -> specs.Spec:
    return specs.parse({"pages": [{"id": "p", "rows": [{"widgets": list(widgets)}]}], **extra})


def run(widget: dict, cross=None, filters=None, form=FORM, data=sample2.rows, **extra):
    spec = _spec(widget, **extra)
    conds = engine.cross_conditions(spec, form, cross) if cross else None
    return engine.compute(spec.widgets()[0], data(), spec, form, filters, cross=conds)


def grid(**change):
    return {**GRID, **change}


def cells(p, key="value"):
    return {r["field"]: [c[key] for c in r["cells"]] for r in p["rows"]}


# -- the spec -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "widget, says",
    [
        ({**SHADED, "measure": {"op": "mode", "field": "q1"}}, "`mode` is an answer"),
        (grid(measure={"op": "pct_of_respondents"}), "needs the value to count"),
        (grid(measure={"op": "mean", "order": ["a"]}), "only `ordinal_mean` takes an order"),
        (grid(measure={"op": "mode"}), "Input should be"),
        (grid(fields=["q1", "q1"]), "lists a question once"),
        (grid(fields=[f"f{i}" for i in range(31)]), "at most 30"),
        (grid(options={"sort": "size"}), "Input should be"),
    ],
)
def test_refusals(widget, says):
    with pytest.raises(ValidationError, match=says):
        _spec(widget)


def test_a_count_choropleth_is_as_before():
    p = run({"id": "c", "type": "choropleth", "field": "area", "boundary": "areas"})
    assert p["measure"] == "count" and "shade" not in p
    assert all("value" not in a for a in p["areas"])


def test_check_against_the_form():
    spec = _spec(
        grid(id="h1", measure={"op": "mean"}),
        grid(id="h2", fields=["q1", "note"], by="loc"),
        grid(id="h3", measure={"op": "pct_of_respondents", "value": "zz"}),
        {**SHADED, "measure": {"op": "mean", "field": "q1"}},
    )
    assert specs.check(spec, FORM, {"areas": {"pcode"}}) == [
        "widget h1: 'q1' is select_one, which doesn't fit here.",
        "widget h1: 'q2' is select_one, which doesn't fit here.",
        "widget h2: 'note' is text, which doesn't fit here.",
        "widget h2 (by): 'loc' is geopoint, which doesn't fit here.",
        "widget h3: 'zz' isn't a choice of any of its questions.",
        "widget m (measure): 'q1' is select_one, which doesn't fit here.",
    ]
    assert specs.check(_spec(GRID, SHADED), FORM, {"areas": {"pcode"}}) == []


def test_a_date_doesnt_shade():
    form = forms.build(sample.CONTENT)
    w = {
        "id": "c",
        "type": "choropleth",
        "field": "region",
        "boundary": "regions",
        "measure": {"op": "max", "field": "joined"},
    }
    assert specs.check(_spec(w), form) == [
        "widget c (measure): 'joined' is a date, which doesn't shade."
    ]


# -- a choropleth shaded by a measure --------------------------------------------------


def test_areas_shaded_by_an_ordinal_mean():
    p = run(SHADED)
    assert p["measure"] == "value"
    assert p["shade"]["op"] == "ordinal_mean" and p["shade"]["percent"] is False
    assert [s["label"] for s in p["shade"]["scale"]] == [
        "Strongly disagree",
        "Disagree",
        "Neutral",
        "Agree",
        "Strongly agree",
    ]
    got = {a["code"]: (a["count"], a["value"], a["answered"], a.get("nearest")) for a in p["areas"]}
    assert got == {
        "N1": (3, 4.67, 3, "Strongly agree"),
        "S1": (2, 2.5, 2, "Disagree"),  # 2.5 rounds to even, as the KPI's nearest does
        "XX": (1, None, 0, None),
    }


def test_a_percentage_shade_and_min_n():
    w = {**SHADED, "measure": {"op": "pct_of_respondents", "field": "q2", "value": "a"}}
    p = run(w)
    assert p["shade"] == {"op": "pct_of_respondents", "percent": True}
    assert {a["code"]: a["value"] for a in p["areas"]} == {"N1": 66.7, "S1": 0.0, "XX": 100.0}
    hidden = run(w, min_n=2)
    assert {a["code"]: a["value"] for a in hidden["areas"]} == {"N1": 66.7, "S1": 0.0, "XX": None}
    assert next(a for a in hidden["areas"] if a["code"] == "XX")["suppressed"] is True


def test_the_top_areas_of_a_shaded_map_are_the_highest_values():
    assert views._top(run(SHADED), 1) == ["N1"]
    by_count = run({**SHADED, "measure": "count"})
    assert views._top(by_count, 2) == ["N1", "S1"]


# -- heatmaps ---------------------------------------------------------------------------


def test_a_heatmap_by_hand():
    p = run(grid(options={"total": True}))
    assert [(c["name"], c["label"], c["n"]) for c in p["columns"]] == [
        ("N1", "North", 3),
        ("S1", "South", 2),
        ("XX", "Elsewhere", 1),
    ]
    assert cells(p) == {"q1": [4.67, 2.5, None], "q2": [3.67, 1.5, 4.0]}
    assert cells(p, "n") == {"q1": [3, 2, 0], "q2": [3, 2, 1]}
    q1, q2 = p["rows"]
    assert (q1["label"], q1["n"], q2["n"]) == ("Sport is good for me", 5, 6)
    assert len(q1["scale"]) == 5 and q1["cells"][0]["nearest"] == "Strongly agree"
    assert (q1["total"]["value"], q1["total"]["n"]) == (3.8, 5)
    assert (q2["total"]["value"], q2["total"]["n"]) == (3.0, 6)
    assert p["total"] == {"n": 6} and p["shade"] == {"op": "ordinal_mean", "percent": False}
    assert (p["n"], p["missing"], p["more"]) == (6, 0, 0)


def test_sorting_and_top():
    assert [c["name"] for c in run(grid(options={"sort": "value"}))["columns"]] == [
        "N1",
        "XX",
        "S1",
    ]
    assert [c["name"] for c in run(grid(options={"sort": "count"}))["columns"]] == [
        "N1",
        "S1",
        "XX",
    ]
    top = run(grid(options={"sort": "value", "top": 2}))
    assert [c["name"] for c in top["columns"]] == ["N1", "XX"] and top["more"] == 1
    assert cells(top) == {"q1": [4.67, None], "q2": [3.67, 4.0]}


def test_min_n_hides_small_groups_and_cells():
    p = run(GRID, min_n=2)
    xx = p["columns"][2]
    assert (xx["n"], xx["suppressed"]) == (None, True)
    assert cells(p) == {"q1": [4.67, 2.5, None], "q2": [3.67, 1.5, None]}
    assert p["rows"][1]["cells"][2]["suppressed"] is True
    p3 = run(GRID, min_n=3)
    assert cells(p3) == {"q1": [4.67, None, None], "q2": [3.67, None, None]}


def test_percentage_cells():
    p = run(grid(measure={"op": "pct_of_respondents", "value": "a"}))
    assert cells(p) == {"q1": [33.3, 0.0, None], "q2": [66.7, 0.0, 100.0]}
    assert p["shade"] == {"op": "pct_of_respondents", "percent": True}
    assert "scale" not in p["rows"][0]


def test_tooltip_extras_per_cell():
    swim = {"op": "pct_of_respondents", "field": "first", "value": "swim"}
    p = run(grid(tooltip={"extra": [{"id": "swim", "label": "Swim first", "measure": swim}]}))
    # q1 in N1 is rows 1, 2 and 5: swim, golf, swim.
    assert p["rows"][0]["cells"][0]["tip"] == {"swim": 66.7}
    with pytest.raises(ValidationError, match="has no count"):
        _spec(grid(tooltip={"show": ["count"]}))


def test_filters_and_cross_filters():
    spec = _spec(
        GRID,
        {"id": "k", "type": "kpi", "measure": {"op": "count"}},
        filters=[{"id": "q", "field": "q2", "kind": "select"}],
    )
    pick = engine.cross_conditions(spec, FORM, [{"field": "area", "value": "N1"}])
    h, k = (engine.compute(w, sample2.rows(), spec, FORM, cross=pick) for w in spec.widgets())
    # The heatmap stays whole and says it picks by area; the rest follow the pick.
    assert h["cross"] == "area" and [c["name"] for c in h["columns"]] == ["N1", "S1", "XX"]
    assert k["value"] == 3
    filtered = engine.compute(spec.widgets()[0], sample2.rows(), spec, FORM, {"q": ["a"]})
    assert cells(filtered) == {"q1": [4.5, None], "q2": [4.0, 4.0]}


def test_spanish_labels():
    form = forms.build(sample.CONTENT, "es")
    w = {
        "id": "h",
        "type": "heatmap",
        "fields": ["g/sport"],
        "by": "region",
        "measure": {"op": "pct_of_respondents", "value": "swim"},
    }
    p = run(w, form=form, data=sample.rows)
    assert [c["label"] for c in p["columns"]] == ["Norte", "Sur"]
    assert p["rows"][0]["label"] == "Deporte principal"
    # North: swim on rows 1 3 5 of 1 3 5 7 9 (60.0%); south: 8 10 of 2 4 8 10 (50.0%).
    assert cells(p) == {"g/sport": [60.0, 50.0]}


# -- narratives and stories ----------------------------------------------------------


def _narrated(body: str) -> specs.Spec:
    kpi = {"id": "k", "type": "kpi", "measure": {"op": "count"}}
    plain = {"id": "c", "type": "choropleth", "field": "area", "boundary": "areas"}
    told = {"id": "n1", "type": "narrative", "body": body}
    return specs.parse(
        {
            "pages": [
                {"id": "p", "rows": [{"widgets": [GRID, SHADED, kpi]}, {"widgets": [plain, told]}]}
            ]
        }
    )


def test_narrative_placeholders():
    spec = _narrated("{{h.cell:q1:N1.value}} {{h.cell:q2:XX.n}} {{m.area:S1.value}}")
    got = narrative.resolve(spec.widget("n1"), {"main": sample2.rows()}, spec, {"main": FORM}, None)
    assert {k: v["value"] for k, v in got.items()} == {
        "h.cell:q1:N1.value": 4.67,
        "h.cell:q2:XX.n": 1,
        "m.area:S1.value": 2.5,
    }
    assert got["h.cell:q1:N1.value"]["label"] == "Sport is good for me (North)"


@pytest.mark.parametrize(
    "path, says",
    [
        ("h.cell:q9:N1.value", "'q9' isn't one of h's questions"),
        ("h.cell:q1:ZZ.value", "'ZZ' isn't a choice of 'area'"),
        ("k.cell:q1:N1.value", "only a heatmap has cells"),
        ("c.area:N1.value", "only a choropleth shaded by a measure"),
    ],
)
def test_bad_placeholders(path, says):
    problems = narrative.check(_narrated("{{" + path + "}}"), {"main": FORM})
    assert any(says in p for p in problems), problems


def test_a_heatmap_in_a_scrolly():
    def step(i: str, highlight):
        return {
            "id": i,
            "text": {"id": f"t{i}", "type": "text", "markdown": "x"},
            "highlight": highlight,
        }

    def story(*steps):
        scrolly = {"graphic": [GRID], "steps": list(steps)}
        return specs.parse({"pages": [{"id": "p", "rows": [{"id": "s", "scrolly": scrolly}]}]})

    spec = story(step("a", ["q1", "N1"]), step("b", ["zz"]))
    assert specs.check(spec, FORM) == ["step b: h has no 'zz' to highlight."]
    with pytest.raises(ValidationError, match="`top` highlights"):
        story(step("a", {"top": 1}))
