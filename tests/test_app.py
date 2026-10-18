"""App wiring and startup checks."""

import pytest

from kobo_dash.app import build_app
from kobo_dash.config import get_settings


async def test_healthz(client):
    resp = await client.get("/healthz")
    assert (resp.status_code, resp.text) == (200, "ok")


async def test_landing_page(client):
    resp = await client.get("/")
    assert resp.status_code == 200
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]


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
