"""Joins and repeats (datasets.py, plans/datasets-plan.md step 3) on
tests/sample_households.py, whose numbers are worked out by hand there; then the
same through the owner API on two polled projects."""

import copy
from collections import Counter

import pytest
from pydantic import ValidationError

from kobo_dash import datasets, engine, poller, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests import helpers, test_sources
from tests.conftest import sign
from tests.sample_households import DATASETS, HOUSEHOLDS, REGISTRY, households, registry
from tests.test_api import bearer

BOB = test_sources.BOB
UID2 = test_sources.UID2


def build_all(definitions=DATASETS):
    """Every dataset in order, as views.data does: main is the households as they are."""
    main_form, main_rows = forms.build(HOUSEHOLDS), households()
    sources = {
        "main": datasets.Input("main", main_form, main_rows),
        "reg": datasets.Input("reg", forms.build(REGISTRY), registry()),
    }
    others = {specs.MAIN: datasets.Other(main_form, main_rows, "main")}
    out = {}
    for raw in definitions:
        d = specs.DatasetDef.model_validate(raw)
        built = datasets.run(
            d,
            {i.source: sources[i.source] for i in d.from_},
            others={x: others[x] for x in d.uses()},
        )
        others[d.id] = datasets.Other(built.form, built.rows)
        out[d.id] = built
    return out


def test_members_from_a_repeat():
    members = build_all()["members"]
    assert members.problems == []
    assert [r["members/name"] for r in members.rows] == list("ABCDEFG")
    assert Counter(r["hh:district"] for r in members.rows) == {"d1": 4, "d2": 3}
    assert Counter(r["members/sex"] for r in members.rows) == {"f": 4, "m": 3}
    first = members.rows[0]
    assert (first["_parent"], first["_index"], first["_row"]) == (
        "main:1",
        1,
        "main:1:members:1",
    )
    assert first["_submission_time"] == "2026-02-01T10:00:00"  # the submission's metadata
    f = members.form
    # Repeat fields are fields of their own dataset, no longer refused as in a repeat.
    assert f.questions["members/age"].repeat is None
    assert f.questions["hh:district"].choices == {"d1": "District 1", "d2": "District 2"}
    spec = specs.parse(
        {
            "dataset": "members",
            "datasets": DATASETS,
            "pages": [
                {
                    "id": "p",
                    "rows": [
                        {
                            "widgets": [
                                {
                                    "id": "age",
                                    "type": "kpi",
                                    "measure": {"op": "mean", "field": "members/age"},
                                },
                                {
                                    "id": "sex",
                                    "type": "bar",
                                    "field": "members/sex",
                                    "by": "hh:district",
                                },
                            ]
                        }
                    ],
                }
            ],
        }
    )
    age = engine.compute(spec.widget("age"), members.rows, spec, f)
    assert age["value"] == pytest.approx(192 / 7, abs=0.05) and age["n"] == 7
    sex = engine.compute(spec.widget("sex"), members.rows, spec, f)
    female = next(c for c in sex["categories"] if c["name"] == "f")
    assert {x["name"]: x["count"] for x in female["segments"]} == {"d1": 3, "d2": 1}


def test_households_lookup_and_rollup():
    households_ = build_all()["households"]
    assert households_.problems == []
    rows = {r["hh_id"]: r for r in households_.rows}
    assert list(rows) == ["HH01", "HH02", "HH03", "HH04", "HH05"]
    looked = {k: (r.get("reg:village"), r.get("reg:target")) for k, r in rows.items()}
    assert looked == {
        "HH01": ("v1", "yes"),
        "HH02": ("v2", "no"),
        "HH03": (None, None),
        "HH04": (None, None),  # registered twice: refused
        "HH05": (None, None),
    }
    sizes = [(r["m:size"], r["m:under5"], r.get("m:oldest"), r["m:women"]) for r in rows.values()]
    assert sizes == [(3, 2, 34, 2), (1, 0, 50, 0), (0, 0, None, 0), (2, 1, 30, 1), (1, 0, 70, 1)]
    assert sum(r["m:under5"] for r in rows.values()) == 3

    lookup, rollup = [s for s in households_.report["steps"] if s["op"] in ("lookup", "rollup")]
    assert {k: lookup[k] for k in ("matched", "unmatched", "ambiguous", "matched_pct")} == {
        "matched": 2,
        "unmatched": 2,
        "ambiguous": 1,
        "matched_pct": 40.0,
    }
    assert (lookup["duplicate_keys"], lookup["duplicate_samples"]) == (1, ["HH04"])
    assert lookup["unmatched_samples"] == ["HH03", "HH05"]
    assert (lookup["unused"], lookup["unused_samples"]) == (1, ["HH09"])
    assert (rollup["with_rows"], rollup["without_rows"], rollup["orphans"]) == (4, 1, 0)
    f = households_.form
    assert f.questions["m:size"].kind == forms.NUMBER
    assert f.questions["reg:target"].choices == {"yes": "Yes", "no": "No"}


def test_lookup_options():
    definitions = copy.deepcopy(DATASETS)
    lookup = definitions[2]["steps"][1]
    lookup["duplicates"] = "first"
    rows = {r["hh_id"]: r for r in build_all(definitions)["households"].rows}
    assert rows["HH04"]["reg:village"] == "v1"
    lookup["duplicates"] = "latest"  # registry _id 4, 2026-01-04
    rows = {r["hh_id"]: r for r in build_all(definitions)["households"].rows}
    assert rows["HH04"]["reg:village"] == "v3"
    lookup["keep"] = "matched"
    built = build_all(definitions)["households"]
    assert [r["hh_id"] for r in built.rows] == ["HH01", "HH02", "HH04"]
    lookup_report = next(s for s in built.report["steps"] if s["op"] == "lookup")
    assert lookup_report["dropped"] == 2


def test_rollup_orphans_and_other_measures():
    definitions = copy.deepcopy(DATASETS)
    households_ = definitions[2]
    # Leave out district 2: its members (D, E, F) now belong to no household here.
    households_["steps"].insert(
        0, {"op": "where", "conditions": [{"field": "district", "op": "eq", "value": "d1"}]}
    )
    households_["steps"][-1]["measures"] = [
        {"id": "names", "op": "distinct", "field": "members/name"},
        {"id": "mean_age", "op": "mean", "field": "members/age"},
        {"id": "child", "op": "any", "where": [{"field": "members/age", "op": "lt", "value": 18}]},
        {
            "id": "adults",
            "op": "all",
            "where": [{"field": "members/age", "op": "gte", "value": 18}],
        },
        {"id": "last", "op": "latest", "field": "members/sex"},
    ]
    built = build_all(definitions)["households"]
    rows = {r["hh_id"]: r for r in built.rows}
    assert {k: r.get("m:names") for k, r in rows.items()} == {"HH01": 3, "HH03": 0, "HH05": 1}
    assert rows["HH01"]["m:mean_age"] == pytest.approx(38 / 3, abs=1e-6)
    assert [rows[k]["m:child"] for k in ("HH01", "HH03", "HH05")] == [1, 0, 0]
    assert [rows[k].get("m:adults") for k in ("HH01", "HH03", "HH05")] == [0, None, 1]
    assert built.form.questions["m:last"].kind == forms.SELECT_ONE
    rollup = built.report["steps"][-1]
    assert (rollup["orphans"], rollup["orphan_samples"]) == (3, ["main:2", "main:4"])


def test_join_problems():
    definitions = copy.deepcopy(DATASETS)
    steps = definitions[2]["steps"]
    steps[1]["on"] = [{"field": "nope", "other": "household"}]
    steps[1]["fields"] = ["village", "members/age"]
    problems = build_all(definitions)["households"].problems
    assert problems == [
        "dataset households, step 2 (lookup): 'nope' isn't in the data at that point."
    ]
    steps[1]["on"] = [{"field": "hh_id", "other": "household"}]
    steps[1]["fields"] = ["village", "ghost"]
    problems = build_all(definitions)["households"].problems
    assert problems == ["dataset households, step 2 (lookup): 'ghost' isn't in dataset 'registry'."]
    bad_repeat = {"id": "x", "from": [{"source": "main", "repeat": "nope"}]}
    problems = build_all([bad_repeat])["x"].problems
    assert problems == [
        "dataset x, input main: 'nope' isn't a repeat group with questions in the form."
    ]
    # A repeat's fields are still refused on main, where they are lists.
    spec = specs.parse(
        {
            "pages": [
                {
                    "id": "p",
                    "rows": [
                        {"widgets": [{"id": "a", "type": "histogram", "field": "members/age"}]}
                    ],
                }
            ]
        }
    )
    assert specs.check(spec, forms.build(HOUSEHOLDS)) == [
        "widget a: 'members/age' is inside a repeat, which isn't supported yet."
    ]


@pytest.mark.parametrize(
    "datasets_,message",
    [
        (list(reversed(DATASETS)), "must be main or a dataset defined before it"),
        (
            [
                {
                    "id": "x",
                    "from": [{"source": "main"}],
                    "steps": [
                        {
                            "op": "rollup",
                            "dataset": "x",
                            "as": "m",
                            "on": [{"field": "a", "other": "b"}],
                            "measures": [{"id": "n", "op": "count"}],
                        }
                    ],
                }
            ],
            "must be main or a dataset defined before it",
        ),
        (
            [
                {
                    "id": "x",
                    "from": [{"source": "main"}],
                    "steps": [
                        {
                            "op": "lookup",
                            "dataset": "main",
                            "as": "calc",
                            "on": [{"field": "a", "other": "b"}],
                            "fields": ["c"],
                        }
                    ],
                }
            ],
            "the calculated fields' prefix",
        ),
        (
            [
                {
                    "id": "x",
                    "from": [{"source": "main"}],
                    "steps": [
                        {
                            "op": "rollup",
                            "dataset": "main",
                            "as": "m",
                            "on": [{"field": "a", "other": "b"}],
                            "measures": [{"id": "s", "op": "sum"}],
                        }
                    ],
                }
            ],
            "`sum` needs a field",
        ),
    ],
)
def test_refused(datasets_, message):
    with pytest.raises(ValidationError, match=message):
        specs.parse({"pages": [{"id": "p"}], "datasets": datasets_})


def test_check_reports_join_problems_in_order():
    spec = specs.parse({"pages": [{"id": "p"}], "datasets": DATASETS})
    problems, found = datasets.check(
        spec, ["main", "reg"], {"main": forms.build(HOUSEHOLDS), "reg": forms.build(REGISTRY)}
    )
    assert problems == []
    assert {"m:size", "reg:village", "hh_id"} <= set(found["households"].questions)


def test_keys_match_numbers_and_text():
    assert datasets.keyed(12) == datasets.keyed(12.0) == datasets.keyed("12") == "12"
    assert datasets.keyed("012") == "012" and datasets.keyed(None) is None
    assert datasets.keyed(1.5) == "1.5" and datasets.keyed([]) is None


# -- through the owner API -----------------------------------------------------------


@pytest.fixture
async def linked(kobo):
    views.clear_caches()
    kobo.load(HOUSEHOLDS, households())
    reg = kobo.another(UID2)
    reg.load(REGISTRY, registry())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    return d.slug, pid


async def _call(client, method, path, **kw):
    return await client.request(method, path, headers=bearer(sign(**BOB)), **kw)


async def test_joins_through_the_api(client, linked):
    slug, main_pid = linked
    assert (await test_sources.add(client, slug, alias="reg")).status_code == 201
    for pid in (main_pid, (await test_sources.project_of(UID2)).id):
        assert (await poller.poll(pid)).status == "ok"
    widgets = [
        {"id": "hh", "type": "kpi", "dataset": "households"},
        {
            "id": "kids",
            "type": "kpi",
            "dataset": "households",
            "measure": {"op": "sum", "field": "m:under5"},
        },
        {"id": "people", "type": "kpi", "dataset": "members"},
        {
            "id": "target",
            "type": "bar",
            "dataset": "households",
            "field": "reg:target",
            "options": {"missing_label": "Not in the registry"},
        },
    ]
    spec = {
        "datasets": DATASETS,
        "filters": [
            {
                "id": "district",
                "field": "district",
                "kind": "select",
                "dataset": "households",
                "also": {"members": "hh:district"},
            }
        ],
        "pages": [{"id": "p", "rows": [{"widgets": widgets}]}],
    }
    saved = await _call(client, "PUT", f"/api/dashboards/{slug}/spec", json={"spec": spec})
    assert saved.status_code == 200 and saved.json()["problems"] == [], saved.text

    page = (await _call(client, "GET", f"/api/dashboards/{slug}/widgets")).json()
    by_id = {w["id"]: w for row in page["rows"] for w in row}
    assert (by_id["hh"]["value"], by_id["kids"]["value"], by_id["people"]["value"]) == (5, 3, 7)
    counts = {c["name"]: c["count"] for c in by_id["target"]["categories"]}
    assert counts == {"yes": 1, "no": 1, "__missing__": 3}

    d1 = await _call(
        client,
        "GET",
        f"/api/dashboards/{slug}/widgets",
        params={"filters": '{"district": ["d1"]}'},
    )
    by_id = {w["id"]: w for row in d1.json()["rows"] for w in row}
    assert (by_id["hh"]["value"], by_id["kids"]["value"], by_id["people"]["value"]) == (3, 2, 4)

    preview = await _call(
        client,
        "POST",
        f"/api/dashboards/{slug}/datasets/preview",
        json={"dataset": {**DATASETS[2], "id": "trial"}},
    )
    # A preview reads the saved spec's datasets, as if it came after them.
    assert preview.status_code == 200, preview.text
    assert (preview.json()["rows"], preview.json()["problems"]) == (5, [])
    details = (await _call(client, "GET", f"/api/dashboards/{slug}")).json()
    reports = {x["id"]: x["report"] for x in details["datasets"]}
    lookup = next(s for s in reports["households"]["steps"] if s["op"] == "lookup")
    assert lookup["matched_pct"] == 40.0


def test_join_report_lines():
    lines = datasets.report_lines(build_all()["households"].report)
    assert lines == [
        "Linked to registry: 40.0% matched; 2 not found (e.g. HH03, HH05); 1 row with a key "
        "found twice there."
    ]
