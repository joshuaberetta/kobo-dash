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


async def test_publishing_reaches_open_tabs(server, kobo):  # noqa: F811
    from kobo_dash import publishing

    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    with_refs = {
        **SPEC,
        "filters": [{"id": "f1", "field": "region", "kind": "select"}],
        "pages": [
            {
                "id": "p1",
                "rows": [
                    *SPEC["pages"][0]["rows"],
                    {"widgets": [{"id": "refs", "type": "references", "title": "Sources"}]},
                ],
            }
        ],
    }
    async with db.session() as s:
        await evidence.save(s, o, [HNO], [PIN])
        d = await s.get(Dashboard, d.id)
        rev, problems = await views.save_spec(s, d, with_refs, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    slug = d.slug

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await (
            await browser.new_context(viewport={"width": 1280, "height": 1000})
        ).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{server}/d/{slug}")
        await expect(page.get_by_text("Main sport").first).to_be_visible()
        await expect(page.locator(".narrative")).to_have_count(0)
        await expect(page.locator(".references")).to_have_count(0)  # nothing cited yet
        await expect(page.get_by_text("Nothing on this page cites a source yet.")).to_be_visible()

        # Published: the open tab shows it by itself, with its citation and the sources.
        async with db.session() as s:
            d = await s.get(Dashboard, d.id)
            await publishing.publish(s, d, None, rev.id, "mcp")
        story = page.locator(".narrative")
        await expect(story).to_be_visible(timeout=10_000)
        await expect(story.locator(".narrative-draft")).to_have_count(0)
        await expect(story.locator(".narrative-value")).to_have_text(["Swimming", "55.6%", "9"])
        await expect(story.locator("sup.cite a")).to_have_text("1")
        await expect(story.locator(".narrative-sources")).to_have_count(0)  # in the block below
        refs = page.locator(".references")
        await expect(refs).to_contain_text("OCHA")
        await expect(refs.locator(".cite-n")).to_have_text(["1"])
        await page.locator(".figure", has=story).screenshot(
            path=str(SHOTS / "narrative-published.png")
        )
        await refs.screenshot(path=str(SHOTS / "narrative-references.png"))

        # A filter leaves the text whole, and says so.
        await page.get_by_role("button", name="Region: All").click()
        await page.get_by_role("option", name="North").click()
        await page.keyboard.press("Escape")
        await expect(story.locator(".narrative-filtered")).to_be_visible()
        await expect(story.locator(".narrative-value")).to_have_text(["Swimming", "55.6%", "9"])

        # An edited draft doesn't reach viewers until it is published again.
        edited = {**with_refs}
        edited["pages"] = [
            {
                "id": "p1",
                "rows": [
                    with_refs["pages"][0]["rows"][0],
                    {
                        "widgets": [
                            {**SPEC["pages"][0]["rows"][1]["widgets"][0], "body": "Changed."}
                        ]
                    },
                    with_refs["pages"][0]["rows"][2],
                ],
            }
        ]
        async with db.session() as s:
            d = await s.get(Dashboard, d.id)
            await views.save_spec(s, d, edited, "mcp")
        await page.wait_for_timeout(1500)  # the layout event, and its refetch
        await expect(story).to_contain_text("is the most common sport")

        # New answers move swim past 5 points: the open tab updates, with a note.
        for _ in range(3):
            kobo.add(**{"g/sport": "golf", "region": "north"})
        await poller.poll(pid)
        await expect(story.locator(".narrative-written")).to_contain_text(
            "with 10 responses; there are now 13.", timeout=10_000
        )
        await expect(story.locator(".narrative-value")).to_have_text(["Swimming", "41.7%", "12"])
        await page.locator(".figure", has=story).screenshot(
            path=str(SHOTS / "narrative-review.png")
        )
        await browser.close()
    assert errors == []
