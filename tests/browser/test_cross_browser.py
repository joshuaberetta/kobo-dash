"""Cross-filtering in the viewer, in Chromium: a click on a bar filters the rest."""

import asyncio

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import db, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_viewer_browser import SHOTS, SPEC, mode, server  # noqa: F401
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser


async def test_click_a_bar_to_filter_the_rest(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, SPEC, "mcp")
    await mode(d.slug, "public")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{server}/d/{d.slug}")
        hero = page.locator(".kpi-value.hero")
        await expect(hero).to_have_text("10")
        played = page.locator(".figure", has_text="Sports people play now")
        await played.get_by_role("button", name="Filter everything by Swimming").click()
        # 1, 3, 4, 7 and 8 play swimming; the clicked chart keeps every answer.
        await expect(hero).to_have_text("5")
        await expect(played.locator(".bar-row")).to_have_count(3)
        await expect(played.locator(".bar-row.picked")).to_have_text("Swimming62.5% (5)")
        await expect(page.get_by_text("Showing only")).to_be_visible()
        # A second pick, in another chart, narrows further: swimmers in the south.
        main = page.locator(".figure", has_text="Main sport, by region")
        await main.get_by_role("button", name="Filter everything by Tennis").click()
        await expect(hero).to_have_text("1")
        await page.screenshot(path=str(SHOTS / "cross-filter.png"), full_page=True)
        # The table pages under the picks too.
        await expect(page.locator(".figure", has_text="What people wrote")).to_contain_text(
            "1 rows"
        )
        await page.get_by_role("button", name="Stop filtering by Swimming").click()
        await page.get_by_role("button", name="Stop filtering by Tennis").click()
        await expect(hero).to_have_text("10")
        await browser.close()
    assert not errors, errors
