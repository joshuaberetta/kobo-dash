"""The homepage in Chromium: it loads nothing from elsewhere and its fonts work. With
HOME_SHOTS=1 it also retakes the homepage's screenshots (static/home/*.jpg: a dashboard,
the editor and the style picker) from the sample survey (tests/sample.py), so they follow
the look of the dashboards:

    HOME_SHOTS=1 uv run pytest -m browser tests/browser/test_home_browser.py
"""

import asyncio
import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import db, poller, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_editor_browser import session_cookie
from tests.browser.test_viewer_browser import SHOTS, SPEC, mode, server  # noqa: F401
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser
IMAGES = Path(__file__).parents[2] / "src/kobo_dash/static/home"


async def test_homepage(server):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        elsewhere: list[str] = []
        failed: list[str] = []
        page.on(
            "request", lambda r: elsewhere.append(r.url) if not r.url.startswith(server) else None
        )
        page.on("response", lambda r: failed.append(r.url) if r.status >= 400 else None)
        await page.goto(server)
        await expect(
            page.get_by_role("heading", name="Live dashboards from your KoboToolbox projects")
        ).to_be_visible()
        await page.wait_for_load_state("networkidle")
        fonts = await page.evaluate(
            "[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family)"
        )
        assert {"Inter", "Lora"} <= set(fonts), fonts
        await page.screenshot(path=str(SHOTS / "home-top.png"))
        await page.get_by_role("link", name="Areas from locations").click()
        await expect(page.locator("#areas")).to_be_in_viewport()
        await page.screenshot(path=str(SHOTS / "home.png"), full_page=True)
        await page.locator("#styles").screenshot(path=str(SHOTS / "home-styles.png"))
        await browser.close()
    assert not elsewhere and not failed, (elsewhere, failed)


@pytest.mark.skipif(not os.environ.get("HOME_SHOTS"), reason="set HOME_SHOTS=1 to retake them")
async def test_retake_the_homepage_screenshots(server, kobo):  # noqa: F811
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
    IMAGES.mkdir(exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 760}, device_scale_factor=2
        )
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        await page.goto(f"{server}/d/{d.slug}")
        await expect(page.locator(".kpi-value.hero")).to_have_text("10")
        await page.wait_for_timeout(1800)  # past the bars' and numbers' animations
        await page.screenshot(path=str(IMAGES / "dashboard.jpg"), type="jpeg", quality=72)

        await page.set_viewport_size({"width": 1440, "height": 900})
        await page.goto(f"{server}/admin/d/{d.slug}/layout")
        await expect(page.locator(".kpi-value.hero")).to_have_text("10")
        await page.locator(".ed-cell", has_text="Main sport, by region").click()
        await page.mouse.move(0, 0)
        await page.wait_for_timeout(1800)
        await page.screenshot(path=str(IMAGES / "editor.jpg"), type="jpeg", quality=72)

        await page.goto(f"{server}/admin/d/{d.slug}#presentation")
        await page.locator("fieldset.styles").screenshot(
            path=str(IMAGES / "styles.jpg"), type="jpeg", quality=80
        )

        # A story: the sports survey's tour, at its second step.
        from tests.browser.test_story_browser import STORY, _to_step

        async with db.session() as s:
            await views.save_spec(s, await s.get(Dashboard, d.id), STORY, "mcp")
        await page.set_viewport_size({"width": 1280, "height": 760})
        await page.goto(f"{server}/d/{d.slug}")
        await _to_step(page, "others")
        await page.mouse.move(0, 0)
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(IMAGES / "story.jpg"), type="jpeg", quality=72)
        await browser.close()
