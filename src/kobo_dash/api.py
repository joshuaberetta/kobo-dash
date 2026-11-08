"""The owner API that kobo-mcp's dashboard tools call. Every request carries a fresh owner
assertion, `Authorization: Bearer <assertion>` with purpose "api"; each works once.

Creating a dashboard, or adding a project to one, also needs the assertion's `asset`
claim to be that project: kobo-mcp sets it only after checking, with the owner's own
token, that they own or manage it. The poller checks that again on every run.
"""

import json
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import JSONResponse

from kobo_dash import (
    access,
    assertions,
    boundaries,
    credentials,
    dashboards,
    db,
    engine,
    espo,
    evidence,
    feeds,
    images,
    owners,
    publishing,
    settings,
    tables,
    views,
)
from kobo_dash import spec as specs
from kobo_dash.config import get_settings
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


async def _json(request: Request, limit: int = MAX_BODY) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > limit:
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


async def _details(s: AsyncSession, d, project) -> dict[str, Any]:
    """Everything an agent needs to work on a dashboard: status, the spec's revision,
    problems against the deployed form, what it shows as written, and the map layers."""
    out = dashboards.summary(d, project)
    out["effective_access"] = access.effective(d)
    out["spec_revision"] = d.spec_revision_id
    out["narratives_needing_review"] = await publishing.needing_review(s, d)
    out["hide_stale_narratives"] = bool((d.settings or {}).get("hide_stale_narratives"))
    out["boundaries"] = [
        {"key": b.key, "code_property": b.code_property, "areas": b.features}
        for b in await boundaries.layers(s, d)
    ]
    uploaded = await images.listing(s, d)
    out["images"] = [
        {"key": k, "width": v["width"], "height": v["height"]} for k, v in uploaded.items()
    ]
    try:
        spec, _ = await views.current_spec(s, d)
    except views.NotReady:
        out["problems"], out["shown_as_written"] = [], []
        return out
    out["problems"], found = await views.check(s, d, spec)
    out["problems"] += await views.evidence_problems(s, d, spec)
    out["shown_as_written"] = [
        {"field": e.field, "label": e.label, "where": e.where, "sensitive": e.sensitive}
        for e in settings.exposure(spec, found)
    ]
    if spec.datasets:
        out["datasets"] = await _reports(s, d, spec)
    return out


async def _reports(s: AsyncSession, d, spec: specs.Spec) -> list[dict[str, Any]]:
    """Each defined dataset's data report (datasets.py), for the owner's agent: it may
    hold sample values, so it is never in a viewer's payload."""
    out = []
    for x in spec.datasets:
        try:
            got = await views.data(s, d, spec, spec.language, only=[x.id])
            out.append({"id": x.id, "report": got.reports[x.id]})
        except views.NotReady as exc:
            out.append({"id": x.id, "error": str(exc)})
    return out


async def get_dashboard(request: Request) -> JSONResponse:
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, project = await dashboards.owned(s, owner.id, request.path_params["slug"])
            return _ok(await _details(s, d, project))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


async def me(request: Request) -> JSONResponse:
    """The owner as kobo-dash knows them: their dashboard account, if they set one."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            cred = await credentials.for_owner(s, owner.id, owner.server)
            base = get_settings().public_url.rstrip("/")
            return _ok(
                {
                    "username": owner.username,
                    "server": owner.server,
                    "dashboard_account": cred.username if cred else None,
                    "dashboard_account_problem": cred.last_error if cred else None,
                    "kobo_access_url": f"{base}/admin",
                }
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))


async def list_revisions(request: Request) -> JSONResponse:
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            revs = await settings.revisions(s, d, limit=50)
            return _ok(
                {
                    "current": d.spec_revision_id,
                    "revisions": [
                        {
                            "id": r.id,
                            "author": r.author,
                            "note": r.note,
                            "created_at": r.created_at.isoformat() if r.created_at else None,
                        }
                        for r in revs
                    ],
                }
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


async def restore_revision(request: Request) -> JSONResponse:
    try:
        revision = int(request.path_params["revision"])
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            new = await settings.restore(s, d, revision)
            return _ok({"revision": new.id, "restored": revision})
    except ValueError:
        return _error(400, "revision must be a number.")
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except settings.SettingProblem as exc:
        return _error(404, str(exc))


async def delete_dashboard(request: Request) -> JSONResponse:
    """Delete, for kobo-mcp's delete_dashboard once its confirmation gate has passed:
    the assertion must carry `delete` equal to this slug, so no other assertion (or a
    replay for another dashboard) can delete."""
    slug = request.path_params["slug"]
    try:
        async with db.session() as s:
            caller, owner = await _caller(request, s)
            if caller.claims.get("delete") != slug:
                return _error(403, "This assertion doesn't approve deleting this dashboard.")
            d, _ = await dashboards.owned(s, owner.id, slug)
            title = d.title
            cache = await settings.delete_dashboard(s, d)
            return _ok({"deleted": slug, "title": title, "cache_deleted": cache})
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


async def refresh_dashboard(request: Request) -> JSONResponse:
    """Ask the worker to poll the dashboard's projects now; it answers 202 at once."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, project = await dashboards.owned(s, owner.id, request.path_params["slug"])
            if project is None:
                return _error(409, "This dashboard has no project to poll.")
            await dashboards.refresh_all(s, d)
            return _ok(dashboards.summary(d, project), 202)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except dashboards.TooSoon as exc:
        return _error(429, str(exc))


async def confirm_roles(request: Request) -> JSONResponse:
    """kobo-mcp confirms that the owner still owns or manages some of the dashboard's
    projects (it checked with their own token; the assertion's `assets` claim lists
    them), so the poller keeps reading those the dashboard account's view can't vouch
    for (poller.ROLE_CONFIRMED_FOR)."""
    try:
        body = await _json(request)
        assets = body.get("assets")
        if not isinstance(assets, list) or not all(isinstance(a, str) for a in assets):
            return _error(400, 'Send {"assets": ["<asset uid>", ...]}.')
        async with db.session() as s:
            caller, owner = await _caller(request, s)
            claimed = caller.claims.get("assets")
            if not isinstance(claimed, list) or sorted(claimed) != sorted(assets):
                return _error(403, "The assertion doesn't cover these projects.")
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            return _ok({"confirmed": await dashboards.confirm_roles(s, d, assets)})
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


MAX_SPEC = 512_000


async def fetch_boundaries(request: Request) -> JSONResponse:
    """Fetch a geoBoundaries layer (countries, level) into the dashboard under `key`, or
    the bundled world layer (countries ["WORLD"], level ADM0, codes iso3 or iso2)."""
    try:
        body = await _json(request)
        countries = body.get("countries")
        if isinstance(countries, str):
            countries = [countries]
        if not isinstance(countries, list) or not all(isinstance(c, str) for c in countries):
            return _error(400, 'Send {"countries": ["KEN"], "level": "ADM1", "key": "counties"}.')
        codes = body.get("codes")
        if codes is not None and not isinstance(codes, str):
            return _error(400, 'codes is "iso3" or "iso2".')
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            layer = await boundaries.fetch(
                s, d, str(body.get("key", "")), countries, str(body.get("level", "")), codes
            )
            names = sorted(
                str(f.get("name") or f["code"]) for f in (layer.geojson or {}).get("features", [])
            )
            return _ok(
                {
                    "key": layer.key,
                    "areas": layer.features,
                    "code_property": layer.code_property,
                    "examples": names[:10],
                }
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except boundaries.BoundaryProblem as exc:
        return _error(400, str(exc))


def _problems(exc: ValidationError) -> list[str]:
    """pydantic's errors as short lines: where, then what."""
    out = []
    for e in exc.errors()[:20]:
        where = ".".join(str(p) for p in e.get("loc", ()))
        out.append(f"{where}: {e.get('msg')}" if where else str(e.get("msg")))
    return out


async def get_spec(request: Request) -> JSONResponse:
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            spec, rev = await views.current_spec(s, d)
            return _ok({"spec": spec.dump(), "revision": rev.id})
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except views.NotReady as exc:
        return _error(409, str(exc))


async def put_spec(request: Request) -> JSONResponse:
    """Save a whole new spec as a revision. 400 lists what is invalid; a valid spec that
    doesn't fit the form is saved, and `problems` says what to fix."""
    raw = await request.body()
    if len(raw) > MAX_SPEC:
        return _error(400, "The spec is too large.")
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return _error(400, "The body must be JSON.")
    if not isinstance(body, dict) or not isinstance(body.get("spec"), dict):
        return _error(400, 'Send {"spec": {...}, "note": "..."}.')
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            note = body.get("note")
            rev, problems = await views.save_spec(
                s, d, body["spec"], "mcp", note[:500] if isinstance(note, str) else None
            )
            return _ok({"revision": rev.id, "problems": problems})
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except ValidationError as exc:
        return JSONResponse(
            {"error": "The spec isn't valid.", "problems": _problems(exc)},
            status_code=400,
            headers=_HEADERS,
        )


def _filters(request: Request) -> dict[str, Any] | None:
    raw = request.query_params.get("filters")
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        raise engine.BadFilter("filters must be a JSON object.") from None
    if not isinstance(value, dict):
        raise engine.BadFilter("filters must be a JSON object.")
    return value


async def get_widgets(request: Request) -> JSONResponse:
    """A page's widget payloads, as viewers will get them (the owner's preview)."""
    q = request.query_params
    try:
        filters = _filters(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            body = await views.page(
                s, d, q.get("page"), filters, q.get("language"), owner_view=True
            )
            return _ok(body)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except (views.NotReady, engine.BadFilter) as exc:
        return _error(409 if isinstance(exc, views.NotReady) else 400, str(exc))


async def get_table_rows(request: Request) -> JSONResponse:
    q = request.query_params
    try:
        filters = _filters(request)
        page_no = int(q.get("page", "1"))
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            body = await views.table_page(
                s,
                d,
                request.path_params["widget"],
                filters=filters,
                language=q.get("language"),
                page_no=page_no,
                search=q.get("q", ""),
                sort=q.get("sort"),
                descending=None if "desc" not in q else q["desc"] == "1",
            )
            return _ok(body)
    except ValueError:
        return _error(400, "page must be a number.")
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except (views.NotReady, engine.BadFilter) as exc:
        return _error(409 if isinstance(exc, views.NotReady) else 400, str(exc))


REFRESH_CHOICES = tuple(settings.REFRESH_CHOICES)


async def patch_settings(request: Request) -> JSONResponse:
    """Access and refresh, from MCP. Never the password: it is set only in the admin
    page, so switching to "password" before one is set leaves the dashboard offline
    and says where to set it."""
    try:
        body = await _json(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, project = await dashboards.owned(s, owner.id, request.path_params["slug"])
            if "password" in body:
                return _error(400, "Set the password in the admin page, not here.")
            notes: list[str] = []
            if "refresh_seconds" in body:
                value = body["refresh_seconds"]
                if value not in REFRESH_CHOICES:
                    return _error(400, f"refresh_seconds is one of {list(REFRESH_CHOICES)}.")
                d.refresh_seconds = value
                if value:
                    await dashboards.refresh_all(s, d, force=True)
            if "hide_stale_narratives" in body:
                hide = body["hide_stale_narratives"]
                if not isinstance(hide, bool):
                    return _error(400, "hide_stale_narratives is true or false.")
                d.settings = {**(d.settings or {}), "hide_stale_narratives": hide}
                await publishing.announce(s, d)
            if "access" in body:
                await access.set_access(s, d, str(body["access"]))
                if d.access == "password" and not d.password_hash:
                    notes.append(
                        "The dashboard stays offline until a password is set in the admin "
                        f"page: {dashboards.admin_url(d)}"
                    )
            out = dashboards.summary(d, project)
            out["effective_access"] = access.effective(d)
            if notes:
                out["note"] = " ".join(notes)
            return _ok(out)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except access.PasswordProblem as exc:
        return _error(400, str(exc))


async def add_source(request: Request) -> JSONResponse:
    """Another project for the dashboard to read, for kobo-mcp's add_dashboard_source.
    As for creating a dashboard, the assertion's `asset` claim must be that project:
    kobo-mcp sets it only after checking that the caller owns or manages it."""
    try:
        body = await _json(request)
        async with db.session() as s:
            caller, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            alias = str(body.get("alias", "")).strip()
            try:
                if body.get("table") is not None:
                    # A table of the owner's own library: no Kobo check needed.
                    source = await dashboards.add_table(s, d, owner, str(body["table"]), alias)
                else:
                    asset_uid = str(body.get("asset_uid", ""))
                    if caller.claims.get("asset") != asset_uid:
                        return _error(403, "The assertion doesn't cover this project.")
                    source = await dashboards.add_source(s, d, owner, asset_uid, alias)
            except dashboards.InvalidRequest as exc:
                return _error(400, str(exc))
            out = dashboards.summary(d, dashboards.main(d))
            out["added"] = source.alias
            return _ok(out, 201)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


async def remove_source(request: Request) -> JSONResponse:
    """Stop reading a project; its cache goes if no other dashboard reads it. Kobo is
    never touched (the share with the dashboard account stays until the owner removes
    it there)."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            try:
                gone = await dashboards.remove_source(s, d, request.path_params["alias"])
            except dashboards.InvalidRequest as exc:
                return _error(400, str(exc))
            cache = bool(gone.project_id) and await settings.purge_unused(s, gone.project_id)
            out = dashboards.summary(d, dashboards.main(d))
            out["removed"] = request.path_params["alias"]
            out["cache_deleted"] = cache
            return _ok(out)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


async def preview_dataset(request: Request) -> JSONResponse:
    """Build an unsaved dataset definition ({"dataset": {...}}) from the dashboard's
    sources, for kobo-mcp's preview_dataset: fields, rows, the data report and
    problems. Nothing is saved."""
    try:
        body = await _json(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            try:
                return _ok(await views.preview_dataset(s, d, body.get("dataset")))
            except ValidationError as exc:
                return JSONResponse(
                    {"error": "The dataset isn't valid.", "problems": _problems(exc)},
                    status_code=400,
                    headers=_HEADERS,
                )
            except views.NotReady as exc:
                return _error(409, str(exc))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


# -- tables (tables.py): the owner's library, for kobo-mcp's put_dashboard_table -------

MAX_TABLE_BODY = 1_200_000  # MAX_AGENT_ROWS rows of about 1 MB, as JSON


async def list_tables(request: Request) -> JSONResponse:
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            found = await tables.library(s, owner.id)
            return _ok({"tables": [tables.summary(t) for t in found]})
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))


async def get_table(request: Request) -> JSONResponse:
    """A table's columns, its first rows (the owner's own data, for their agent) and
    the dashboards that read it."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            t = await tables.get(s, owner.id, request.path_params["key"])
            first = [r for _, r in (await tables.rows(s, t))[:10]]
            return _ok(
                {**tables.summary(t), "sample": first, "read_by": await tables.readers(s, t)}
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except tables.TableProblem as exc:
        return _error(404, str(exc))


async def put_table(request: Request) -> JSONResponse:
    """Create or replace a table from {name?, columns, rows} (at most MAX_AGENT_ROWS
    rows: larger tables are uploaded in the admin page)."""
    try:
        body = await _json(request, MAX_TABLE_BODY)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            columns, data = tables.declared(body.get("columns"), body.get("rows"))
            t = await tables.put(
                s,
                owner,
                request.path_params["key"],
                str(body.get("name") or "")[:200],
                columns,
                data,
            )
            return _ok(tables.summary(t))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except (dashboards.InvalidRequest, tables.TableProblem) as exc:
        return _error(400, str(exc))


async def patch_table_columns(request: Request) -> JSONResponse:
    try:
        body = await _json(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            t = await tables.get(s, owner.id, request.path_params["key"])
            t = await tables.set_columns(s, t, body.get("columns"))
            return _ok(tables.summary(t))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except (dashboards.InvalidRequest, tables.TableProblem) as exc:
        return _error(400, str(exc))


# -- EspoCRM (espo.py, feeds.py): connections and feeds, for kobo-mcp's EspoCRM tools ---------
# Connections are made in the admin page only (their keys never pass through kobo-mcp);
# here they're listed, and feeds are made, changed and removed through them.


async def list_espo(request: Request) -> JSONResponse:
    """The owner's EspoCRM connections (name, URL, API user, status; never keys) and feeds."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            conns = await espo.for_owner(s, owner.id)
            found = await feeds.for_owner(s, owner.id)
            return _ok(
                {
                    "connections": [espo.summary(c) for c in conns],
                    "feeds": [feeds.summary(f) for f in found],
                    "add_connections_at": f"{get_settings().public_url}/admin#espo",
                }
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))


async def create_espo_feed(request: Request) -> JSONResponse:
    """{connection, key, entity, fields, where?, name?, refresh?}: a feed, read once now."""
    try:
        body = await _json(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            f = await feeds.create(
                s,
                owner,
                str(body.get("connection") or ""),
                str(body.get("key") or ""),
                str(body.get("entity") or ""),
                body.get("fields"),
                body.get("where"),
                str(body.get("name") or "")[:200],
                int(body.get("refresh") or 300),
            )
            sample = [r for _, r in (await tables.rows(s, f.table))[:5]]
            return _ok({**feeds.summary(f), "sample": sample}, 201)
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except (ValueError, TypeError):
        return _error(400, "refresh is a number of seconds.")
    except (dashboards.InvalidRequest, tables.TableProblem, espo.EspoProblem) as exc:
        return _error(400, str(exc))


async def update_espo_feed(request: Request) -> JSONResponse:
    """{fields?, where?, refresh?}: the feed changed, and read again now."""
    try:
        body = await _json(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            f = await feeds.update(
                s,
                owner,
                request.path_params["key"],
                fields=body.get("fields"),
                where=body.get("where"),
                refresh=body.get("refresh"),
            )
            return _ok(feeds.summary(f))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except (ValueError, TypeError):
        return _error(400, "refresh is a number of seconds.")
    except (dashboards.InvalidRequest, tables.TableProblem, espo.EspoProblem) as exc:
        return _error(400, str(exc))


async def delete_espo_feed(request: Request) -> JSONResponse:
    """The feed and its table, if no dashboard reads it."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            await feeds.remove(s, owner, request.path_params["key"])
            return _ok({"deleted": request.path_params["key"]})
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except (tables.TableProblem, espo.EspoProblem) as exc:
        return _error(400, str(exc))


async def describe_sources(request: Request) -> JSONResponse:
    """For kobo-mcp's describe_dashboard_sources: each source's fields, repeat groups
    and key candidates; how fields line up across them and which could link them
    (describe.py). Owner only: it holds sample values."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            return _ok(await views.describe_sources(s, d))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))


async def _evidence_json(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > evidence.MAX_BODY:
        raise evidence.EvidenceProblem("The request is too large; send fewer records at a time.")
    try:
        value = json.loads(raw or b"{}")
    except ValueError:
        raise evidence.EvidenceProblem("The body must be JSON.") from None
    if not isinstance(value, dict):
        raise evidence.EvidenceProblem("The body must be a JSON object.")
    return value


def _evidence_error(exc: evidence.EvidenceProblem) -> JSONResponse:
    body: dict[str, Any] = {"error": str(exc)}
    if exc.problems:
        body["problems"] = exc.problems
    return JSONResponse(body, status_code=400, headers=_HEADERS)


async def get_evidence(request: Request) -> JSONResponse:
    """The owner's evidence library (secondary-evidence-plan.md), filtered by
    `theme` or `source`; archived records too with `archived=1`."""
    q = request.query_params
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            return _ok(
                await evidence.library(
                    s,
                    owner.id,
                    theme=q.get("theme") or None,
                    source=q.get("source") or None,
                    archived=q.get("archived") == "1",
                )
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))


async def put_evidence(request: Request) -> JSONResponse:
    """Add or replace sources and findings by key, all or none; 400 lists every
    problem, by record."""
    try:
        body = await _evidence_json(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            return _ok(await evidence.save(s, owner, body.get("sources"), body.get("findings")))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except evidence.EvidenceProblem as exc:
        return _evidence_error(exc)


async def archive_evidence(request: Request) -> JSONResponse:
    """Archive records, or restore them with `"archived": false`."""
    try:
        body = await _evidence_json(request)
        archived = body.get("archived", True)
        if not isinstance(archived, bool):
            return _error(400, "archived is true or false.")
        async with db.session() as s:
            _, owner = await _caller(request, s)
            return _ok(
                await evidence.set_archived(
                    s, owner.id, body.get("sources"), body.get("findings"), archived
                )
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except evidence.EvidenceProblem as exc:
        return _evidence_error(exc)


async def narrative_context(request: Request) -> JSONResponse:
    """For the owner's agent: placeholders with their values now, the narratives and
    their problems, and the evidence library (narrowed by `theme`)."""
    q = request.query_params
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            return _ok(
                await views.narrative_context(
                    s, d, q.get("page") or None, q.get("theme") or None, q.get("language")
                )
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except views.NotReady as exc:
        return _error(409, str(exc))


async def list_narratives(request: Request) -> JSONResponse:
    """Each narrative's state (draft, published, changed), its problems, and how it
    reads now, in plain text: what the owner reviews before publishing."""
    try:
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            return _ok(await publishing.listing(s, d, request.query_params.get("language")))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except views.NotReady as exc:
        return _error(409, str(exc))


def _publish_error(exc: publishing.PublishProblem) -> JSONResponse:
    body: dict[str, Any] = {"error": str(exc)}
    if exc.problems:
        body["problems"] = exc.problems
    return JSONResponse(body, status_code=exc.status, headers=_HEADERS)


async def publish_narratives(request: Request) -> JSONResponse:
    """Publish, for kobo-mcp's publish_narrative once its confirmation gate has passed:
    the assertion must carry `publish` equal to this slug. `revision` is the layout the
    owner previewed; `widgets` (default all) the narratives to publish."""
    slug = request.path_params["slug"]
    try:
        body = await _json(request)
        async with db.session() as s:
            caller, owner = await _caller(request, s)
            if caller.claims.get("publish") != slug:
                return _error(403, "This assertion doesn't approve publishing on this dashboard.")
            d, _ = await dashboards.owned(s, owner.id, slug)
            return _ok(
                await publishing.publish(s, d, body.get("widgets"), body.get("revision"), "mcp")
            )
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except views.NotReady as exc:
        return _error(409, str(exc))
    except publishing.PublishProblem as exc:
        return _publish_error(exc)


async def withdraw_narratives(request: Request) -> JSONResponse:
    try:
        body = await _json(request)
        async with db.session() as s:
            _, owner = await _caller(request, s)
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            return _ok(await publishing.withdraw(s, d, body.get("widgets")))
    except assertions.InvalidAssertion as exc:
        return _error(401, str(exc))
    except dashboards.InvalidRequest as exc:
        return _error(404, str(exc))
    except publishing.PublishProblem as exc:
        return _publish_error(exc)
