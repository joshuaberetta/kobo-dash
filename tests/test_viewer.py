"""Viewer access (access.py, viewer.py), the owner's access controls, and the broker."""

import pytest
from sqlalchemy import select

from kobo_dash import access, db, poller, views
from kobo_dash.live import Broker
from kobo_dash.models import Dashboard
from tests import helpers
from tests.conftest import sign
from tests.sample import CONTENT, rows
from tests.test_api import bearer
from tests.test_spec import GOOD

BOB = {"usr": "bob", "sub": "kf.kobotoolbox.org/bob"}


@pytest.fixture
async def dash(kobo):
    views.clear_caches()
    access.password_attempts._hits.clear()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, GOOD, "mcp")
    return d.slug


async def set_mode(slug: str, mode: str, password: str | None = None) -> None:
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        await access.set_access(s, d, mode)
        if password:
            await access.set_password(s, d, password, password)


async def test_offline_is_a_404_everywhere(client, dash):
    assert (await client.get(f"/d/{dash}")).status_code == 404
    assert (await client.get(f"/api/d/{dash}/page")).status_code == 404
    assert (await client.get(f"/api/d/{dash}/events")).status_code == 404
    assert (await client.get("/d/nope")).status_code == 404


async def test_public(client, dash):
    await set_mode(dash, "public")
    shell = await client.get(f"/d/{dash}")
    assert shell.status_code in (200, 503)  # 503 only if the viewer isn't built
    csp = shell.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert shell.headers["x-robots-tag"] == "noindex"
    page = await client.get(f"/api/d/{dash}/page")
    assert page.status_code == 200
    body = page.json()
    assert body["rows"][0][0]["value"] == 5 and body["owner"] == "bob"
    assert "theme" in body
    v = (await client.get(f"/api/d/{dash}/version")).json()
    assert v["data_version"] == body["data_version"]
    rows_ = await client.get(f"/api/d/{dash}/widgets/tbl/rows", params={"q": "great"})
    assert rows_.json()["total"] == 1


async def test_password_mode_without_a_password_is_offline(client, dash):
    await set_mode(dash, "password")
    assert (await client.get(f"/d/{dash}")).status_code == 404


async def test_password_flow_and_sign_out_on_change(client, dash):
    await set_mode(dash, "password", "correct horse")
    page = await client.get(f"/d/{dash}")
    assert page.status_code == 200 and 'name="password"' in page.text
    assert (await client.get(f"/api/d/{dash}/page")).status_code == 401
    wrong = await client.post(f"/d/{dash}/password", data={"password": "nope nope"})
    assert wrong.status_code == 403
    ok = await client.post(f"/d/{dash}/password", data={"password": "correct horse"})
    assert ok.status_code == 303 and f"kdv_{dash}" in ok.headers["set-cookie"]
    assert (await client.get(f"/api/d/{dash}/page")).status_code == 200
    # The owner changes it: the old cookie stops working.
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        await access.set_password(s, d, "battery staple", "battery staple")
    assert (await client.get(f"/api/d/{dash}/page")).status_code == 401
    assert 'name="password"' in (await client.get(f"/d/{dash}")).text


async def test_password_attempts_are_limited(client, dash):
    await set_mode(dash, "password", "correct horse")
    for _ in range(access.ATTEMPTS):
        await client.post(f"/d/{dash}/password", data={"password": "nope nope"})
    blocked = await client.post(f"/d/{dash}/password", data={"password": "correct horse"})
    assert blocked.status_code == 429


def test_password_rules():
    import asyncio

    d = Dashboard(slug="x", title="t", password_version=0)

    class S:
        async def execute(self, *a, **k):
            return None

    with pytest.raises(access.PasswordProblem):
        asyncio.run(access.set_password(S(), d, "short", "short"))
    with pytest.raises(access.PasswordProblem):
        asyncio.run(access.set_password(S(), d, "long enough", "different!"))
    asyncio.run(access.set_password(S(), d, "long enough", "long enough"))
    assert d.password_version == 1 and d.password_hash.startswith("$argon2id$")
    assert "long enough" not in d.password_hash
    assert access.check_password(d, "long enough") and not access.check_password(d, "nope")


async def test_settings_api(client, dash):
    def patch(body):
        return client.patch(
            f"/api/dashboards/{dash}/settings", json=body, headers=bearer(sign(**BOB))
        )

    assert (await patch({"password": "x" * 10})).status_code == 400
    resp = await patch({"access": "password"})
    assert resp.status_code == 200
    assert resp.json()["effective_access"] == "offline" and "admin" in resp.json()["note"]
    resp = await patch({"access": "public", "refresh_seconds": 900})
    assert resp.json()["effective_access"] == "public"
    assert resp.json()["refresh_seconds"] == 900
    assert (await patch({"refresh_seconds": 7})).status_code == 400
    assert (await patch({"access": "secret"})).status_code == 400


async def test_admin_access_and_password_forms(client, kobo, dash):
    from tests.test_admin import signed_in

    csrf = await signed_in(client, kobo)
    page = await client.get(f"/admin/d/{dash}")
    assert page.status_code == 200 and "Who can see it" in page.text
    resp = await client.post(
        f"/admin/d/{dash}/access", data={"csrf": csrf, "access": "password"}, follow_redirects=True
    )
    assert "Set a password below" in resp.text
    resp = await client.post(
        f"/admin/d/{dash}/password", data={"csrf": csrf, "password": "short", "confirm": "short"}
    )
    assert resp.status_code == 400
    resp = await client.post(
        f"/admin/d/{dash}/password",
        follow_redirects=True,
        data={"csrf": csrf, "password": "a fine one", "confirm": "a fine one"},
    )
    assert "Password saved" in resp.text and "a fine one" not in resp.text
    assert "badge badge-password" in resp.text
    bad = await client.post(f"/admin/d/{dash}/access", data={"csrf": "x", "access": "public"})
    assert bad.status_code == 400


def test_broker_routes_events():
    b = Broker()
    one = b.open(dashboard_id=1, projects={10: (0, "ok")}, ip="a")
    two = b.open(dashboard_id=2, projects={10: (0, "ok")}, ip="a")
    other = b.open(dashboard_id=3, projects={11: (0, "ok")}, ip="b")
    b.dispatch("dash_updates", "10:4:ok")
    b.dispatch("dash_layout", "2:7")
    b.dispatch("dash_access", "1:3:password")
    b.dispatch("dash_updates", "garbage")
    assert one.queue.get_nowait() == {"event": "data", "data_version": 4, "status": "ok"}
    assert one.queue.get_nowait() == {"event": "access", "password_version": 3, "mode": "password"}
    assert two.queue.get_nowait()["event"] == "data"
    assert two.queue.get_nowait() == {"event": "layout", "spec_revision": 7}
    assert other.queue.empty()
    assert b.count == 3 and b.per_ip["a"] == 2
    for s in (one, two, other):
        b.close(s)
    assert b.count == 0 and not b.per_ip


def test_broker_caps(monkeypatch):
    from kobo_dash.config import get_settings

    monkeypatch.setattr(get_settings(), "max_streams_per_ip", 2)
    b = Broker()
    b.open(1, {1: (0, "ok")}, "a")
    assert not b.full("a")
    b.open(1, {1: (0, "ok")}, "a")
    assert b.full("a") and not b.full("b")
