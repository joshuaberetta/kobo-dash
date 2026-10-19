"""House styles in Chromium (plans/themes-plan.md): each style in light and dark, an open
viewer repainting when the owner picks another, the admin's style cards, and the editor
previewing in the saved style.

    uv run pytest -m browser tests/browser/test_house_browser.py

Screenshots go to $SCREENSHOTS (default /tmp/kobo-dash-shots) as house-<style>-<mode>.png.
"""

import asyncio
import copy

import pytest
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from kobo_dash import db, house, poller, settings, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_editor_browser import session_cookie
from tests.browser.test_viewer_browser import SHOTS, SPEC, mode, server  # noqa: F401  (fixture)
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser


def _rgb(hex_: str) -> str:
    r, g, b = bytes.fromhex(hex_[1:])
    return f"rgb({r}, {g}, {b})"


def _header(style: str, dark: bool) -> str:
    return house.effective(house.resolve_style(style), "dark" if dark else "light")["--header-bg"]


async def _theme(slug: str, **theme) -> None:
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        await settings.presentation(
            s,
            d,
            title=d.title,
            language=None,
            style=theme.pop("style"),
            mode=theme.pop("mode", "auto"),
            axes=theme,
            accent=None,
            min_n=None,
            approved_only=False,
        )
        await s.commit()


async def test_house_styles(server, kobo):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    spec = copy.deepcopy(SPEC)
    # A second page, so the header has tabs to style.
    more = {"widgets": [{"id": "note", "type": "text", "markdown": "More to come."}]}
    spec["pages"].append({"id": "more", "title": "More", "rows": [more]})
    spec["pages"][0].setdefault("title", "Overview")
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
    slug = d.slug
    await mode(slug, "public")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        header = page.locator(".dash-header")

        for style in house.STYLE_NAMES:
            for dark in (False, True):
                await _theme(slug, style=style, mode="dark" if dark else "light")
                await page.goto(f"{server}/d/{slug}")
                await expect(page.get_by_text("Sports people play now")).to_be_visible()
                await expect(header).to_have_css("background-color", _rgb(_header(style, dark)))
                await page.wait_for_timeout(500)  # bars finish growing
                name = f"house-{style}-{'dark' if dark else 'light'}.png"
                await page.screenshot(path=str(SHOTS / name), full_page=True)

        # Inter is loaded for the Kobo styles, from our own origin.
        assert await page.evaluate("document.fonts.check('16px Inter')")
        font = await page.locator(".dash-header h1").evaluate("e => getComputedStyle(e).fontFamily")
        assert font.startswith('"Inter"') or font.startswith("Inter")

        # An open viewer repaints when the owner picks another style, with no reload.
        await _theme(slug, style="classic", mode="light")
        await page.goto(f"{server}/d/{slug}")
        await expect(header).to_have_css("background-color", _rgb(_header("classic", False)))
        await page.evaluate("window.__same = true")
        await _theme(slug, style="ocean", mode="light", pills="tint")
        await expect(header).to_have_css("background-color", _rgb(_header("ocean", False)))
        assert await page.evaluate("window.__same === true")
        root = page.locator(".viz-root")
        await expect(root).to_have_attribute("data-pills", "tint")
        # Back to standard: nothing the styles set is left behind.
        await _theme(slug, style="standard", mode="light")
        await expect(header).to_have_css("background-color", _rgb("#fcfcfb"))
        assert await root.evaluate("e => e.getAttribute('style') || ''") == ""

        # The admin's style cards, and the editor previewing in the saved style.
        await _theme(slug, style="lagoon", mode="light")
        context = await browser.new_context(viewport={"width": 1440, "height": 950})
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        admin = await context.new_page()
        admin.on("pageerror", lambda e: errors.append(str(e)))
        await admin.goto(f"{server}/admin/d/{slug}#presentation")
        cards = admin.locator("label.style-option")
        await expect(cards).to_have_count(len(house.STYLE_NAMES))
        lagoon = admin.locator(".sw-lagoon .sw-head")
        await expect(lagoon).to_have_css("background-color", _rgb("#14545a"))
        await expect(admin.locator("input[name=style][value=lagoon]")).to_be_checked()
        await admin.locator("fieldset.styles").screenshot(path=str(SHOTS / "house-admin.png"))
        await admin.goto(f"{server}/admin/d/{slug}/layout")
        preview = admin.locator(".ed-preview .dash-header")
        await expect(preview).to_have_css("background-color", _rgb("#14545a"))
        await admin.wait_for_timeout(400)
        await admin.screenshot(path=str(SHOTS / "house-editor.png"))
        await browser.close()
    assert errors == []
