"""plans/datasets-plan.md step 1's acceptance, live on kf: a dashboard reads two
throwaway projects; a new submission in the second changes the dashboard's version; a
manager (not the owner) reads a project through their own dashboard account, and losing
"Manage project" in Kobo gives not_manager on the next poll.

    set -a; source ../kobo-mcp/.dev.vars; set +a
    uv run pytest -m live tests/live/test_live_sources.py

kf has two test accounts: KOBO_TOKEN (the projects' owner) and KOBO_TOKEN_3 (its
dashboard account). For the manager case they swap roles: KOBO_TOKEN_3's account gets
"Manage project" on the second project and makes a dashboard of it, with KOBO_TOKEN's
account as its dashboard account. Both tokens are stored only in the test database,
encrypted, and sent only to kf.
"""

import os

import pytest
from sqlalchemy import func, select

from kobo_dash import assertions, credentials, dashboards, db, owners, poller
from kobo_dash.models import NOT_MANAGER, OK, Project, Submission
from tests.live.test_live_poll import KF, fixture

pytestmark = pytest.mark.live


@pytest.fixture
def projects():
    for name in ("KOBO_TOKEN", "KOBO_TOKEN_3"):
        if not os.environ.get(name):
            pytest.skip(f"{name} is not set")
    if os.environ.get("KOBO_BASE_URL", KF).rstrip("/") != KF:
        pytest.skip("the live test runs on kf")
    made: list[dict] = []
    try:
        made.append(fixture("setup"))
        made.append(fixture("setup"))
        yield made
    finally:
        for p in made:
            fixture("teardown", p["uid"])


async def count(pid: int) -> int:
    async with db.session() as s:
        q = select(func.count()).select_from(Submission).where(Submission.project_id == pid)
        return int(await s.scalar(q) or 0)


async def version(slug: str) -> int:
    async with db.session() as s:
        d = await s.scalar(select(dashboards.Dashboard).where(dashboards.Dashboard.slug == slug))
        found = [await s.get(Project, x.project_id) for x in d.sources]
        return dashboards.data_version(found)


async def test_live_sources(projects):
    first, second = projects
    owner_name, dash_name = first["owner"], first["dash_username"]

    # What a view-only account sees of other users' permissions: the poller's manager
    # check relies on it (the plan's ⚠ under "Managed projects").
    seen = fixture("perms-as-dash", first["uid"])["permissions"]
    assert [owner_name, "manage_asset"] in seen, seen

    # One dashboard, two projects, both read through the owner's dashboard account.
    async with db.session() as s:
        owner = await owners.upsert(s, assertions.Caller(KF, owner_name, {}))
        await credentials.save(s, owner, os.environ["KOBO_TOKEN_3"])
        d = await dashboards.create(s, owner, first["uid"], "Live sources test")
        await dashboards.add_source(s, d, owner, second["uid"], "round2")
        slug, pids = d.slug, [x.project_id for x in d.sources]
    for pid in pids:
        result = await poller.poll(pid)
        assert result.status == OK, result.error
        assert await count(pid) == 2
    before = await version(slug)
    fixture("add", second["uid"])
    assert (await poller.poll(pids[1])).fetched == 1
    assert await version(slug) == before + 1

    # The dashboard account's user manages the second project and makes a dashboard of
    # it, read through the owner's account: a project row of its own.
    fixture("grant-manage", second["uid"])
    async with db.session() as s:
        manager = await owners.upsert(s, assertions.Caller(KF, dash_name, {}))
        await credentials.save(s, manager, os.environ["KOBO_TOKEN"])
        theirs = await dashboards.create(s, manager, second["uid"], "Managed")
        managed = theirs.sources[0].project_id
    assert managed != pids[1]
    result = await poller.poll(managed)
    assert result.status == OK, result.error
    assert await count(managed) == 3

    fixture("revoke-manage", second["uid"])
    result = await poller.poll(managed)
    assert result.status == NOT_MANAGER, result.error
    assert dash_name in (result.error or "")
    # The owner's own dashboard is untouched.
    assert (await poller.poll(pids[1])).status == OK
