"""The owner API that kobo-mcp's dashboard tools call. Every request carries a fresh owner
assertion, `Authorization: Bearer <assertion>` with purpose "api"; each works once.

Creating a dashboard also needs the assertion's `asset` claim to be that project:
kobo-mcp sets it only after checking, with the owner's own token, that they own it.
"""

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import JSONResponse

from kobo_dash import assertions, dashboards, db, owners
from kobo_dash.models import Owner

MAX_BODY = 64_000
_HEADERS = {"Cache-Control": "no-store"}


def _error(status: int, text: str) -> JSONResponse:
    return JSONResponse({"error": text}, status_code=status, headers=_HEADERS)


def _ok(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=_HEADERS)


async def _caller(request: Request, s: AsyncSession) -> tuple[assertions.Caller, Owner]:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise assertions.InvalidAssertion("Send an owner assertion from kobo-mcp.")
    caller = await assertions.accept(s, token.strip(), assertions.API)
    return caller, await owners.upsert(s, caller)


async def _json(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise dashboards.InvalidRequest("The request is too large.")
    try:
        value = json.loads(raw or b"{}")
    except ValueError:
        raise dashboards.InvalidRequest("The body must be JSON.") from None
    if not isinstance(value, dict):
        raise dashboards.InvalidRequest("The body must be a JSON object.")
    return value


async def create_dashboard(request: Request) -> JSONResponse:
    try:
        body = await _json(request)
        async with db.session() as s:
            caller, owner = await _caller(request, s)
            asset_uid = str(body.get("asset_uid", ""))
            if caller.claims.get("asset") != asset_uid:
                return _error(403, "The assertion doesn't cover this project.")
            d = await dashboards.create(s, owner, asset_uid, str(body.get("title", "")))
            return _ok(dashboards.summary(d), 201)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(400, str(exc))


async def list_dashboards(request: Request) -> JSONResponse:
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            items = await dashboards.for_owner(s, owner.id)
            return _ok({"dashboards": [dashboards.summary(d) for d in items]})
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))


async def get_dashboard(request: Request) -> JSONResponse:
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, project = await dashboards.owned(s, owner.id, request.path_params["slug"])
            return _ok(dashboards.summary(d, project))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


async def refresh_dashboard(request: Request) -> JSONResponse:
    """Ask the worker to poll the dashboard's project now; it answers 202 at once."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, project = await dashboards.owned(s, owner.id, request.path_params["slug"])
            if project is None:
                return _error(409, "This dashboard has no project to poll.")
            await dashboards.request_refresh(s, project)
            return _ok(dashboards.summary(d, project), 202)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except dashboards.TooSoon as exc:
        return _error(429, str(exc))
