"""App wiring and startup checks."""

import pytest

from kobo_dash.app import build_app
from kobo_dash.config import get_settings


async def test_healthz(client):
    resp = await client.get("/healthz")
    assert (resp.status_code, resp.text) == (200, "ok")


async def test_homepage(client):
    """The docs at the root: addresses filled in, and nothing from other origins."""
    import re

    resp = await client.get("/")
    assert resp.status_code == 200
    csp = resp.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp and "font-src 'self'" in csp
    assert "script" not in resp.text.lower().replace("description", "")
    assert "$" not in re.sub(r"<code>.*?</code>", "", resp.text)  # every placeholder filled
    assert (
        "https://mcp.kobolabs.dev/#connect" in resp.text
        and "<code>https://dash.kobolabs.dev</code>" in resp.text
    )
    # Every local asset it names is served.
    for path in set(re.findall(r'(?:src|href)="(/static/[^"]+)"', resp.text)):
        assert (await client.get(path)).status_code == 200, path
    css = (await client.get("/static/home.css")).text
    for path in set(re.findall(r'url\("(/static/[^"]+)"\)', css)):
        assert (await client.get(path)).status_code == 200, path
    # In-page links all have a target.
    ids = set(re.findall(r'id="([^"]+)"', resp.text))
    assert {h for h in re.findall(r'href="#([^"]+)"', resp.text)} <= ids


@pytest.mark.parametrize("name,value", [("SECRET_KEY", "short"), ("DASH_PUBLIC_KEY", "abc")])
def test_startup_refuses_bad_secrets(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    try:
        with pytest.raises((RuntimeError, ValueError)):
            build_app()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_do_database_urls_become_asyncpg_urls(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example:25060/d?sslmode=require")
    from kobo_dash.config import Settings

    assert Settings().database_url == "postgresql+asyncpg://u:p@db.example:25060/d?ssl=require"
