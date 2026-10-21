"""A map tour in Chromium (plans/story-plan.md, step 3): a choropleth on stand-in tiles
zooms to one area, another, a box and back as the steps scroll, easing between views
(and jumping under reduced motion); a point map takes its own focus; a custom frame
logs the steps it is sent.

    uv run pytest -m browser tests/browser/test_map_steps_browser.py
"""

import copy
import json

import pytest
from playwright.async_api import async_playwright, expect

from kobo_dash import access, boundaries, db, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.browser.test_story_browser import _errors, _to_step
from tests.browser.test_viewer_browser import SHOTS, TILE_PNG, server  # noqa: F401  (fixture)
from tests.sample2 import CONTENT, GEOJSON, rows
from tests.test_map_steps import TOUR

pytestmark = pytest.mark.browser


async def _tour(kobo) -> str:
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    spec = copy.deepcopy(TOUR)
    spec["pages"][1]["rows"][0]["scrolly"]["graphic"][0]["basemap"] = True  # tiles under it
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await boundaries.save(s, d, "areas", json.dumps(GEOJSON).encode(), "pcode")
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    return d.slug


async def _tiles(page) -> list[str]:
    seen: list[str] = []

    async def tile(route):
        seen.append(route.request.url)
        await route.fulfill(body=TILE_PNG, content_type="image/png")

    await page.route("https://tile.openstreetmap.org/**", tile)
    return seen


def _centre_offset(box, frame) -> float:
    """How far a shape's centre is from its frame's, in px."""
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    fx, fy = frame["x"] + frame["width"] / 2, frame["y"] + frame["height"] / 2
    return max(abs(cx - fx), abs(cy - fy))


async def test_a_map_tour(server, kobo):  # noqa: F811
    slug = await _tour(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors = _errors(page)
        seen = await _tiles(page)
        await page.goto(f"{server}/d/{slug}")
        tour = page.locator("#tour .scrolly")
        layer = tour.locator(".scrolly-layer.on")
        frame = layer.locator(".map-frame")
        live = tour.locator("[aria-live]")

        await _to_step(page, "all")
        await expect(layer.locator("path.area-shape")).to_have_count(2)
        whole = int(await frame.get_attribute("data-zoom"))

        # One area: deeper, centred on it, marked, and eased there.
        await _to_step(page, "north")
        await expect(frame).not_to_have_attribute("data-zoom", str(whole))
        north = int(await frame.get_attribute("data-zoom"))
        assert north > whole
        moving = layer.locator(".map-move")
        assert (await moving.evaluate("e => e.style.transition")).startswith("transform")
        await page.wait_for_timeout(700)
        assert await moving.evaluate("e => getComputedStyle(e).transform") == "none"
        n1 = layer.locator("path.area-shape.marked")
        await expect(n1).to_have_count(1)
        assert _centre_offset(await n1.bounding_box(), await frame.bounding_box()) < 30
        await expect(live).to_have_text("Answers by area: North highlighted; zoomed to North.")
        # Its tiles came at the new zoom.
        assert any(f"/{north}/" in u for u in seen)
        await page.screenshot(path=str(SHOTS / "story-map-north.png"))

        # Another area.
        await _to_step(page, "south")
        await page.wait_for_timeout(700)
        s1 = layer.locator("path.area-shape.marked")
        await expect(s1).to_have_count(1)
        assert _centre_offset(await s1.bounding_box(), await frame.bounding_box()) < 30

        # A box, then a step that only highlights: the view stays.
        await _to_step(page, "box")
        await page.wait_for_timeout(700)
        boxed = await frame.get_attribute("data-zoom")
        await _to_step(page, "same")
        await expect(layer.locator("path.area-shape.marked")).to_have_count(2)
        assert await frame.get_attribute("data-zoom") == boxed

        # And back to the whole map.
        await _to_step(page, "back")
        await expect(frame).to_have_attribute("data-zoom", str(whole))
        await expect(live).to_have_text("Answers by area: the whole map.")

        # The point map has its own focus, on the south's outline.
        await _to_step(page, "points")
        await expect(layer.get_by_role("heading", name="Where answers came from")).to_be_visible()
        await expect(layer.locator("path.outline")).to_have_count(2)

        # The custom frame is told each step it is shown for.
        await _to_step(page, "frame")
        log = page.frame_locator("#tour iframe.custom").locator("#log")
        await expect(log).to_have_text("frame ")
        await _to_step(page, "frame2")
        await expect(log).to_have_text("frame frame2 ")
        await browser.close()
    assert errors == [], errors


async def test_reduced_motion_jumps(server, kobo):  # noqa: F811
    slug = await _tour(kobo)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(
            viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
        )
        errors = _errors(page)
        await _tiles(page)
        await page.goto(f"{server}/d/{slug}")
        layer = page.locator("#tour .scrolly-layer.on")
        await _to_step(page, "all")
        await expect(layer.locator("path.area-shape")).to_have_count(2)
        whole = await layer.locator(".map-frame").get_attribute("data-zoom")
        await _to_step(page, "north")
        await expect(layer.locator(".map-frame")).not_to_have_attribute("data-zoom", whole)
        moving = layer.locator(".map-move")
        assert await moving.evaluate("e => e.style.transform") == ""
        assert await moving.evaluate("e => e.style.transition") == ""
        # The list view shows each step's map where that step puts it.
        await page.get_by_role("button", name="Read as a list").click()
        steps = page.locator("#tour .scrolly-list-step")
        await expect(steps).to_have_count(9)
        zooms = [
            await steps.nth(i).locator(".map-frame").get_attribute("data-zoom") for i in (0, 1, 5)
        ]
        # (Wider than the sticky column, so its own zooms.)
        assert zooms[0] == zooms[2] and zooms[1] != zooms[0]
        await page.screenshot(path=str(SHOTS / "story-map-list.png"))
        await browser.close()
    assert errors == [], errors
