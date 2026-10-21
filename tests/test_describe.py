"""describe.py (plans/datasets-plan.md step 5): what the agent reads before combining
sources. On tests/sample_households.py, and on two small forms with an ambiguous
label and similar choice lists."""

from kobo_dash import describe, poller
from kobo_dash import form as forms
from tests import helpers, test_sources
from tests.conftest import sign
from tests.sample_households import HOUSEHOLDS, REGISTRY, households, registry
from tests.test_api import bearer


def _sources():
    return [
        describe.Source("main", "project", "Households", forms.build(HOUSEHOLDS), households()),
        describe.Source("reg", "project", "Registry", forms.build(REGISTRY), registry()),
    ]


def test_fields_keys_and_repeats():
    got = describe.describe(_sources())
    main, reg = got["sources"]
    assert [f["field"] for f in main["fields"]] == ["hh_id", "district"]
    assert main["repeats"] == [
        {
            "repeat": "members",
            "fields": ["members/name", "members/age", "members/sex"],
            "entries": 7,
        }
    ]
    assert [k["field"] for k in main["keys"]] == ["hh_id"]
    assert "unique by chance" in main["keys"][0]["caution"]  # 5 rows
    # HH04 is registered twice: the registry's ids aren't a key.
    assert reg["keys"] == []
    district = main["fields"][1]
    assert district["choices"] == {"d1": "District 1", "d2": "District 2"}
    assert district["answered_pct"] == 100.0


def test_how_households_link_to_the_registry():
    [pair] = describe.describe(_sources())["pairs"]
    alignment = pair["alignment"]
    assert [(p["a"], p["b"], p["reason"]) for p in alignment["pairs"]] == [
        ("hh_id", "household", "same label")
    ]
    assert alignment["only_a"] == ["district"] and alignment["only_b"] == ["village", "target"]
    [link] = pair["links"]
    assert {k: link[k] for k in ("a", "b", "a_unique", "b_unique")} == {
        "a": "hh_id",
        "b": "household",
        "a_unique": True,
        "b_unique": False,
    }
    # After the normalize: HH01, HH02 and HH04 match; HH03 and HH05 are only in the
    # households, HH09 only in the registry. As written, nothing does.
    assert (link["a_found_in_b_pct"], link["b_found_in_a_pct"]) == (60.0, 75.0)
    assert link["a_unmatched_samples"] == ["HH03", "HH05"]
    assert link["b_unmatched_samples"] == ["HH09"]
    assert link["as_written_match_pct"] == 0.0


def _form(*questions, choices=()):
    return forms.build(
        {
            "survey": [
                {"type": t, "name": n, "$xpath": n, "label": [label], **extra}
                for t, n, label, extra in questions
            ],
            "choices": [{"list_name": ln, "name": n, "label": [label]} for ln, n, label in choices],
            "translations": [None],
        }
    )


def test_ambiguous_labels_and_similar_choices():
    a = _form(
        ("integer", "q_age", "Age", {}),
        ("select_one", "src", "Main water source", {"select_from_list_name": "w"}),
        choices=[("w", "pump", "Hand pump"), ("w", "river", "River"), ("w", "tap", "Tap")],
    )
    b = _form(
        ("integer", "age_head", "Age", {}),
        ("integer", "age_spouse", "age", {}),
        ("select_one", "water", "Water", {"select_from_list_name": "w"}),
        choices=[("w", "handpump", "Hand pump"), ("w", "river", "River"), ("w", "tap", "Tap")],
    )
    got = describe.align(
        describe.Source("a", "project", None, a, None),
        describe.Source("b", "project", None, b, None),
    )
    by_a = {}
    for p in got["pairs"]:
        by_a.setdefault(p["a"], []).append(p)
    assert [(p["b"], p["reason"], p.get("ambiguous")) for p in by_a["q_age"]] == [
        ("age_head", "same label", True),
        ("age_spouse", "same label", True),
    ]
    [water] = by_a["src"]
    assert (water["b"], water["reason"], water["choices_shared_pct"]) == (
        "water",
        "similar choices",
        100,
    )
    assert (water["only_a"], water["only_b"]) == (["pump"], ["handpump"])


async def test_through_the_api(client, kobo):
    kobo.load(HOUSEHOLDS, households())
    reg = kobo.another(test_sources.UID2)
    reg.load(REGISTRY, registry())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    assert (await test_sources.add(client, d.slug, alias="reg")).status_code == 201
    for p in (pid, (await test_sources.project_of(test_sources.UID2)).id):
        await poller.poll(p)
    resp = await client.get(
        f"/api/dashboards/{d.slug}/sources", headers=bearer(sign(**test_sources.BOB))
    )
    assert resp.status_code == 200, resp.text
    got = resp.json()
    assert [x["alias"] for x in got["sources"]] == ["main", "reg"]
    assert got["pairs"][0]["links"][0]["a_found_in_b_pct"] == 60.0
    assert got["links_assume"] == describe.NORMALIZE
