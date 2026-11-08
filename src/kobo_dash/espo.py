"""EspoCRM as a source (plans/espo-source-plan.md): the client and the owners' connections.

A connection is an EspoCRM API user's key, entered only in the admin page. It is checked
against the instance's /api/v1/App/user, refused if it is an admin's (a feed's user is an
API user with a narrow role, which decides what a dashboard can show), encrypted
(crypto.py, bound to the owner, the URL and the API user) and decrypted only to read.

The key goes only to its own EspoCRM, over https, to a public address: the URL is checked,
its host resolved and refused if private, redirects are not followed. An offline box's own
EspoCRM is accepted when its origin is in LOCAL_ESPO_ORIGINS. Errors carry safe messages,
never the key or a query string.
"""

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import crypto
from kobo_dash.config import get_settings
from kobo_dash.models import EspoConnection, Owner

MAX_KEY = 200
NAME = re.compile(r"^[^\x00-\x1f]{1,60}$")
OK, KEY_REFUSED, UNREACHABLE = "ok", "key_refused", "unreachable"


class EspoProblem(Exception):
    """A connection or a request that can't be used; the message is safe to show."""


class KeyRefused(EspoProblem):
    """401/403 on the user itself: the key no longer works."""


class Unavailable(EspoProblem):
    """Timeouts, connection errors and 5xx."""


def origin(url: str) -> str:
    parts = urlsplit(url.strip())
    return f"{parts.scheme}://{parts.netloc}".lower()


async def _addresses(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [i[4][0] for i in infos]


async def checked_url(url: str) -> str:
    """The EspoCRM URL, without a trailing slash, if a key may be sent there."""
    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise EspoProblem("Give the EspoCRM address as https://espo.example.org.")
    if origin(url) in get_settings().local_espo:
        return url
    if parts.scheme != "https":
        raise EspoProblem("EspoCRM's address must be https.")
    try:
        found = await _addresses(parts.hostname)
    except OSError:
        raise EspoProblem(f"Couldn't find {parts.hostname}.") from None
    for a in found:
        ip = ipaddress.ip_address(a)
        if not ip.is_global:
            raise EspoProblem(f"{parts.hostname} is on a private network address.")
    return url


class Espo:
    """A read-only EspoCRM client with an API user's key."""

    def __init__(self, url: str, key: str, http: httpx.AsyncClient | None = None) -> None:
        self.url = url.rstrip("/")
        self._key = key
        timeout = httpx.Timeout(get_settings().espo_timeout)
        self._http = http or httpx.AsyncClient(timeout=timeout, follow_redirects=False)
        self._own = http is None

    async def __aenter__(self) -> "Espo":
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._own:
            await self._http.aclose()

    def __repr__(self) -> str:  # never the key
        return f"Espo({self.url!r})"

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            resp = await self._http.get(
                f"{self.url}/api/v1/{path.lstrip('/')}",
                params=params,
                headers={"X-Api-Key": self._key, "Accept": "application/json"},
            )
        except httpx.HTTPError:
            raise Unavailable("Couldn't reach EspoCRM. It's retried later.") from None
        if resp.status_code in (401, 403):
            if path.strip("/") == "App/user" or resp.status_code == 401:
                raise KeyRefused("EspoCRM didn't accept the key.")
            raise EspoProblem(
                f"The API user may not read {path.strip('/').split('/')[0]} in EspoCRM: "
                "give its role read access (team level)."
            )
        if resp.status_code >= 500 or resp.status_code == 429:
            raise Unavailable(f"EspoCRM answered {resp.status_code}. It's retried later.")
        if resp.status_code != 200:
            raise EspoProblem(f"EspoCRM answered {resp.status_code}.")
        try:
            return resp.json()
        except ValueError:
            raise EspoProblem("That doesn't look like EspoCRM (no JSON).") from None

    async def me(self) -> dict[str, Any]:
        found = await self.get("App/user")
        user = found.get("user") if isinstance(found, dict) else None
        if not isinstance(user, dict) or not user.get("userName"):
            raise EspoProblem("That doesn't look like EspoCRM (no user in /App/user).")
        return user


async def check(url: str, key: str) -> str:
    """The key's API user name on `url`, or EspoProblem."""
    try:
        async with Espo(url, key) as e:
            user = await e.me()
    except Unavailable:
        raise EspoProblem("Couldn't reach EspoCRM to check the key. Try again.") from None
    if user.get("type") == "admin" or user.get("isAdmin"):
        raise EspoProblem(
            "That is an administrator's key. Make an API user with a role that reads only "
            "what the dashboards should show (the EspoCRM MCP's create_dashboard_feed does), "
            "and use its key here."
        )
    if user.get("type") != "api":
        raise EspoProblem("Use an API user's key (Administration → API users), not a person's.")
    return str(user["userName"])


def _clean(key: str) -> str:
    key = key.strip()
    if not key or len(key) > MAX_KEY or any(c.isspace() for c in key):
        raise EspoProblem("Paste the API user's key.")
    return key


def _context(owner_id: int, url: str, api_user: str) -> str:
    return crypto.context(owner_id, url, f"espo:{api_user}")


async def save(s: AsyncSession, owner: Owner, name: str, url: str, raw_key: str) -> EspoConnection:
    """Check and store (or replace, by name) a connection."""
    name = name.strip()
    if not NAME.match(name):
        raise EspoProblem("Give the connection a name (up to 60 characters).")
    key = _clean(raw_key)
    url = await checked_url(url)
    api_user = await check(url, key)
    kid, blob = crypto.keyring().encrypt(key, _context(owner.id, url, api_user))
    conn = await s.scalar(
        select(EspoConnection).where(
            EspoConnection.owner_id == owner.id, EspoConnection.name == name
        )
    )
    if conn is None:
        conn = EspoConnection(owner_id=owner.id, name=name)
        s.add(conn)
    conn.base_url, conn.api_user, conn.key_id, conn.key_ciphertext = url, api_user, kid, blob
    conn.status, conn.last_error, conn.checked_at = OK, None, datetime.now(UTC)
    await s.flush()
    return conn


async def for_owner(s: AsyncSession, owner_id: int) -> list[EspoConnection]:
    return list(
        await s.scalars(
            select(EspoConnection)
            .where(EspoConnection.owner_id == owner_id)
            .order_by(EspoConnection.name)
        )
    )


async def get(s: AsyncSession, owner_id: int, name: str) -> EspoConnection:
    conn = await s.scalar(
        select(EspoConnection).where(
            EspoConnection.owner_id == owner_id, EspoConnection.name == name
        )
    )
    if conn is None:
        raise EspoProblem(f"No EspoCRM connection called {name!r}.")
    return conn


async def remove(s: AsyncSession, conn: EspoConnection) -> None:
    await s.delete(conn)
    await s.flush()


@dataclass(frozen=True, slots=True)
class Usable:
    connection: EspoConnection
    key: str

    def __repr__(self) -> str:  # never the key
        return f"Usable({self.connection.api_user!r}@{self.connection.base_url!r})"

    def client(self, http: httpx.AsyncClient | None = None) -> Espo:
        return Espo(self.connection.base_url, self.key, http)


def usable(conn: EspoConnection) -> Usable | None:
    try:
        key = crypto.keyring().decrypt(
            conn.key_id, conn.key_ciphertext, _context(conn.owner_id, conn.base_url, conn.api_user)
        )
    except crypto.CannotDecrypt:
        conn.last_error = "The stored key can't be read any more; add it again."
        return None
    return Usable(conn, key)


def summary(conn: EspoConnection) -> dict[str, Any]:
    """For the owner and kobo-mcp: never the key."""
    return {
        "name": conn.name,
        "url": conn.base_url,
        "api_user": conn.api_user,
        "status": conn.status,
        "error": conn.last_error,
        "checked_at": conn.checked_at.isoformat() if conn.checked_at else None,
    }
