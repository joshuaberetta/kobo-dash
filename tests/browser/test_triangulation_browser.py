"""Reference markers and an author's assessment in the viewer, in Chromium, light and
dark (secondary-evidence-plan.md step 5).

    uv run pytest -m browser tests/browser/test_triangulation_browser.py
"""

import asyncio
import json

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import access, boundaries, db, evidence, poller, publishing, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_viewer_browser import SHOTS, server  # noqa: F401  (fixture)
from tests.sample import CONTENT, rows
from tests.test_evidence import HNO, PIN
from tests.test_triangulation import LAYER, SWIM, WIDGETS

pytestmark = pytest.mark.browser

SPEC = {
    "title": "Sports",
    "pages": [
        {
            "id": "p1",
            "rows": [
                {"widgets": WIDGETS[:2]},
                {
                    "widgets": [
                        {**WIDGETS[2], "title": "Where"},
                        {
                            "id": "tiles",
                            "type": "tiles",
                            "field": "g/sport",
                            "title": "Tiles",
                            "reference": [{"finding": "swim_share", "choice": "swim"}],
                        },
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "a1",
                            "type": "narrative",
                            "kind": "assessment",
                            "verdict": "partly",
                            "title": "Do they agree?",
                            "body": "The survey's {{sport.pct:swim}} is close to the 60% "
                            "reported for the north [[swim_share]].",
                        },
                        {"id": "refs", "type": "references"},
                    ]
                },
            ],
        }
    ],
}


async def test_markers_and_assessment(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        await evidence.save(s, o, [HNO], [PIN, SWIM])
        d = await s.get(Dashboard, d.id)
        await boundaries.save(s, d, "regions", json.dumps(LAYER).encode(), "code")
        rev, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
        await publishing.publish(s, d, None, rev.id, "mcp")
        await access.set_access(s, d, "public")
    slug = d.slug

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await (
            await browser.new_context(viewport={"width": 1280, "height": 1100})
        ).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{server}/d/{slug}")
        kpi = page.locator(".figure", has=page.locator(".kpi-value"))
        await expect(kpi.locator(".ref-notes")).to_contain_text("OCHA 2026: 60.0%")
        bar = page.locator(".figure", has=page.locator(".bars"))
        await expect(bar.locator(".ref-tick")).to_have_count(1)
        await expect(bar.locator(".ref-notes")).to_contain_text(
            "Survey of adults: 60.0% (Swimming)"
        )
        tile = page.locator(".tile", has_text="Swimming")
        await expect(tile.locator(".tile-ref")).to_contain_text("OCHA 2026: 60.0%")
        story = page.locator(".narrative")
        await expect(story.locator(".narrative-kind")).to_have_text("Author's assessment")
        await expect(story.locator(".verdict")).to_have_text("Partly consistent")
        await expect(page.locator(".references li[id='source-1']")).to_contain_text("60% of adults")

        # The area's tooltip carries the source's figure.
        await page.locator("path.area-shape").first.hover()
        await expect(page.locator(".tooltip")).to_contain_text("OCHA 2026 [1]")

        await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOTS / "triangulation-light.png"), full_page=True)
        await page.emulate_media(color_scheme="dark")
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOTS / "triangulation-dark.png"), full_page=True)
        await browser.close()
    assert errors == []
