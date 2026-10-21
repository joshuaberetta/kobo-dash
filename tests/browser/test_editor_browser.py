"""The layout editor and the admin pages, in Chromium (Playwright) against a real server.

    uv run pytest -m browser            (as test_viewer_browser.py)

The owner is signed in with a session cookie signed the way Starlette's middleware signs
it, since signing in for real goes through kobo-mcp. The dashboard stays offline: the
editor previews from the owner's endpoints, not the viewer's.
"""

import asyncio
import base64
import json

import pytest
from itsdangerous import TimestampSigner
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from kobo_dash import db, poller, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.config import get_settings
from kobo_dash.login import SESSION_OWNER
from kobo_dash.models import Dashboard, SpecRevision
from tests import helpers
from tests.browser.test_viewer_browser import SHOTS, SPEC, server  # noqa: F401  (fixture)
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser


def session_cookie(owner_id: int) -> str:
    data = base64.b64encode(json.dumps({SESSION_OWNER: owner_id}).encode())
    return TimestampSigner(get_settings().secret_key).sign(data).decode()


async def test_editor(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        first, _ = await views.save_spec(s, d, SPEC, "mcp")
    slug = d.slug

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 950})
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        # The admin pages.
        await page.goto(f"{server}/admin")
        await expect(page.get_by_role("heading", name="Your dashboards")).to_be_visible()
        await page.screenshot(path=str(SHOTS / "admin-home.png"), full_page=True)
        await page.get_by_role("link", name="Settings").click()
        await expect(page.get_by_role("heading", name="Who can see it")).to_be_visible()
        await page.screenshot(path=str(SHOTS / "admin-settings.png"), full_page=True)

        # The editor, from the settings page.
        await page.locator(".page-head").get_by_role("link", name="Edit layout").click()
        hero = page.locator(".kpi-value.hero")
        await expect(hero).to_have_text("10")
        await expect(page.get_by_text("Sports people play now").first).to_be_visible()
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(SHOTS / "editor.png"))

        # Drag "Main sport, by region" (row 3) to the top, as a row of its own.
        cell = page.locator(".ed-cell", has_text="Main sport, by region")
        await cell.locator(".ed-strip").drag_to(page.locator(".ed-gap").first)
        first_row = page.locator(".ed-row").first
        await expect(first_row.locator(".ed-cell")).to_have_count(1)
        await expect(first_row).to_contain_text("Main sport, by region")
        await expect(page.get_by_text("Unsaved changes")).to_be_visible()

        # Then beside "Responses" (now row 2): drop on its right half.
        target = page.locator(".ed-cell", has_text="Responses").first
        box = await target.bounding_box()
        await (
            page.locator(".ed-cell", has_text="Main sport, by region")
            .locator(".ed-strip")
            .drag_to(target, target_position={"x": box["width"] - 20, "y": box["height"] / 2})
        )
        await expect(page.locator(".ed-row").first.locator(".ed-cell")).to_have_count(2)

        # Undo puts it back on a row of its own; redo again.
        await page.get_by_role("button", name="Undo").click()
        await expect(page.locator(".ed-row").first.locator(".ed-cell")).to_have_count(1)
        await page.get_by_role("button", name="Redo").click()
        await expect(page.locator(".ed-row").first.locator(".ed-cell")).to_have_count(2)

        # Add a bar chart in a new row and point it at another question.
        await page.get_by_role("button", name="+ Add a widget in a new row").click()
        await page.get_by_role("button", name="Bar chart").click()
        panel = page.get_by_label("Edit widget")
        await expect(panel.get_by_role("heading", name="Bar chart")).to_be_visible()
        await panel.get_by_label("Title", exact=True).fill("Regions")
        await panel.get_by_label("Question").select_option("region")
        added = page.locator(".ed-cell", has_text="Regions")
        await expect(added.locator(".bar-row")).to_have_count(2)
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOTS / "editor-inspector.png"))

        # Delete the histogram from its strip.
        await (
            page.locator(".ed-cell", has_text="Hours a week")
            .filter(has=page.locator(".ed-kind", has_text="Histogram"))
            .get_by_role("button", name="Delete")
            .click()
        )
        await expect(page.locator(".ed-kind", has_text="Histogram")).to_have_count(0)

        # A second page, renamed.
        await page.get_by_role("button", name="+ Page").click()
        await page.get_by_label("Tab title").fill("Details")
        await expect(page.get_by_role("tab", name="Details")).to_be_visible()
        await expect(page.get_by_text("This page is empty.")).to_be_visible()
        await page.get_by_role("tab", name="Overview").click()

        await page.get_by_role("button", name="Save").click()
        await expect(page.get_by_text("Viewers see it now.")).to_be_visible()
        await expect(page.get_by_text("Saved · revision")).to_be_visible()

        # The settings page's History lists it as ours.
        await page.get_by_role("link", name="← Settings").click()
        await expect(page.locator("#history")).to_contain_text("Layout edited")
        await browser.close()
    assert not errors, errors

    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        rev = await s.get(SpecRevision, d.spec_revision_id)
    assert rev.id != first.id and rev.author == "admin"
    spec = rev.spec
    assert [w["id"] for w in spec["pages"][0]["rows"][0]["widgets"]] == ["responses", "main"]
    ids = [w["id"] for p in spec["pages"] for r in p["rows"] for w in r["widgets"]]
    assert "hours_hist" not in ids
    bar = next(
        w
        for p in spec["pages"]
        for r in p["rows"]
        for w in r["widgets"]
        if w.get("title") == "Regions"
    )
    assert bar["type"] == "bar" and bar["field"] == "region"
    assert [p.get("title") for p in spec["pages"]] == ["Overview", "Details"]


async def test_calculated_tiles_in_the_editor(server, kobo):  # noqa: F811
    """A validation-status calculated field from its template, shown as tiles, and a
    KPI with a target: built in the editor and saved."""
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, SPEC, "mcp")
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
        await expect(page.locator(".kpi-value.hero")).to_have_text("10")

        await page.get_by_label("Add a calculated field").select_option(
            label="Validation status, with “Not validated”"
        )
        await page.get_by_role("button", name="+ Add a widget in a new row").click()
        await page.get_by_role("button", name="Tiles").click()
        panel = page.get_by_label("Edit widget")
        await panel.get_by_label("Question").select_option("calc:c1")
        await panel.get_by_label("Title", exact=True).fill("Validation")
        tiles = page.locator(".ed-cell", has_text="Validation").locator(".tile")
        await expect(tiles).to_have_count(4)
        await expect(tiles.filter(has_text="Not validated").locator(".tile-value")).to_have_text(
            "5"
        )

        # The hero KPI gets a target.
        await page.locator(".ed-cell", has_text="Responses").first.click()
        await page.get_by_label("Edit widget").get_by_label("Target").fill("40")
        await expect(page.get_by_text("25% of the target, 40")).to_be_visible()
        await page.get_by_role("button", name="Save").click()
        await expect(page.get_by_text("Viewers see it now.")).to_be_visible()
        await page.locator(".ed-cell", has_text="Validation").last.scroll_into_view_if_needed()
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(SHOTS / "editor-tiles.png"))
        await browser.close()
    assert not errors, errors
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        spec, _ = await views.current_spec(s, d)
    assert spec.calculated[0].id == "c1" and spec.widget("responses").target == 40
