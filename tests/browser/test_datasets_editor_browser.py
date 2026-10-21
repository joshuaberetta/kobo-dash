"""Datasets in the layout editor, in Chromium (plans/datasets-plan.md step 6): a widget
switched to a dataset of two appended rounds (tests/sample_rounds.py), then the
recode edited in the Data panel: the bar and the report change, and it saves."""

import asyncio
import json

import pytest
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from kobo_dash import dashboards, db, poller, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.models import Dashboard, Owner, SpecRevision
from tests import helpers, test_sources
from tests.browser.test_editor_browser import session_cookie
from tests.browser.test_viewer_browser import SHOTS, server  # noqa: F401
from tests.sample_rounds import ROUND1, ROUND2, ROUNDS, round1, round2

pytestmark = pytest.mark.browser

SPEC = {
    "title": "Water",
    "datasets": [ROUNDS],
    "pages": [
        {
            "id": "p",
            "rows": [
                {"widgets": [{"id": "w", "type": "bar", "title": "Regions", "field": "region"}]}
            ],
        }
    ],
}


async def test_datasets_in_the_editor(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(ROUND1, round1())
    kobo.another(test_sources.UID2).load(ROUND2, round2())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        src = await dashboards.add_source(s, d, await s.get(Owner, o.id), test_sources.UID2, "r2")
        other = src.project_id
    for p in (pid, other):
        assert (await poller.poll(p)).status == "ok"
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, SPEC, "mcp")
    slug = d.slug

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 1000})
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await page.goto(f"{server}/admin/d/{slug}/layout")
        cell = page.locator(".ed-cell", has_text="Regions")
        await expect(cell.locator(".bar-row")).to_have_count(2)  # round 1: north, south

        # Switch the widget to both rounds, then to the merged water question.
        await cell.click()
        panel = page.get_by_label("Edit widget")
        await panel.get_by_label("Dataset").select_option("rounds")
        await expect(cell.locator(".bar-row")).to_have_count(3)  # round 2 adds east
        await panel.get_by_label("Question").select_option("water_source")
        bars = cell.locator(".bar-row")
        # borehole 3, tap 2, river 1, rain 1, well 1, piped 1
        await expect(bars).to_have_count(6)
        await expect(bars.first).to_contain_text("Borehole")
        await expect(bars.first).to_contain_text("(3)")

        # The Data panel says what the recode missed; map "well" too.
        await page.keyboard.press("Escape")
        data = page.get_by_label("Data", exact=True)
        rounds = data.get_by_label("Dataset rounds")
        await expect(rounds).to_contain_text("9 rows")
        await expect(rounds).to_contain_text("1 answer the recode didn't cover: well (1)")
        await expect(rounds).to_contain_text("Not in main: test")
        await data.scroll_into_view_if_needed()
        await data.screenshot(path=str(SHOTS / "editor-data.png"))
        await rounds.get_by_role("button", name="Edit rounds").click()
        box = rounds.get_by_label("rounds as JSON")
        definition = json.loads(await box.input_value())
        definition["from"][0]["steps"][1]["map"]["well"] = "borehole"
        await box.fill(json.dumps(definition, indent=2))
        await rounds.get_by_role("button", name="Apply").click()
        await expect(bars).to_have_count(5)
        await expect(bars.first).to_contain_text("(4)")
        await expect(rounds).not_to_contain_text("didn't cover")

        await page.get_by_role("button", name="Save").click()
        await expect(page.get_by_text("Saved · revision")).to_be_visible()

        # The settings page's Data card says the same.
        await page.goto(f"{server}/admin/d/{slug}#data")
        card = page.locator("#data")
        await expect(card).to_contain_text("Both rounds")
        await expect(card).to_contain_text("9 rows")
        await expect(card).to_contain_text("1 duplicate row merged")
        await expect(card).not_to_contain_text("didn't cover")
        await card.screenshot(path=str(SHOTS / "admin-data.png"))
        await browser.close()
    assert not errors, errors

    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        spec = (await s.get(SpecRevision, d.spec_revision_id)).spec
    widget = spec["pages"][0]["rows"][0]["widgets"][0]
    assert (widget["dataset"], widget["field"]) == ("rounds", "water_source")
    assert spec["datasets"][0]["from"][0]["steps"][1]["map"] == {
        "borehole_pump": "borehole",
        "well": "borehole",
    }
