"""Owner sign-in through kobo-mcp (plan, "Owner identity").

/auth/login keeps a state and PKCE verifier in a signed, 10-minute cookie and sends the
browser to kobo-mcp's /sso/authorize. kobo-mcp's login page checks the owner's Kobo token
and redirects to /auth/callback with a code, which this server exchanges, with the
verifier, for a signed owner assertion. The Kobo token never comes here.
"""

import base64
import hashlib
import hmac
import secrets
from urllib.parse import urlencode

import httpx
from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from kobo_dash import assertions, db, owners
from kobo_dash.config import get_settings
from kobo_dash.pages import PAGE_HEADERS, message

STATE_COOKIE = "kd_signin"
STATE_TTL = 600
SESSION_OWNER = "o"
TOKEN_TIMEOUT = 10.0
CALLBACK_PATH = "/auth/callback"


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="kobo-dash sign-in")


def callback_url() -> str:
    return get_settings().public_url.rstrip("/") + CALLBACK_PATH


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def owner_id(request: Request) -> int | None:
    value = request.session.get(SESSION_OWNER)
    return value if isinstance(value, int) else None


async def login(request: Request) -> Response:
    settings = get_settings()
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    query = urlencode(
        {
            "redirect_uri": callback_url(),
            "state": state,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
        }
    )
    target = f"{settings.mcp_url.rstrip('/')}/sso/authorize?{query}"
    response = RedirectResponse(target, status_code=303, headers=PAGE_HEADERS)
    response.set_cookie(
        STATE_COOKIE,
        _serializer().dumps({"s": state, "v": verifier}),
        max_age=STATE_TTL,
        path=CALLBACK_PATH,
        secure=settings.secure_cookies,
        httponly=True,
        # Lax: the browser comes back through a cross-site redirect.
        samesite="lax",
    )
    return response


async def _exchange(code: str, verifier: str) -> str | None:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=TOKEN_TIMEOUT) as http:
            resp = await http.post(
                f"{settings.mcp_url.rstrip('/')}/sso/token",
                data={"code": code, "code_verifier": verifier, "redirect_uri": callback_url()},
            )
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    value = resp.json().get("assertion") if "json" in resp.headers.get("content-type", "") else None
    return value if isinstance(value, str) else None


async def callback(request: Request) -> Response:
    code, state = request.query_params.get("code", ""), request.query_params.get("state", "")
    try:
        saved = _serializer().loads(request.cookies.get(STATE_COOKIE, ""), max_age=STATE_TTL)
    except BadSignature:
        saved = None
    if (
        not isinstance(saved, dict)
        or not code
        or not hmac.compare_digest(str(saved.get("s", "")), state)
    ):
        return message("Sign-in failed", "This sign-in expired. Start again.", 400)
    token = await _exchange(code, str(saved.get("v", "")))
    if token is None:
        return message("Sign-in failed", "kobo-mcp didn't confirm the sign-in. Start again.", 502)
    try:
        async with db.session() as s:
            caller = await assertions.accept(s, token, assertions.LOGIN)
            owner = await owners.upsert(s, caller, login=True)
    except assertions.InvalidAssertion as exc:
        return message("Sign-in failed", str(exc), 403)
    request.session.clear()
    request.session[SESSION_OWNER] = owner.id
    response = RedirectResponse("/admin", status_code=303, headers=PAGE_HEADERS)
    response.delete_cookie(STATE_COOKIE, path=CALLBACK_PATH)
    return response


async def logout(request: Request) -> Response:
    request.session.clear()
    return RedirectResponse("/", status_code=303, headers=PAGE_HEADERS)
