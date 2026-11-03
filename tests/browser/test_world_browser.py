"""The bundled world layer in Chromium: a choropleth of a country question coded with
ISO 3166-1 alpha-2 (as many forms' country lists are): every country drawn and the
answered ones shaded.

    uv run pytest -m browser tests/browser/test_world_browser.py
"""

import asyncio

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import access, boundaries, db, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_viewer_browser import SHOTS, server  # noqa: F401  (fixture)

pytestmark = pytest.mark.browser

COUNTRIES = (("SO", "Somalia"), ("CM", "Cameroon"), ("UA", "Ukraine"), ("AR", "Argentina"))
CONTENT = {
    "schema": "1",
    "translations": [None],
    "survey": [
        {
            "type": "select_one",
            "name": "country",
            "$xpath": "country",
            "select_from_list_name": "c",
            "label": ["Country of focus"],
        }
    ],
    "choices": [{"list_name": "c", "name": n, "label": [label]} for n, label in COUNTRIES],
}
ROWS = [
    {"_id": i, "country": c} for i, c in enumerate(["SO"] * 5 + ["CM"] * 3 + ["UA", "AR"], start=1)
]
SPEC = {
    "schema": 1,
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {
                            "id": "m",
                            "type": "choropleth",
                            "title": "Submissions by country",
                            "field": "country",
                            "boundary": "world",
                        }
                    ]
                }
            ],
        }
    ],
}


async def test_a_world_map_of_iso2_answers(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, ROWS)
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await boundaries.fetch(s, d, "world", ["WORLD"], "ADM0", "iso2")
        _, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await page.goto(f"{server}/d/{d.slug}")
        fig = page.locator(".figure", has_text="Submissions by country")
        shapes = fig.locator("path.area-shape")
        await expect(shapes.first).to_be_visible()
        assert await shapes.count() > 230
        shaded = await fig.evaluate(
            "f => [...f.querySelectorAll('path.area-shape')]"
            ".filter(p => p.style.fill !== 'var(--nodata)').length"
        )
        assert shaded == 4
        await page.mouse.move(5, 5)
        await page.screenshot(path=str(SHOTS / "world.png"), full_page=True)
        await fig.get_by_role("tab", name="Table").click()
        await expect(fig.locator("tr", has_text="Somalia").locator("td").nth(2)).to_have_text("5")
        await browser.close()
    assert not errors, errors
