"""The editor's story tools in Chromium (plans/story-plan.md, step 4): switch a dashboard
to a story, fill its cover and a chapter, build a two-step scrolly from scratch (a
graphic of two widgets, a top-1 step and a step that shows the other and highlights an
answer), preview it scrolling, save, and play it in the viewer.

    uv run pytest -m browser tests/browser/test_story_editor_browser.py
"""

import pytest
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from kobo_dash import access, db, poller, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_editor_browser import session_cookie
from tests.browser.test_story_browser import _errors, _to_step
from tests.browser.test_viewer_browser import SHOTS, SPEC, server  # noqa: F401  (fixture)
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser


async def test_a_scrolly_from_scratch(server, kobo):  # noqa: F811
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, SPEC, "mcp")
        await access.set_access(s, d, "public")
    slug = d.slug

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 950})
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        errors = _errors(page)
        await page.goto(f"{server}/admin/d/{slug}/layout")
        panel = page.locator(".ed-panel")

        # A story, its cover and the chapter.
        await page.get_by_role("radio", name="Story").click()
        await panel.get_by_label("Standfirst").fill("What members told us.")
        await panel.get_by_label("Label").fill("Chapter one")
        await expect(panel.get_by_label("Chapter title")).to_have_value("Overview")
        # A row at reading width, and a subtitle on a chart.
        await page.get_by_label("Width of row 1").select_option("column")
        await page.locator(".ed-cell", has_text="Sports people play now").first.click()
        await panel.get_by_label("Subtitle").fill("Swimming leads")
        await panel.get_by_role("button", name="Close").click()

        # A scrolly section: it starts with a bar chart and one step.
        await page.get_by_role("button", name="+ Add a scrolly section").click()
        await expect(panel.get_by_role("heading", name="Scrolly section")).to_be_visible()
        # A donut beside the bar in the graphic.
        await panel.get_by_role("button", name="+ Add to the graphic").click()
        await page.locator(".ed-type", has_text="Donut").click()
        await expect(panel.get_by_role("heading", name="Donut")).to_be_visible()
        # Graphic widgets have no row position.
        await expect(panel.get_by_text("Position")).to_have_count(0)
        await panel.get_by_role("button", name="← The scrolly section").click()

        # Step one: its text, and the most common answer.
        await panel.get_by_role("button", name="1. What this shows.").click()
        await expect(panel.get_by_role("heading", name="Step 1 of 1")).to_be_visible()
        await panel.get_by_label("Text", exact=True).fill("Swimming is what most members play.")
        await panel.get_by_label("Highlight").select_option("top")
        steps = page.locator(".ed-steps .ed-step")
        await expect(steps.nth(0).locator(".bar-row.marked")).to_have_count(1, timeout=10_000)

        # Step two: the donut, with golf highlighted.
        await panel.get_by_role("button", name="Back to the section").click()
        await panel.get_by_role("button", name="+ Add a step").click()
        await expect(panel.get_by_role("heading", name="Step 2 of 2")).to_be_visible()
        await panel.get_by_label("Text", exact=True).fill("As a main sport, golf comes second.")
        await panel.get_by_label("Shows").select_option(index=2)  # the donut, second in the graphic
        await panel.get_by_label("Highlight").select_option("names")
        await panel.get_by_label("Golf").check()
        await expect(steps).to_have_count(2)
        await expect(steps.nth(1).locator(".legend .marked")).to_contain_text(
            "Golf", timeout=10_000
        )
        await page.screenshot(path=str(SHOTS / "story-editor-steps.png"))

        # The real scroll view, inside the canvas.
        await page.get_by_role("button", name="Preview scrolling").click()
        await expect(page.locator(".ed-scroll-preview .scrolly")).to_be_attached()
        await page.get_by_role("button", name="Show the steps").click()

        await page.get_by_role("button", name="Save").click()
        await expect(page.get_by_text("Saved · revision")).to_be_visible()

        async with db.session() as s:
            dd = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
            spec, _ = await views.current_spec(s, dd)
        assert spec.format == "story" and spec.story.dek == "What members told us."
        p0 = spec.pages[0]
        assert p0.kicker == "Chapter one" and p0.rows[0].width == "column"
        assert spec.widget("played").subtitle == "Swimming leads"
        row = p0.rows[-1]
        assert row.scrolly is not None and [w.type for w in row.scrolly.graphic] == ["bar", "donut"]
        one, two = row.scrolly.steps
        assert one.highlight.top == 1 and one.text.markdown.startswith("Swimming")
        assert two.show == row.scrolly.graphic[1].id and two.highlight == ["golf"]

        # The viewer plays it.
        viewer = await context.new_page()
        await viewer.goto(f"{server}/d/{slug}")
        await expect(viewer.locator(".story-dek")).to_have_text("What members told us.")
        await _to_step(viewer, two.id)
        layer = viewer.locator(".scrolly-layer.on")
        await expect(layer.locator(".donut-wrap")).to_be_visible()
        await expect(layer.locator(".legend .marked")).to_contain_text("Golf")
        await browser.close()
    assert errors == [], errors
