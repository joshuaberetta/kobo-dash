"""Step 4's acceptance, in Chromium (Playwright) against a real kobo-dash server.

    uv run pytest -m browser            (needs `uv run playwright install chromium`
                                         and a built viewer: cd frontend && npm run build)

The server runs as a subprocess on the test database. This process fills the cache by
polling FakeKobo, then plays the poller's part (new submissions, a poll, its NOTIFY),
so the open page must update by itself.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from kobo_dash import access, db, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.sample import CONTENT, rows

pytestmark = pytest.mark.browser
ROOT = Path(__file__).parents[2]
SPEC = json.loads((ROOT / "examples/sports-survey.json").read_text())
SHOTS = Path(os.environ.get("SCREENSHOTS", "/tmp/kobo-dash-shots"))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server():
    if not (ROOT / "src/kobo_dash/viewer/index.html").exists():
        pytest.skip("build the viewer first: cd frontend && npm run build")
    port = free_port()
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env.update(
        PUBLIC_URL=f"http://127.0.0.1:{port}",
        PORT=str(port),
        PYTHONPATH="src",
        STREAM_PING_SECONDS="2",
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "kobo_dash"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError(proc.stderr.read().decode()[-2000:])
    yield url
    proc.terminate()
    proc.wait(10)


async def mode(slug: str, value: str, password: str | None = None) -> None:
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        await access.set_access(s, d, value)
        if password:
            await access.set_password(s, d, password, password)


HIDE = """() => {
    Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => '%s'});
    document.dispatchEvent(new Event('visibilitychange'));
}"""


async def test_viewer(server, kobo):
    await asyncio.to_thread(SHOTS.mkdir, parents=True, exist_ok=True)
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
    slug = d.slug
    await mode(slug, "public")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await page.goto(f"{server}/d/{slug}")
        hero = page.locator(".kpi-value.hero")
        await expect(hero).to_have_text("10")
        await expect(page.get_by_role("heading", name="Sports Survey Results")).to_be_visible()
        await expect(page.get_by_text("Sports people play now")).to_be_visible()
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(SHOTS / "light.png"), full_page=True)
        await page.emulate_media(color_scheme="dark")
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOTS / "dark.png"), full_page=True)
        await page.emulate_media(color_scheme="light")

        # A filter, and the table on its second page.
        await page.get_by_role("button", name="Region: All").click()
        await page.get_by_role("option", name="North").click()
        await page.keyboard.press("Escape")
        await expect(hero).to_have_text("5")
        table = page.locator(".figure", has_text="What people wrote")
        await table.get_by_role("button", name="Next").click()
        await expect(table.get_by_text("Page 2 of 2")).to_be_visible()

        # Live: a new northern submission arrives and is polled. No reload happens.
        await page.evaluate("window.__stayed = true")
        kobo.add(
            **{
                "g/sport": "golf",
                "region": "north",
                "hours": "6",
                "joined": "2026-10-31",
                "comment": "new",
            }
        )
        await poller.poll(pid)
        await expect(hero).to_have_text("6", timeout=10_000)
        assert await page.evaluate("window.__stayed === true")
        await expect(page.get_by_role("button", name="Region: North")).to_be_visible()
        await expect(table.get_by_text("1 new row")).to_be_visible()
        await expect(table.get_by_text("Page 2 of 2")).to_be_visible()

        # A hidden tab waits, then catches up when shown.
        await page.evaluate(HIDE % "hidden")
        kobo.add(**{"g/sport": "swim", "region": "north", "hours": "2"})
        await poller.poll(pid)
        await page.wait_for_timeout(1500)
        await expect(hero).to_have_text("6")
        await page.evaluate(HIDE % "visible")
        await expect(hero).to_have_text("7", timeout=10_000)

        # Public -> password: the open page goes to the password page by itself.
        await mode(slug, "password", "correct horse")
        await expect(page.get_by_label("Password")).to_be_visible(timeout=10_000)
        await page.get_by_label("Password").fill("correct horse")
        await page.get_by_role("button", name="View the dashboard").click()
        await expect(page.locator(".kpi-value.hero")).to_have_text("12", timeout=10_000)
        # A password change signs this viewer out.
        await mode(slug, "password", "battery staple")
        await expect(page.get_by_label("Password")).to_be_visible(timeout=10_000)
        await browser.close()
    assert not [e for e in errors if "401" not in e], errors


async def test_more_widgets(server, kobo):
    """Step 6: matrix, ranking, ordinal bar, point map, choropleth and a custom frame."""
    from kobo_dash import boundaries
    from tests.sample2 import CONTENT as CONTENT2
    from tests.sample2 import GEOJSON
    from tests.sample2 import SPEC as SPEC2
    from tests.sample2 import rows as rows2

    views.clear_caches()
    kobo.load(CONTENT2, rows2())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await boundaries.save(s, d, "areas", json.dumps(GEOJSON).encode(), "pcode")
        _, problems = await views.save_spec(s, d, SPEC2, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{server}/d/{d.slug}")
        await expect(page.get_by_text("How people feel")).to_be_visible()
        await expect(page.locator(".matrix-row")).to_have_count(2)
        await expect(
            page.locator(".figure", has_text="Average agreement").locator(".kpi-value")
        ).to_have_text("3.8")
        await expect(
            page.locator(".figure", has_text="Where answers came from").locator("circle.bubble")
        ).to_have_count(2)
        await expect(
            page.locator(".figure", has_text="Answers by area").locator("path.area-shape")
        ).to_have_count(2)
        frame = page.frame_locator("iframe.custom")
        await expect(frame.locator("#out")).to_have_text("Top: Swim", timeout=10_000)
        await page.locator(".figure", has_text="Made by hand").screenshot(
            path=str(SHOTS / "custom-frame.png")
        )
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOTS / "widgets-light.png"), full_page=True)
        await page.emulate_media(color_scheme="dark")
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOTS / "widgets-dark.png"), full_page=True)
        await browser.close()
    assert not errors, errors
