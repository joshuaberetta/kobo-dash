"""Tooltips (plans/tooltips-plan.md) in Chromium: a spec's rows, extras and caption on
hover and focus, the extras in the table view, `off`, and the default left as it was.

    uv run pytest -m browser tests/browser/test_tooltips_browser.py
"""

import asyncio
import re

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import access, db, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_viewer_browser import SHOTS, server  # noqa: F401
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser

SPEC = {
    "schema": 1,
    "title": "Tooltips",
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {
                            "id": "sport",
                            "type": "bar",
                            "title": "Main sport",
                            "field": "g/sport",
                            "tooltip": {
                                "show": ["pct", "count"],
                                "labels": {"count": "people"},
                                "extra": [
                                    {
                                        "id": "hrs",
                                        "label": "Average hours",
                                        "measure": {"op": "mean", "field": "hours"},
                                    }
                                ],
                                "caption": "Click to filter the other charts",
                            },
                        },
                        {"id": "region", "type": "bar", "title": "Region", "field": "region"},
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "hours",
                            "type": "histogram",
                            "title": "Hours",
                            "field": "hours",
                            "tooltip": {"off": True},
                        }
                    ]
                },
            ],
        }
    ],
}


async def test_tooltips(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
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
        sport = page.locator(".figure", has_text="Main sport")
        tip = page.locator(".tooltip")

        # Swimming: 5 of the 9 who answered; hours 2 1 4 10 3.
        swim = sport.locator(".bar-row", has_text="Swimming").locator(".mark")
        await swim.hover()
        await expect(tip).to_be_visible()
        lines = (await tip.inner_text()).split("\n")
        assert [x.strip() for x in lines if x.strip()] == [
            "Swimming",
            "55.6% of those who answered",
            "5 people",
            "4 Average hours",
            "Click to filter the other charts",
        ], lines
        await page.screenshot(path=str(SHOTS / "tooltip.png"))
        # Inside .viz-root, so it has the theme's surface (it once sat outside it).
        background = await tip.evaluate("t => getComputedStyle(t).backgroundColor")
        assert background not in ("rgba(0, 0, 0, 0)", "transparent"), background
        label = await swim.get_attribute("aria-label")
        assert label == (
            "Swimming; of those who answered: 55.6%; people: 5; Average hours: 4; "
            "Click to filter the other charts"
        )

        # Focus shows the same tooltip as hover.
        await page.mouse.move(5, 5)
        await expect(tip).to_be_hidden()
        await swim.focus()
        await expect(tip).to_contain_text("4 Average hours")
        await swim.blur()

        # The default tooltip is the usual line: North is 5 of 10.
        north = page.locator(".figure", has_text="Region").locator(".bar-row", has_text="North")
        await north.locator(".mark").hover()
        await expect(tip).to_have_text("50.0% (5)North")
        assert await north.locator(".mark").get_attribute("aria-label") == "North: 50.0% (5)"

        # Off: no tooltip, but the mark keeps its label for keyboards and readers.
        hours = page.locator(".figure", has_text="Hours").locator("rect.mark").first
        await hours.hover()
        await page.wait_for_timeout(200)
        await expect(tip).to_be_hidden()
        assert await hours.get_attribute("aria-label") == "1: 1"

        # Tooltips never gate a value: the extra is a column of the table view.
        await sport.get_by_role("tab", name="Table").click()
        await expect(sport.locator("th", has_text="Average hours")).to_be_visible()
        swim_row = sport.locator("tr", has_text="Swimming")
        await expect(swim_row.locator("td").last).to_have_text("4")
        await browser.close()
    assert not errors, errors


async def test_tooltip_in_the_editor(server, kobo):  # noqa: F811
    """Chosen rows, an extra value and a caption, set in the panel, shown on the canvas
    and saved."""
    from kobo_dash.app import SESSION_COOKIE
    from tests.browser.test_editor_browser import session_cookie
    from tests.browser.test_viewer_browser import SPEC as SPORTS

    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, SPORTS, "mcp")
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
        cell = page.locator(".ed-cell", has_text="Sports people play now")
        await cell.get_by_role("heading", name="Sports people play now").click()
        panel = page.get_by_label("Edit widget")
        await panel.locator("summary", has_text="Tooltip").click()
        await panel.get_by_label("Shows", exact=True).select_option("rows")
        await panel.get_by_role("button", name="+ Add a value").click()
        extra = panel.get_by_role("group", name="Extra value 1")
        await expect(extra.get_by_label("Label")).to_have_value("Average Hours")
        await panel.get_by_label("Caption").fill("From the sample")

        # Swimming: rows 1 3 4 7 8 played it, 5 of the 8 who answered; hours 2 1 3 2 10.
        mark = cell.locator(".bar-row", has_text="Swimming").locator(".mark")
        await expect(mark).to_have_attribute("aria-label", re.compile("From the sample"))
        await mark.hover()
        tip = page.locator(".tooltip")
        await expect(tip).to_contain_text("62.5% of those who answered")
        await expect(tip).to_contain_text("3.6 Average Hours")
        await expect(tip).to_contain_text("From the sample")
        await page.screenshot(path=str(SHOTS / "editor-tooltip.png"))

        await page.get_by_role("button", name="Save").click()
        await expect(page.get_by_text("Viewers see it now.")).to_be_visible()
        await browser.close()
    assert not errors, errors
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        spec, _ = await views.current_spec(s, d)
    t = spec.widget("played").tooltip
    assert t.show == ["count", "pct", "base"] and t.caption == "From the sample"
    assert [(x.label, x.measure.op, x.measure.field) for x in t.extra] == [
        ("Average Hours", "mean", "hours")
    ]
