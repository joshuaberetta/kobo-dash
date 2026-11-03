"""Several projects per dashboard (plans/datasets-plan.md, step 1): adding and removing
them, polling each, the dashboard's combined version and state, live events from any of
them, deleting, and projects the owner manages rather than owns."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from kobo_dash import db, poller, settings
from kobo_dash.live import Broker
from kobo_dash.models import (
    NOT_MANAGER,
    OK,
    Dashboard,
    DashboardSource,
    FormVersion,
    Project,
    Submission,
)
from tests import helpers, test_settings
from tests.conftest import sign
from tests.fake_kobo import KF
from tests.test_api import bearer

BOB = {"usr": "bob", "sub": "kf.kobotoolbox.org/bob"}
UID2 = "aRound2Project00000001"
# A public dashboard with a layout, on bob's polled project, and its admin forms.
dash, admin = test_settings.dash, test_settings.admin


@pytest.fixture
def round2(kobo):
    """A second project on kf: alice owns it, bob manages it, bob_dash can view it."""
    other = kobo.another(UID2)
    other.owner = "alice"
    other.perms = {"bob": ["manage_asset"], "bob_dash": ["view_asset", "view_submissions"]}
    other.add(sport="swim")
    other.add(sport="golf")
    return other


async def add(client, slug, uid=UID2, alias="round2", **claims):
    claims = {**BOB, "asset": uid, **claims}
    return await client.post(
        f"/api/dashboards/{slug}/sources",
        json={"asset_uid": uid, "alias": alias},
        headers=bearer(sign(**claims)),
    )


async def unconfirm(project_id: int) -> None:
    """kobo-mcp last confirmed the owner's role longer ago than the poller trusts."""
    async with db.session() as s:
        row = await s.get(Project, project_id)
        row.role_confirmed_at = datetime.now(UTC) - poller.ROLE_CONFIRMED_FOR - timedelta(1)


async def project_of(uid: str) -> Project:
    async with db.session() as s:
        p = await s.scalar(select(Project).where(Project.asset_uid == uid))
        assert p is not None
        return p


async def submissions(pid: int) -> int:
    async with db.session() as s:
        return int(
            await s.scalar(
                select(func.count()).select_from(Submission).where(Submission.project_id == pid)
            )
            or 0
        )


async def test_a_second_project_is_polled_and_counted(client, dash, round2):
    resp = await add(client, dash)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert [x["alias"] for x in body["sources"]] == ["main", "round2"]
    assert body["added"] == "round2" and body["asset_uid"] != UID2  # still the main one
    second = await project_of(UID2)
    # Added projects are due at once, and poll on the dashboard's interval.
    assert second.next_poll_at is not None
    async with db.session() as s:
        assert await poller.interval(s, second.id) == 3600
    result = await poller.poll(second.id)
    assert result.status == OK, result.error
    assert await submissions(second.id) == 2

    # Widgets still read the main project; version and state cover both.
    page = (await client.get(f"/api/d/{dash}/page")).json()
    assert page["rows"][0][0]["value"] == 5
    main = await project_of(helpers.UID)
    assert page["data_version"] == main.data_version + 1 == 2
    assert page["status"] == "ok"
    version = (await client.get(f"/api/d/{dash}/version")).json()
    assert version["data_version"] == 2

    got = await client.get(f"/api/dashboards/{dash}", headers=bearer(sign(**BOB)))
    sources = got.json()["sources"]
    assert [(x["alias"], x["status"], x["submissions"]) for x in sources] == [
        ("main", "ok", 10),
        ("round2", "ok", 2),
    ]


async def test_adding_is_checked(client, dash, round2):
    assert (await add(client, dash, asset=None)).status_code == 403
    assert (await add(client, dash, asset="aSomeOtherProject01")).status_code == 403
    assert (await add(client, dash, alias="Round 2")).status_code == 400
    assert (await add(client, dash, alias="main")).status_code == 400
    assert (await add(client, dash, uid="../etc", asset="../etc")).status_code == 400
    # Someone else's dashboard is not found, whatever the assertion covers.
    alice = {"usr": "alice", "sub": "kf.kobotoolbox.org/alice"}
    assert (await add(client, dash, **alice)).status_code == 404
    assert (await add(client, dash)).status_code == 201
    again = await add(client, dash, alias="again")
    assert again.status_code == 400 and "already reads" in again.json()["error"]


async def test_removing_a_source(client, dash, round2):
    await add(client, dash)
    second = await project_of(UID2)
    await poller.poll(second.id)
    gone = await client.delete(
        f"/api/dashboards/{dash}/sources/round2", headers=bearer(sign(**BOB))
    )
    assert gone.status_code == 200, gone.text
    assert gone.json()["cache_deleted"] is True
    assert [x["alias"] for x in gone.json()["sources"]] == ["main"]
    assert await submissions(second.id) == 0
    async with db.session() as s:
        assert await s.get(Project, second.id) is None
    for alias in ("main", "nope"):
        refused = await client.delete(
            f"/api/dashboards/{dash}/sources/{alias}", headers=bearer(sign(**BOB))
        )
        assert refused.status_code == 400


async def test_the_admin_page_lists_and_removes_projects(client, dash, admin, round2):
    await add(client, dash)
    await poller.poll((await project_of(UID2)).id)
    page = (await client.get(f"/admin/d/{dash}")).text
    assert 'id="sources"' in page and "round2" in page and UID2 in page
    listing = (await client.get("/admin")).text
    assert "Projects: " in listing
    resp = await admin("/sources/remove", {"alias": "round2"})
    assert "Removed round2" in resp.text
    resp = await admin("/sources/remove", {"alias": "main"})
    assert "at least one project" in resp.text


async def test_delete_keeps_only_caches_still_read(client, dash, round2):
    o = await helpers.owner("bob")
    await helpers.dashboard(o)  # another dashboard on the main project
    await add(client, dash)
    second = await project_of(UID2)
    await poller.poll(second.id)
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        assert await settings.delete_dashboard(s, d) is True
    main = await project_of(helpers.UID)
    assert await submissions(main.id) == 10
    assert await submissions(second.id) == 0
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(DashboardSource)) == 1


def test_may_read():
    asset = {
        "owner__username": "alice",
        "permissions": [
            {
                "user": f"{KF}/api/v2/users/bob/?format=json",
                "permission": f"{KF}/api/v2/permissions/manage_asset/?format=json",
            },
            {
                "user": f"{KF}/api/v2/users/carol/",
                "permission": f"{KF}/api/v2/permissions/view_submissions/",
            },
        ],
    }
    assert poller.may_read(asset, "alice")
    assert poller.may_read(asset, "bob")
    assert not poller.may_read(asset, "carol")
    assert not poller.may_read(asset, "bo")
    assert not poller.may_read({"owner__username": "alice"}, "bob")
    # A view that doesn't list bob's role: kobo-mcp's confirmation holds for 30 days.
    now = datetime.now(UTC)
    hidden = {"owner__username": "alice"}
    assert poller.may_read(hidden, "bob", now - timedelta(days=29), now)
    assert not poller.may_read(hidden, "bob", now - timedelta(days=31), now)


async def test_a_manager_who_loses_the_role(client, dash, round2):
    await add(client, dash)
    second = await project_of(UID2)
    assert (await poller.poll(second.id)).status == OK
    before = (await project_of(UID2)).data_version

    round2.perms = {"bob_dash": ["view_asset", "view_submissions"]}  # bob only views now
    await unconfirm(second.id)
    result = await poller.poll(second.id)
    assert result.status == NOT_MANAGER
    assert "no longer owns or manages" in (result.error or "")
    p = await project_of(UID2)
    # Open pages refetch; the rows are kept for now; it is checked again in 6 hours.
    assert p.data_version == before + 1 and p.not_manager_since is not None
    assert await submissions(second.id) == 2
    assert p.next_poll_at and p.next_poll_at - datetime.now(UTC) > timedelta(hours=5)
    page = (await client.get(f"/api/d/{dash}/page")).json()
    assert page["status"] == NOT_MANAGER and page["rows"][0][0]["value"] == 5

    # Kobo being down neither shows the data again nor restarts the week.
    since = p.not_manager_since
    round2.status = 503
    assert (await poller.poll(second.id)).status == NOT_MANAGER
    assert (await project_of(UID2)).not_manager_since == since
    round2.status = 200

    # A week on, the copy is deleted; the role back, it is read again.
    async with db.session() as s:
        row = await s.get(Project, second.id)
        row.not_manager_since = datetime.now(UTC) - timedelta(days=8)
    await poller.poll(second.id)
    p = await project_of(UID2)
    assert await submissions(second.id) == 0 and (p.row_count, p.cursor) == (0, 0)
    async with db.session() as s:
        forms = select(func.count()).select_from(FormVersion)
        assert await s.scalar(forms.where(FormVersion.project_id == second.id)) == 0
    round2.perms["bob"] = ["manage_asset"]
    gone = (await project_of(UID2)).data_version
    assert (await poller.poll(second.id)).status == OK
    p = await project_of(UID2)
    assert await submissions(second.id) == 2 and p.not_manager_since is None
    assert p.data_version > gone  # open pages show it again


async def test_a_role_the_view_hides_holds_while_kobo_mcp_confirms_it(client, dash, round2):
    """On eu a view-only account sees only its own and the owner's permission rows, so
    bob's manage_asset isn't listed: kobo-mcp's confirmation (on adding the source, and
    POST .../roles) is what keeps the project read."""
    round2.perms = {"bob_dash": ["view_asset", "view_submissions"]}
    await add(client, dash)
    second = await project_of(UID2)
    assert second.role_confirmed_at is not None
    assert (await poller.poll(second.id)).status == OK

    await unconfirm(second.id)
    result = await poller.poll(second.id)
    assert result.status == NOT_MANAGER and "refresh the dashboard" in (result.error or "")

    # kobo-mcp checks with bob's own token and confirms: it is polled again at once.
    resp = await client.post(
        f"/api/dashboards/{dash}/roles",
        json={"assets": [UID2, "aSomeoneElsesProject0001"]},
        headers=bearer(sign(**BOB, assets=["aSomeoneElsesProject0001", UID2])),
    )
    assert resp.status_code == 200 and resp.json() == {"confirmed": ["round2"]}
    p = await project_of(UID2)
    assert p.next_poll_at and p.next_poll_at <= datetime.now(UTC) + timedelta(seconds=5)
    assert (await poller.poll(second.id)).status == OK


async def test_roles_need_an_assertion_that_covers_them(client, dash, round2):
    await add(client, dash)
    url = f"/api/dashboards/{dash}/roles"
    for claims in ({}, {"assets": [helpers.UID]}, {"assets": UID2}):
        resp = await client.post(
            url, json={"assets": [UID2]}, headers=bearer(sign(**BOB, **claims))
        )
        assert resp.status_code == 403, claims
    resp = await client.post(url, json={"assets": "x"}, headers=bearer(sign(**BOB, assets="x")))
    assert resp.status_code == 400
    # Another owner can't confirm on bob's dashboard.
    resp = await client.post(url, json={"assets": [UID2]}, headers=bearer(sign(assets=[UID2])))
    assert resp.status_code == 404


async def test_the_main_project_no_longer_managed_hides_the_data(client, dash, kobo):
    main = await project_of(helpers.UID)
    kobo.owner = "alice"  # the project moved to alice, and bob has no role on it
    await unconfirm(main.id)
    assert (await poller.poll(main.id)).status == NOT_MANAGER
    page = await client.get(f"/api/d/{dash}/page")
    assert page.status_code == 409 and "no longer owns or manages" in page.json()["error"]


async def test_two_owners_read_one_project_separately(client, kobo):
    """bob owns it, alice manages it: each has their own copy, through their own account."""
    bob, alice = await helpers.owner("bob"), await helpers.owner("alice")
    await helpers.account(bob)
    kobo.users["alice-dash-token-0123456789abcdef01234"] = "alice_dash"
    await helpers.account(alice, "alice-dash-token-0123456789abcdef01234")
    kobo.perms["alice"] = ["manage_asset"]
    kobo.add(sport="swim")
    _, mine = await helpers.dashboard(bob)
    _, theirs = await helpers.dashboard(alice)
    assert mine != theirs
    for pid in (mine, theirs):
        assert (await poller.poll(pid)).status == OK
        assert await submissions(pid) == 1


def test_a_stream_hears_every_project():
    b = Broker()
    stream = b.open(1, {10: (3, "ok"), 11: (4, "ok")}, "a")
    b.dispatch("dash_updates", "11:5:ok")
    assert stream.queue.get_nowait() == {"event": "data", "data_version": 8, "status": "ok"}
    b.dispatch("dash_updates", "10:4:not_manager")
    assert stream.queue.get_nowait() == {
        "event": "data",
        "data_version": 9,
        "status": "not_manager",
    }
    b.close(stream)
    assert not b.by_project[10] and not b.by_project[11]
