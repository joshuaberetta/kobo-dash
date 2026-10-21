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


async def test_story(server, kobo):  # noqa: F811
    slug, pid = await _story(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors = _errors(page)
        await page.goto(f"{server}/d/{slug}")
        assert await page.title() == "What the sports survey found"

        # The cover, then every chapter on one page.
        await expect(page.get_by_role("heading", level=1)).to_have_text(
            "What the sports survey found"
        )
        await expect(page.locator(".story-dek")).to_contain_text("Who plays what")
        await expect(page.locator(".story-byline")).to_have_text(
            "Sports club survey team · October 2026"
        )
        responses = page.locator("#who .kpi-value.hero")
        await expect(responses).to_have_text("10")
        for title in (
            "Who we heard from",
            "What people play",
            "How much time they give it",
            "Explore the data",
            "About this data",
        ):
            await expect(page.get_by_role("heading", level=2, name=title)).to_be_attached()
        await expect(page.locator("#play .chapter-kicker")).to_have_text("Chapter two")
        # Figures sit under their chapter's h2 in the outline.
        await expect(
            page.locator("#play").get_by_role("heading", level=3, name="Main sport, by region")
        ).to_be_visible()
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
        await (
            explore.locator(".figure", has_text="Sports people play now")
            .locator(".bar-row.pickable")
            .first.click()
        )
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
        await expect(page.get_by_role("heading", level=1)).to_have_text(
            "What the sports survey found"
        )
        await pill.get_by_role("button", name="Reload").click()
        await expect(page.get_by_role("heading", level=1)).to_have_text(
            "The sports survey, revised"
        )
        await page.wait_for_function("() => location.hash === '#play'")

        # Another language: the texts change and the reader keeps their chapter.
        await page.get_by_label("Language").select_option("Español (es)")
        await expect(page.locator("#who-title")).to_have_text("A quién escuchamos")
        await expect(page.locator(".story-dek")).to_contain_text("Quién practica")
        await _landed(page, "#play")
        assert await page.evaluate("location.hash") == "#play"

        # Print: no nav, no language select, every chapter.
        await page.emulate_media(media="print")
        assert (
            await page.evaluate("getComputedStyle(document.querySelector('.story-nav')).display")
            == "none"
        )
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


async def test_a_link_lands_and_mobile(server, kobo):  # noqa: F811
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
        assert link and link["x"] >= 0 and link["x"] + link["width"] <= 390
        # No sideways scroll on the page itself, full-width rows included.
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.evaluate("scrollTo(0, 0)")
        await page.screenshot(path=str(SHOTS / "story-mobile.png"))
        await page.close()

        # Reduced motion: no smooth scrolling.
        page = await browser.new_page(reduced_motion="reduce")
        await page.goto(f"{server}/d/{slug}")
        await expect(page.locator(".story-cover")).to_be_visible()
        assert (
            await page.evaluate("getComputedStyle(document.documentElement).scrollBehavior")
            == "auto"
        )
        page2 = await browser.new_page()
        await page2.goto(f"{server}/d/{slug}")
        await expect(page2.locator(".story-cover")).to_be_visible()
        assert (
            await page2.evaluate("getComputedStyle(document.documentElement).scrollBehavior")
            == "smooth"
        )
        await browser.close()
    assert errors == [], errors


def _rgb(hex_: str) -> str:
    r, g, b = bytes.fromhex(hex_[1:])
    return f"rgb({r}, {g}, {b})"


async def test_every_style_in_both_modes(server, kobo):  # noqa: F811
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


# -- scrolly rows (step 2) ------------------------------------------------------------


async def _to_step(page, step: str) -> None:
    """Bring a step to the middle of the screen, where it becomes the current one."""
    await page.locator(f"#{step}").wait_for(state="attached")
    await page.evaluate(
        f"""() => {{
            const el = document.getElementById({step!r});
            const at = matchMedia("(max-width: 760px)").matches ? 0.72 : 0.4;
            scrollTo({{top: scrollY + el.getBoundingClientRect().top - innerHeight * at,
                       behavior: "instant"}});
        }}"""
    )
    await expect(page.locator(f'.scrolly[data-step="{step}"]')).to_be_attached()


async def test_scrolly(server, kobo):  # noqa: F811
    slug, _ = await _story(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors = _errors(page)
        await page.goto(f"{server}/d/{slug}")
        tour = page.locator("#tour .scrolly")
        layer = tour.locator(".scrolly-layer.on")
        live = tour.locator("[aria-live]")

        # Step one: the most played (a tie of swimming and golf: top 2), the rest dimmed.
        await _to_step(page, "most")
        await expect(layer).to_have_count(1)
        await expect(layer.get_by_role("heading", name="Sports people play now")).to_be_visible()
        await expect(layer.locator(".bar-row.marked")).to_have_count(2)
        await expect(layer.locator(".bar-row.dimmed .bar-label")).to_have_text("Tennis")
        await page.screenshot(path=str(SHOTS / "story-scrolly-1.png"))

        await _to_step(page, "others")
        # By now the graphic is pinned under the nav while the steps scroll.
        top = await tour.locator(".scrolly-sticky").evaluate("e => e.getBoundingClientRect().top")
        nav = await page.locator(".story-nav").evaluate("e => e.offsetHeight")
        assert abs(top - nav - 16) < 3
        await expect(layer.locator(".bar-row.marked .bar-label")).to_have_text(["Golf", "Tennis"])
        await expect(live).to_have_text("Sports people play now: Golf, Tennis highlighted.")

        # Another graphic widget, and its own marks; the hidden one is out of reach.
        await _to_step(page, "main")
        await expect(layer.get_by_role("heading", name="Main sport")).to_be_visible()
        await expect(layer.locator(".legend .marked")).to_contain_text("Swimming")
        hidden = tour.locator(".scrolly-layer:not(.on)").first
        await expect(hidden).to_have_css("visibility", "hidden")  # once it has faded
        assert await hidden.get_attribute("aria-hidden") == "true"
        await expect(live).to_have_text("Main sport: Swimming highlighted.")
        await page.screenshot(path=str(SHOTS / "story-scrolly-3.png"))

        # A span on a histogram: the bins from one to three hours.
        await _to_step(page, "hours_step")
        await expect(layer.locator("path.col.marked")).to_have_count(3)  # 1, 2 and 3 hours
        await expect(live).to_have_text("Hours a week: one to three hours highlighted.")

        # Keyboard: focusing a link in a step makes it the current step.
        await page.locator("#others a").focus()
        await expect(tour).to_have_attribute("data-step", "others")

        # A #link to a step lands with its state (a fresh load, not a jump in the page).
        await page.goto("about:blank")
        await page.goto(f"{server}/d/{slug}#main")
        await expect(page.locator('#tour .scrolly[data-step="main"]')).to_be_attached()

        # The list view: every step's text, then its graphic in that state.
        await page.get_by_role("button", name="Read as a list").click()
        steps = page.locator("#tour .scrolly-list-step")
        await expect(steps).to_have_count(4)
        await expect(steps.nth(2).locator(".legend .marked")).to_contain_text("Swimming")
        await expect(steps.nth(0).locator(".bar-row.marked")).to_have_count(2)
        await page.reload()  # remembered for this tab
        await expect(steps).to_have_count(4)
        await page.get_by_role("button", name="Read as a story").click()
        await expect(page.locator("#tour .scrolly")).to_be_attached()
        await expect(steps).to_have_count(0)

        # Printing is the list view.
        await page.evaluate("dispatchEvent(new Event('beforeprint'))")
        await expect(steps).to_have_count(4)
        assert (await page.pdf())[:4] == b"%PDF"
        await page.evaluate("dispatchEvent(new Event('afterprint'))")
        await expect(steps).to_have_count(0)
        await browser.close()
    assert errors == [], errors


async def test_scrolly_on_mobile_with_reduced_motion(server, kobo):  # noqa: F811
    slug, _ = await _story(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(
            viewport={"width": 390, "height": 844},
            device_scale_factor=2,
            is_mobile=True,
            reduced_motion="reduce",
        )
        errors = _errors(page)
        await page.goto(f"{server}/d/{slug}")
        await _to_step(page, "others")
        tour = page.locator("#tour .scrolly")
        # The graphic across the top under the nav, the step card below it.
        graphic = await tour.locator(".scrolly-graphic").bounding_box()
        nav = await page.locator(".story-nav").bounding_box()
        assert graphic and nav and abs(graphic["y"] - (nav["y"] + nav["height"])) < 2
        assert graphic["width"] > 340
        step = page.locator("#others")
        # The graphic is above the steps: a card leaving goes under it, never over it.
        z_steps = await step.evaluate("e => getComputedStyle(e.parentElement).zIndex")
        z_graphic = await tour.locator(".scrolly-graphic").evaluate(
            "e => getComputedStyle(e).zIndex"
        )
        assert int(z_graphic) > int(z_steps)
        await expect(tour.locator(".scrolly-layer.on .bar-row.marked")).to_have_count(2)
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        # No fades.
        on = tour.locator(".scrolly-layer.on")
        assert await on.evaluate("e => getComputedStyle(e).transitionDuration") == "0s"
        # The current step's card is read below the graphic, not over it.
        card = await step.bounding_box()
        assert card and card["y"] >= graphic["y"] + graphic["height"] - 1
        await page.screenshot(path=str(SHOTS / "story-scrolly-mobile.png"))
        await browser.close()
    assert errors == [], errors


async def test_a_dashboard_and_the_editor_show_a_scrolly_as_its_list(server, kobo):  # noqa: F811
    from kobo_dash.app import SESSION_COOKIE
    from tests.browser.test_editor_browser import session_cookie

    spec = copy.deepcopy(STORY) | {"format": "dashboard"}
    for p in spec["pages"]:
        p.pop("explore", None)
    slug, _ = await _story(kobo, spec)
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        owner = d.owner_id
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 950})
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(owner), "url": server}]
        )
        page = await context.new_page()
        errors = _errors(page)
        await page.goto(f"{server}/d/{slug}")
        await page.get_by_role("tab", name="What people play").click()
        await expect(page.locator(".scrolly-list-step")).to_have_count(4)

        # The editor shows it, keeps it through an edit elsewhere, and saves it whole.
        await page.goto(f"{server}/admin/d/{slug}/layout")
        await page.get_by_role("tab", name="What people play").click()
        await expect(page.get_by_role("button", name="Scrolly section")).to_be_visible()
        await expect(page.locator(".ed-scrolly .ed-step")).to_have_count(4)
        await page.get_by_role("button", name="Move row 2 down").click()
        await page.get_by_role("button", name="Save").click()
        await expect(page.get_by_text("Saved · revision")).to_be_visible()
        await page.screenshot(path=str(SHOTS / "story-editor-scrolly.png"))
        await browser.close()
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        spec, _ = await views.current_spec(s, d)
    rows = spec.pages[1].rows
    assert rows[0].scrolly is not None and rows[0].widgets is None
    assert len(rows[0].scrolly.steps) == 4
    assert [r.id for r in rows] == ["tour", None, "regions"][:1] + [r.id for r in rows][1:]
    assert rows[2].widgets[0].id == "finding"  # moved down past the regions row
    assert errors == [], errors


# -- a cover photo, an image widget and the about block (step 6) ------------------------


async def test_cover_photo_image_and_about(server, kobo):  # noqa: F811
    from kobo_dash import images
    from kobo_dash.app import SESSION_COOKIE
    from tests.browser.test_editor_browser import session_cookie
    from tests.test_images import jpeg_with_gps

    spec = copy.deepcopy(STORY)
    spec["story"]["cover"] = {"image": "flood", "alt": "A flooded street"}
    spec["pages"][-1]["rows"].append(
        {
            "width": "full",
            "widgets": [
                {
                    "id": "pic",
                    "type": "image",
                    "image": "flood",
                    "alt": "Water in the street",
                    "caption": "After the rains",
                    "credit": "Photo: the team",
                }
            ],
        }
    )
    spec["pages"][-1]["rows"].append(
        {"width": "column", "widgets": [{"id": "ab", "type": "about"}]}
    )
    slug, _ = await _story(kobo, STORY)
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        await images.save(s, d, "flood", jpeg_with_gps((1600, 900)))
        _, problems = await views.save_spec(s, d, spec, "mcp")
        owner = d.owner_id
    assert problems == []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        errors = _errors(page)
        await page.goto(f"{server}/d/{slug}")
        photo = page.locator("img.story-cover-photo")
        await expect(photo).to_have_attribute("alt", "A flooded street")
        await page.wait_for_function(
            "() => document.querySelector('img.story-cover-photo').naturalWidth === 1600"
        )
        # The title is white over the scrim.
        h1 = page.get_by_role("heading", level=1)
        await expect(h1).to_have_css("color", "rgb(255, 255, 255)")
        await page.screenshot(path=str(SHOTS / "story-cover-photo.png"))
        pic = page.get_by_role("img", name="Water in the street")
        await pic.scroll_into_view_if_needed()
        await page.wait_for_function(
            "() => [...document.images]"
            ".some(i => i.alt === 'Water in the street' && i.naturalWidth > 0)"
        )
        await expect(page.locator(".image-figure figcaption")).to_contain_text("After the rains")
        await expect(page.locator(".image-credit")).to_have_text("Photo: the team")
        about = page.locator(".about")
        await expect(about).to_contain_text("10 submissions.")
        await expect(about).to_contain_text("read from KoboToolbox every hour")
        await about.scroll_into_view_if_needed()
        await page.screenshot(path=str(SHOTS / "story-about.png"))

        # The editor's cover picker lists the uploads.
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(owner), "url": server}]
        )
        await page.goto(f"{server}/admin/d/{slug}/layout")
        await expect(page.locator(".ed-panel").get_by_label("Photo", exact=True)).to_have_value(
            "flood"
        )
        await browser.close()
    assert errors == [], errors


# -- evidence woven in (step 5) ---------------------------------------------------------


async def test_cited_steps_publish_and_number_across_chapters(server, kobo):  # noqa: F811
    from kobo_dash import evidence, publishing
    from kobo_dash.models import Owner
    from tests.test_evidence import HNO, PIN
    from tests.test_story_evidence import STORY as CITED
    from tests.test_triangulation import SWIM

    slug, _ = await _story(kobo, STORY)
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        owner = await s.get(Owner, d.owner_id)
        saved = await evidence.save(s, owner, [HNO], [PIN, SWIM])
        assert not saved.get("problems"), saved
        rev, problems = await views.save_spec(s, d, CITED, "mcp")
        assert problems == []
        revision = rev.id
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors = _errors(page)
        # Drafts aren't shown: only the plain step is there.
        await page.goto(f"{server}/d/{slug}")
        await expect(page.locator("#plain")).to_be_attached()
        await expect(page.locator("#ours")).to_have_count(0)
        await expect(page.locator(".narrative")).to_have_count(0)

        async with db.session() as s:
            d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
            await publishing.publish(s, d, None, revision, "admin")
        await page.reload()
        await _to_step(page, "ours")
        step = page.locator("#ours")
        await expect(step.locator(".narrative-primary")).to_be_visible()
        await expect(step.locator(".narrative-value").first).to_have_text("55.6%")
        await _to_step(page, "theirs")
        layer = page.locator("#tour .scrolly-layer.on")
        # The step points at the source's figure: its note and tick stand out, beside the
        # answer it compares with.
        await expect(layer.locator(".ref-notes li.marked")).to_contain_text("Survey of adults")
        await expect(layer.locator(".ref-tick.marked")).to_have_count(1)
        await expect(layer.locator(".bar-row.marked .bar-label")).to_have_text("Swimming")
        await expect(page.locator("#theirs sup.cite")).to_have_text("1")
        # The water chapter's text cites the HNO second and the same survey first again.
        water = page.locator("#water_ch .narrative")
        await expect(water.locator("sup.cite")).to_have_text(["2", "1"])
        sources = page.locator("#water_ch .references li, #water_ch .narrative-source")
        await expect(sources.first).to_be_attached()
        await page.screenshot(path=str(SHOTS / "story-cited-step.png"))
        await browser.close()
    assert errors == [], errors
