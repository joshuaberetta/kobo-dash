"""Step 4's acceptance (secondary-evidence-plan.md), live on kf: a narrative published
on a throwaway project needs review once new submissions move a placeholder past 5
points, and its viewers' note says how many responses it was written with.

    set -a; source ../kobo-mcp/.dev.vars; set +a
    uv run pytest -m live tests/live/test_live_drift.py
"""

import os

import pytest

from kobo_dash import assertions, credentials, dashboards, db, owners, poller, publishing, views
from tests.live.test_live_poll import KF, fixture, project  # noqa: F401 (fixture)

pytestmark = pytest.mark.live

SPEC = {
    "pages": [
        {
            "id": "p",
            "rows": [
                {"widgets": [{"id": "sport", "type": "bar", "field": "sport"}]},
                {
                    "widgets": [
                        {
                            "id": "n1",
                            "type": "narrative",
                            "kind": "primary",
                            "body": "{{sport.pct:swim}} of the {{sport.n}} who answered swim.",
                        }
                    ]
                },
            ],
        }
    ],
}


async def test_live_drift(project):  # noqa: F811
    uid = project["uid"]  # setup made swim/1 and golf/2
    async with db.session() as s:
        owner = await owners.upsert(s, assertions.Caller(KF, project["owner"], {}))
        await credentials.save(s, owner, os.environ["KOBO_TOKEN_3"])
        d = await dashboards.create(s, owner, uid, "Live drift test")
        pid, slug = d.project_id, d.slug
    assert (await poller.poll(pid)).fetched == 2
    views.clear_caches()
    async with db.session() as s:
        d, _ = await dashboards.owned(s, owner.id, slug)
        rev, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
        await publishing.publish(s, d, None, rev.id, "mcp")
    async with db.session() as s:
        d, _ = await dashboards.owned(s, owner.id, slug)
        assert await publishing.needing_review(s, d) == []

    # Swim was 1 of 2, 50.0%; two more golfers make it 1 of 4, 25.0%.
    fixture("add", uid, "golf", "3")
    fixture("add", uid, "golf", "4")
    assert (await poller.poll(pid)).fetched == 2
    views.clear_caches()
    async with db.session() as s:
        d, _ = await dashboards.owned(s, owner.id, slug)
        (n,) = await publishing.needing_review(s, d)
        page = await views.page(s, d)
    assert n["reasons"][0] == "{{sport.pct:swim}} was 50.0% when published, now 25.0%."
    story = page["rows"][1][0]
    assert story["values"]["sport.pct:swim"]["value"] == 25.0
    assert (story["review"]["responses_then"], story["review"]["responses_now"]) == (2, 4)
