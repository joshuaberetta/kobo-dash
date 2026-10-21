"""Datasets (datasets.py, plans/datasets-plan.md step 2): two rounds appended and
cleaned, with the numbers worked out by hand in tests/sample_rounds.py; the same
through the owner API on two polled projects; and old specs unchanged."""

from collections import Counter

import pytest
from pydantic import ValidationError

from kobo_dash import datasets, engine, poller, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests import helpers, sample, sample2, test_sources
from tests.conftest import sign
from tests.sample_rounds import ROUND1, ROUND2, ROUNDS, round1, round2
from tests.test_api import bearer
from tests.test_spec import GOOD

BOB = test_sources.BOB
UID2 = test_sources.UID2


# Round 2's form with a date written as text, for the cast.
WITH_VISIT = {
    **ROUND2,
    "survey": [*ROUND2["survey"], {"type": "text", "name": "visit", "$xpath": "visit"}],
}


def build(definition=ROUNDS, first=None, second=None, second_form=ROUND2):
    d = specs.DatasetDef.model_validate(definition)
    given = {
        "main": datasets.Input("main", forms.build(ROUND1), round1() if first is None else first),
        "r2": datasets.Input(
            "r2", forms.build(second_form), round2() if second is None else second
        ),
    }
    return datasets.run(d, given)


def test_two_rounds_by_hand():
    first, second = round1(), round2()
    built = build(first=first, second=second)
    assert built.problems == []
    assert [r["hh_id"] for r in built.rows] == [
        *("HH001", "HH002", "HH003", "HH004", "HH005"),
        *("HH001", "HH002", "HH006", "HH008"),
    ]
    by_round = Counter((r["_round"], r["water_source"]) for r in built.rows)
    assert by_round == {
        ("main", "borehole"): 2,
        ("main", "river"): 1,
        ("main", "tap"): 1,
        ("main", "well"): 1,
        ("r2", "borehole"): 1,
        ("r2", "tap"): 1,
        ("r2", "rain"): 1,
        ("r2", "piped"): 1,
    }
    hh002 = [r for r in built.rows if r["hh_id"] == "HH002" and r["_round"] == "r2"]
    assert [(r["water_source"], r["hh_size"]) for r in hh002] == [("tap", 7)]
    assert len({r["_row"] for r in built.rows}) == 9  # both rounds have _ids 1..5
    # The cached rows are shared: never changed.
    assert first == round1() and second == round2()

    f = built.form
    assert f.questions["water_source"].choices == {
        "borehole": "Borehole",
        "river": "River",
        "tap": "Tap",
        "rain": "Rain",
    }
    assert list(f.questions["region"].choices) == ["north", "south", "east"]
    assert f.questions["_round"].choices == {"main": "Round 1", "r2": "Round 2"}
    assert "hh_code" not in f.questions and "water/q_source" not in f.questions

    report = built.report
    assert (report["rows"], report["inputs"]) == (9, {"main": 5, "r2": 5})
    assert report["missing_fields"] == {"main": ["test"]}
    steps = {s["op"]: s for s in report["steps"]}
    assert steps["recode"]["uncovered"] == [{"value": "well", "count": 1}]
    assert steps["where"]["dropped"] == 1
    assert (steps["dedupe"]["removed"], steps["dedupe"]["keys_repeated"]) == (1, 1)


def _spec(**extra):
    widgets = [
        {"id": "src", "type": "bar", "field": "water_source", "by": "_round"},
        {"id": "size", "type": "kpi", "measure": {"op": "mean", "field": "hh_size"}},
        {"id": "n", "type": "kpi"},
    ]
    return specs.parse(
        {
            "dataset": "rounds",
            "datasets": [ROUNDS],
            "filters": [{"id": "f1", "field": "region", "kind": "select"}],
            "pages": [{"id": "p", "rows": [{"widgets": widgets}]}],
            **extra,
        }
    )


def test_the_engine_reads_a_dataset():
    built, spec = build(), _spec()
    by_id = {w.id: w for w in spec.widgets()}

    def compute(w, **filters):
        return engine.compute(by_id[w], built.rows, spec, built.form, filters or None)

    bar = compute("src")
    groups = {
        c["name"]: {s["name"]: s["count"] for s in c["segments"] if s["count"]}
        for c in bar["categories"]
    }
    assert groups["borehole"] == {"main": 2, "r2": 1}
    assert groups["well"] == {"main": 1} and groups["piped"] == {"r2": 1}
    # A code only one round used is a 0 in the other round, not a hidden value.
    well = next(c for c in bar["categories"] if c["name"] == "well")
    assert [(x["name"], x["count"], x["pct"]) for x in well["segments"]] == [
        ("main", 1, 20.0),
        ("r2", 0, 0.0),
    ]
    assert compute("size")["value"] == pytest.approx(38 / 9, abs=0.05)
    assert compute("n")["value"] == 9
    assert compute("n", f1=["north"])["value"] == 4


def test_problems_name_the_step_and_the_dataset():
    bad = {
        **ROUNDS,
        "from": [
            {"source": "main", "steps": [{"op": "rename", "fields": {"nope": "x"}}]},
            {"source": "r2", "steps": [{"op": "cast", "field": "hh_size", "to": "text"}]},
        ],
        "steps": [{"op": "recode", "field": "hh_size", "map": {"1": "one"}}],
    }
    problems = build(bad).problems
    assert "dataset rounds, input main, step 1 (rename): 'nope' isn't in the data" in problems[0]
    assert any("'hh_size' is text here but integer in main" in p for p in problems)
    spec = _spec()
    raw = spec.dump()
    raw["pages"][0]["rows"][0]["widgets"].append({"id": "x", "type": "bar", "field": "hh_code"})
    _, forms_by = datasets.check(
        specs.parse(raw),
        ["main", "r2"],
        {"main": forms.build(ROUND1), "r2": forms.build(ROUND2)},
    )
    found = specs.check(specs.parse(raw), None, None, forms_by)
    assert found == ["widget x: 'hh_code' isn't in dataset 'rounds'."]


@pytest.mark.parametrize(
    "raw,message",
    [
        ({"dataset": "nope"}, "there is no dataset 'nope'"),
        ({"datasets": [ROUNDS, ROUNDS]}, "dataset ids must be unique"),
        (
            {"datasets": [{"id": "x", "from": [{"source": "a"}, {"source": "a"}]}]},
            "reads a source twice",
        ),
        (
            {"datasets": [{"id": "x", "from": [{"source": "a"}], "steps": [{"op": "explode"}]}]},
            "op",
        ),
        (
            {
                "datasets": [{"id": "main", "from": [{"source": "a"}]}],
                "calculated": [{"id": "c", "kind": "count_selected", "field": "x"}],
            },
            "put its calculated fields in it",
        ),
    ],
)
def test_refused(raw, message):
    with pytest.raises(ValidationError, match=message):
        specs.parse({"pages": [{"id": "p"}], **raw})


def _same_through_a_dataset(spec_raw, form, data, boundaries=None):
    """Every widget of a spec computed on main, then through an explicit dataset of
    the same source with no steps: the payloads are identical."""
    spec = specs.parse(spec_raw)
    raw = spec.dump()
    raw["datasets"] = [
        {"id": "all", "from": [{"source": "p"}], "calculated": raw.pop("calculated", [])}
    ]
    raw["dataset"] = "all"
    through = specs.parse(raw)
    from kobo_dash import calc

    main_form = calc.form(spec, form)
    main_rows = calc.rows(spec, main_form, data)
    built = datasets.run(through.datasets[0], {"p": datasets.Input("p", form, data)})
    assert built.problems == []
    for w in spec.widgets():
        if w.type == "custom":
            continue
        one = engine.compute(w, main_rows, spec, main_form)
        other = engine.compute(through.widget(w.id), built.rows, through, built.form)
        assert one == other, w.id


def test_old_specs_compute_the_same_through_a_dataset():
    _same_through_a_dataset(GOOD, forms.build(sample.CONTENT), sample.rows())
    _same_through_a_dataset(sample2.SPEC, forms.build(sample2.CONTENT), sample2.rows())


# -- through the owner API, on two polled projects -----------------------------------


@pytest.fixture
async def rounds(kobo):
    views.clear_caches()
    kobo.load(ROUND1, round1())
    second = kobo.another(UID2)
    second.load(ROUND2, round2())
    second.owner = "alice"
    second.perms = {"bob": ["manage_asset"], "bob_dash": ["view_asset", "view_submissions"]}
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    return d.slug, pid


async def _call(client, method, path, **kw):
    return await client.request(method, path, headers=bearer(sign(**BOB)), **kw)


async def test_rounds_through_the_api(client, rounds):
    slug, main_pid = rounds
    added = await test_sources.add(client, slug, alias="r2")
    assert added.status_code == 201, added.text
    for pid in (main_pid, (await test_sources.project_of(UID2)).id):
        assert (await poller.poll(pid)).status == "ok"

    preview = await _call(
        client, "POST", f"/api/dashboards/{slug}/datasets/preview", json={"dataset": ROUNDS}
    )
    assert preview.status_code == 200, preview.text
    got = preview.json()
    assert (got["rows"], got["problems"]) == (9, [])
    fields = {x["field"]: x for x in got["fields"]}
    assert fields["_round"]["choices"] == {"main": "Round 1", "r2": "Round 2"}
    assert got["report"]["missing_fields"] == {"main": ["test"]}

    widgets = [
        {"id": "src", "type": "bar", "field": "water_source", "by": "_round"},
        {"id": "n", "type": "kpi"},
        {"id": "raw", "type": "kpi", "dataset": "main"},
    ]
    spec = {
        "dataset": "rounds",
        "datasets": [ROUNDS],
        "filters": [
            {"id": "f1", "field": "region", "kind": "select", "also": {"main": "region"}},
            {"id": "f2", "field": "hh_size", "kind": "number_range", "dataset": "main"},
        ],
        "pages": [{"id": "p", "rows": [{"widgets": widgets}]}],
    }
    saved = await _call(client, "PUT", f"/api/dashboards/{slug}/spec", json={"spec": spec})
    assert saved.status_code == 200, saved.text
    assert saved.json()["problems"] == []

    page = (await _call(client, "GET", f"/api/dashboards/{slug}/widgets")).json()
    by_id = {w["id"]: w for row in page["rows"] for w in row}
    assert (by_id["n"]["value"], by_id["raw"]["value"]) == (9, 5)
    assert by_id["n"]["not_filtered"] == ["f2"] and "not_filtered" not in by_id["raw"]
    choices = {f["id"]: [c["name"] for c in f.get("choices", [])] for f in page["filters"]}
    assert choices["f1"] == ["north", "south", "east"]

    north = await _call(
        client, "GET", f"/api/dashboards/{slug}/widgets", params={"filters": '{"f1": ["north"]}'}
    )
    by_id = {w["id"]: w for row in north.json()["rows"] for w in row}
    assert (by_id["n"]["value"], by_id["raw"]["value"]) == (4, 3)

    details = (await _call(client, "GET", f"/api/dashboards/{slug}")).json()
    assert details["problems"] == []
    [report] = details["datasets"]
    assert report["id"] == "rounds" and report["report"]["rows"] == 9


async def test_preview_refusals(client, rounds):
    slug, _ = rounds
    bad = await _call(
        client,
        "POST",
        f"/api/dashboards/{slug}/datasets/preview",
        json={"dataset": {"id": "x", "from": []}},
    )
    assert bad.status_code == 400 and bad.json()["problems"]
    unread = await _call(
        client,
        "POST",
        f"/api/dashboards/{slug}/datasets/preview",
        json={"dataset": {"id": "x", "from": [{"source": "main"}]}},
    )
    assert unread.status_code == 409  # the project hasn't been polled yet


def test_the_other_steps():
    """cast, coalesce, set, choices, keep and drop, and a calculated field, on round 2:
    hh_size as text then back to a number ("x" can't be read), the ids coalesced."""
    second = round2()
    second[0]["hh_size"] = "x"
    second[1]["visit"] = "01/03/2026"
    second[2]["visit"] = "2026-03-05"
    second[3]["visit"] = "5 March"
    definition = {
        "id": "r2only",
        "from": [{"source": "r2"}],
        "steps": [
            {"op": "coalesce", "field": "key", "from": ["nothing", "hh_id"]},
            {"op": "set", "field": "site", "value": "Camp A", "label": "Camp A (east)"},
            {"op": "cast", "field": "hh_size", "to": "number"},
            {"op": "cast", "field": "visit", "to": "date", "format": "dd/mm/yyyy"},
            {"op": "cast", "field": "test", "to": "text"},
            {"op": "cast", "field": "key", "to": "select_one"},
            {"op": "choices", "field": "region", "order": ["east"], "labels": {"east": "Far east"}},
            {"op": "normalize", "fields": ["hh_id"], "remove": "-hH", "strip_leading_zeros": True},
            {"op": "drop", "fields": ["water_source"]},
        ],
        "calculated": [
            {"id": "big", "kind": "bands", "field": "hh_size",
             "bands": [{"label": "Small", "max": 4}, {"label": "Large", "min": 4}]},
        ],
    }  # fmt: skip
    built = build(definition, second=second, second_form=WITH_VISIT)
    assert built.problems == []
    rows = {r["_id"]: r for r in built.rows}
    assert "hh_size" not in rows[1] and rows[2]["hh_size"] == 6
    assert [rows[i].get("visit") for i in (2, 3, 4)] == ["2026-03-01", "2026-03-05", None]
    assert {r["site"] for r in built.rows} == {"Camp A"}
    assert [rows[i]["hh_id"] for i in (1, 6)] == ["1", "8"]
    assert rows[5]["test"] == "yes" and rows[1]["key"] == "HH001"
    assert [rows[i].get("calc:big") for i in (1, 2, 4)] == [None, "2", "1"]
    f = built.form
    assert "water_source" not in f.questions
    assert list(f.questions["region"].choices.items())[0] == ("east", "Far east")
    assert f.questions["site"].choices == {"Camp A": "Camp A (east)"}
    assert list(f.questions["key"].choices) == ["HH001", "HH002", "HH006", "HH007", "hh-008"]
    assert (f.questions["hh_size"].kind, f.questions["visit"].kind) == ("number", "date")
    casts = [s for s in built.report["steps"] if s["op"] == "cast"]
    assert (casts[0]["unread_rows"], casts[0]["unread"]) == (1, [{"value": "x", "count": 1}])
    assert casts[1]["unread"] == [{"value": "5 March", "count": 1}]
    # In another language, the form comes without rows, and the learned choices hold.
    again = datasets.run(
        specs.DatasetDef.model_validate(definition),
        {"r2": datasets.Input("r2", forms.build(WITH_VISIT), None)},
        learned=built.learned,
    )
    assert list(again.form.questions["key"].choices) == list(f.questions["key"].choices)
    keep = {"id": "k", "from": [{"source": "r2"}], "steps": [{"op": "keep", "fields": ["hh_id"]}]}
    kept = build(keep).form.questions
    assert [x for x in kept if not x.startswith("_")] == ["hh_id"]


def test_report_lines():
    lines = datasets.report_lines(build().report)
    assert lines == [
        "Rows per input: main 5, r2 5.",
        "Not in main: test.",
        "water_source: 1 answer the recode didn't cover: well (1).",
        "1 row left out by a condition.",
        "1 duplicate row merged (1 key seen more than once).",
    ]
    assert datasets.report_lines(None) == []
