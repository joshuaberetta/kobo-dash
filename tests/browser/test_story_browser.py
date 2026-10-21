"""Stories in Chromium (plans/story-plan.md, step 1): the cover, chapters, the sticky
nav with its scrollspy and progress, #links, the explore chapter's filters and
cross-filters, live data without moving the reader, the "updated" pill, the language
switch, mobile, print and reduced motion, and every house style in both modes.

    uv run pytest -m browser tests/browser/test_story_browser.py

Screenshots go to $SCREENSHOTS (default /tmp/kobo-dash-shots) as story-*.png.
"""

import asyncio
import copy
import json

import pytest
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from kobo_dash import db, house, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_viewer_browser import ROOT, SHOTS, mode, server  # noqa: F401  (fixture)
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser
STORY = json.loads((ROOT / "examples/sports-story.json").read_text())


async def _story(kobo, spec=STORY) -> tuple[str, int]:
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
    await mode(d.slug, "public")
    return d.slug, pid


async def _save(slug: str, spec) -> None:
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        await views.save_spec(s, d, spec, "mcp")


def _errors(page) -> list[str]:
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    return errors


async def _top(page, selector: str) -> float:
    return await page.evaluate(f"document.querySelector({selector!r}).getBoundingClientRect().top")


async def _landed(page, selector: str, below: int = 80) -> None:
    """Smooth scrolling takes a moment: wait until `selector` is at the top. (Arrow
    functions: a bare expression is polled through eval, which the viewer's CSP blocks.)"""
    await page.wait_for_function(
        f"""() => {{
            const el = document.querySelector({selector!r});
            const top = el ? el.getBoundingClientRect().top : -1;
            return top >= 0 && top < {below};
        }}"""
    )


async def test_story(server, kobo):
    slug, pid = await _story(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors = _errors(page)
        await page.goto(f"{server}/d/{slug}")
        assert await page.title() == "What the sports survey found"

        # The cover, then every chapter on one page.
        await expect(page.get_by_role("heading", level=1)).to_have_text("What the sports survey found")
        await expect(page.locator(".story-dek")).to_contain_text("Who plays what")
        await expect(page.locator(".story-byline")).to_have_text("Sports club survey team · October 2026")
        responses = page.locator("#who .kpi-value.hero")
        await expect(responses).to_have_text("10")
        for title in ("Who we heard from", "What people play", "How much time they give it",
                      "Explore the data", "About this data"):
            await expect(page.get_by_role("heading", level=2, name=title)).to_be_attached()
        await expect(page.locator("#play .chapter-kicker")).to_have_text("Chapter two")
        # Figures sit under their chapter's h2 in the outline.
        await expect(page.locator("#play").get_by_role("heading", level=3, name="Main sport, by region")).to_be_visible()
        await expect(page.locator("#play .figure-subtitle").first).to_contain_text("Swimming is")
        await expect(page.locator(".text-callout")).to_contain_text("Key finding")
        # Narrative chapters have no filters; the explore chapter has them.
        await expect(page.locator(".filters")).to_have_count(1)
        assert await page.locator("#explore .filters").count() == 1
        nav = page.get_by_role("navigation", name="Chapters")
        await expect(nav.get_by_role("link")).to_have_count(5)
        await page.screenshot(path=str(SHOTS / "story-cover.png"))

        # The nav: a click goes to the chapter, which becomes the current one, in the #.
        await nav.get_by_role("link", name="How much time they give it").click()
        await expect(nav.locator("a.on")).to_have_text("How much time they give it")
        await expect(nav.locator('a[aria-current="location"]')).to_have_count(1)
        await page.wait_for_function("() => location.hash === '#time'")
        await _landed(page, "#time")
        # The nav stays on screen, and the progress bar has moved.
        assert await _top(page, ".story-nav") == 0
        scale = await page.evaluate(
            "getComputedStyle(document.querySelector('.story-progress div')).transform"
        )
        assert scale.startswith("matrix(") and not scale.startswith("matrix(0,")
        await page.screenshot(path=str(SHOTS / "story-chapter.png"))

        # Scrolling back to the top leaves no chapter current and no # behind.
        await page.evaluate("scrollTo(0, 0)")
        await page.wait_for_function("() => location.hash === ''")
        await expect(nav.locator("a.on")).to_have_count(0)

        # The lede's in-page link goes to the explore chapter; filters apply there only.
        await page.locator(".text-lede").get_by_role("link", name="explore the data").click()
        await page.wait_for_function("() => location.hash === '#explore'")
        explore = page.locator("#explore")
        await explore.get_by_role("button", name="Region: All").click()
        await page.get_by_role("option", name="North").click()
        await page.keyboard.press("Escape")
        region = explore.locator(".figure").filter(has=page.get_by_role("heading", name="Region"))
        await expect(region.locator(".n-line")).to_contain_text("n = 5 ")
        await expect(responses).to_have_text("10")  # the narrative's numbers are all the data
        # A cross-filter pick in the explore chapter: its chips, and nothing else moves.
        await explore.locator(".figure", has_text="Sports people play now").locator(
            ".bar-row.pickable"
        ).first.click()
        await expect(explore.locator(".picks")).to_contain_text("Showing only")
        await expect(responses).to_have_text("10")
        await page.screenshot(path=str(SHOTS / "story-explore.png"))

        # Live: new data updates the numbers in place and the reader stays where they are.
        await nav.get_by_role("link", name="What people play").click()
        await _landed(page, "#play")
        await page.wait_for_timeout(300)
        await page.evaluate("window.__stayed = true")
        before = await page.evaluate("scrollY")
        kobo.add(**{"g/sport": "golf", "g/played": "golf", "region": "north", "hours": "6"})
        await poller.poll(pid)
        await expect(responses).to_have_text("11", timeout=10_000)
        assert await page.evaluate("window.__stayed === true")
        assert abs(await page.evaluate("scrollY") - before) < 2

        # A new layout doesn't re-render under the reader: a pill offers the reload.
        changed = copy.deepcopy(STORY) | {"title": "The sports survey, revised"}
        await _save(slug, changed)
        pill = page.get_by_role("status").filter(has_text="This story was updated")
        await expect(pill).to_be_visible(timeout=10_000)
        await expect(page.get_by_role("heading", level=1)).to_have_text("What the sports survey found")
        await pill.get_by_role("button", name="Reload").click()
        await expect(page.get_by_role("heading", level=1)).to_have_text("The sports survey, revised")
        await page.wait_for_function("() => location.hash === '#play'")

        # Another language: the texts change and the reader keeps their chapter.
        await page.get_by_label("Language").select_option("Español (es)")
        await expect(page.locator("#who-title")).to_have_text("A quién escuchamos")
        await expect(page.locator(".story-dek")).to_contain_text("Quién practica")
        await _landed(page, "#play")
        assert await page.evaluate("location.hash") == "#play"

        # Print: no nav, no language select, every chapter.
        await page.emulate_media(media="print")
        assert await page.evaluate(
            "getComputedStyle(document.querySelector('.story-nav')).display"
        ) == "none"
        await page.emulate_media(media="screen")
        pdf = await page.pdf()
        assert pdf[:4] == b"%PDF"

        # The owner turns it back into a dashboard: the pill, then tabs.
        await _save(slug, copy.deepcopy(changed) | {"format": "dashboard"})
        await expect(pill).to_be_visible(timeout=10_000)
        await pill.get_by_role("button", name="Reload").click()
        await expect(page.locator("nav.tabs")).to_be_visible()
        await expect(page.get_by_role("tab", name="Explore the data")).to_be_visible()
        await browser.close()
    assert errors == [], errors


async def test_a_link_lands_and_mobile(server, kobo):
    slug, _ = await _story(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        # A #link straight to a row of a chapter.
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors = _errors(page)
        await page.goto(f"{server}/d/{slug}#regions")
        await _landed(page, "#regions", 120)
        await expect(page.locator(".story-nav a.on")).to_have_text("What people play")
        await page.close()

        # Mobile: the nav scrolls sideways and keeps the current chapter in sight.
        page = await browser.new_page(
            viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True
        )
        errors += _errors(page)
        await page.goto(f"{server}/d/{slug}#about")
        await expect(page.locator(".story-nav a.on")).to_have_text("About this data")
        inner = page.locator(".story-nav-in")
        assert await inner.evaluate("e => e.scrollWidth > e.clientWidth")
        assert await inner.evaluate("e => e.scrollLeft > 0")
        link = await page.locator(".story-nav a.on").bounding_box()
        assert link and 0 <= link["x"] and link["x"] + link["width"] <= 390
        # No sideways scroll on the page itself, full-width rows included.
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.evaluate("scrollTo(0, 0)")
        await page.screenshot(path=str(SHOTS / "story-mobile.png"))
        await page.close()

        # Reduced motion: no smooth scrolling.
        page = await browser.new_page(reduced_motion="reduce")
        await page.goto(f"{server}/d/{slug}")
        await expect(page.locator(".story-cover")).to_be_visible()
        assert await page.evaluate(
            "getComputedStyle(document.documentElement).scrollBehavior"
        ) == "auto"
        page2 = await browser.new_page()
        await page2.goto(f"{server}/d/{slug}")
        await expect(page2.locator(".story-cover")).to_be_visible()
        assert await page2.evaluate(
            "getComputedStyle(document.documentElement).scrollBehavior"
        ) == "smooth"
        await browser.close()
    assert errors == [], errors


def _rgb(hex_: str) -> str:
    r, g, b = bytes.fromhex(hex_[1:])
    return f"rgb({r}, {g}, {b})"


async def test_every_style_in_both_modes(server, kobo):
    slug, _ = await _story(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors = _errors(page)
        for style in house.STYLE_NAMES:
            await _save(slug, copy.deepcopy(STORY) | {"theme": {"style": style}})
            for scheme in ("light", "dark"):
                await page.emulate_media(color_scheme=scheme)
                await page.goto(f"{server}/d/{slug}")
                cover = page.locator(".story-cover")
                want = house.effective(house.resolve_style(style), scheme)["--header-bg"]
                await expect(cover).to_have_css("background-color", _rgb(want))
                await page.wait_for_timeout(200)
                await page.screenshot(path=str(SHOTS / f"story-{style}-{scheme}.png"))
        await browser.close()
    assert errors == [], errors
