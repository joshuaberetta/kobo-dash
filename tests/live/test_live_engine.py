"""Step 3's acceptance, live on kf: on the same throwaway project, the engine's numbers
match kobo-mcp's summarize_submissions (what the agent sees), and the hand-computed
values.

    set -a; source ../kobo-mcp/.dev.vars; set +a
    uv run pytest -m live tests/live/test_live_engine.py
"""

import os

import pytest

from kobo_dash import assertions, credentials, dashboards, db, owners, poller, views
from tests.live.test_live_poll import KF, fixture, project  # noqa: F401 (fixture)

pytestmark = pytest.mark.live

SPEC = {
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {
                            "id": "sport",
                            "type": "bar",
                            "field": "sport",
                            "options": {"top": None, "sort": "form"},
                        },
                        {"id": "mean", "type": "kpi", "measure": {"op": "mean", "field": "hours"}},
                        {
                            "id": "median",
                            "type": "kpi",
                            "measure": {"op": "median", "field": "hours"},
                        },
                        {"id": "min", "type": "kpi", "measure": {"op": "min", "field": "hours"}},
                        {"id": "max", "type": "kpi", "measure": {"op": "max", "field": "hours"}},
                    ]
                }
            ],
        }
    ],
}


async def test_engine_matches_summarize_submissions(project):  # noqa: F811
    uid = project["uid"]
    # setup made swim/1 and golf/2; add four more: 6 rows, hours 1 2 3 4 7 10.
    for sport, hours in (("swim", "3"), ("tennis", "4"), ("swim", "7"), ("golf", "10")):
        fixture("add", uid, sport, hours)
    async with db.session() as s:
        owner = await owners.upsert(s, assertions.Caller(KF, project["owner"], {}))
        await credentials.save(s, owner, os.environ["KOBO_TOKEN_3"])
        d = await dashboards.create(s, owner, uid, "Live engine test")
        pid, slug = d.sources[0].project_id, d.slug
    assert (await poller.poll(pid)).fetched == 6
    views.clear_caches()
    async with db.session() as s:
        d, _ = await dashboards.owned(s, owner.id, slug)
        await views.save_spec(s, d, SPEC, "mcp")
    async with db.session() as s:
        d, _ = await dashboards.owned(s, owner.id, slug)
        page = await views.page(s, d)
    widgets = {w["id"]: w for w in page["rows"][0]}

    theirs = fixture("summary", uid)
    ours = {c["name"]: [c["count"], c["pct"]] for c in widgets["sport"]["categories"]}
    assert ours == theirs["sport"]
    assert widgets["sport"]["n"] == theirs["sport_answered"]
    for op in ("mean", "median", "min", "max"):
        assert widgets[op]["value"] == theirs["hours"][op], op
    assert widgets["mean"]["n"] == theirs["hours"]["answered"]

    # By hand: swim 3 (50.0), golf 2 (33.3), tennis 1 (16.7); hours mean 27/6 = 4.5,
    # median (3+4)/2 = 3.5.
    assert ours == {"swim": [3, 50.0], "golf": [2, 33.3], "tennis": [1, 16.7]}
    assert (widgets["mean"]["value"], widgets["median"]["value"]) == (4.5, 3.5)
