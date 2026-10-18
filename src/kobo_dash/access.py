"""Who may view a dashboard (plan, "Viewer access").

- offline (or `password` with no password set yet): nobody; the page is a 404.
- public: anyone with the link.
- password: a viewer who entered the current password. The cookie is signed and holds
  the dashboard id and password_version, so changing the password (which bumps the
  version) signs every viewer out at their next request or stream reconnect.

The password is set only in the owner's admin page, never through MCP, stored as an
argon2id hash, and never logged.
"""

import time
from collections import deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from kobo_dash.config import get_settings
from kobo_dash.models import OFFLINE, PASSWORD, PUBLIC, Dashboard

VIEW_TTL = 7 * 24 * 3600
MIN_PASSWORD, MAX_PASSWORD = 8, 200
ATTEMPTS, WINDOW = 10, 600.0
ACCESS_CHANNEL = "dash_access"
_hasher = PasswordHasher()


class PasswordProblem(Exception):
    """The new password can't be used; the message is safe to show."""


def cookie_name(d: Dashboard) -> str:
    return f"kdv_{d.slug}"


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="kobo-dash viewer")


def effective(d: Dashboard) -> str:
    """offline, public or password, as viewers meet it."""
    if d.deleted_at is not None or d.access == OFFLINE:
        return OFFLINE
    if d.access == PASSWORD and not d.password_hash:
        return OFFLINE
    return d.access if d.access in (PUBLIC, PASSWORD) else OFFLINE


def view_token(d: Dashboard) -> str:
    return _serializer().dumps({"d": d.id, "v": d.password_version})


def has_view(request: Request, d: Dashboard) -> bool:
    raw = request.cookies.get(cookie_name(d), "")
    try:
        value = _serializer().loads(raw, max_age=VIEW_TTL)
    except BadSignature:
        return False
    return isinstance(value, dict) and value == {"d": d.id, "v": d.password_version}


def can_view(request: Request, d: Dashboard) -> bool:
    mode = effective(d)
    return mode == PUBLIC or (mode == PASSWORD and has_view(request, d))


def check_password(d: Dashboard, given: str) -> bool:
    if not d.password_hash or not given or len(given) > MAX_PASSWORD:
        return False
    try:
        return _hasher.verify(d.password_hash, given)
    except (VerificationError, InvalidHashError):
        return False


async def announce(s: AsyncSession, d: Dashboard) -> None:
    """Tell open streams that access changed; they re-check and may close."""
    await s.execute(
        text("SELECT pg_notify(:c, :m)"),
        {"c": ACCESS_CHANNEL, "m": f"{d.id}:{d.password_version}:{effective(d)}"},
    )


async def set_password(s: AsyncSession, d: Dashboard, new: str, confirm: str) -> None:
    if new != confirm:
        raise PasswordProblem("The two passwords don't match.")
    if not MIN_PASSWORD <= len(new) <= MAX_PASSWORD:
        raise PasswordProblem(f"Use {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    d.password_hash = _hasher.hash(new)
    d.password_version += 1
    await announce(s, d)


async def set_access(s: AsyncSession, d: Dashboard, mode: str) -> None:
    if mode not in (OFFLINE, PUBLIC, PASSWORD):
        raise PasswordProblem("Access is offline, public or password.")
    d.access = mode
    await announce(s, d)


class Limiter:
    """Sliding-window attempts per key, in memory (per instance)."""

    def __init__(self, limit: int = ATTEMPTS, window: float = WINDOW) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        if len(self._hits) > 10_000:
            self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - self.window}
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True


password_attempts = Limiter()


def client_ip(request: Request) -> str:
    header = get_settings().client_ip_header
    if header:
        value = request.headers.get(header, "").split(",")[0].strip()
        if value:
            return value
    return request.client.host if request.client else "unknown"
