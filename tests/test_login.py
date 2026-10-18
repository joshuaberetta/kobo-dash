"""Owner sign-in through kobo-mcp (login.py), with kobo-mcp's /sso/token mocked."""

import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import httpx
import respx

from tests.conftest import DASH, MCP, sign

TOKEN_URL = f"{MCP}/sso/token"


async def start(client) -> dict[str, str]:
    resp = await client.get("/auth/login")
    assert resp.status_code == 303
    loc = urlsplit(resp.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == f"{MCP}/sso/authorize"
    q = {k: v[0] for k, v in parse_qs(loc.query).items()}
    assert q["redirect_uri"] == f"{DASH}/auth/callback"
    assert q["code_challenge_method"] == "S256"
    return q


async def test_full_sign_in(client):
    q = await start(client)
    with respx.mock:
        route = respx.post(TOKEN_URL).mock(
            return_value=httpx.Response(200, json={"assertion": sign("login")})
        )
        resp = await client.get("/auth/callback", params={"code": "c1", "state": q["state"]})
    assert resp.status_code == 303, resp.text
    assert resp.headers["location"] == "/admin"
    sent = parse_qs(route.calls[0].request.content.decode())
    verifier = sent["code_verifier"][0]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    assert challenge.rstrip(b"=").decode() == q["code_challenge"]
    assert sent["code"] == ["c1"]
    admin = await client.get("/admin")
    assert admin.status_code == 200
    assert "alice" in admin.text
    assert admin.headers["x-frame-options"] == "DENY"
    out = await client.post("/auth/logout")
    assert out.status_code == 303
    assert (await client.get("/admin")).headers["location"] == "/auth/login"


async def test_admin_without_a_session_goes_to_sign_in(client):
    resp = await client.get("/admin")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/auth/login"


async def test_state_must_match(client):
    await start(client)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"assertion": "x"}))
        resp = await client.get("/auth/callback", params={"code": "c1", "state": "other"})
    assert resp.status_code == 400


async def test_callback_without_the_cookie_fails(client):
    resp = await client.get("/auth/callback", params={"code": "c1", "state": "s"})
    assert resp.status_code == 400


async def test_kobo_mcp_refusing_or_down(client):
    q = await start(client)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(400, json={"error": "x"}))
        resp = await client.get("/auth/callback", params={"code": "c1", "state": q["state"]})
    assert resp.status_code == 502
    q = await start(client)
    with respx.mock:
        respx.post(TOKEN_URL).mock(side_effect=httpx.ConnectError("down"))
        resp = await client.get("/auth/callback", params={"code": "c1", "state": q["state"]})
    assert resp.status_code == 502


async def test_an_api_assertion_cannot_sign_in(client):
    q = await start(client)
    with respx.mock:
        respx.post(TOKEN_URL).mock(
            return_value=httpx.Response(200, json={"assertion": sign("api")})
        )
        resp = await client.get("/auth/callback", params={"code": "c1", "state": q["state"]})
    assert resp.status_code == 403
    assert (await client.get("/admin")).status_code == 303
