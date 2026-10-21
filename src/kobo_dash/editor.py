"""The owner's layout editor (plan, "Layout editor"): /admin/d/{slug}/layout runs the
editor app (frontend/src/editor), and /admin/api/d/{slug}/... is the JSON it uses,
behind the admin session.

The draft lives in the browser. Preview computes it without saving; Save stores it as
one "admin" revision, so History can undo it like any other. Writes need the session's
CSRF token in an X-CSRF-Token header, and Save refuses (409) when the layout changed
since the draft was loaded, e.g. because an agent edited it through MCP.
"""

import hmac
import json
from importlib.resources import files
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from kobo_dash import (
    access,
    admin,
    boundaries,
    calc,
    dashboards,
    datasets,
    db,
    engine,
    house,
    images,
    settings,
    viewer,
    views,
)
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.config import get_settings
from kobo_dash.models import Dashboard, Project
from kobo_dash.pages import page
from kobo_dash.viewer import viewer_csp

SHELL = files("kobo_dash").joinpath("viewer/editor.html")
MAX_SPEC = 512_000
MAX_CHOICES = 300
_JSON = {"Cache-Control": "no-store"}
META_LABELS = forms.META_LABELS


class _Refused(Exception):
    def __init__(self, status: int, text: str, **extra: Any) -> None:
        super().__init__(text)
        self.status, self.extra = status, extra


def _error(status: int, text: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": text, **extra}, status_code=status, headers=_JSON)


def _problems(exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors()[:20]:
        where = ".".join(str(p) for p in e.get("loc", ()))
        out.append(f"{where}: {e.get('msg')}" if where else str(e.get("msg")))
    return out


async def _mine(request: Request, s: AsyncSession) -> tuple[Dashboard, Project | None]:
    try:
        owner = await admin._owner(request, s)
    except admin._NotSignedIn:
        raise _Refused(401, "Your session ended. Sign in again.") from None
    try:
        return await dashboards.owned(s, owner.id, request.path_params["slug"])
    except dashboards.InvalidRequest:
        raise _Refused(404, "No such dashboard of yours.") from None


async def _body(request: Request) -> dict[str, Any]:
    """A write's JSON body, after the CSRF header check."""
    token = request.session.get(admin.CSRF)
    sent = request.headers.get("x-csrf-token", "")
    if not (isinstance(token, str) and sent and hmac.compare_digest(token, sent)):
        raise _Refused(403, "This page expired. Reload it and try again.")
    raw = await request.body()
    if len(raw) > MAX_SPEC:
        raise _Refused(400, "The layout is too large.")
    try:
        value = json.loads(raw or b"{}")
    except ValueError:
        raise _Refused(400, "The body must be JSON.") from None
    if not isinstance(value, dict):
        raise _Refused(400, "The body must be a JSON object.")
    return value


def _draft(body: dict[str, Any]) -> specs.Spec:
    try:
        return specs.parse(body.get("spec"))
    except ValidationError as exc:
        raise _Refused(400, "The layout isn't valid.", problems=_problems(exc)) from None


def _filters(body: dict[str, Any]) -> dict[str, Any] | None:
    value = body.get("filters")
    if value is not None and not isinstance(value, dict):
        raise _Refused(400, "filters must be a JSON object.")
    return value or None


def _handled(fn):
    async def run(request: Request) -> Response:
        try:
            return await fn(request)
        except _Refused as exc:
            return _error(exc.status, str(exc), **exc.extra)
        except views.NotReady as exc:
            return _error(409, str(exc))
        except engine.BadFilter as exc:
            return _error(400, str(exc))

    return run


def fields(f: forms.Form) -> list[dict[str, Any]]:
    """The questions a widget can use, in form order, then the submission metadata."""

    def one(q: forms.Question, label: str | None, meta: bool) -> dict[str, Any]:
        return {
            "xpath": q.xpath,
            "label": label or q.xpath,
            "kind": q.kind,
            "type": q.type,
            "list": q.list_name,
            "repeat": bool(q.repeat),
            "meta": meta,
            "calculated": q.type == calc.CALCULATED,
            "choices": [{"name": k, "label": v} for k, v in list(q.choices.items())[:MAX_CHOICES]],
        }

    out = [one(q, q.label, False) for q in f.questions.values() if q.kind != forms.NONE]
    for xpath, label in META_LABELS.items():
        q = f.get(xpath)
        if q is not None:
            out.append(one(q, label, True))
    return out


async def datasets_of(
    s: Any, d: Any, spec: specs.Spec, language: str | None
) -> list[dict[str, Any]]:
    """Each dataset the editor can put widgets on (main, then the spec's), with its
    fields and, for defined ones, its data report; or why it can't be built yet."""
    names = ([] if spec.definition(specs.MAIN) else [specs.MAIN]) + [x.id for x in spec.datasets]
    out = []
    for name in names:
        defn = spec.definition(name)
        label = engine.text_for(defn.label, language) if defn and defn.label else None
        item: dict[str, Any] = {"id": name, "label": label or name}
        try:
            got = await views.data(s, d, spec, language, only=[name])
        except views.NotReady as exc:
            item["error"] = str(exc)
        else:
            item["fields"] = fields(got.forms[name])
            item["rows"] = len(got.rows[name])
            if name in got.reports:
                item["report"] = got.reports[name]
                item["lines"] = datasets.report_lines(got.reports[name])
        out.append(item)
    return out


async def shell(request: Request) -> Response:
    try:
        async with db.session() as s:
            await _mine(request, s)
    except _Refused as exc:
        if exc.status == 401:
            return admin._to_login()
        return page("Not found", "<p>No such dashboard of yours.</p>", 404)
    if not SHELL.is_file():
        return page("Layout editor", "<p>The editor hasn't been built (npm run build).</p>", 503)
    headers = {
        "Content-Security-Policy": viewer_csp(),
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "X-Robots-Tag": "noindex",
    }
    return HTMLResponse(SHELL.read_text(), headers=headers)


@_handled
async def load(request: Request) -> Response:
    """The saved layout (or none yet), and what the editor offers: the form's fields
    and languages, the map layers, and the CSRF token for writes."""
    async with db.session() as s:
        d, p = await _mine(request, s)
        try:
            spec, rev = await views.current_spec(s, d)
            saved, revision = spec.dump(), rev.id
        except views.NotReady:
            spec, saved, revision = None, None, None
        f = None
        if p is not None:
            try:
                f = await views.form(s, p, spec.language if spec else None)
                if spec is not None:
                    # The fields of the spec's default dataset (main, until the editor
                    # picks datasets: plans/datasets-plan.md, step 6).
                    got = await views.data(s, d, spec, spec.language, only=[spec.dataset])
                    f = got.forms[spec.dataset]
            except views.NotReady:
                f = None
        layers = await boundaries.layers(s, d)
        uploaded = await images.listing(s, d)
        sets = await datasets_of(s, d, spec, spec.language) if spec is not None else []
    return JSONResponse(
        {
            "dashboard": {
                "slug": d.slug,
                "title": d.title,
                "access": access.effective(d),
                "view_url": dashboards.view_url(d),
                "settings_url": f"/admin/d/{d.slug}",
                "status": p.status if p else None,
                "rows": p.row_count if p else 0,
            },
            "spec": saved,
            "revision": revision,
            "fields": fields(f) if f else [],
            "datasets": sets,
            # What datasets can read, by alias: the dashboard's projects and tables.
            "sources": [
                {
                    "alias": x.alias,
                    "kind": "table" if x.table else "project",
                    "name": x.table.name if x.table else x.project.name,
                }
                for x in d.sources
            ],
            "languages": [n for n in (f.languages if f else []) if n],
            "boundaries": [
                {"key": b.key, "code_property": b.code_property, "areas": b.features}
                for b in layers
            ],
            "images": [
                {
                    "key": k,
                    "width": v["width"],
                    "height": v["height"],
                    "src": f"/admin/api/d/{d.slug}/images/{k}?v={v['version']}",
                }
                for k, v in uploaded.items()
            ],
            "logo": settings.logo_url(d),
            # The saved look: the editor previews in it, and doesn't change it.
            "theme": house.payload(spec.theme if spec else specs.Theme()),
            "basemap": get_settings().basemap,
            "csrf": admin._csrf(request),
        },
        headers=_JSON,
    )


@_handled
async def preview(request: Request) -> Response:
    """A draft page's payloads, as viewers would get them once saved, and the draft's
    problems against the deployed form."""
    body = await _body(request)
    draft = _draft(body)
    page_id = body.get("page")
    language = body.get("language")
    async with db.session() as s:
        d, p = await _mine(request, s)
        out = await views.page(
            s,
            d,
            page_id if isinstance(page_id, str) else None,
            _filters(body),
            language if isinstance(language, str) else None,
            draft=draft,
            cross=body.get("cross"),
            owner_view=True,
        )
        problems = await views.spec_problems(s, d, draft) if p is not None else []
        sets = await datasets_of(
            s, d, draft, language if isinstance(language, str) else draft.language
        )
    return JSONResponse({**out, "problems": problems, "datasets": sets}, headers=_JSON)


@_handled
async def rows(request: Request) -> Response:
    """A page of a draft's table."""
    body = await _body(request)
    draft = _draft(body)
    try:
        page_no = int(body.get("page", 1))
    except (TypeError, ValueError):
        raise _Refused(400, "page must be a number.") from None
    desc = body.get("desc")
    async with db.session() as s:
        d, _ = await _mine(request, s)
        out = await views.table_page(
            s,
            d,
            str(body.get("widget", "")),
            filters=_filters(body),
            language=body.get("language") if isinstance(body.get("language"), str) else None,
            page_no=page_no,
            search=str(body.get("q", "")),
            sort=body.get("sort") if isinstance(body.get("sort"), str) else None,
            descending=desc if isinstance(desc, bool) else None,
            draft=draft,
            cross=body.get("cross"),
        )
    return JSONResponse(out, headers=_JSON)


@_handled
async def save(request: Request) -> Response:
    """Save the draft as a new revision, if the layout is still the one it started from."""
    body = await _body(request)
    draft = _draft(body)
    base = body.get("revision")
    note = body.get("note")
    async with db.session() as s:
        d, _ = await _mine(request, s)
        # Lock the row, so a write through MCP can't land between the check and the save.
        await s.refresh(d, with_for_update=True)
        if d.spec_revision_id != base:
            raise _Refused(
                409,
                "The layout changed since you opened it (perhaps your assistant edited it). "
                "Reload to see the latest; your changes here aren't saved.",
                revision=d.spec_revision_id,
            )
        rev, problems = await views.save_spec(
            s,
            d,
            draft.dump(),
            "admin",
            note.strip()[:500] if isinstance(note, str) and note.strip() else "Layout edited",
        )
    return JSONResponse({"revision": rev.id, "problems": problems}, headers=_JSON)


@_handled
async def image(request: Request) -> Response:
    """An uploaded image for the owner's preview, also of an offline dashboard."""
    async with db.session() as s:
        d, _ = await _mine(request, s)
        found = await images.get(s, d, request.path_params["key"])
    return viewer.image_response(found, request, public=False)


async def boundary(request: Request) -> Response:
    async with db.session() as s:
        d, _ = await _mine(request, s)
        geo = await boundaries.geometry(s, d, request.path_params["key"])
    if geo is None:
        return _error(404, "No such map layer.")
    return JSONResponse(geo, headers={"Cache-Control": "private, max-age=300"})
