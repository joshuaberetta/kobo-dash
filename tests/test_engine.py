"""engine.py on tests/sample.py, whose table has the numbers worked out by hand."""

import pytest

from kobo_dash import engine
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests.sample import CONTENT, rows

FORM = forms.build(CONTENT)


def run(
    widget: dict,
    *,
    spec_extra: dict | None = None,
    filters=None,
    language=None,
    form=FORM,
    **table_args,
):
    spec = specs.parse(
        {"pages": [{"id": "p", "rows": [{"widgets": [widget]}]}], **(spec_extra or {})}
    )
    return engine.compute(spec.widgets()[0], rows(), spec, form, filters, language, **table_args)


def cats(payload):
    return [(c["name"], c["count"], c["pct"]) for c in payload["categories"]]


def test_select_one_bar():
    # sport: 9 answered (row 6 is blank); swim 5, golf 2, tennis 2.
    p = run({"id": "b", "type": "bar", "field": "g/sport"})
    assert cats(p) == [("swim", 5, 55.6), ("golf", 2, 22.2), ("tennis", 2, 22.2)]
    assert (p["n"], p["missing"], p["denominator"]) == (
        9,
        1,
        {"kind": "respondents", "value": 9},
    )
    assert p["categories"][0]["label"] == "Swimming"


def test_select_multiple_shares_of_respondents():
    # played: 8 answered; swim 5, golf 5, tennis 3 -> shares add up to more than 100.
    p = run({"id": "d", "type": "bar", "field": "g/played"})
    assert cats(p) == [("swim", 5, 62.5), ("golf", 5, 62.5), ("tennis", 3, 37.5)]
    assert p["n"] == 8


def test_sort_top_and_zero_choices():
    p = run({"id": "b", "type": "bar", "field": "g/sport", "options": {"sort": "label", "top": 2}})
    assert [c["label"] for c in p["categories"]] == ["Golf", "Swimming"]
    assert p["more"] == 1
    # A choice nobody picked still shows, with 0.
    p = run(
        {
            "id": "b",
            "type": "bar",
            "field": "g/sport",
            "where": [{"field": "g/sport", "op": "ne", "value": "tennis"}],
        }
    )
    assert ("tennis", 0, 0.0) in cats(p)


def test_bar_by_region():
    # north (1,3,5,7,9): swim 3, golf 1, tennis 1 of 5. south (2,4,8,10 answered): swim 2,
    # golf 1, tennis 1 of 4.
    p = run({"id": "b", "type": "bar", "field": "g/sport", "by": "region"})
    assert [(s["name"], s["label"], s["n"]) for s in p["series"]] == [
        ("north", "North", 5),
        ("south", "South", 4),
    ]
    swim = p["categories"][0]
    assert [(g["name"], g["count"], g["pct"]) for g in swim["segments"]] == [
        ("north", 3, 60.0),
        ("south", 2, 50.0),
    ]


def test_kpis():
    # hours: 2,5,1,3,4,2,10,3 (row 9 is "x", row 6 blank) -> n 8, sum 30, mean 3.75,
    # median 3.0.
    def kpi(**m):
        return run({"id": "k", "type": "kpi", "measure": m})

    assert kpi()["value"] == 10 and kpi()["denominator"]["kind"] == "submissions"
    assert (kpi(op="mean", field="hours")["value"], kpi(op="mean", field="hours")["n"]) == (3.75, 8)
    assert kpi(op="median", field="hours")["value"] == 3.0
    assert kpi(op="sum", field="hours")["value"] == 30
    assert (kpi(op="min", field="hours")["value"], kpi(op="max", field="hours")["value"]) == (1, 10)
    assert kpi(op="pct_of_respondents", field="g/sport", value="swim")["value"] == 55.6
    assert kpi(op="pct_of_respondents", field="g/played", value="golf")["value"] == 62.5
    # comment: great, ok, great, ok, great, fine -> 6 answered, 3 distinct.
    d = kpi(op="distinct", field="comment")
    assert (d["value"], d["n"]) == (3, 6)
    assert kpi(op="count", field="comment")["value"] == 6
    assert kpi(op="min", field="joined")["value"] == "2026-10-01"
    assert kpi(op="max", field="joined")["value"] == "2026-10-31"


def test_histogram_one_bin_per_value():
    p = run({"id": "h", "type": "histogram", "field": "hours"})
    got = {b["from"]: b["count"] for b in p["bins"]}
    assert got == {1: 1, 2: 2, 3: 2, 4: 1, 5: 1, 6: 0, 7: 0, 8: 0, 9: 0, 10: 1}
    assert p["stats"] == {"min": 1, "max": 10, "mean": 3.75, "median": 3.0}
    assert (p["n"], p["not_numeric"]) == (8, 1)


def test_histogram_equal_width():
    p = run({"id": "h", "type": "histogram", "field": "hours", "options": {"bins": 3}})
    # width 3: [1,4) 1,2,2,3,3 -> 5; [4,7) 4,5 -> 2; [7,10] 10 -> 1
    assert [b["count"] for b in p["bins"]] == [5, 2, 1]


def test_timeline():
    p = run({"id": "t", "type": "timeline", "field": "joined", "options": {"cumulative": True}})
    assert (p["n"], p["undated"]) == (9, 1)
    assert len(p["points"]) == 31  # every day 1-31 October, gaps included
    by_day = {x["start"]: x["count"] for x in p["points"]}
    assert (by_day["2026-10-01"], by_day["2026-10-03"], by_day["2026-10-15"]) == (2, 0, 2)
    assert p["points"][-1]["cumulative"] == 9
    month = run({"id": "t", "type": "timeline", "field": "joined", "options": {"period": "month"}})
    assert month["points"] == [{"start": "2026-10-01", "count": 9}]
    week = run({"id": "t", "type": "timeline", "field": "joined", "options": {"period": "week"}})
    assert all(engine.day(x["start"]).weekday() == 0 for x in week["points"])
    assert sum(x["count"] for x in week["points"]) == 9


def test_filters_and_base():
    spec_extra = {
        "filters": [
            {"id": "r", "field": "region", "kind": "select"},
            {"id": "j", "field": "joined", "kind": "date_range"},
            {"id": "h", "field": "hours", "kind": "number_range"},
            {"id": "p", "field": "g/played", "kind": "select"},
        ]
    }
    count = {"id": "k", "type": "kpi"}
    assert run(count, spec_extra=spec_extra, filters={"r": ["north"]})["value"] == 5
    # 5 to 15 October: rows 4, 5, 6, 8, 9.
    assert (
        run(
            count, spec_extra=spec_extra, filters={"j": {"from": "2026-10-05", "to": "2026-10-15"}}
        )["value"]
        == 5
    )
    # hours >= 3: rows 2, 4, 5, 8, 10.
    assert run(count, spec_extra=spec_extra, filters={"h": {"min": 3}})["value"] == 5
    # played includes tennis: rows 4, 6, 7.
    assert run(count, spec_extra=spec_extra, filters={"p": "tennis"})["value"] == 3
    # An empty filter is no filter.
    assert run(count, spec_extra=spec_extra, filters={"r": []})["value"] == 10
    base = {"base": [{"field": "region", "op": "eq", "value": "south"}]}
    assert run(count, spec_extra=base)["value"] == 5
    approved = {
        "base": [{"field": "_validation_status", "op": "eq", "value": "validation_status_approved"}]
    }
    assert run(count, spec_extra=approved)["value"] == 5
    with pytest.raises(engine.BadFilter):
        run(count, spec_extra=spec_extra, filters={"nope": "x"})
    with pytest.raises(engine.BadFilter):
        run(count, spec_extra=spec_extra, filters={"j": {"from": "yesterday"}})


@pytest.mark.parametrize(
    "cond,expected",
    [
        ({"field": "hours", "op": "gt", "value": 3}, 3),  # 5, 4, 10 ("x" isn't a number)
        ({"field": "hours", "op": "lte", "value": "2"}, 3),  # 2, 1, 2
        ({"field": "g/sport", "op": "in", "value": ["golf", "tennis"]}, 4),
        ({"field": "g/sport", "op": "nin", "value": ["swim"]}, 5),  # golf 2, tennis 2, blank 1
        ({"field": "g/played", "op": "has", "value": "swim"}, 5),
        ({"field": "g/played", "op": "eq", "value": "swim"}, 2),  # the whole answer
        ({"field": "comment", "op": "missing"}, 4),
        ({"field": "joined", "op": "gte", "value": "2026-10-15"}, 3),
    ],
)
def test_conditions(cond, expected):
    assert run({"id": "k", "type": "kpi", "where": [cond]})["value"] == expected


def test_min_n_hides_small_groups():
    p = run({"id": "b", "type": "bar", "field": "g/sport", "min_n": 3})
    assert cats(p) == [("swim", 5, 55.6), ("golf", None, None), ("tennis", None, None)]
    assert p["categories"][1]["suppressed"]
    small = run(
        {"id": "k", "type": "kpi", "measure": {"op": "mean", "field": "hours"}},
        spec_extra={"min_n": 20},
    )
    assert small["value"] is None and small["suppressed"]


def test_table():
    w = {
        "id": "t",
        "type": "table",
        "columns": ["g/sport", "g/played", "hours", "comment"],
        "options": {"page_size": 3, "sort": "hours"},
    }
    p = run(w)
    assert p["total"] == 10 and len(p["rows"]) == 3
    assert [c["label"] for c in p["columns"]] == ["Main sport", "Sports played", "Hours", "Comment"]
    assert p["rows"][0] == ["Swimming", "Swimming", "10", "great"]
    assert p["rows"][1][2] == "5"
    last = run(w, page=4)
    assert last["rows"] == [[None, "Golf, Tennis", None, "ok"]]  # blanks sort last
    found = run(w, search="great")
    assert found["total"] == 3
    # Newest first by default.
    plain = run({"id": "t", "type": "table", "columns": ["comment"]})
    assert plain["rows"][0] == ["fine"]
    # Submissions that answered none of the columns aren't rows.
    assert plain["total"] == 6 and None not in sum(plain["rows"], [])


def test_language():
    p = run(
        {"id": "b", "type": "bar", "field": "g/sport", "title": {"Español (es)": "Deporte"}},
        language="Español (es)",
        form=forms.build(CONTENT, "es"),
    )
    assert p["title"] == "Deporte"
    assert p["categories"][0]["label"] == "Natación"


def test_text_block():
    p = run(
        {"id": "x", "type": "text", "markdown": {"default": "Hi", "Español (es)": "Hola"}},
        language="Español (es)",
    )
    assert p == {"id": "x", "type": "text", "markdown": "Hola"}
