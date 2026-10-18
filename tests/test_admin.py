"""The admin page: Kobo access and refresh, behind sign-in and CSRF."""

import re

import httpx
import respx
from sqlalchemy import select

from kobo_dash import db
from kobo_dash.models import KoboCredential
from tests import helpers
from tests.conftest import MCP, sign
from tests.fake_kobo import GOOD, OWNER_TOKEN


async def signed_in(client, kobo) -> str:
    """Sign bob in through a mocked kobo-mcp; returns the page's CSRF token."""
    resp = await client.get("/auth/login")
    state = re.search(r"state=([^&]+)", resp.headers["location"]).group(1)
    # A router of its own for kobo-mcp, with the fake Kobo mounted again inside it.
    with respx.mock(assert_all_called=False) as r:
        kobo.mount(r)
        r.post(f"{MCP}/sso/token").mock(
            return_value=httpx.Response(200, json={"assertion": sign("login", usr="bob")})
        )
        await client.get("/auth/callback", params={"code": "c", "state": state})
    page = await client.get("/admin")
    return re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)


async def test_add_replace_and_remove_the_account(client, kobo):
    csrf = await signed_in(client, kobo)
    resp = await client.post("/admin/kobo-access", data={"csrf": csrf, "token": GOOD})
    assert resp.status_code == 200, resp.text
    assert "Saved bob_dash" in resp.text
    assert GOOD not in resp.text
    resp = await client.post("/admin/kobo-access", data={"csrf": csrf, "token": OWNER_TOKEN})
    assert resp.status_code == 400 and "your own account" in resp.text
    async with db.session() as s:
        assert (await s.scalar(select(KoboCredential))).username == "bob_dash"
    resp = await client.post("/admin/kobo-access", data={"csrf": csrf, "action": "remove"})
    assert "Removed" in resp.text


async def test_forms_need_the_csrf_token(client, kobo):
    await signed_in(client, kobo)
    resp = await client.post("/admin/kobo-access", data={"csrf": "x", "token": GOOD})
    assert resp.status_code == 400
    async with db.session() as s:
        assert await s.scalar(select(KoboCredential)) is None


async def test_status_and_refresh(client, kobo):
    csrf = await signed_in(client, kobo)
    o = await helpers.owner("bob")
    d, _ = await helpers.dashboard(o)
    page = await client.get("/admin")
    assert "Needs a dashboard account" in page.text or "Waiting" in page.text
    resp = await client.post(f"/admin/d/{d.slug}/refresh", data={"csrf": csrf})
    assert "Refreshing" in resp.text
    again = await client.post(f"/admin/d/{d.slug}/refresh", data={"csrf": csrf})
    assert again.status_code == 400 and "less than a minute" in again.text


async def test_signed_out_posts_go_to_sign_in(client):
    resp = await client.post("/admin/kobo-access", data={"csrf": "", "token": GOOD})
    assert resp.status_code in (303, 400)
