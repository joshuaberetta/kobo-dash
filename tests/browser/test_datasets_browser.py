"""Two rounds appended into one dataset, in Chromium (tests/sample_rounds.py has the
numbers): a bar per round, a filter that reaches both datasets through `also`, and a
note on the widget a filter doesn't reach."""

import asyncio

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import dashboards, db, poller, views
from kobo_dash.models import Dashboard, Owner
from tests import helpers, test_sources
from tests.browser.test_viewer_browser import SHOTS, mode, server  # noqa: F401
from tests.sample_rounds import ROUND1, ROUND2, ROUNDS, round1, round2

pytestmark = pytest.mark.browser

SPEC = {
    "title": "Water, both rounds",
    "dataset": "rounds",
    "datasets": [ROUNDS],
    "filters": [
        {"id": "region", "field": "region", "kind": "select", "also": {"main": "region"}},
        {"id": "size", "field": "hh_size", "kind": "number_range", "label": "Household size"},
    ],
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {"id": "n", "type": "kpi", "title": "Households, both rounds"},
                        {"id": "r1", "type": "kpi", "dataset": "main", "title": "Round 1 only"},
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "src",
                            "type": "bar",
                            "field": "water_source",
                            "by": "_round",
                            "title": "Water source by round",
                        }
                    ]
                },
            ],
        }
    ],
}


async def test_rounds_in_the_viewer(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(ROUND1, round1())
    second = kobo.another(test_sources.UID2)
    second.load(ROUND2, round2())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        owner = await s.get(Owner, o.id)
        source = await dashboards.add_source(s, d, owner, test_sources.UID2, "r2")
        other = source.project_id
    for p in (pid, other):
        assert (await poller.poll(p)).status == "ok"
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
    await mode(d.slug, "public")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{server}/d/{d.slug}")
        both = page.locator(".figure", has_text="Households, both rounds")
        only = page.locator(".figure", has_text="Round 1 only")
        await expect(both.locator(".kpi-value")).to_have_text("9")
        await expect(only.locator(".kpi-value")).to_have_text("5")
        bar = page.locator(".figure", has_text="Water source by round")
        await expect(bar).to_contain_text("Round 1")
        await expect(bar).to_contain_text("Round 2")
        await page.screenshot(path=str(SHOTS / "datasets-rounds.png"), full_page=True)

        # The household-size filter is on the rounds only: round 1's KPI says so.
        await only.get_by_role("tab", name="Details").click()
        await expect(only).to_contain_text("Not filtered by Household size")

        # Region reaches both: north is 4 households across rounds, 3 in round 1.
        await page.get_by_role("button", name="Region: All").click()
        await page.get_by_role("option", name="North").click()
        await page.keyboard.press("Escape")
        await expect(both.locator(".kpi-value")).to_have_text("4")
        await only.get_by_role("tab", name="Chart").click()
        await expect(only.locator(".kpi-value")).to_have_text("3")
        await browser.close()
    assert not errors, errors
