"""spec.py: parsing, refusals, and checking a spec against the form."""

import pytest
from pydantic import ValidationError

from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests.sample import CONTENT

GOOD = {
    "schema": 1,
    "title": {"English (en)": "Sports", "Español (es)": "Deportes"},
    "filters": [{"id": "f1", "field": "region", "kind": "select"}],
    "base": [{"field": "_validation_status", "op": "exists"}],
    "pages": [
        {
            "id": "p1",
            "rows": [
                {
                    "widgets": [
                        {"id": "n", "type": "kpi"},
                        {"id": "mean", "type": "kpi", "measure": {"op": "mean", "field": "hours"}},
                        {"id": "s", "type": "bar", "field": "g/sport", "by": "region"},
                    ]
                },
                {
                    "widgets": [
                        {"id": "h", "type": "histogram", "field": "hours"},
                        {"id": "t", "type": "timeline"},
                        {"id": "d", "type": "donut", "field": "g/played"},
                    ]
                },
                {
                    "widgets": [
                        {"id": "tbl", "type": "table", "columns": ["g/sport", "comment"]},
                        {"id": "md", "type": "text", "markdown": "Hello"},
                    ]
                },
            ],
        }
    ],
}


def test_a_good_spec_parses_and_round_trips():
    spec = specs.parse(GOOD)
    assert len(spec.widgets()) == 8
    again = specs.parse(spec.dump())
    assert again.dump() == spec.dump()
    assert spec.dump()["schema"] == 1
    assert specs.check(spec, forms.build(CONTENT)) == []


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["pages"][0]["rows"][0]["widgets"][0].update(colour="red"),
        lambda s: s["pages"][0]["rows"][0]["widgets"][0].update(type="pie"),
        lambda s: s["pages"][0]["rows"][0]["widgets"][1].update(id="n"),
        lambda s: s["pages"][0]["rows"][0]["widgets"][1]["measure"].pop("field"),
        lambda s: s["base"].append({"field": "x", "op": "in", "value": "a"}),
        lambda s: s["base"].append({"field": "x", "op": "eq"}),
        lambda s: s.update(schema=2),
        lambda s: s.update(pages=[]),
        lambda s: s["pages"][0]["rows"][0]["widgets"][0].update(id="has space"),
    ],
)
def test_bad_specs_are_refused(change):
    import copy

    bad = copy.deepcopy(GOOD)
    change(bad)
    with pytest.raises(ValidationError):
        specs.parse(bad)


def test_check_reports_fields_that_do_not_fit():
    import copy

    s = copy.deepcopy(GOOD)
    w = s["pages"][0]["rows"]
    w[0]["widgets"][2]["field"] = "gone"
    w[1]["widgets"][0]["field"] = "g/sport"  # histogram of a select
    w[2]["widgets"][0]["columns"].append("kids/age")
    s["filters"].append({"id": "f2", "field": "hours", "kind": "date_range"})
    problems = specs.check(specs.parse(s), forms.build(CONTENT))
    assert len(problems) == 4
    assert any("'gone' isn't in the deployed form" in p for p in problems)
    assert any("inside a repeat" in p for p in problems)
    assert any("widget h" in p and "select_one" in p for p in problems)
    assert any("filter f2" in p for p in problems)
