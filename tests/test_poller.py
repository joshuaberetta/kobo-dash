"""poller.poll() against FakeKobo: first load, new rows, edits, validation, deletes,
early stops, and every failure path keeping the cached data."""

from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from sqlalchemy import func, select

from kobo_dash import db, kobo, poller
from kobo_dash.models import (
    FAILING,
    NEEDS_ACCOUNT,
    NO_ACCESS,
    OK,
    TOKEN_REFUSED,
    TOO_LARGE,
    FormVersion,
    KoboCredential,
    PollRun,
    Submission,
)
from tests import helpers
from tests.conftest import TEST_URL


@pytest.fixture
async def setup(kobo):
    for sport in ("swim", "golf", "swim"):
        kobo.add(sport=sport)
    o = await helpers.owner()
    await helpers.account(o)
    _, pid = await helpers.dashboard(o)
    return kobo, pid


async def cached(pid: int) -> dict[int, dict]:
    async with db.session() as s:
        rows = await s.scalars(select(Submission).where(Submission.project_id == pid))
        return {r.kobo_id: r.data for r in rows}


async def test_first_poll_loads_everything(setup, monkeypatch):
    fake, pid = setup
    monkeypatch.setattr(kobo, "PAGE", 2)  # follow `next` across pages
    result = await poller.poll(pid)
    assert result.status == OK, result.error
    assert result.fetched == 3
    rows = await cached(pid)
    assert sorted(r["sport"] for r in rows.values()) == ["golf", "swim", "swim"]
    p = await helpers.project(pid)
    assert (p.status, p.row_count, p.cursor, p.data_version) == (OK, 3, max(fake.rows), 1)
    assert p.name == "Sports survey" and p.deployed_version_id == "v1"
    assert p.next_poll_at is not None
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(FormVersion)) == 1
        run = await s.scalar(select(PollRun))
        assert run is not None and run.fetched == 3 and run.reconciled
        cred = await s.scalar(select(KoboCredential))
        assert cred is not None and cred.last_used_at is not None


async def test_added_edited_validated_and_deleted(setup):
    fake, pid = setup
    await poller.poll(pid)
    ids = sorted(fake.rows)
    new = fake.add(sport="tennis")
    fake.edit(ids[0], sport="cycling")
    fake.validate(ids[1])
    fake.delete(ids[2])
    result = await poller.poll(pid)
    assert (result.fetched, result.updated, result.deleted) == (1, 2, 1)
    rows = await cached(pid)
    assert set(rows) == {ids[0], ids[1], new}
    assert rows[ids[0]]["sport"] == "cycling"
    assert rows[ids[0]]["meta/instanceID"] == fake.rows[ids[0]]["meta/instanceID"]
    assert rows[ids[1]]["_validation_status"]["uid"] == "validation_status_approved"
    p = await helpers.project(pid)
    assert (p.row_count, p.data_version) == (3, 2)


async def test_nothing_changed_keeps_the_version(setup):
    _, pid = setup
    await poller.poll(pid)
    result = await poller.poll(pid)
    assert not result.changed
    assert (await helpers.project(pid)).data_version == 1


async def test_large_projects_stop_early_between_reconciles(setup, monkeypatch):
    fake, pid = setup
    monkeypatch.setattr(poller.get_settings(), "reconcile_always_below", 0)
    await poller.poll(pid)  # first load: cursor 0, so it pulls
    fake.calls.clear()
    result = await poller.poll(pid)
    assert not result.reconciled
    assert fake.calls == [f"/api/v2/assets/{fake.uid}/"]
    # An edit alone doesn't change the last submission time, so it waits for the
    # reconcile, which comes on every `reconcile_every`th run (two have run so far).
    i = sorted(fake.rows)[0]
    fake.edit(i, sport="rowing")
    every = poller.get_settings().reconcile_every
    for _ in range(every - 3):
        assert (await poller.poll(pid)).updated == 0
    result = await poller.poll(pid)
    assert result.reconciled and result.updated == 1


async def test_a_new_form_version_is_stored(setup):
    fake, pid = setup
    await poller.poll(pid)
    fake.version = "v2"
    result = await poller.poll(pid)
    assert result.form_changed
    async with db.session() as s:
        versions = await s.scalars(select(FormVersion.version_id).order_by(FormVersion.version_id))
        assert list(versions) == ["v1", "v2"]
    assert (await helpers.project(pid)).deployed_version_id == "v2"


async def test_without_an_account_it_waits(kobo):
    o = await helpers.owner()
    _, pid = await helpers.dashboard(o)
    result = await poller.poll(pid)
    assert result.status == NEEDS_ACCOUNT
    p = await helpers.project(pid)
    assert p.status == NEEDS_ACCOUNT and p.next_poll_at is None
    assert kobo.calls == []
    # Saving an account makes it due again.
    await helpers.account(o)
    assert (await helpers.project(pid)).next_poll_at is not None


@pytest.mark.parametrize(
    "status,state,next_poll",
    [(401, TOKEN_REFUSED, None), (404, NO_ACCESS, "hours"), (503, FAILING, "normal")],
)
async def test_failures_keep_the_data(setup, status, state, next_poll):
    fake, pid = setup
    await poller.poll(pid)
    fake.status = status
    before = datetime.now(UTC)
    result = await poller.poll(pid)
    assert result.status == state
    assert "token" not in (result.error or "").lower() or state == TOKEN_REFUSED
    p = await helpers.project(pid)
    assert p.status == state and p.last_error
    assert p.row_count == 3 and len(await cached(pid)) == 3
    if next_poll is None:
        assert p.next_poll_at is None
    elif next_poll == "hours":
        assert p.next_poll_at > before + timedelta(hours=5)
    else:
        assert p.next_poll_at < before + timedelta(hours=2)
    async with db.session() as s:
        cred = await s.scalar(select(KoboCredential))
        assert (cred.last_error is not None) == (state == TOKEN_REFUSED)


async def test_errors_never_carry_the_token(setup):
    fake, pid = setup
    fake.status = 401
    result = await poller.poll(pid)
    from tests.fake_kobo import GOOD

    assert GOOD not in str(result.error)
    p = await helpers.project(pid)
    assert GOOD not in str(p.last_error)


async def test_too_large_is_refused(setup, monkeypatch):
    _, pid = setup
    monkeypatch.setattr(poller.get_settings(), "max_submissions", 2)
    result = await poller.poll(pid)
    assert result.status == TOO_LARGE
    assert await cached(pid) == {}


async def test_manual_only_dashboards_are_not_scheduled(kobo):
    kobo.add(sport="swim")
    o = await helpers.owner()
    await helpers.account(o)
    _, pid = await helpers.dashboard(o, refresh=0)
    await poller.poll(pid)
    assert (await helpers.project(pid)).next_poll_at is None


async def test_the_interval_has_a_floor(kobo):
    o = await helpers.owner()
    await helpers.account(o)
    _, pid = await helpers.dashboard(o, refresh=10)
    async with db.session() as s:
        assert await poller.interval(s, pid) == poller.get_settings().min_poll_seconds


async def test_a_change_is_announced(setup):
    _, pid = setup
    conn = await asyncpg.connect(TEST_URL.replace("+asyncpg", ""))
    heard: list[str] = []
    await conn.add_listener(poller.CHANNEL, lambda *args: heard.append(args[3]))
    try:
        await poller.poll(pid)
        await poller.poll(pid)  # no change: no second message
        import asyncio

        await asyncio.sleep(0.2)
    finally:
        await conn.close()
    # The first poll changes the data and the status (waiting -> ok); the second neither.
    assert heard == [f"{pid}:1:ok"]
