"""Custom HTML frames, boundary uploads and their viewer routes."""

import json

import pytest
from sqlalchemy import select

from kobo_dash import access, boundaries, db, poller, views
from kobo_dash.models import Dashboard
from tests import helpers
from tests.sample2 import CONTENT, GEOJSON, SPEC, rows

IFRAME = {"Sec-Fetch-Dest": "iframe"}


@pytest.fixture
async def dash(kobo):
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await boundaries.save(s, d, "areas", json.dumps(GEOJSON).encode(), "pcode")
        _, problems = await views.save_spec(s, d, SPEC, "mcp")
        assert problems == []
        await access.set_access(s, d, "public")
    return d.slug


async def test_page_carries_frame_and_its_data(client, dash):
    page = (await client.get(f"/api/d/{dash}/page")).json()
    own = page["rows"][3][0]
    assert own["frame"].startswith(f"/frame/{dash}/own?r=")
    assert own["data"]["rank"]["items"][0]["name"] == "swim"
    assert "html" not in own  # the HTML goes only to the frame


async def test_frame_only_as_an_iframe_and_sandboxed(client, dash):
    assert (await client.get(f"/frame/{dash}/own")).status_code == 404
    resp = await client.get(f"/frame/{dash}/own", headers=IFRAME)
    assert resp.status_code == 200
    csp = resp.headers["content-security-policy"]
    assert csp.startswith("sandbox allow-scripts;") and "connect-src 'none'" in csp
    assert "frame-ancestors 'self'" in csp
    assert "window.dash" in resp.text and "id='out'" in resp.text
    # The house style's colours come with the data, as variables on :root.
    assert "root.dataset.style" in resp.text and "root.style.setProperty" in resp.text
    assert (await client.get(f"/frame/{dash}/likert", headers=IFRAME)).status_code == 404
    # The viewer page may frame it.
    shell = await client.get(f"/d/{dash}")
    assert "frame-src 'self'" in shell.headers["content-security-policy"]


async def test_frame_respects_access(client, dash):
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        await access.set_access(s, d, "password")
        await access.set_password(s, d, "long enough", "long enough")
    assert (await client.get(f"/frame/{dash}/own", headers=IFRAME)).status_code == 404
    assert (await client.get(f"/api/d/{dash}/boundaries/areas")).status_code == 401


async def test_boundary_route(client, dash):
    geo = (await client.get(f"/api/d/{dash}/boundaries/areas")).json()
    assert [f["code"] for f in geo["features"]] == ["N1", "S1"]
    assert (await client.get(f"/api/d/{dash}/boundaries/nope")).status_code == 404


async def test_admin_boundary_upload(client, kobo, dash):
    from tests.test_admin import signed_in

    csrf = await signed_in(client, kobo)
    files = {"file": ("a.geojson", json.dumps(GEOJSON).encode(), "application/geo+json")}
    ok = await client.post(
        f"/admin/d/{dash}/boundaries",
        files=files,
        data={"csrf": csrf, "key": "zones", "code_property": "pcode"},
        follow_redirects=True,
    )
    assert "Saved the zones layer: 2 areas" in ok.text
    bad = await client.post(
        f"/admin/d/{dash}/boundaries",
        files=files,
        data={"csrf": csrf, "key": "zones", "code_property": "nope"},
    )
    assert bad.status_code == 400 and "No polygon has a" in bad.text
    gone = await client.post(
        f"/admin/d/{dash}/boundaries/remove",
        data={"csrf": csrf, "key": "zones"},
        follow_redirects=True,
    )
    assert "Removed the zones layer" in gone.text


async def test_basemap_in_csp_and_payload(client, dash, monkeypatch):
    shell = await client.get(f"/d/{dash}")
    assert (
        "img-src 'self' data: https://tile.openstreetmap.org;"
        in (shell.headers["content-security-policy"])
    )
    page = (await client.get(f"/api/d/{dash}/page")).json()
    assert page["basemap"]["url"] == "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    assert "OpenStreetMap" in page["basemap"]["attribution"]
    where = page["rows"][2][0]
    assert where["type"] == "map" and where["basemap"] is True
    assert page["rows"][2][1]["basemap"] is False  # choropleths default to a plain ground


async def test_no_tile_url_means_no_basemap(client, dash, monkeypatch):
    from kobo_dash.config import get_settings

    monkeypatch.setattr(get_settings(), "tile_url", "")
    shell = await client.get(f"/d/{dash}")
    assert "img-src 'self' data:;" in shell.headers["content-security-policy"]
    assert (await client.get(f"/api/d/{dash}/page")).json()["basemap"] is None


def test_tile_origin_allows_http_only_on_an_http_service():
    from kobo_dash.config import Settings

    def origin(public_url, tile_url):
        return Settings(public_url=public_url, tile_url=tile_url).tile_origin

    osm = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    box = "http://kobo.local/tiles/{z}/{x}/{y}.png"
    assert origin("https://dash.kobolabs.dev", osm) == "https://tile.openstreetmap.org"
    assert origin("http://dash.kobo.local", osm) == "https://tile.openstreetmap.org"
    # An offline box serves its own tiles over http, to dashboards also on http
    assert origin("http://dash.kobo.local", box) == "http://kobo.local"
    # An https page can't load http tiles (mixed content), so no basemap at all
    assert origin("https://dash.kobolabs.dev", box) is None
    assert origin("http://dash.kobo.local", "ftp://tiles.example/{z}/{x}/{y}.png") is None
    assert origin("http://dash.kobo.local", "") is None
