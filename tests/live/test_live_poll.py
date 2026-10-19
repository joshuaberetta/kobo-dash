"""Step 2's acceptance, live on kf: a throwaway project shared view-only with the
dashboard account; an added, an edited and a deleted submission each show after one
poll; removing the share gives the no-access state and keeps the data.

    set -a; source ../kobo-mcp/.dev.vars; set +a
    uv run pytest -m live tests/live/test_live_poll.py

KOBO_TOKEN is the owner (used only by kobo-mcp's scripts/dash_fixture.py, which makes
and deletes the project); KOBO_TOKEN_3 is the dashboard account, stored here as an
owner would store it.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from kobo_dash import assertions, credentials, dashboards, db, owners, poller
from kobo_dash.models import NO_ACCESS, OK, Submission

pytestmark = pytest.mark.live
# KOBO_MCP_DIR: a kobo-mcp checkout other than the sibling one (e.g. a worktree).
KOBO_MCP = Path(os.environ.get("KOBO_MCP_DIR") or Path(__file__).parents[3] / "kobo-mcp")
KF = "https://kf.kobotoolbox.org"


def fixture(*args: str) -> dict:
    out = subprocess.run(
        ["uv", "run", "python", "scripts/dash_fixture.py", *args],
        cwd=KOBO_MCP,
        capture_output=True,
        text=True,
        timeout=180,
        env={k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
    )
    if out.returncode:
        token = os.environ.get("KOBO_TOKEN", "?")
        raise RuntimeError(out.stderr[-2000:].replace(token, "[token]"))
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.fixture
def project():
    for name in ("KOBO_TOKEN", "KOBO_TOKEN_3"):
        if not os.environ.get(name):
            pytest.skip(f"{name} is not set")
    if os.environ.get("KOBO_BASE_URL", KF).rstrip("/") != KF:
        pytest.skip("the live test runs on kf")
    made = fixture("setup")
    try:
        yield made
    finally:
        fixture("teardown", made["uid"])


async def rows(pid: int) -> dict[int, dict]:
    async with db.session() as s:
        found = await s.scalars(select(Submission).where(Submission.project_id == pid))
        return {r.kobo_id: r.data for r in found}


async def test_live_poll(project):
    uid, first, second = project["uid"], *project["ids"]
    async with db.session() as s:
        owner = await owners.upsert(s, assertions.Caller(KF, project["owner"], {}))
        cred = await credentials.save(s, owner, os.environ["KOBO_TOKEN_3"])
        assert cred.username == project["dash_username"]
        d = await dashboards.create(s, owner, uid, "Live poll test")
        pid = d.sources[0].project_id

    result = await poller.poll(pid)
    assert result.status == OK, result.error
    assert set(await rows(pid)) == {first, second}

    added = fixture("add", uid)["id"]
    assert (await poller.poll(pid)).fetched == 1
    assert added in await rows(pid)

    fixture("edit", uid, str(first))
    assert (await poller.poll(pid)).updated == 1
    assert (await rows(pid))[first]["hours"] == "9"

    fixture("delete", uid, str(second))
    assert (await poller.poll(pid)).deleted == 1
    assert set(await rows(pid)) == {first, added}

    fixture("unshare", uid)
    result = await poller.poll(pid)
    assert result.status == NO_ACCESS
    assert "isn't shared" in (result.error or "")
    assert set(await rows(pid)) == {first, added}
    assert os.environ["KOBO_TOKEN_3"] not in str(result.error)
