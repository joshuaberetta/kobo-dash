"""The homepage in Chromium: it loads nothing from elsewhere and its fonts work. With
HOME_SHOTS=1 it also retakes the homepage's screenshots (static/home/*.jpg: a dashboard,
the editor and the style picker, from the sample survey, tests/sample.py; and for
"Combining projects", a rounds dashboard, the editor's datasets, a data report and a
table, from tests/sample_rounds.py; and for "Desk research and narratives", a page with
reference markers, a published assessment and its sources, and the Evidence page; and
for "Stories", a cover with a photo, a step on a phone, a map tour, a cited step and the
editor's step panel; and an area map and heatmap shaded by a measure, from
tests/sample_needs.py), so they follow the look of the dashboards:

    HOME_SHOTS=1 uv run pytest -m browser tests/browser/test_home_browser.py
"""

import asyncio
import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import dashboards, db, poller, tables, views
from kobo_dash.app import SESSION_COOKIE
from kobo_dash.models import Dashboard, Owner
from tests import helpers, test_sources
from tests.browser.test_editor_browser import session_cookie
from tests.browser.test_viewer_browser import SHOTS, SPEC, mode, server  # noqa: F401
from tests.sample import CONTENT, rows
from tests.sample_rounds import ROUND1, ROUND2, ROUNDS, round1, round2

pytestmark = pytest.mark.browser
IMAGES = Path(__file__).parents[2] / "src/kobo_dash/static/home"


async def test_homepage(server):  # noqa: F811
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        elsewhere: list[str] = []
        failed: list[str] = []
        page.on(
            "request", lambda r: elsewhere.append(r.url) if not r.url.startswith(server) else None
        )
        page.on("response", lambda r: failed.append(r.url) if r.status >= 400 else None)
        await page.goto(server)
        await expect(
            page.get_by_role("heading", name="Live dashboards from your KoboToolbox projects")
        ).to_be_visible()
        await page.wait_for_load_state("networkidle")
        fonts = await page.evaluate(
            "[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family)"
        )
        assert {"Inter", "Lora"} <= set(fonts), fonts
        await page.screenshot(path=str(SHOTS / "home-top.png"))
        await page.get_by_role("link", name="Areas from locations").click()
        await expect(page.locator("#areas")).to_be_in_viewport()
        await page.screenshot(path=str(SHOTS / "home.png"), full_page=True)
        await page.locator("#styles").screenshot(path=str(SHOTS / "home-styles.png"))
        await page.locator("#stories").screenshot(path=str(SHOTS / "home-stories.png"))
        await page.locator("#combining").screenshot(path=str(SHOTS / "home-combining.png"))
        await page.locator("#narratives").screenshot(path=str(SHOTS / "home-narratives.png"))
        await browser.close()
    assert not elsewhere and not failed, (elsewhere, failed)


@pytest.mark.skipif(not os.environ.get("HOME_SHOTS"), reason="set HOME_SHOTS=1 to retake them")
async def test_retake_the_homepage_screenshots(server, kobo):  # noqa: F811
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, SPEC, "mcp")
    await mode(d.slug, "public")
    IMAGES.mkdir(exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 760}, device_scale_factor=2
        )
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        await page.goto(f"{server}/d/{d.slug}")
        await expect(page.locator(".kpi-value.hero")).to_have_text("10")
        await page.wait_for_timeout(1800)  # past the bars' and numbers' animations
        await page.screenshot(path=str(IMAGES / "dashboard.jpg"), type="jpeg", quality=72)

        await page.set_viewport_size({"width": 1440, "height": 900})
        await page.goto(f"{server}/admin/d/{d.slug}/layout")
        await expect(page.locator(".kpi-value.hero")).to_have_text("10")
        await page.locator(".ed-cell", has_text="Main sport, by region").click()
        await page.mouse.move(0, 0)
        await page.wait_for_timeout(1800)
        await page.screenshot(path=str(IMAGES / "editor.jpg"), type="jpeg", quality=72)

        await page.goto(f"{server}/admin/d/{d.slug}#presentation")
        await page.locator("fieldset.styles").screenshot(
            path=str(IMAGES / "styles.jpg"), type="jpeg", quality=80
        )

        # A story: the sports survey's tour, at its second step.
        from tests.browser.test_story_browser import STORY, _to_step

        async with db.session() as s:
            await views.save_spec(s, await s.get(Dashboard, d.id), STORY, "mcp")
        await page.set_viewport_size({"width": 1280, "height": 760})
        await page.goto(f"{server}/d/{d.slug}")
        await _to_step(page, "others")
        await page.mouse.move(0, 0)
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(IMAGES / "story.jpg"), type="jpeg", quality=72)
        await browser.close()


ROUNDS_SPEC = {
    "title": "Water access, rounds 1 and 2",
    "dataset": "rounds",
    "datasets": [ROUNDS],
    "filters": [
        {"id": "round", "field": "_round", "kind": "select", "label": "Round"},
        {"id": "region", "field": "region", "kind": "select"},
    ],
    "pages": [
        {
            "id": "overview",
            "title": "Overview",
            "rows": [
                {
                    "widgets": [
                        {"id": "n", "type": "kpi", "title": "Households, both rounds"},
                        {
                            "id": "size",
                            "type": "kpi",
                            "title": "People per household",
                            "measure": {"op": "mean", "field": "hh_size"},
                        },
                        {
                            "id": "by_round",
                            "type": "bar",
                            "title": "Households by round",
                            "field": "_round",
                            "options": {"sort": "form"},
                        },
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "water",
                            "type": "bar",
                            "title": "Main water source, by round",
                            "field": "water_source",
                            "by": "_round",
                        },
                        {
                            "id": "region_by_round",
                            "type": "bar",
                            "title": "Region, by round",
                            "field": "region",
                            "by": "_round",
                            "options": {"sort": "form"},
                        },
                    ]
                },
            ],
        }
    ],
}
SITES = (
    b"Code,Name,Target,Visit date,Region\n"
    b"007,Kibera Est,120,01/03/2026,Nairobi\n"
    b"012,Mathare,80,15/03/2026,Nairobi\n"
    b"031,Kisumu Ndogo,45,02/04/2026,Kisumu\n"
    b"040,Ngong,60,10/04/2026,Nairobi\n"
)


@pytest.mark.skipif(not os.environ.get("HOME_SHOTS"), reason="set HOME_SHOTS=1 to retake them")
async def test_retake_the_combining_screenshots(server, kobo):  # noqa: F811
    """The "Combining projects" section's images (static/home/rounds.jpg, datasets.jpg,
    data-report.jpg, table.jpg), from tests/sample_rounds.py's two rounds."""
    views.clear_caches()
    kobo.load(ROUND1, round1())
    kobo.another(test_sources.UID2).load(ROUND2, round2())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        owner = await s.get(Owner, o.id)
        other = (await dashboards.add_source(s, d, owner, test_sources.UID2, "r2")).project_id
        columns, data = tables.parse(SITES)
        await tables.put(s, owner, "sites", "Sites and targets", columns, data)
    for p in (pid, other):
        await poller.poll(p)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        d.title = "Water access"
        await views.save_spec(s, d, ROUNDS_SPEC, "mcp")
    await mode(d.slug, "public")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 760}, device_scale_factor=2
        )
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        await page.goto(f"{server}/d/{d.slug}")
        await expect(page.locator(".figure", has_text="Households, both rounds")).to_contain_text(
            "9"
        )
        await page.wait_for_timeout(1800)  # past the bars' and numbers' animations
        await page.screenshot(path=str(IMAGES / "rounds.jpg"), type="jpeg", quality=72)

        await page.set_viewport_size({"width": 1440, "height": 900})
        await page.goto(f"{server}/admin/d/{d.slug}/layout")
        water = page.locator(".ed-cell", has_text="Main water source, by round")
        await expect(water.locator(".bar-row").first).to_be_visible()
        await water.click()
        await expect(page.get_by_label("Edit widget").get_by_label("Dataset")).to_have_value(
            "rounds"
        )
        await page.mouse.move(0, 0)
        # Clicking the widget scrolled it into view: back to the top, tabs and all.
        await page.evaluate(
            "window.scrollTo(0, 0); document.querySelectorAll('*').forEach(e => e.scrollTop = 0)"
        )
        await page.wait_for_timeout(1800)
        await page.screenshot(path=str(IMAGES / "datasets.jpg"), type="jpeg", quality=72)

        await page.keyboard.press("Escape")
        report = page.get_by_label("Data", exact=True)
        await expect(report).to_contain_text("didn't cover")
        await report.scroll_into_view_if_needed()
        await report.screenshot(path=str(IMAGES / "data-report.jpg"), type="jpeg", quality=80)

        await page.set_viewport_size({"width": 1100, "height": 900})
        await page.goto(f"{server}/admin/tables/sites")
        await expect(page.get_by_role("heading", name="Columns")).to_be_visible()
        await page.locator(".card").first.screenshot(
            path=str(IMAGES / "table.jpg"), type="jpeg", quality=80
        )
        await browser.close()


@pytest.mark.skipif(not os.environ.get("HOME_SHOTS"), reason="set HOME_SHOTS=1 to retake them")
async def test_retake_the_narrative_screenshots(server, kobo):  # noqa: F811
    """The "Desk research and narratives" section's images (static/home/narratives.jpg,
    evidence.jpg), from tests/sample.py with tests/test_triangulation.py's findings."""
    import json

    from kobo_dash import access, boundaries, evidence, publishing
    from tests.test_evidence import HNO, PIN
    from tests.test_triangulation import LAYER, SWIM

    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    spec = {
        "title": "Sports and water",
        "pages": [
            {
                "id": "p1",
                "rows": [
                    {
                        "widgets": [
                            {
                                "id": "share",
                                "type": "kpi",
                                "title": "Swim as their main sport",
                                "measure": {
                                    "op": "pct_of_respondents",
                                    "field": "g/sport",
                                    "value": "swim",
                                },
                                "reference": [{"finding": "swim_share"}],
                            },
                            {
                                "id": "sport",
                                "type": "bar",
                                "field": "g/sport",
                                "title": "Main sport",
                                "reference": [{"finding": "swim_share", "choice": "swim"}],
                            },
                        ]
                    },
                    {
                        "widgets": [
                            {
                                "id": "n1",
                                "type": "narrative",
                                "kind": "synthesis",
                                "title": "What the survey and the sources say",
                                "body": "**{{sport.top1.label}}** is the most common sport: "
                                "{{sport.pct:swim}} of the {{sport.n}} who answered. "
                                "A regional survey puts it at 60% of adults in the "
                                "north [[swim_share]]. Nationally, 4.1 million people "
                                "need WASH assistance [[hno_wash_pin]].",
                            },
                            {
                                "id": "a1",
                                "type": "narrative",
                                "kind": "assessment",
                                "verdict": "partly",
                                "title": "Do they agree?",
                                "body": "The survey's {{sport.pct:swim}} is close to the 60% "
                                "reported for the north [[swim_share]], though the "
                                "survey covers both regions and all ages.",
                            },
                        ]
                    },
                    {"widgets": [{"id": "refs", "type": "references", "title": "Sources"}]},
                ],
            }
        ],
    }
    survey = {
        **HNO,
        "key": "north_sport_survey_2026",
        "kind": "dataset",
        "title": "Adult sport participation in the north, 2026",
        "org": "Northern Sport Council",
        "url": "https://example.org/north-sport-2026",
    }
    async with db.session() as s:
        await evidence.save(s, o, [HNO, survey], [PIN, {**SWIM, "source": survey["key"]}])
        d = await s.get(Dashboard, d.id)
        await boundaries.save(s, d, "regions", json.dumps(LAYER).encode(), "code")
        rev, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
        await publishing.publish(s, d, None, rev.id, "mcp")
        await access.set_access(s, d, "public")
    IMAGES.mkdir(exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900}, device_scale_factor=2
        )
        await context.add_cookies(
            [{"name": SESSION_COOKIE, "value": session_cookie(o.id), "url": server}]
        )
        page = await context.new_page()
        await page.goto(f"{server}/d/{d.slug}")
        await expect(page.locator(".narrative").first).to_be_visible()
        await page.wait_for_timeout(1800)
        await page.screenshot(path=str(IMAGES / "narratives.jpg"), type="jpeg", quality=72)

        await page.set_viewport_size({"width": 1100, "height": 760})
        await page.goto(f"{server}/admin/evidence")
        await expect(page.get_by_role("heading", name="Evidence", exact=True)).to_be_visible()
        await page.screenshot(path=str(IMAGES / "evidence.jpg"), type="jpeg", quality=72)
        await browser.close()


def _cover_photo() -> bytes:
    """A stand-in cover photo, drawn: dusk over water. The upload re-encodes it."""
    import io

    from PIL import Image, ImageDraw

    w, h = 1600, 900
    im = Image.new("RGB", (w, h))
    px = ImageDraw.Draw(im)
    sky, glow, sea = (40, 70, 120), (240, 170, 110), (20, 45, 70)
    for y in range(h):
        t = y / (h * 0.62)
        if t <= 1:
            c = tuple(round(a + (b - a) * t) for a, b in zip(sky, glow, strict=True))
        else:
            u = min(1, (y - h * 0.62) / (h * 0.38))
            c = tuple(round(a + (b - a) * u) for a, b in zip((90, 90, 110), sea, strict=True))
        px.line([(0, y), (w, y)], fill=c)
    px.ellipse([w * 0.62, h * 0.42, w * 0.74, h * 0.63], fill=(255, 214, 150))
    for i in range(14):  # the sun's light on the water
        y = h * 0.66 + i * 18
        px.line([(w * 0.6 + i * 6, y), (w * 0.76 - i * 6, y)], fill=(230, 180, 120), width=3)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90)
    return out.getvalue()


SKIP = pytest.mark.skipif(
    not os.environ.get("HOME_SHOTS"), reason="set HOME_SHOTS=1 to retake them"
)


async def _public(kobo, content, data, spec, setup=None) -> Dashboard:
    """bob's dashboard of FakeKobo's one project, public, with `spec` saved."""
    from kobo_dash import access

    views.clear_caches()
    kobo.load(content, data)
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        if setup:
            await setup(s, d)
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == [], problems
        await access.set_access(s, d, "public")
    return d


async def _browser(pw, url, owner_id, width=1280, height=760, **kw):
    browser = await pw.chromium.launch()
    context = await browser.new_context(
        viewport={"width": width, "height": height}, device_scale_factor=2, **kw
    )
    await context.add_cookies(
        [{"name": SESSION_COOKIE, "value": session_cookie(owner_id), "url": url}]
    )
    return browser, await context.new_page()


async def _jpeg(page, name: str) -> None:
    await page.mouse.move(0, 0)
    await page.screenshot(path=str(IMAGES / name), type="jpeg", quality=72)


@SKIP
async def test_retake_the_story_screenshots(server, kobo):  # noqa: F811
    """The "Stories" section's cover, editor and phone images (static/home/story-cover.jpg,
    story-editor.jpg, story-phone.jpg), from examples/sports-story.json on
    tests/sample.py, with a drawn cover photo."""
    import copy

    from kobo_dash import images
    from tests.browser.test_story_browser import STORY, _to_step

    IMAGES.mkdir(exist_ok=True)

    async def photo(s, d):
        await images.save(s, d, "dusk", _cover_photo())

    story = copy.deepcopy(STORY)
    story["story"]["cover"] = {"image": "dusk", "alt": "Dusk over the water"}
    d = await _public(kobo, CONTENT, rows(), story, photo)
    async with async_playwright() as pw:
        browser, page = await _browser(pw, server, d.owner_id)
        await page.goto(f"{server}/d/{d.slug}")
        await page.wait_for_function(
            "() => document.querySelector('img.story-cover-photo')?.naturalWidth > 0"
        )
        await page.wait_for_timeout(600)
        await _jpeg(page, "story-cover.jpg")

        await page.set_viewport_size({"width": 1440, "height": 900})
        await page.goto(f"{server}/admin/d/{d.slug}/layout")
        await page.get_by_role("tab", name="What people play").click()
        await page.locator(".ed-steps .ed-step").nth(1).click()
        panel = page.locator(".ed-panel")
        await expect(panel.get_by_role("heading", name="Step 2 of 4")).to_be_visible()
        await page.wait_for_timeout(1200)
        await _jpeg(page, "story-editor.jpg")
        await browser.close()

        browser, page = await _browser(pw, server, d.owner_id, 390, 844, is_mobile=True)
        await page.goto(f"{server}/d/{d.slug}")
        await _to_step(page, "others")
        await page.wait_for_timeout(1000)
        await _jpeg(page, "story-phone.jpg")
        await browser.close()


@SKIP
async def test_retake_the_story_map_screenshot(server, kobo):  # noqa: F811
    """A map tour (static/home/story-map.jpg): tests/test_map_steps.py's tour on
    tests/sample2.py, zoomed to the north."""
    import copy
    import json

    from kobo_dash import boundaries
    from tests.browser.test_story_browser import _to_step
    from tests.sample2 import CONTENT as CONTENT2
    from tests.sample2 import GEOJSON
    from tests.sample2 import rows as rows2
    from tests.test_map_steps import TOUR

    async def layer(s, d):
        await boundaries.save(s, d, "areas", json.dumps(GEOJSON).encode(), "pcode")

    tour = copy.deepcopy(TOUR)
    tour["title"] = "Where the answers came from"
    tour["pages"][1]["rows"][0]["scrolly"]["steps"][1]["text"]["markdown"] = (
        "Most answers came from the north, where the survey team started."
    )
    d = await _public(kobo, CONTENT2, rows2(), tour, layer)
    async with async_playwright() as pw:
        browser, page = await _browser(pw, server, d.owner_id)
        await page.goto(f"{server}/d/{d.slug}")
        await _to_step(page, "north")
        await page.wait_for_timeout(1200)  # past the map's easing
        await _jpeg(page, "story-map.jpg")
        await browser.close()


@SKIP
async def test_retake_the_story_cited_screenshot(server, kobo):  # noqa: F811
    """A published, cited step pointing at a source's figure (static/home/
    story-cited.jpg): tests/test_story_evidence.py's story on tests/sample.py."""
    import copy

    from kobo_dash import evidence, publishing
    from tests.browser.test_story_browser import _to_step
    from tests.test_evidence import HNO, PIN
    from tests.test_story_evidence import STORY as CITED
    from tests.test_triangulation import SWIM

    async def library(s, d):
        await evidence.save(s, await s.get(Owner, d.owner_id), [HNO], [PIN, SWIM])

    cited = copy.deepcopy(CITED)
    cited["pages"][0]["rows"][0]["scrolly"]["graphic"][0]["title"] = "Main sport"
    d = await _public(kobo, CONTENT, rows(), cited, library)
    async with db.session() as s:
        dd = await s.get(Dashboard, d.id)
        await publishing.publish(s, dd, None, dd.spec_revision_id, "admin")
    async with async_playwright() as pw:
        browser, page = await _browser(pw, server, d.owner_id)
        await page.goto(f"{server}/d/{d.slug}")
        await _to_step(page, "theirs")
        await page.wait_for_timeout(1000)
        await _jpeg(page, "story-cited.jpg")
        await browser.close()


@SKIP
async def test_retake_the_shading_screenshot(server, kobo):  # noqa: F811
    """An area map shaded by a measure and a heatmap (static/home/shading.jpg), from
    tests/sample_needs.py's needs assessment."""
    import json

    from kobo_dash import boundaries
    from tests import sample_needs

    async def layer(s, d):
        geo = json.dumps(sample_needs.GEOJSON).encode()
        await boundaries.save(s, d, "districts", geo, "pcode")

    d = await _public(kobo, sample_needs.CONTENT, sample_needs.rows(), sample_needs.SPEC, layer)
    async with async_playwright() as pw:
        browser, page = await _browser(pw, server, d.owner_id)
        await page.goto(f"{server}/d/{d.slug}")
        await expect(page.locator(".heatmap td.cell").first).to_be_visible()
        await expect(page.locator("path.area-shape")).to_have_count(8)
        await page.wait_for_timeout(500)
        await _jpeg(page, "shading.jpg")
        await browser.close()
