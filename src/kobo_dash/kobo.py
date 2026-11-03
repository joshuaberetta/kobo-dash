"""A read-only Kobo client for the poller: GETs with a dashboard account's token, retries,
pagination by `next`, and a host guard.

The token goes only to its own server (kobo-mcp KB §6.2): a `next` or redirect to any
other host is refused, not followed. It goes over https, unless the operator listed the
server's http:// URL in ALLOWED_SERVERS (a Kobo on an offline box's LAN). Errors carry
safe messages, never the token or a query string.
"""

import asyncio
import json
import random
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from kobo_dash.config import get_settings

RETRY_STATUSES = frozenset({429, 502, 503, 504})
RETRY_DELAYS = (0.5, 1.0, 2.0)
RETRY_AFTER_CAP = 10.0
PAGE = 1000
_limits: dict[str, asyncio.Semaphore] = {}


class KoboError(Exception):
    """Something the owner can act on or wait out; the message is safe to show."""


class TokenRefused(KoboError):
    """401/403: the dashboard account's token no longer works."""


class NoAccess(KoboError):
    """404: the project is gone, or no longer shared with the dashboard account (§10)."""


class Unavailable(KoboError):
    """Timeouts, connection errors, 5xx and 429 after the retries."""


def _limit(host: str) -> asyncio.Semaphore:
    if host not in _limits:
        _limits[host] = asyncio.Semaphore(get_settings().kobo_concurrency)
    return _limits[host]


def query_params(params: dict[str, Any]) -> dict[str, str]:
    """JSON-encode dict/list values (query, fields, sort), as Kobo expects (§12.2)."""
    return {
        k: json.dumps(v, separators=(",", ":")) if isinstance(v, dict | list) else str(v)
        for k, v in params.items()
    }


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return min(max(float(resp.headers.get("Retry-After", "")), 0.0), RETRY_AFTER_CAP)
    except ValueError:
        return None


class Kobo:
    def __init__(self, server: str, token: str, http: httpx.AsyncClient | None = None) -> None:
        parts = urlsplit(server)
        self.server = server.rstrip("/")
        if (
            parts.scheme != "https"
            and parts.hostname not in ("localhost", "127.0.0.1")
            and self.server not in get_settings().servers
        ):
            raise ValueError("Kobo servers must be https, or listed as http:// in ALLOWED_SERVERS")
        self.scheme = parts.scheme
        self.host = parts.netloc
        self._token = token
        timeout = httpx.Timeout(get_settings().kobo_timeout)
        self._http = http or httpx.AsyncClient(timeout=timeout, follow_redirects=False)
        self._own = http is None

    async def aclose(self) -> None:
        if self._own:
            await self._http.aclose()

    async def __aenter__(self) -> "Kobo":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    def __repr__(self) -> str:
        return f"Kobo({self.server!r})"

    def _url(self, path_or_url: str, params: dict[str, Any] | None) -> str:
        url = path_or_url if "://" in path_or_url else self.server + path_or_url
        parts = urlsplit(url)
        if parts.netloc != self.host:
            raise KoboError(f"{self.host} pointed to another host; not following it.")
        if parts.scheme != self.scheme:
            # e.g. an https server behind a proxy that emits http:// next links: keep the
            # server's own scheme, so the token never drops to http
            url = parts._replace(scheme=self.scheme).geturl()
        if params:
            url += ("&" if "?" in url else "?") + urlencode(query_params(params))
        return url

    async def get(self, path_or_url: str, params: dict[str, Any] | None = None) -> Any:
        url = self._url(path_or_url, {"format": "json", **(params or {})})
        headers = {"Authorization": f"Token {self._token}", "Accept": "application/json"}
        for attempt in range(len(RETRY_DELAYS) + 1):
            last = attempt == len(RETRY_DELAYS)
            try:
                async with _limit(self.host):
                    resp = await self._http.get(url, headers=headers)
            except httpx.TransportError:
                if last:
                    raise Unavailable(f"Couldn't reach {self.host}; will retry.") from None
                await asyncio.sleep(RETRY_DELAYS[attempt] * random.uniform(0.8, 1.2))
                continue
            if resp.status_code in RETRY_STATUSES and not last:
                delay = _retry_after(resp) or RETRY_DELAYS[attempt] * random.uniform(0.8, 1.2)
                await asyncio.sleep(delay)
                continue
            return self._result(resp)
        raise Unavailable(f"{self.host} is busy; will retry.")  # pragma: no cover

    def _result(self, resp: httpx.Response) -> Any:
        status = resp.status_code
        if status in (401, 403):
            raise TokenRefused(f"{self.host} no longer accepts the dashboard account's token.")
        if status == 404:
            raise NoAccess("The project isn't shared with the dashboard account, or is gone.")
        if status in RETRY_STATUSES or status >= 500:
            raise Unavailable(f"{self.host} answered {status}; will retry.")
        if 300 <= status < 400:
            raise KoboError(f"{self.host} redirected unexpectedly ({status}).")
        if status >= 400:
            raise KoboError(f"{self.host} refused the request ({status}).")
        try:
            return resp.json()
        except ValueError:
            raise KoboError(f"{self.host} didn't answer with JSON.") from None

    async def pages(
        self, path: str, params: dict[str, Any] | None = None
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Each page's `results`, following `next` verbatim (§12.1)."""
        url: str | None = path
        first: dict[str, Any] | None = {"limit": PAGE, **(params or {})}
        while url:
            body = await self.get(url, first)
            first = None
            if not isinstance(body, dict):
                raise KoboError(f"{self.host} sent an unexpected page.")
            yield [r for r in body.get("results") or [] if isinstance(r, dict)]
            nxt = body.get("next")
            url = nxt if isinstance(nxt, str) and nxt else None

    async def me(self) -> dict[str, Any]:
        body = await self.get("/me/")
        return body if isinstance(body, dict) else {}
