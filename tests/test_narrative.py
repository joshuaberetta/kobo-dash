"""Narratives (narrative.py, secondary-evidence-plan.md step 2): placeholder values on
tests/sample.py, worked out by hand, and each check passing and failing.

By hand, from sample.py's table:
- g/sport answered by 9 (row 6 has none): swim 5 (55.6%), golf 2 (22.2%), tennis 2
  (22.2%). Most common: swim, then golf and tennis tied, golf first in the form.
- By region: north (1 3 5 7 9) answered 5, swim 3 (60.0%); south (2 4 6 8 10) answered 4
  (row 6 has no sport), swim 2 (50.0%).
- hours: 2 5 1 3 4 2 10 3 are numbers (row 6 empty, row 9 "x"): n 8, mean 3.75.
- region on a choropleth: north 5 (50.0%), south 5 (50.0%).
"""

import pytest

from kobo_dash import evidence, narrative, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from tests import helpers
from tests.conftest import sign
from tests.sample import CONTENT, rows
from tests.test_api import bearer
from tests.test_evidence import HNO, PIN

FORM = forms.build(CONTENT)
ROWS = rows()
# By dataset, as views.data gives them: here only the implicit main.
BY_ROWS, BY_FORMS = {specs.MAIN: ROWS}, {specs.MAIN: FORM}


def make(body, values=(), extra=(), **spec_keys):
    widgets = [
        {"id": "total", "type": "kpi", "measure": {"op": "count"}},
        {"id": "hours", "type": "kpi", "measure": {"op": "mean", "field": "hours"}},
        {"id": "sport", "type": "bar", "field": "g/sport", "options": {"top": 1}},
        {"id": "by_region", "type": "bar", "field": "g/sport", "by": "region"},
        {"id": "areas", "type": "choropleth", "field": "region", "boundary": "regions"},
        {"id": "note", "type": "text", "markdown": "Hello"},
        *extra,
        {"id": "n1", "type": "narrative", "body": body, "values": list(values)},
    ]
    return specs.parse(
        {"pages": [{"id": "p1", "rows": [{"widgets": widgets[i : i + 6]} for i in (0, 6)]}]}
        | spec_keys
    )


def values(spec):
    n = spec.widget("n1")
    return {k: v["value"] for k, v in narrative.resolve(n, BY_ROWS, spec, BY_FORMS, None).items()}


# -- placeholder values ----------------------------------------------------------------


def test_widget_placeholders_by_hand():
    body = (
        "{{total.n}} {{total.value}} {{hours.value}} {{hours.n}} {{sport.n}} {{sport.pct:swim}} "
        "{{sport.count:tennis}} {{sport.top1.label}} {{sport.top1.pct}} {{sport.top2.label}} "
        "{{sport.top3.count}} {{by_region.group:north.n}} {{by_region.group:north.pct:swim}} "
        "{{by_region.group:south.count:swim}} {{areas.area:north.count}} {{areas.area:south.pct}}"
    )
    assert values(make(body)) == {
        "total.n": 10,
        "total.value": 10,
        "hours.value": 3.75,
        "hours.n": 8,
        "sport.n": 9,
        # The bar shows only its top answer; a placeholder can still name any of them.
        "sport.pct:swim": 55.6,
        "sport.count:tennis": 2,
        "sport.top1.label": "Swimming",
        "sport.top1.pct": 55.6,
        "sport.top2.label": "Golf",
        "sport.top3.count": 2,
        "by_region.group:north.n": 5,
        "by_region.group:north.pct:swim": 60.0,
        "by_region.group:south.count:swim": 2,
        "areas.area:north.count": 5,
        "areas.area:south.pct": 50.0,
    }


def test_own_values_and_their_min_n():
    north_swim = {
        "id": "north_swim",
        "measure": {"op": "pct_of_respondents", "field": "g/sport", "value": "swim"},
        "where": [{"field": "region", "op": "eq", "value": "north"}],
    }
    spec = make("{{v.north_swim}} of {{v.north_swim.n}}", [north_swim])
    assert values(spec) == {"v.north_swim": 60.0, "v.north_swim.n": 5}
    hidden = make("{{v.north_swim}}", [north_swim], min_n=6)
    assert values(hidden) == {"v.north_swim": None}


def test_values_are_over_base_not_filters():
    spec = make(
        "{{sport.n}} {{sport.pct:swim}}", base=[{"field": "region", "op": "eq", "value": "north"}]
    )
    assert values(spec) == {"sport.n": 5, "sport.pct:swim": 60.0}
    # The payload has no filters to take: a narrative describes all the data.
    f = [{"id": "f1", "field": "region", "kind": "select"}]
    spec = make("{{sport.n}}", filters=f)
    got = narrative.payload(spec.widget("n1"), BY_ROWS, spec, BY_FORMS, None)
    assert got["values"]["sport.n"]["value"] == 9 and got["describes"] == "all"
    assert got["responses"] == 10


def test_payload_in_a_language():
    spec = make({"en": "{{sport.top1.label}} [[a_key]]", "es": "{{sport.top1.label}} [[a_key]]"})
    es = forms.build(CONTENT, "es")
    got = narrative.payload(spec.widget("n1"), BY_ROWS, spec, {specs.MAIN: es}, es.language)
    assert got["body"].startswith("{{sport.top1.label}}") and got["cites"] == ["a_key"]
    assert got["values"]["sport.top1.label"]["value"] == "Natación"


# -- checks against the spec and form -----------------------------------------------------


@pytest.mark.parametrize(
    ("path", "says"),
    [
        ("nope.n", "there is no widget 'nope'"),
        ("sport.value", "only a kpi has a .value"),
        ("total.pct:swim", "only a bar, donut or tiles"),
        ("sport.pct:cricket", "'cricket' isn't a choice of 'g/sport'"),
        ("sport.group:north.n", "only a bar with `by`"),
        ("by_region.group:east.n", "'east' isn't a choice of 'region'"),
        ("sport.top4.label", "top1 to top3"),
        ("sport.area:north.count", "only a choropleth"),
        ("note.n", "a text widget has no numbers"),
        ("v.ghost", "no value 'ghost'"),
        ("v.ghost.mean", "isn't a value placeholder"),
        ("sport.mean", "isn't a placeholder"),
        ("", "isn't a placeholder"),
    ],
)
def test_bad_placeholders(path, says):
    problems = specs.check(make("{{" + path + "}} text"), FORM)
    assert any(says in p and p.startswith("widget n1") for p in problems), problems


def test_good_placeholders_have_no_problems():
    body = (
        "{{sport.pct:swim}}, {{by_region.group:south.pct:golf}}, {{hours.value}}, "
        "{{areas.area:x.count}}"
    )
    assert specs.check(make(body), FORM) == []


def test_every_language_carries_the_same_tokens():
    spec = make(
        {
            "English (en)": "{{sport.pct:swim}} swim [[hno_wash_pin]].",
            "Español (es)": "{{sport.pct:swim}} nada.",
        }
    )
    (problem,) = specs.check(spec, FORM)
    assert problem.startswith("widget n1 (Español (es))") and "lacks [[hno_wash_pin]]" in problem
    assert specs.check(make({"en": "{{sport.n}}", "es": "{{sport.n}}"}), FORM) == []


def test_bad_citation_keys_and_narratives_in_custom_frames():
    assert any("isn't a finding key" in p for p in specs.check(make("x [[Not A Key]]"), FORM))
    with pytest.raises(ValueError, match="can't use narratives"):
        make("x", extra=[{"id": "c", "type": "custom", "html": "<p>", "uses": ["n1"]}])
    with pytest.raises(ValueError, match="needs a body"):
        make({"en": " "})


# -- checks against the evidence library ----------------------------------------------


def library(**changes):
    f = evidence.FindingIn.model_validate(PIN)
    row = {
        "key": f.key,
        "claim": f.claim,
        "quote": f.quote,
        "value": f.value,
        "citable": True,
        **changes,
    }
    return {f.key: row}


def check_ev(body, lib=None):
    return narrative.check_evidence(make(body), library() if lib is None else lib)


def test_backed_numbers_pass():
    ok = [
        "{{sport.pct:swim}} of respondents swim. "
        "OCHA counts 4.1 million people in need [[hno_wash_pin]].",
        "OCHA counts 4.1 million people in need. [[hno_wash_pin]]",  # cited after the stop
        "Se estima que 4,1 millones necesitan asistencia [[hno_wash_pin]].",
        "In 2026, {{sport.n}} people answered.",
        "1. A list item with {{sport.n}}.\n2. Another one, [a link](https://x.org/2026/4).",
    ]
    for body in ok:
        assert check_ev(body) == [], body


def test_unbacked_numbers_are_problems():
    (p,) = check_ev("55.6% of respondents swim.")
    assert p.startswith("widget n1: '55.6' isn't from a placeholder or a finding")
    # A finding's figure in a sentence that doesn't cite it.
    (p,) = check_ev("4.1 million need help. Water is short [[hno_wash_pin]].")
    assert "'4.1 million'" in p
    # A rounded figure, even with the citation.
    (p,) = check_ev("About 4 million need help [[hno_wash_pin]].")
    assert "'4 million'" in p
    # In each language.
    probs = check_ev({"en": "9 answered.", "es": "{{sport.n}} respondieron."})
    assert probs == [
        "widget n1 (en): '9' isn't from a placeholder or a finding cited in its sentence. "
        "Write the survey's numbers as {{…}} placeholders, and cite a source's figures with "
        "[[finding]] in the same sentence."
    ]


def test_citations_must_be_in_the_library_and_citable():
    (p,) = check_ev("Water is short [[nope]].")
    assert "[[nope]] isn't in the evidence library" in p
    (p,) = check_ev("Water is short [[hno_wash_pin]].", library(citable=False))
    assert "[[hno_wash_pin]] is archived" in p


def test_sentences():
    assert narrative.sentences("One. [[a]] Two!\nThree [[b]].  [[c]][[d]]") == [
        "One. [[a]]",
        "Two!",
        "Three [[b]]. [[c]][[d]]",
    ]


# -- through the API ------------------------------------------------------------------

BOB = {"usr": "bob", "sub": "kf.kobotoolbox.org/bob"}
STORY = {
    "id": "n1",
    "type": "narrative",
    "kind": "synthesis",
    "body": "{{sport.pct:swim}} of respondents swim ({{sport.n}} answered). Nationally, "
    "4.1 million people need WASH assistance [[hno_wash_pin]]. 12 more said so.",
}
SPEC = {
    "title": "Sports",
    "pages": [
        {
            "id": "p1",
            "rows": [
                {"widgets": [{"id": "sport", "type": "bar", "field": "g/sport"}]},
                {"widgets": [STORY]},
            ],
        }
    ],
}


@pytest.fixture
async def dash(kobo):
    from kobo_dash import poller

    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    return d.slug


async def test_through_the_api(client, dash):
    slug = dash
    h = bearer(sign(**BOB))
    resp = await client.put(f"/api/dashboards/{slug}/spec", json={"spec": SPEC}, headers=h)
    assert resp.status_code == 200, resp.text
    problems = resp.json()["problems"]
    assert any("[[hno_wash_pin]] isn't in the evidence library" in p for p in problems)
    assert any("'12' isn't from a placeholder" in p for p in problems)

    saved = await client.put(
        "/api/evidence", json={"sources": [HNO], "findings": [PIN]}, headers=bearer(sign(**BOB))
    )
    assert saved.status_code == 200, saved.text
    got = (await client.get(f"/api/dashboards/{slug}", headers=bearer(sign(**BOB)))).json()
    assert [p for p in got["problems"] if "evidence library" in p] == []
    assert any("'12'" in p for p in got["problems"])

    # The owner's view of the page has the draft, with its values and citations.
    page = (await client.get(f"/api/dashboards/{slug}/widgets", headers=bearer(sign(**BOB)))).json()
    story = page["rows"][1][0]
    assert story["type"] == "narrative" and story["draft"] is True
    assert story["values"]["sport.pct:swim"]["value"] == 55.6
    (cite,) = story["citations"]
    assert cite["n"] == 1 and cite["key"] == "hno_wash_pin" and cite["locator"] == "p. 34"
    assert cite["source"]["org"] == "OCHA" and cite["claim"] == PIN["claim"]["en"]

    # Viewers never get a draft.
    from sqlalchemy import select

    from kobo_dash import access, db
    from kobo_dash.models import Dashboard

    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        await access.set_access(s, d, "public")
    public = (await client.get(f"/api/d/{slug}/page")).json()
    assert [[w["type"] for w in r] for r in public["rows"]] == [["bar"]]

    # The agent's context: placeholders with values, the narrative, the library.
    ctx = await client.get(f"/api/dashboards/{slug}/narrative-context", headers=bearer(sign(**BOB)))
    assert ctx.status_code == 200, ctx.text
    body = ctx.json()
    (w,) = body["widgets"]
    assert w["id"] == "sport" and w["placeholders"]["sport.pct:swim"] == {
        "value": 55.6,
        "kind": "pct",
        "label": "Swimming",
        "n": 9,
    }
    assert w["placeholders"]["sport.top1.label"]["value"] == "Swimming"
    (story,) = body["narratives"]
    assert story["placeholders"]["sport.n"]["value"] == 9
    assert any("'12'" in p for p in body["problems"])
    assert body["evidence"]["findings"][0]["key"] == "hno_wash_pin"
    assert "{{v.<id>}}" in body["help"]


async def test_context_needs_a_layout_and_the_owner(client, dash):
    slug = dash
    resp = await client.get(
        f"/api/dashboards/{slug}/narrative-context", headers=bearer(sign(**BOB))
    )
    assert resp.status_code == 409
    resp = await client.get(f"/api/dashboards/{slug}/narrative-context", headers=bearer(sign()))
    assert resp.status_code == 404


async def test_values_and_placeholders_on_another_dataset(client, dash):
    """With datasets (datasets-plan.md): a widget on a defined dataset gives its
    placeholders from that dataset, and a narrative value reads the dataset it names."""
    slug = dash
    north = {
        "id": "north",
        "from": [{"source": "main"}],
        "steps": [
            {"op": "where", "conditions": [{"field": "region", "op": "eq", "value": "north"}]}
        ],
    }
    story = {
        "id": "n1",
        "type": "narrative",
        "values": [
            {
                "id": "golf_north",
                "dataset": "north",
                "measure": {"op": "pct_of_respondents", "field": "g/sport", "value": "golf"},
            }
        ],
        "body": "{{nsport.pct:swim}} of {{nsport.n}} in the north swim, and {{v.golf_north}} golf.",
    }
    spec = {
        "datasets": [north],
        "pages": [
            {
                "id": "p1",
                "rows": [
                    {
                        "widgets": [
                            {"id": "nsport", "type": "bar", "field": "g/sport", "dataset": "north"}
                        ]
                    },
                    {"widgets": [story]},
                ],
            }
        ],
    }
    resp = await client.put(
        f"/api/dashboards/{slug}/spec", json={"spec": spec}, headers=bearer(sign(**BOB))
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["problems"] == []
    page = (await client.get(f"/api/dashboards/{slug}/widgets", headers=bearer(sign(**BOB)))).json()
    values = {k: v["value"] for k, v in page["rows"][1][0]["values"].items()}
    # North: rows 1 3 5 7 9; sport swim swim swim golf tennis.
    assert values == {"nsport.pct:swim": 60.0, "nsport.n": 5, "v.golf_north": 20.0}


def test_paths_on_a_dataset_not_known_yet_are_not_checked():
    """A narrative on a widget whose dataset's form isn't known yet (its project not
    read): its choices can't be checked, and the check doesn't fail on it."""
    spec = specs.parse(
        {
            "schema": 1,
            "pages": [
                {
                    "id": "p",
                    "rows": [
                        {"widgets": [{"id": "s", "type": "bar", "field": "g/sport"}]},
                        {
                            "widgets": [
                                {"id": "n", "type": "narrative", "body": "{{s.pct:swim}} swim."}
                            ]
                        },
                    ],
                }
            ],
        }
    )
    assert narrative.check(spec, {}) == []
