"""Calculated fields (calc.py), tiles, missing labels, ratio KPIs and targets, on
tests/sample.py: odd _ids are approved, even ones have no validation status."""

import copy

from kobo_dash import calc, engine
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests.sample import CONTENT, rows

STATUS = {
    "id": "status",
    "kind": "cases",
    "label": "Validation",
    "cases": [
        {
            "when": [
                {"field": "_validation_status", "op": "eq", "value": "validation_status_approved"}
            ],
            "value": "approved",
            "label": "Approved",
        }
    ],
    "otherwise": {"value": "none", "label": {"English (en)": "Not validated", "es": "Sin validar"}},
}
CALCULATED = [
    STATUS,
    {
        "id": "busy",
        "kind": "bands",
        "label": "Hours band",
        "field": "hours",
        "bands": [
            {"label": "Under 3", "max": 3},
            {"label": "3 to 5", "min": 3, "max": 6},
            {"label": "6 or more", "min": 6},
        ],
    },
    {"id": "n_played", "kind": "count_selected", "field": "g/played"},
    {"id": "double", "kind": "sum", "fields": ["hours", "hours"]},
    {"id": "share", "kind": "ratio", "fields": ["hours", "calc:double"], "percent": True},
    {
        "id": "wait",
        "kind": "duration",
        "start": "joined",
        "end": "_submission_time",
        "unit": "days",
    },
    # A case on an earlier calculated field.
    {
        "id": "keen",
        "kind": "cases",
        "cases": [{"when": [{"field": "calc:busy", "op": "eq", "value": "3"}], "value": "yes"}],
        "otherwise": {"value": "no"},
    },
]


def spec(*widgets, **extra) -> specs.Spec:
    return specs.parse(
        {
            "calculated": CALCULATED,
            "pages": [{"id": "p", "rows": [{"widgets": list(widgets)}]}],
            **extra,
        }
    )


def compute(s: specs.Spec, widget: str = "w", filters=None, language=None):
    f = calc.form(s, forms.build(CONTENT, language))
    data = calc.rows(s, f, rows())
    return engine.compute(s.widget(widget), data, s, f, filters, f.language)


def test_values_per_submission():
    s = spec({"id": "w", "type": "kpi"})
    f = calc.form(s, forms.build(CONTENT))
    by_id = {r["_id"]: r for r in calc.rows(s, f, rows())}
    assert by_id[1]["calc:status"] == "approved" and by_id[2]["calc:status"] == "none"
    assert by_id[3]["calc:busy"] == "1" and by_id[2]["calc:busy"] == "2"
    assert by_id[8]["calc:busy"] == "3" and by_id[8]["calc:keen"] == "yes"
    assert "calc:busy" not in by_id[9]  # "x" isn't a number
    assert by_id[7]["calc:n_played"] == 3 and "calc:n_played" not in by_id[5]
    assert by_id[2]["calc:double"] == 10 and by_id[2]["calc:share"] == 50
    assert by_id[1]["calc:wait"] == 0.375  # 2026-10-01 to 09:00 that day
    assert "hours" in by_id[1] and "calc:status" not in rows()[0]  # the cache is untouched


def test_a_bar_and_tiles_of_a_cases_field():
    s = spec({"id": "w", "type": "tiles", "field": "calc:status"})
    out = compute(s)
    assert out["type"] == "tiles"
    assert [(c["label"], c["count"]) for c in out["categories"]] == [
        ("Approved", 5),
        ("Not validated", 5),
    ]
    assert compute(s, language="Español (es)")["categories"][1]["label"] == "Sin validar"


def test_bands_keep_their_order_and_filter():
    s = spec(
        {"id": "w", "type": "bar", "field": "calc:busy", "options": {"sort": "form"}},
        filters=[{"id": "f", "field": "calc:status", "kind": "select"}],
    )
    out = compute(s)
    assert [(c["label"], c["count"]) for c in out["categories"]] == [
        ("Under 3", 3),
        ("3 to 5", 4),
        ("6 or more", 1),
    ]
    approved = compute(s, filters={"f": ["approved"]})
    assert sum(c["count"] for c in approved["categories"]) == 4  # _id 9 has "x"


def test_missing_label_counts_no_answer():
    s = spec(
        {
            "id": "w",
            "type": "bar",
            "field": "_validation_status",
            "options": {"missing_label": "Not validated"},
        }
    )
    out = compute(s)
    cats = {c["label"]: c for c in out["categories"]}
    assert cats["Not validated"]["count"] == 5 and cats["Not validated"]["missing"]
    assert cats["Approved"]["pct"] == 50.0
    assert out["categories"][-1]["label"] == "Not validated"


def test_ratio_kpi_and_target():
    s = spec(
        {
            "id": "w",
            "type": "kpi",
            "measure": {
                "op": "ratio",
                "field": "hours",
                "denominator": "calc:double",
                "percent": True,
            },
            "target": 60,
        }
    )
    out = compute(s)
    assert out["value"] == 50 and out["percent"] and out["target"] == 60 and out["n"] == 8
    count = compute(spec({"id": "w", "type": "kpi", "target": 40}))
    assert count["value"] == 10 and count["target"] == 40


def test_check_reports_bad_sources():
    raw = copy.deepcopy(CALCULATED)
    raw[1]["field"] = "region"  # not a number
    raw.append({"id": "late", "kind": "count_selected", "field": "calc:later"})
    s = specs.parse(
        {
            "calculated": raw,
            "pages": [
                {
                    "id": "p",
                    "rows": [{"widgets": [{"id": "w", "type": "bar", "field": "calc:nope"}]}],
                }
            ],
        }
    )
    problems = specs.check(s, forms.build(CONTENT))
    assert any("calculated busy" in p and "region" in p for p in problems)
    assert any("calculated late" in p and "defined before" in p for p in problems)
    assert any("no calculated field 'calc:nope'" in p for p in problems)
    # A good spec has none, and widgets may use calculated fields where questions go.
    good = spec({"id": "w", "type": "bar", "field": "calc:status", "by": "calc:busy"})
    assert specs.check(good, forms.build(CONTENT)) == []


def test_refusals():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        specs.parse({"calculated": [STATUS, STATUS], "pages": [{"id": "p"}]})
    with pytest.raises(ValidationError):
        specs.parse(
            {"calculated": [{"id": "r", "kind": "ratio", "fields": ["a"]}], "pages": [{"id": "p"}]}
        )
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
                                        "id": "w",
                                        "type": "kpi",
                                        "measure": {"op": "ratio", "field": "a"},
                                    }
                                ]
                            }
                        ],
                    }
                ]
            }
        )


def test_disaggregating_bands_by_another_question():
    """Age-groups-by-sex style: a bands field split by a select_one, as grouped bars."""
    s = spec(
        {
            "id": "w",
            "type": "bar",
            "field": "calc:busy",
            "by": "region",
            "options": {"sort": "form"},
        }
    )
    out = compute(s)
    assert [x["label"] for x in out["series"]] == ["North", "South"]
    under3 = out["categories"][0]
    assert under3["label"] == "Under 3"
    # North: hours 2, 1, 4, 2 (and "x"): under 3 is 3 of 4; South: 5, 3, 10, 3: none.
    north, south = under3["segments"]
    assert (north["count"], north["pct"]) == (3, 75.0) and south["count"] == 0
