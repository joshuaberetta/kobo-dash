"""What viewers reach (plan, "Viewer access", "Live updates in open browsers").

- GET  /d/{slug}            the app shell, the password page, or a 404 when offline
- POST /d/{slug}/password   checks the password, sets the viewer cookie
- GET  /api/d/{slug}/page   a page's widget payloads (views.page)
- GET  /api/d/{slug}/story  every chapter of a story at once (views.story)
- GET  /api/d/{slug}/images/{key}       an uploaded image (images.py)
- GET  /api/d/{slug}/widgets/{id}/rows   a table page
- GET  /api/d/{slug}/version            data_version and spec revision (the fallback)
- GET  /api/d/{slug}/events             Server-Sent Events: data, layout, status, auth

Every API call checks access again. An offline or unknown dashboard is a 404 either
way, so a slug's existence isn't revealed.
"""

import asyncio
import json
from importlib.resources import files
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import undefer
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)

from kobo_dash import access, boundaries, dashboards, db, engine, images, settings, views
from kobo_dash.config import get_settings
from kobo_dash.live import broker
from kobo_dash.models import OFFLINE, PASSWORD, Dashboard, Project, Table
from kobo_dash.pages import esc

SHELL = files("kobo_dash").joinpath("viewer/index.html")
_JSON = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}
_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:{tiles}; "
    "font-src 'self'; connect-src 'self'; frame-src 'self'; form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


def viewer_csp() -> str:
    """The viewer page's CSP; img-src also allows the basemap's tile host, if any."""
    origin = get_settings().tile_origin
    return _CSP.format(tiles=f" {origin}" if origin else "")


def _headers(d: Dashboard | None = None) -> dict[str, str]:
    conf = (d.settings or {}) if d is not None else {}
    public = d is not None and access.effective(d) == "public"
    # Embedding works for public dashboards only: browsers don't send the password
    # cookie (SameSite=Lax) inside another site's frame.
    embed = [o for o in conf.get("embed_origins", []) if isinstance(o, str)] if public else []
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Content-Security-Policy": viewer_csp(),
    }
    if embed:
        headers["Content-Security-Policy"] = viewer_csp().replace(
            "frame-ancestors 'none'", "frame-ancestors 'self' " + " ".join(embed)
        )
    else:
        headers["X-Frame-Options"] = "DENY"
    if not (public and conf.get("allow_indexing")):
        headers["X-Robots-Tag"] = "noindex"
    return headers


async def _dashboard(slug: str) -> Dashboard | None:
    async with db.session() as s:
        return await s.scalar(
            select(Dashboard).where(Dashboard.slug == slug, Dashboard.deleted_at.is_(None))
        )


def _plain(title: str, body: str, status: int) -> HTMLResponse:
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{esc(title)}</title>
<link rel="stylesheet" href="/static/site.css"></head>
<body class="plain"><main class="narrow"><div class="card">
<h1>{esc(title)}</h1>{body}</div></main></body></html>"""
    return HTMLResponse(html, status_code=status, headers=_headers())


def not_found() -> HTMLResponse:
    return _plain("Dashboard not found", "<p>This dashboard doesn't exist or is offline.</p>", 404)


def _password_page(d: Dashboard, error: str = "", status: int = 200) -> HTMLResponse:
    problem = f'<p class="error">{esc(error)}</p>' if error else ""
    body = f"""<p>This dashboard is protected by a password.</p>{problem}
<form method="post" action="/d/{esc(d.slug)}/password">
  <label for="pw">Password</label>
  <input id="pw" name="password" type="password" autocomplete="current-password" required
         maxlength="{access.MAX_PASSWORD}" autofocus>
  <div class="form-actions">
    <button class="btn primary" type="submit">View the dashboard</button></div>
</form>"""
    return _plain(d.title, body, status)


async def show(request: Request) -> Response:
    d = await _dashboard(request.path_params["slug"])
    if d is None or access.effective(d) == OFFLINE:
        return not_found()
    if not access.can_view(request, d):
        return _password_page(d)
    if not SHELL.is_file():
        return _plain(d.title, "<p>The viewer hasn't been built (npm run build).</p>", 503)
    return HTMLResponse(await _shell(d), headers=_headers(d))


async def _shell(d: Dashboard) -> str:
    """The built shell with the dashboard's title, its format (so a story's first
    request is /story) and, for public dashboards only, share-card tags: a password or
    offline dashboard's link preview shows nothing but the page's name."""
    try:
        async with db.session() as s:
            spec, _ = await views.current_spec(s, d)
    except views.NotReady:
        spec = None
    lang = spec.language if spec else None
    title = (engine.text_for(spec.title, lang) if spec else None) or d.title
    fmt = spec.format if spec else "dashboard"
    head = [f'<meta name="kd-format" content="{fmt}">']
    if access.effective(d) == "public":
        dek = engine.text_for(spec.story.dek, lang) if spec and spec.story else None
        url = f"{get_settings().public_url.rstrip('/')}/d/{d.slug}"
        tags = {
            "og:title": title,
            "og:type": "article" if fmt == "story" else "website",
            "og:url": url,
            "og:site_name": "KoboToolbox dashboards",
            "og:description": dek,
        }
        head += [f'<meta property="{k}" content="{esc(v)}">' for k, v in tags.items() if v]
        cover = spec.story.cover if spec and spec.story and fmt == "story" else None
        found = None
        if cover is not None:
            async with db.session() as s:
                found = (await images.listing(s, d)).get(cover.image)
        if cover is not None and found is not None:
            root = get_settings().public_url.rstrip("/")
            src = f"{root}/api/d/{d.slug}/images/{cover.image}?v={found['version']}"
            alt = engine.text_for(cover.alt, lang) or ""
            head += [
                f'<meta property="og:image" content="{esc(src)}">',
                f'<meta property="og:image:width" content="{found["width"]}">',
                f'<meta property="og:image:height" content="{found["height"]}">',
                f'<meta property="og:image:alt" content="{esc(alt)}">',
                '<meta name="twitter:card" content="summary_large_image">',
            ]
        else:
            head.append('<meta name="twitter:card" content="summary">')
        if dek:
            head.append(f'<meta name="description" content="{esc(dek)}">')
    html = SHELL.read_text().replace("<title>Dashboard</title>", f"<title>{esc(title)}</title>")
    return html.replace("</head>", "\n".join(head) + "\n</head>", 1)


async def password(request: Request) -> Response:
    d = await _dashboard(request.path_params["slug"])
    if d is None or access.effective(d) != PASSWORD:
        return not_found()
    if not access.password_attempts.allow(f"{access.client_ip(request)}|{d.id}"):
        return _password_page(d, "Too many attempts. Wait a few minutes and try again.", 429)
    form = await request.form()
    given = str(form.get("password", ""))
    if not await run_in_threadpool(access.check_password, d, given):
        return _password_page(d, "That password isn't right.", 403)
    response = RedirectResponse(f"/d/{d.slug}", status_code=303, headers=_headers())
    response.set_cookie(
        access.cookie_name(d),
        access.view_token(d),
        max_age=access.VIEW_TTL,
        path="/",
        secure=get_settings().secure_cookies,
        httponly=True,
        samesite="lax",
    )
    return response


# -- API --------------------------------------------------------------------------


def _error(status: int, text: str) -> JSONResponse:
    return JSONResponse({"error": text}, status_code=status, headers=_JSON)


async def _viewable(request: Request) -> Dashboard | JSONResponse:
    d = await _dashboard(request.path_params["slug"])
    if d is None or access.effective(d) == OFFLINE:
        return _error(404, "Not found.")
    if not access.can_view(request, d):
        return _error(401, "Enter the dashboard's password.")
    return d


def _cross(request: Request) -> Any:
    raw = request.query_params.get("cross")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise engine.BadFilter("cross must be JSON.") from None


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


async def page(request: Request) -> JSONResponse:
    d = await _viewable(request)
    if isinstance(d, JSONResponse):
        return d
    q = request.query_params
    try:
        filters = _filters(request)
        async with db.session() as s:
            body = await views.page(
                s, d, q.get("page"), filters, q.get("language"), cross=_cross(request)
            )
        body = {**body, "logo": settings.logo_url(d), "basemap": get_settings().basemap}
    except views.NotReady as exc:
        return _error(409, str(exc))
    except engine.BadFilter as exc:
        return _error(400, str(exc))
    return JSONResponse(body, headers=_JSON)


async def story(request: Request) -> JSONResponse:
    d = await _viewable(request)
    if isinstance(d, JSONResponse):
        return d
    try:
        async with db.session() as s:
            body = await views.story(s, d, request.query_params.get("language"))
        body = {**body, "logo": settings.logo_url(d), "basemap": get_settings().basemap}
    except views.NotReady as exc:
        return _error(409, str(exc))
    return JSONResponse(body, headers=_JSON)


async def image(request: Request) -> Response:
    """An uploaded image, for anyone who may view the dashboard. Cached for good at its
    version when public; a password or offline change reaches it within the hour."""
    d = await _dashboard(request.path_params["slug"])
    if d is None or access.effective(d) == OFFLINE or not access.can_view(request, d):
        return Response(status_code=404)
    async with db.session() as s:
        found = await images.get(s, d, request.path_params["key"])
    return image_response(found, request, public=access.effective(d) == "public")


def image_response(found: Any, request: Request, *, public: bool) -> Response:
    if found is None:
        return Response(status_code=404)
    current = request.query_params.get("v") == found.sha256[:12]
    return Response(
        found.data,
        media_type=found.mime,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable"
            if public and current
            else "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
            "Cross-Origin-Resource-Policy": "same-site" if not public else "cross-origin",
        },
    )


async def table_rows(request: Request) -> JSONResponse:
    d = await _viewable(request)
    if isinstance(d, JSONResponse):
        return d
    q = request.query_params
    try:
        filters = _filters(request)
        page_no = int(q.get("page", "1"))
        async with db.session() as s:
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
                cross=_cross(request),
            )
    except ValueError:
        return _error(400, "page must be a number.")
    except views.NotReady as exc:
        return _error(409, str(exc))
    except engine.BadFilter as exc:
        return _error(400, str(exc))
    return JSONResponse(body, headers=_JSON)


async def _projects(d: Dashboard) -> tuple[list[Project], list[Table]]:
    """The dashboard's projects and tables as they are now (`d` was loaded when the
    request began)."""
    ids = [x.project_id for x in d.sources if x.project_id]
    table_ids = [x.table_id for x in d.sources if x.table_id]
    async with db.session() as s:
        found = {p.id: p for p in await s.scalars(select(Project).where(Project.id.in_(ids)))}
        read = list(await s.scalars(select(Table).where(Table.id.in_(table_ids))))
    return [found[i] for i in ids if i in found], read


async def _state(
    d: Dashboard, now: tuple[list[Project], list[Table]] | None = None
) -> dict[str, Any]:
    found, read = await _projects(d) if now is None else now
    return {
        "data_version": dashboards.data_version(found, read),
        "status": dashboards.status(found),
        "spec_revision": d.spec_revision_id,
        "narrative_version": views.narrative_version(d),
    }


async def version(request: Request) -> JSONResponse:
    d = await _viewable(request)
    if isinstance(d, JSONResponse):
        return d
    return JSONResponse(await _state(d), headers=_JSON)


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


async def events(request: Request) -> Response:
    d = await _viewable(request)
    if isinstance(d, JSONResponse):
        return d
    ip = access.client_ip(request)
    if broker.full(ip):
        return _error(503, "Too many open streams; poll /version instead.")
    now = await _projects(d)
    found, read = now
    stream = broker.open(
        d.id, {p.id: (p.data_version, p.status) for p in found}, ip, {t.id: t.version for t in read}
    )
    first = await _state(d, now)
    view_version = d.password_version

    async def body():
        try:
            # The state now, so a reconnecting tab catches up at once.
            yield _sse("hello", first)
            ping = get_settings().stream_ping_seconds
            while True:
                try:
                    event = await asyncio.wait_for(stream.queue.get(), timeout=ping)
                except TimeoutError:
                    yield b": ping\n\n"
                    continue
                kind = event.pop("event")
                if kind == "access":
                    if event["mode"] == OFFLINE:
                        yield _sse("status", {"status": "offline"})
                        return
                    if event["mode"] == PASSWORD and event["password_version"] != view_version:
                        yield _sse("auth", {})
                        return
                    if event["mode"] == PASSWORD and access.effective(d) != PASSWORD:
                        # public -> password: everyone must now sign in.
                        yield _sse("auth", {})
                        return
                    continue
                yield _sse(kind, event)
        finally:
            broker.close(stream)

    headers = {
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
        "X-Robots-Tag": "noindex",
    }
    return StreamingResponse(body(), media_type="text/event-stream", headers=headers)


async def logo(request: Request) -> Response:
    """The owner's logo, for anyone who may view the dashboard."""
    async with db.session() as s:
        d = await s.scalar(
            select(Dashboard)
            .options(undefer(Dashboard.logo))
            .where(Dashboard.slug == request.path_params["slug"], Dashboard.deleted_at.is_(None))
        )
    if d is None or not d.logo or not access.can_view(request, d):
        return Response(status_code=404)
    if request.path_params["digest"] != d.logo_digest:
        return RedirectResponse(settings.logo_url(d) or "/", status_code=302)
    public = access.effective(d) == "public"
    return Response(
        d.logo,
        media_type=d.logo_type,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable"
            if public
            else "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


# The frame's page: its own origin is opaque (CSP sandbox, applied even if the URL is
# opened directly), it can't fetch anything, and it may sit only in our own pages.
FRAME_CSP = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'; "
    "form-action 'none'; frame-ancestors 'self'; base-uri 'none'"
)
FRAME_BRIDGE = """<style>
:root { color-scheme: light; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  color: var(--text-primary, #0b0b0b); }
:root[data-theme="dark"] { color-scheme: dark; color: var(--text-primary, #f0efec); }
body { margin: 0; }
</style>
<script>
// kobo-dash: the parent page posts {type: "dash:data", widgets: {id: payload}, theme,
// style, vars} here, on load, after every live update and when the theme changes.
// window.dash.data holds the latest; listen with addEventListener("dash:data", e => e.detail).
// <html data-theme> is "light" or "dark" and <html data-style> the house style, matching
// the dashboard; the page's colours are on :root as var(--accent), var(--series-1) to
// var(--series-8), var(--text-primary), var(--surface-1) and so on.
// As a story's scrolly graphic, it also gets {type: "dash:step", step, marks, span,
// focus} as the reader reaches each step: window.dash.step holds the latest; listen with
// addEventListener("dash:step", e => e.detail).
window.dash = {data: {}, step: null};
addEventListener("message", function (e) {
  if (e.source !== parent || !e.data) return;
  if (e.data.type === "dash:step") {
    window.dash.step = {step: String(e.data.step), marks: e.data.marks || null,
      span: e.data.span || null, focus: e.data.focus || null};
    dispatchEvent(new CustomEvent("dash:step", {detail: window.dash.step}));
    return;
  }
  if (e.data.type !== "dash:data") return;
  window.dash.data = e.data.widgets || {};
  var root = document.documentElement;
  root.dataset.theme = e.data.theme === "dark" ? "dark" : "light";
  root.dataset.style = String(e.data.style || "standard");
  var vars = e.data.vars || {};
  for (var k in vars) if (/^--[a-z0-9-]+$/.test(k)) root.style.setProperty(k, String(vars[k]));
  dispatchEvent(new CustomEvent("dash:data", {detail: window.dash.data}));
});
parent.postMessage({type: "dash:ready"}, "*");
</script>
"""


async def frame(request: Request) -> Response:
    """A custom widget's HTML, only as an iframe (Sec-Fetch-Dest), so nobody can send a
    link that shows owner-written HTML as a page under this domain."""
    if request.headers.get("sec-fetch-dest") != "iframe":
        return Response(status_code=404)
    d = await _dashboard(request.path_params["slug"])
    if d is None or not access.can_view(request, d):
        return Response(status_code=404)
    async with db.session() as s:
        try:
            spec, _ = await views.current_spec(s, d)
        except views.NotReady:
            return Response(status_code=404)
    w = spec.widget(request.path_params["widget"])
    if w is None or w.type != "custom":
        return Response(status_code=404)
    html = FRAME_BRIDGE + w.html
    return HTMLResponse(
        html,
        headers={
            "Content-Security-Policy": FRAME_CSP,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "private, no-cache",
            "X-Robots-Tag": "noindex",
        },
    )


async def boundary(request: Request) -> JSONResponse:
    d = await _viewable(request)
    if isinstance(d, JSONResponse):
        return d
    async with db.session() as s:
        geo = await boundaries.geometry(s, d, request.path_params["key"])
    if geo is None:
        return _error(404, "No such map layer.")
    return JSONResponse(
        geo, headers={"Cache-Control": "private, max-age=300", "X-Robots-Tag": "noindex"}
    )
