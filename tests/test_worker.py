"""worker.py: claiming due projects."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from kobo_dash import db, worker
from kobo_dash.models import OK, Project
from tests import helpers


async def test_claims_once_and_polls(kobo):
    kobo.add(sport="swim")
    o = await helpers.owner()
    await helpers.account(o)
    _, pid = await helpers.dashboard(o)
    first, second = await worker.claim(4), await worker.claim(4)
    assert (first, second) == ([pid], [])
    leased = (await helpers.project(pid)).next_poll_at
    assert leased > datetime.now(UTC) + timedelta(minutes=10)
    # Due again: run_once polls it. (A minute back: the worker compares with the
    # database's clock, which may trail this one.)
    async with db.session() as s:
        await s.execute(
            update(Project).values(next_poll_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    assert await worker.run_once() == 1
    p = await helpers.project(pid)
    assert p.status == OK and p.row_count == 1


async def test_nothing_due(kobo):
    assert await worker.run_once() == 0
