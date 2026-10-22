"""Shading by a measure (plans/shading-plan.md) in Chromium: a choropleth coloured by
an ordinal mean, a heatmap's cells, tooltip, table view and cross-filter, and both
built in the editor. Numbers from tests/test_shading.py.

    uv run pytest -m browser tests/browser/test_shading_browser.py
"""

import asyncio
import json

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import access, boundaries, db, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_viewer_browser import SHOTS, server  # noqa: F401  (fixture)
from tests.sample2 import CONTENT, GEOJSON, rows
from tests.sample2 import SPEC as SPEC2

pytestmark = pytest.mark.browser

SPEC = {
    "schema": 1,
    "title": "Shading",
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {
                            "id": "k",
                            "type": "kpi",
                            "title": "Responses",
                            "measure": {"op": "count"},
                        },
                        {
                            "id": "m",
                            "type": "choropleth",
                            "title": "Agreement by area",
                            "field": "area",
                            "boundary": "areas",
                            "measure": {"op": "ordinal_mean", "field": "q1"},
                        },
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "h",
                            "type": "heatmap",
                            "title": "Agreement across areas",
                            "fields": ["q1", "q2"],
                            "by": "area",
                            "measure": {"op": "ordinal_mean"},
                            "options": {"sort": "value", "total": True},
                        }
                    ]
                },
            ],
        }
    ],
}


async def _dashboard(kobo, spec) -> tuple[Dashboard, object]:
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await boundaries.save(s, d, "areas", json.dumps(GEOJSON).encode(), "pcode")
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    return d, o


async def test_shaded_map_and_heatmap(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    d, _ = await _dashboard(kobo, SPEC)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await page.goto(f"{server}/d/{d.slug}")
        tip = page.locator(".tooltip")

        # The map: N1 at 4.67 and S1 at 2.5 on the 1-5 scale, in 5 classes.
        shaded = page.locator(".figure", has_text="Agreement by area")
        shapes = shaded.locator("path.area-shape")
        await expect(shapes).to_have_count(2)
        fills = [await shapes.nth(i).evaluate("p => p.style.fill") for i in range(2)]
        assert fills == ["var(--ord-5)", "var(--ord-2)"], fills
        await expect(shaded.locator(".scale-legend")).to_contain_text("Strongly disagree")
        await expect(shaded.locator(".scale-legend")).to_contain_text("Strongly agree")
        await shapes.first.hover()
        await expect(tip).to_contain_text("4.67 · Strongly agree")

        # The heatmap: All first, then the areas by value (N1, XX, S1).
        grid = page.locator(".figure", has_text="Agreement across areas")
        heads = grid.locator("thead th")
        await expect(heads).to_have_text(["All", "North", "Elsewhere", "South"])
        q1 = grid.locator("tbody tr").first
        await expect(q1.locator("th")).to_contain_text("Sport is good for me (5)")
        await expect(q1.locator("td.cell")).to_have_text(["3.8", "4.7", "–", "2.5"])
        await expect(grid.locator("tbody tr").nth(1).locator("td.cell")).to_have_text(
            ["3", "3.7", "4", "1.5"]
        )
        empty = q1.locator("td.cell").nth(2)
        assert await empty.evaluate("c => c.style.background") == "var(--nodata)"
        await q1.locator("td.cell").nth(1).hover()
        await expect(tip).to_contain_text("4.67 · Strongly agree")
        await expect(tip).to_contain_text("Sport is good for me · North")
        await page.mouse.move(5, 5)
        await page.screenshot(path=str(SHOTS / "shading.png"), full_page=True)

        # A click on a column picks its area for the other widgets.
        kpi = page.locator(".figure", has_text="Responses").locator(".kpi-value")
        await expect(kpi).to_have_text("6")
        await heads.nth(1).click()
        await expect(kpi).to_have_text("3")
        await expect(heads.nth(1)).to_have_attribute("aria-pressed", "true")
        await heads.nth(1).click()
        await expect(kpi).to_have_text("6")

        # Every value is in the table view, a row per question and group, with its n.
        await grid.get_by_role("tab", name="Table").click()
        row = grid.locator("tr", has_text="North").first
        await expect(row.locator("td")).to_have_text(["Sport is good for me", "North", "4.67", "3"])
        await browser.close()
    assert not errors, errors


async def test_shading_in_the_editor(server, kobo):  # noqa: F811
    """Shade a choropleth by a measure and add a heatmap, in the panels; save both."""
    from kobo_dash.app import SESSION_COOKIE
    from tests.browser.test_editor_browser import session_cookie

    d, o = await _dashboard(kobo, SPEC2)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 950})
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{server}/admin/d/{d.slug}/layout")
        panel = page.get_by_label("Edit widget")

        # The area map: shaded by the average of the first ordered question, q1.
        areas = page.locator(".ed-cell", has_text="Answers by area")
        await areas.get_by_role("heading", name="Answers by area").click()
        await panel.get_by_label("Shade by").select_option("measure")
        await expect(panel.get_by_label("Measure")).to_have_value("ordinal_mean")
        await expect(areas.locator(".scale-legend")).to_contain_text("Strongly agree")

        # A heatmap: q1 and q2 share a list, so they are its rows; columns by area.
        await page.get_by_role("button", name="+ Add a widget in a new row").click()
        await page.get_by_role("button", name="Heatmap").click()
        await expect(panel.get_by_role("heading", name="Heatmap")).to_be_visible()
        await panel.get_by_label("Title", exact=True).fill("Across areas")
        await panel.get_by_label("Columns: one per answer of").select_option("area")
        await panel.get_by_label("An “All” column first").check()
        added = page.locator(".ed-cell", has_text="Across areas")
        await expect(added.locator("thead th")).to_have_text(["All", "North", "South", "Elsewhere"])
        await expect(added.locator("tbody tr").first.locator("td.cell")).to_have_text(
            ["3.8", "4.7", "2.5", "–"]
        )
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOTS / "editor-heatmap.png"))

        await page.get_by_role("button", name="Save").click()
        await expect(page.get_by_text("Viewers see it now.")).to_be_visible()
        await browser.close()
    assert not errors, errors
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        spec, _ = await views.current_spec(s, d)
    shaded = spec.widget("areas")
    assert (shaded.measure.op, shaded.measure.field) == ("ordinal_mean", "q1")
    heat = next(w for w in spec.widgets() if w.type == "heatmap")
    assert (heat.fields, heat.by, heat.measure.op) == (["q1", "q2"], "area", "ordinal_mean")
    assert heat.options.total is True
