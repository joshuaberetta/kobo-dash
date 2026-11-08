"""Test setup: a throwaway Postgres database, a test Ed25519 key pair standing in for
kobo-mcp's, and helpers to sign owner assertions with it.

Needs the compose database (`docker compose up -d db`), or TEST_DATABASE_URL.
"""

import base64
import os
import secrets
import time
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ADMIN_URL = "postgresql+asyncpg://kobo_dash:kobo_dash@127.0.0.1:5433/kobo_dash"
TEST_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://kobo_dash:kobo_dash@127.0.0.1:5433/kobo_dash_test"
)
DASH = "https://dash.kobolabs.dev"
MCP = "https://mcp.kobolabs.dev"
KF = "https://kf.kobotoolbox.org"
KEY = Ed25519PrivateKey.generate()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


os.environ.update(
    DATABASE_URL=TEST_URL,
    PUBLIC_URL=DASH,
    MCP_URL=MCP,
    SECRET_KEY=secrets.token_urlsafe(32),
    DASH_PUBLIC_KEY=_b64(KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)),
    CRED_KEYS="t1:" + _b64(os.urandom(32)),
)


def sign(purpose: str = "api", *, key: Ed25519PrivateKey = KEY, **overrides: Any) -> str:
    """An assertion as kobo-mcp's auth/sso.py makes them; `overrides` changes or drops
    (None) claims."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": MCP,
        "aud": DASH,
        "sub": "kf.kobotoolbox.org/alice",
        "srv": KF,
        "usr": "alice",
        "pur": purpose,
        "iat": now,
        "exp": now + 60,
        "jti": secrets.token_urlsafe(16),
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="EdDSA")


@pytest.fixture(scope="session", autouse=True)
async def database():
    admin = create_async_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    name = TEST_URL.rsplit("/", 1)[-1]
    async with admin.connect() as c:
        exists = await c.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name})
        if not exists:
            await c.execute(text(f'CREATE DATABASE "{name}"'))
    await admin.dispose()

    from kobo_dash import db
    from kobo_dash.config import get_settings
    from kobo_dash.models import Base

    get_settings.cache_clear()
    async with db.engine().begin() as c:
        # A fresh schema each run, whatever an older run left behind.
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
        await c.run_sync(Base.metadata.create_all)
    yield
    await db.dispose()


@pytest.fixture(autouse=True)
async def clean(database):
    from kobo_dash import db, views

    yield
    # Ids restart with the tables below, so cached rows keyed by them would be another
    # test's.
    views.clear_caches()
    async with db.engine().begin() as c:
        await c.execute(
            text(
                "TRUNCATE narrative_citations, narrative_publications, evidence_findings, "
                "evidence_sources, dashboard_images, boundaries, spec_revisions, "
                "dashboard_sources, espo_feeds, table_rows, tables, poll_runs, submissions, "
                "form_versions, dashboards, projects, kobo_credentials, espo_connections, owners, "
                "used_assertions "
                "RESTART IDENTITY"
            )
        )


@pytest.fixture
async def client():
    from kobo_dash.app import build_app

    transport = httpx.ASGITransport(app=build_app())
    async with httpx.AsyncClient(transport=transport, base_url=DASH) as c:
        yield c


@pytest.fixture
def kobo():
    """A FakeKobo on kf.kobotoolbox.org; other hosts are not mocked."""
    import respx

    from tests.fake_kobo import FakeKobo

    fake = FakeKobo()
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        fake.mount(router)
        router.route(host="127.0.0.1").pass_through()  # a local server under test
        yield fake


@pytest.fixture(autouse=True)
def no_retry_waits(monkeypatch):
    from kobo_dash import kobo

    monkeypatch.setattr(kobo, "RETRY_DELAYS", (0.0, 0.0, 0.0))
