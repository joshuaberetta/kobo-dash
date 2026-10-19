"""A draft narrative in the layout editor, in Chromium (secondary-evidence-plan.md step
2): placeholders filled from the data, a numbered citation with its source under the
text, the Details tab, and nothing of it on the public page.

    uv run pytest -m browser tests/browser/test_narrative_browser.py
"""

import asyncio

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import access, db, evidence, poller, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_editor_browser import session_cookie
from tests.browser.test_viewer_browser import SHOTS, server  # noqa: F401  (fixture)
from tests.sample import CONTENT, rows
from tests.test_evidence import HNO, PIN

pytestmark = pytest.mark.browser

SPEC = {
    "title": "Sports",
    "pages": [
        {
            "id": "p1",
            "rows": [
                {
                    "widgets": [
                        {"id": "sport", "type": "bar", "field": "g/sport", "title": "Main sport"}
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "n1",
                            "type": "narrative",
                            "title": "Water and sport",
                            "kind": "synthesis",
                            "body": "**{{sport.top1.label}}** is the most common sport: "
                            "{{sport.pct:swim}} of the {{sport.n}} who answered. Nationally, "
                            "4.1 million people need WASH assistance [[hno_wash_pin]].",
                        }
                    ]
                },
            ],
        }
    ],
}


async def test_draft_narrative(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        await evidence.save(s, o, [HNO], [PIN])
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    slug = d.slug

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        await page.goto(f"{server}/admin/d/{slug}/layout")
        story = page.locator(".narrative")
        await expect(story).to_be_visible()
        await expect(story.locator(".narrative-draft")).to_have_text("Draft")
        values = story.locator(".narrative-value")
        await expect(values).to_have_text(["Swimming", "55.6%", "9"])
        await expect(story.locator("strong")).to_have_text("Swimming")
        cite = story.locator("sup.cite a")
        await expect(cite).to_have_text("1")
        assert await cite.get_attribute("title") == PIN["claim"]["en"]
        source = story.locator(".narrative-source")
        await expect(source).to_contain_text("OCHA")
        await expect(source).to_contain_text("Se estima que 4,1 millones")
        link = source.locator("a")
        assert await link.get_attribute("href") == HNO["url"]
        assert await link.get_attribute("rel") == "noopener noreferrer"
        rule = await story.evaluate("e => getComputedStyle(e).borderLeftWidth")
        assert rule == "3px", rule  # a synthesis is set apart by a side rule
        await page.wait_for_timeout(300)
        await story.screenshot(path=str(SHOTS / "narrative-draft.png"))

        # By its title: the Details tab hides the text itself.
        figure = page.locator(".figure", has=page.get_by_role("heading", name="Water and sport"))
        await figure.get_by_role("tab", name="Details").click()
        await expect(figure.locator("code", has_text="sport.pct:swim")).to_be_visible()
        await expect(figure.get_by_text("Swimming: from “Main sport”, n = 9")).to_be_visible()
        await figure.screenshot(path=str(SHOTS / "narrative-details.png"))

        # The public page has the bar, not the draft.
        viewer = await context.new_page()
        await viewer.goto(f"{server}/d/{slug}")
        await expect(viewer.get_by_text("Main sport").first).to_be_visible()
        await expect(viewer.locator(".narrative")).to_have_count(0)

        await browser.close()
    assert errors == []
