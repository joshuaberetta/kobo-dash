"""An uploaded table read by a dashboard, in Chromium: a new upload reaches an open
tab with no reload (tables.put notifies dash_updates as table:<id>:<version>)."""

import asyncio

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import dashboards, db, poller, tables, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.models import Dashboard, Owner
from tests import helpers
from tests.browser.test_editor_browser import session_cookie
from tests.browser.test_viewer_browser import SHOTS, mode, server  # noqa: F401
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser

SPEC = {
    "title": "Sites",
    "datasets": [{"id": "sites", "from": [{"source": "sites"}]}],
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {"id": "n", "type": "kpi", "dataset": "sites", "title": "Sites"},
                        {
                            "id": "target",
                            "type": "kpi",
                            "dataset": "sites",
                            "title": "Total target",
                            "measure": {"op": "sum", "field": "target"},
                        },
                    ]
                }
            ],
        }
    ],
}


async def _upload(owner_id: int, csv: bytes) -> None:
    columns, data = tables.parse(csv)
    async with db.session() as s:
        await tables.put(s, await s.get(Owner, owner_id), "sites", "Sites", columns, data)


async def test_a_new_upload_reaches_an_open_tab(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    await _upload(o.id, b"site,target\nA,10\nB,20\n")
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await dashboards.add_table(s, d, await s.get(Owner, o.id), "sites", "sites")
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
    await mode(d.slug, "public")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1100, "height": 600})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{server}/d/{d.slug}")
        sites = page.locator(".figure", has_text="Sites").locator(".kpi-value")
        total = page.locator(".figure", has_text="Total target").locator(".kpi-value")
        await expect(sites).to_have_text("2")
        await expect(total).to_have_text("30")
        await page.wait_for_timeout(500)  # the event stream is open
        await _upload(o.id, b"site,target\nA,10\nB,20\nC,45\n")
        await expect(sites).to_have_text("3", timeout=10_000)
        await expect(total).to_have_text("75")
        await page.screenshot(path=str(SHOTS / "table-replaced.png"))

        # The owner's pages: the table, and the dashboard's Projects card.
        owner = await browser.new_context(viewport={"width": 1100, "height": 900})
        await owner.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        admin = await owner.new_page()
        await admin.goto(f"{server}/admin/tables/sites")
        await expect(admin.get_by_role("heading", name="Columns")).to_be_visible()
        await expect(admin.get_by_label("Kind of target")).to_have_value("number")
        await admin.screenshot(path=str(SHOTS / "admin-table.png"), full_page=True)
        await admin.goto(f"{server}/admin/d/{d.slug}#sources")
        await expect(admin.locator("#sources")).to_contain_text("3 rows, version 2")
        await admin.locator("#sources").screenshot(path=str(SHOTS / "admin-sources.png"))
        await browser.close()
    assert not errors, errors
