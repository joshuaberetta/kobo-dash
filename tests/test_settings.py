"""Step 5: the admin page's settings (settings.py, admin.py)."""

import base64

import pytest
from sqlalchemy import func, select

from kobo_dash import access, db, poller, settings, views
from kobo_dash.models import Dashboard, Project, SpecRevision, Submission
from tests import helpers
from tests.sample import CONTENT, rows
from tests.test_spec import GOOD

# A 1x1 PNG.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


@pytest.fixture
async def dash(kobo):
    views.clear_caches()
    access.password_attempts._hits.clear()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        await views.save_spec(s, d, GOOD, "mcp")
        await access.set_access(s, d, "public")
    return d.slug


@pytest.fixture
async def admin(client, kobo, dash):
    from tests.test_admin import signed_in

    csrf = await signed_in(client, kobo)

    async def post(path, data=None, **kw):
        return await client.post(
            f"/admin/d/{dash}{path}",
            data={"csrf": csrf, **(data or {})},
            follow_redirects=True,
            **kw,
        )

    return post


async def dashboard(slug) -> Dashboard:
    async with db.session() as s:
        return await s.scalar(select(Dashboard).where(Dashboard.slug == slug))


async def test_presentation_saves_a_revision(client, dash, admin):
    resp = await admin(
        "/presentation",
        {
            "title": "Sports, live",
            "language": "Español (es)",
            "preset": "dark",
            "accent": "#ff6600",
            "min_n": "3",
            "approved_only": "1",
        },
    )
    assert resp.status_code == 200 and "Saved as a new revision" in resp.text
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        spec, rev = await views.current_spec(s, d)
        assert rev.author == "admin"
    assert d.title == "Sports, live"
    assert spec.language == "Español (es)" and spec.theme.preset == "dark"
    assert spec.theme.accent == "#ff6600" and spec.min_n == 3
    assert settings.approved_only(spec)
    # GOOD's own base condition is kept next to "approved".
    assert len(spec.base) == 2
    page = (await client.get(f"/api/d/{dash}/page")).json()
    assert page["language"] == "Español (es)" and page["theme"]["preset"] == "dark"
    # Turning it off again removes only "approved".
    await admin("/presentation", {"title": "Sports, live", "preset": "kobo"})
    async with db.session() as s:
        spec, _ = await views.current_spec(
            s, await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        )
    assert not settings.approved_only(spec) and len(spec.base) == 1 and spec.min_n is None


@pytest.mark.parametrize(
    "data,message",
    [
        ({"title": "", "preset": "kobo"}, "needs a title"),
        ({"title": "x", "preset": "neon"}, "Choose a theme"),
        ({"title": "x", "preset": "kobo", "accent": "red"}, "accent colour"),
        ({"title": "x", "preset": "kobo", "min_n": "lots"}, "must be a number"),
    ],
)
async def test_presentation_refusals(admin, data, message):
    resp = await admin("/presentation", data)
    assert resp.status_code == 400 and message in resp.text


async def test_history_and_restore(dash, admin):
    await admin("/presentation", {"title": "Renamed", "preset": "dark"})
    async with db.session() as s:
        first = await s.scalar(select(func.min(SpecRevision.id)))
    page = await admin("/restore", {"revision": str(first)})
    assert f"Restored revision {first}" in page.text
    async with db.session() as s:
        spec, rev = await views.current_spec(
            s, await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        )
    assert spec.theme.preset == "kobo" and rev.note == f"Restored revision {first}"
    assert (await admin("/restore", {"revision": "99999"})).status_code == 400


async def test_refresh_interval(dash, admin):
    resp = await admin("/refresh-interval", {"refresh_seconds": "900"})
    assert "every 15 minutes" in resp.text
    assert (await dashboard(dash)).refresh_seconds == 900
    assert (await admin("/refresh-interval", {"refresh_seconds": "7"})).status_code == 400


async def test_indexing_and_embedding(client, dash, admin):
    await admin(
        "/link",
        {"allow_indexing": "1", "embed_origins": "https://example.org\nhttps://Partner.example/"},
    )
    shell = await client.get(f"/d/{dash}")
    assert "x-robots-tag" not in shell.headers
    csp = shell.headers["content-security-policy"]
    assert "frame-ancestors 'self' https://example.org https://partner.example" in csp
    assert "x-frame-options" not in shell.headers
    bad = await admin("/link", {"embed_origins": "http://insecure.example"})
    assert bad.status_code == 400 and "https origin" in bad.text
    # Password dashboards never allow either.
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        await access.set_access(s, d, "password")
        await access.set_password(s, d, "long enough", "long enough")
    page = await client.get(f"/d/{dash}")
    assert page.headers["x-robots-tag"] == "noindex" and page.headers["x-frame-options"] == "DENY"


async def test_new_link(client, dash, admin):
    resp = await admin("/new-link")
    assert "old one no longer works" in resp.text
    new = (await dashboard_by_id(1)).slug
    assert new != dash
    assert (await client.get(f"/api/d/{dash}/page")).status_code == 404
    assert (await client.get(f"/api/d/{new}/page")).status_code == 200


async def dashboard_by_id(i: int) -> Dashboard:
    async with db.session() as s:
        return await s.get(Dashboard, i)


async def test_logo(client, dash, admin):
    files = {"logo": ("logo.png", PNG, "image/png")}
    resp = await admin("/logo", files=files)
    assert "Logo saved" in resp.text
    page = (await client.get(f"/api/d/{dash}/page")).json()
    assert page["logo"].startswith(f"/logo/{dash}/")
    img = await client.get(page["logo"])
    assert img.status_code == 200 and img.content == PNG
    assert img.headers["content-type"] == "image/png"
    wrong = await admin("/logo", files={"logo": ("x.png", b"<svg/>", "image/png")})
    assert wrong.status_code == 400
    await admin("/logo/remove")
    assert (await client.get(page["logo"])).status_code == 404


async def test_exposure_lists_raw_answers(dash, admin, client):
    page = await client.get(f"/admin/d/{dash}")
    # GOOD's table shows g/sport and comment as written; comment is free text.
    assert "Answers shown as written" in page.text
    assert "comment" in page.text and "free text or identifying" in page.text
    assert "anyone with the link sees" in page.text


async def test_delete_is_two_steps_and_purges_the_cache(client, dash, admin):
    first = await admin("/delete")
    assert "Nothing in KoboToolbox is deleted" in first.text
    assert (await dashboard(dash)) is not None
    token = first.text.split('name="confirm" value="')[1].split('"')[0]
    bad = await admin("/delete", {"confirm": "forged"})
    assert bad.status_code == 400 and await dashboard(dash) is not None
    done = await admin("/delete", {"confirm": token})
    assert done.status_code == 200 and "Deleted" in done.text
    assert await dashboard(dash) is None
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Submission)) == 0
        assert await s.scalar(select(func.count()).select_from(Project)) == 0
        assert await s.scalar(select(func.count()).select_from(SpecRevision)) == 0
    assert (await client.get(f"/api/d/{dash}/page")).status_code == 404


async def test_delete_token_is_bound_to_the_revision(dash, admin):
    first = await admin("/delete")
    token = first.text.split('name="confirm" value="')[1].split('"')[0]
    await admin("/presentation", {"title": "Changed meanwhile", "preset": "kobo"})
    resp = await admin("/delete", {"confirm": token})
    assert resp.status_code == 400 and "changed since" in resp.text
    assert await dashboard(dash) is not None


async def test_delete_keeps_a_shared_projects_cache(dash, admin):
    o = await helpers.owner("bob")
    await helpers.dashboard(o)  # a second dashboard on the same project
    first = await admin("/delete")
    assert "another dashboard still uses" in first.text
    token = first.text.split('name="confirm" value="')[1].split('"')[0]
    await admin("/delete", {"confirm": token})
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Submission)) == 10
