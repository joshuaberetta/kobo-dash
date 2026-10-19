"""plans/datasets-plan.md step 3's acceptance, live on kf: two throwaway projects joined
on a household id typed differently in each ("HH-01" / "hh01", "hh02" / "HH 02"),
and the households' members read from a repeat group and rolled up.

    set -a; source ../kobo-mcp/.dev.vars; set +a
    uv run pytest -m live tests/live/test_live_joins.py

kobo-mcp's scripts/dash_fixture.py `setup-linked` makes the projects (households with
a members repeat: ages 3 and 40, then 70; a registry: targeted yes, then no) and
shares them view-only with KOBO_TOKEN_3's account; both are deleted at the end.
"""

import os

import pytest

from kobo_dash import assertions, credentials, dashboards, db, owners, poller, views
from kobo_dash.models import OK
from tests.live.test_live_poll import KF, fixture

pytestmark = pytest.mark.live

CLEAN = {"op": "normalize", "case": "upper", "remove": " -"}
DATASETS = [
    {"id": "registry", "from": [{"source": "reg"}], "steps": [{**CLEAN, "fields": ["household"]}]},
    {"id": "members", "from": [{"source": "main", "repeat": "members"}]},
    {
        "id": "households",
        "from": [{"source": "main"}],
        "steps": [
            {**CLEAN, "fields": ["hh_id"]},
            {
                "op": "lookup",
                "dataset": "registry",
                "as": "reg",
                "on": [{"field": "hh_id", "other": "household"}],
                "fields": ["target"],
            },
            {
                "op": "rollup",
                "dataset": "members",
                "as": "m",
                "on": [{"field": "_row", "other": "_parent"}],
                "measures": [
                    {"id": "size", "op": "count"},
                    {
                        "id": "under5",
                        "op": "count",
                        "where": [{"field": "members/age", "op": "lt", "value": 5}],
                    },
                ],
            },
        ],
    },
]


@pytest.fixture
def linked():
    for name in ("KOBO_TOKEN", "KOBO_TOKEN_3"):
        if not os.environ.get(name):
            pytest.skip(f"{name} is not set")
    if os.environ.get("KOBO_BASE_URL", KF).rstrip("/") != KF:
        pytest.skip("the live test runs on kf")
    made = fixture("setup-linked")
    try:
        yield made
    finally:
        for key in ("households", "registry"):
            fixture("teardown", made[key])


async def test_live_joins(linked):
    async with db.session() as s:
        owner = await owners.upsert(s, assertions.Caller(KF, linked["owner"], {}))
        await credentials.save(s, owner, os.environ["KOBO_TOKEN_3"])
        d = await dashboards.create(s, owner, linked["households"], "Live joins test")
        await dashboards.add_source(s, d, owner, linked["registry"], "reg")
        pids = [x.project_id for x in d.sources]
    for pid in pids:
        result = await poller.poll(pid)
        assert result.status == OK, result.error

    spec = {"dataset": "households", "datasets": DATASETS, "pages": [{"id": "p"}]}
    async with db.session() as s:
        d = await s.get(dashboards.Dashboard, d.id)
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
        got = await views.data(s, d, (await views.current_spec(s, d))[0], None)
    assert all("hh_id" in r for r in got.rows["households"]), [
        sorted(r) for r in got.rows["households"]
    ]
    rows = {r["hh_id"]: r for r in got.rows["households"]}
    assert {k: (r.get("reg:target"), r["m:size"], r["m:under5"]) for k, r in rows.items()} == {
        "HH01": ("yes", 2, 1),
        "HH02": ("no", 1, 0),
    }
    lookup = next(x for x in got.reports["households"]["steps"] if x["op"] == "lookup")
    assert (lookup["matched_pct"], lookup["unused"]) == (100.0, 0)
    assert sorted(r["members/age"] for r in got.rows["members"]) == ["3", "40", "70"]
