"""The owner's admin pages: the dashboard list, Kobo access (the dashboard account), and
each dashboard's settings (plan, "Owner admin"; the logic is in settings.py).

Forms carry a CSRF token tied to the session. Pages have no scripts.
"""

import hmac
import secrets
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from kobo_dash import access, boundaries, credentials, dashboards, db, owners, settings, views
from kobo_dash.login import owner_id
from kobo_dash.models import (
    FAILING,
    NEEDS_ACCOUNT,
    NO_ACCESS,
    OK,
    TOKEN_REFUSED,
    TOO_LARGE,
    WAITING,
    Owner,
    Project,
)
from kobo_dash.pages import PAGE_HEADERS, esc, page

CSRF = "csrf"
FLASH = "flash"
STATUS_LABELS = {
    OK: "Up to date",
    WAITING: "Waiting for the first poll",
    NEEDS_ACCOUNT: "Needs a dashboard account",
    TOKEN_REFUSED: "Dashboard account's token refused",
    NO_ACCESS: "No access to the project",
    TOO_LARGE: "Project too large",
    FAILING: "Kobo unavailable; retrying",
}


class _NotSignedIn(Exception):
    pass


def _csrf(request: Request) -> str:
    token = request.session.get(CSRF)
    if not isinstance(token, str):
        token = secrets.token_urlsafe(24)
        request.session[CSRF] = token
    return token


def _csrf_ok(request: Request, sent: str) -> bool:
    token = request.session.get(CSRF)
    return isinstance(token, str) and bool(sent) and hmac.compare_digest(token, sent)


def _when(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M UTC") if value else "never"


def _to_login() -> Response:
    return RedirectResponse("/auth/login", status_code=303, headers=PAGE_HEADERS)


async def _owner(request: Request, s: AsyncSession) -> Owner:
    oid = owner_id(request)
    owner = await owners.by_id(s, oid) if oid is not None else None
    if owner is None:
        request.session.clear()
        raise _NotSignedIn
    return owner


def _status(project: Project | None) -> str:
    if project is None:
        return ""
    label = STATUS_LABELS.get(project.status, project.status)
    detail = f" — {esc(project.last_error)}" if project.last_error and project.status != OK else ""
    return (
        f"<div class='hint'>{esc(label)}{detail}. {project.row_count} submissions, last "
        f"updated {esc(_when(project.last_ok_at))}.</div>"
    )


def _account(cred, csrf: str) -> str:
    if cred is None:
        current = (
            "<p>No dashboard account yet. Dashboards read your projects through a separate "
            "KoboToolbox account that you share them with as <b>view-only</b>, so this site "
            "never holds your own account's token.</p>"
        )
        remove = ""
    else:
        problem = f" <span class='error'>{esc(cred.last_error)}</span>" if cred.last_error else ""
        current = (
            f"<p>Dashboard account: <b>{esc(cred.username)}</b>, last used "
            f"{esc(_when(cred.last_used_at))}.{problem}</p>"
        )
        remove = (
            "<form method='post' action='/admin/kobo-access'>"
            f"<input type='hidden' name='csrf' value='{csrf}'>"
            "<button type='submit' name='action' value='remove'>"
            "Remove the dashboard account</button></form>"
        )
    return f"""{current}
<form method="post" action="/admin/kobo-access">
  <input type="hidden" name="csrf" value="{csrf}">
  <label for="token">{"Replace the" if cred else "The"} dashboard account's API token</label>
  <input id="token" name="token" type="password" autocomplete="off" spellcheck="false"
         maxlength="{credentials.MAX_TOKEN}" required>
  <div class="hint">Sign in to KoboToolbox as the dashboard account (not your own) and copy
  its token from Account Settings → Security. It is stored encrypted and used only to read
  the projects you share with that account.</div>
  <button type="submit" name="action" value="save">Save</button>
</form>
{remove}"""


async def home(request: Request, *, error: str = "", notice: str = "") -> Response:
    notice = notice or str(request.session.pop(FLASH, ""))
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            cred = await credentials.for_owner(s, owner.id, owner.server)
            items = [
                await dashboards.owned(s, owner.id, d.slug)
                for d in await dashboards.for_owner(s, owner.id)
            ]
    except _NotSignedIn:
        return _to_login()
    csrf = esc(_csrf(request))
    rows = "".join(
        f"<li><b><a href='/admin/d/{esc(d.slug)}'>{esc(d.title)}</a></b> "
        f"<span class='hint'>project {esc(d.asset_uid)} · {esc(access.effective(d))}</span>"
        f"{_status(p)}"
        f"<form method='post' action='/admin/d/{esc(d.slug)}/refresh'>"
        f"<input type='hidden' name='csrf' value='{csrf}'>"
        "<button type='submit'>Refresh now</button></form></li>"
        for d, p in items
    )
    listing = (
        f"<ul>{rows}</ul>"
        if rows
        else "<p>None yet. Ask your AI assistant to make one with the KoboToolbox connector.</p>"
    )
    messages = (f'<p class="error">{esc(error)}</p>' if error else "") + (
        f'<p class="notice">{esc(notice)}</p>' if notice else ""
    )
    body = f"""
<p>Signed in as <b>{esc(owner.username)}</b> on {esc(owner.server)}.</p>
<form method="post" action="/auth/logout"><button type="submit">Sign out</button></form>
{messages}
<h2>Your dashboards</h2>
{listing}
<h2>Kobo access</h2>
{_account(cred, csrf)}"""
    return page("Dashboards", body, 400 if error else 200)


async def kobo_access(request: Request) -> Response:
    form = await request.form()
    if not _csrf_ok(request, str(form.get("csrf", ""))):
        return await home(request, error="This form expired. Try again.")
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            if form.get("action") == "remove":
                await credentials.remove(s, owner)
                notice = "Removed the dashboard account. Its dashboards stop updating."
            else:
                cred = await credentials.save(s, owner, str(form.get("token", "")))
                notice = f"Saved {cred.username} as your dashboard account."
    except _NotSignedIn:
        return _to_login()
    except credentials.CredentialProblem as exc:
        return await home(request, error=str(exc))
    return await home(request, notice=notice)


async def refresh(request: Request) -> Response:
    form = await request.form()
    if not _csrf_ok(request, str(form.get("csrf", ""))):
        return await home(request, error="This form expired. Try again.")
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            _, project = await dashboards.owned(s, owner.id, request.path_params["slug"])
            if project is not None:
                await dashboards.request_refresh(s, project)
    except _NotSignedIn:
        return _to_login()
    except (dashboards.InvalidRequest, dashboards.TooSoon) as exc:
        return await home(request, error=str(exc))
    return await home(request, notice="Refreshing; reload the page in a moment.")


ACCESS_LABELS = {
    "offline": "Offline — nobody can open it",
    "public": "Public — anyone with the link",
    "password": "Password — anyone with the link and the password",
}


def _layers(layers: list, a: str, h: str) -> str:
    out = "".join(
        f"<p><b>{esc(b.key)}</b> <span class='hint'>{b.features} areas, codes from "
        f"{esc(b.code_property)}</span> "
        f"<form class='inline' method='post' action='{a}/boundaries/remove'>{h}"
        f"<input type='hidden' name='key' value='{esc(b.key)}'>"
        "<button type='submit'>Remove</button></form></p>"
        for b in layers
    )
    none = "<p class='hint'>None yet. Upload area boundaries to shade a map by an answer.</p>"
    return out or none


def _messages(error: str, notice: str) -> str:
    return (f'<p class="error">{esc(error)}</p>' if error else "") + (
        f'<p class="notice">{esc(notice)}</p>' if notice else ""
    )


def _hidden(csrf: str) -> str:
    return f'<input type="hidden" name="csrf" value="{csrf}">'


async def dashboard_page(
    request: Request, *, error: str = "", notice: str = "", slug: str | None = None
) -> Response:
    notice = notice or str(request.session.pop(FLASH, ""))
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            d, p = await dashboards.owned(s, owner.id, slug or request.path_params["slug"])
            try:
                spec, _ = await views.current_spec(s, d)
            except views.NotReady:
                spec = None
            f = None
            if spec is not None and p is not None:
                try:
                    f = await views.form(s, p, spec.language)
                except views.NotReady:
                    f = None
            revs = await settings.revisions(s, d)
            layers = await boundaries.layers(s, d)
    except _NotSignedIn:
        return _to_login()
    except dashboards.InvalidRequest:
        return page("Not found", "<p>No such dashboard of yours.</p>", 404)
    csrf = esc(_csrf(request))
    h = _hidden(csrf)
    a = f"/admin/d/{esc(d.slug)}"
    view = dashboards.view_url(d)
    access_opts = "".join(
        f"<label class='check'><input type='radio' name='access' value='{m}'"
        f"{' checked' if d.access == m else ''}> {esc(label)}</label>"
        for m, label in ACCESS_LABELS.items()
    )
    warn = ""
    if d.access == "password" and not d.password_hash:
        warn = "<p class='error'>Set a password below: until then the dashboard is offline.</p>"
    refresh_opts = "".join(
        f"<option value='{v}'{' selected' if d.refresh_seconds == v else ''}>{esc(label)}</option>"
        for v, label in settings.REFRESH_CHOICES.items()
    )
    conf = d.settings or {}

    # Presentation and data: from the spec, once there is one.
    if spec is None:
        present = (
            "<p class='hint'>These come once the layout exists: ask your assistant "
            "to design it.</p>"
        )
        exposed = ""
    else:
        langs = [n for n in (f.languages if f else []) if n]
        lang_opts = "<option value=''>The form's default</option>" + "".join(
            f"<option{' selected' if spec.language == n else ''}>{esc(n)}</option>" for n in langs
        )
        theme_opts = "".join(
            f"<option value='{t}'{' selected' if spec.theme.preset == t else ''}>{label}</option>"
            for t, label in (
                ("kobo", "Light, dark when the viewer's device is"),
                ("plain", "Always light"),
                ("dark", "Always dark"),
            )
        )
        present = f"""
<form method="post" action="{a}/presentation">{h}
  <label for="title">Title</label>
  <input id="title" name="title" type="text" required maxlength="{dashboards.MAX_TITLE}"
         value="{esc(d.title)}">
  <label for="language">Default language</label>
  <select id="language" name="language">{lang_opts}</select>
  <label for="preset">Theme</label>
  <select id="preset" name="preset">{theme_opts}</select>
  <label for="accent">Accent colour (header and links; charts keep their palette)</label>
  <input id="accent" name="accent" type="text" pattern="#[0-9a-fA-F]{{6}}" placeholder="#2a78d6"
         value="{esc(spec.theme.accent or "")}">
  <label for="min_n">Hide groups smaller than</label>
  <input id="min_n" name="min_n" type="text" inputmode="numeric" placeholder="off"
         value="{esc(spec.min_n or "")}">
  <div class="hint">Small groups can identify people; 5 is a common choice for public
  dashboards.</div>
  <label class="check"><input type="checkbox" name="approved_only" value="1"
    {" checked" if settings.approved_only(spec) else ""}> Only approved submissions</label>
  <button type="submit">Save</button>
</form>"""
        items = settings.exposure(spec, f) if f else []
        if items:
            flag = " <span class=error>free text or identifying</span>"
            rows_ = "".join(
                f"<li><b>{esc(e.label)}</b> "
                f"<span class='hint'>{esc(e.field)} · {esc(e.where)}</span>"
                f"{flag if e.sensitive else ''}</li>"
                for e in items
            )
            caution = (
                "<p class='error'>This dashboard is public: anyone with the link sees "
                "these answers as written.</p>"
                if settings.is_public(d) and any(e.sensitive for e in items)
                else ""
            )
            exposed = f"<h3>Answers shown as written</h3>{caution}<ul>{rows_}</ul>"
        else:
            exposed = "<p class='hint'>Only counts and summaries leave the server.</p>"

    logo = settings.logo_url(d)
    logo_html = (
        f"<p><img src='{esc(logo)}' alt='Logo' height='40'></p>"
        f"<form method='post' action='{a}/logo/remove'>{h}"
        "<button type='submit'>Remove the logo</button></form>"
        if logo
        else ""
    )
    history = (
        "".join(
            f"<li>#{r.id} · {esc(_when(r.created_at))} · {esc(r.author)}"
            f"{' · ' + esc(r.note) if r.note else ''}"
            + (
                " <b>(current)</b>"
                if r.id == d.spec_revision_id
                else f"<form class='inline' method='post' action='{a}/restore'>{h}"
                f"<input type='hidden' name='revision' value='{r.id}'>"
                "<button type='submit'>Restore</button></form>"
            )
            + "</li>"
            for r in revs
        )
        or "<li class='hint'>No layout saved yet.</li>"
    )
    body = f"""
<p><a href="/admin">← All dashboards</a></p>
{_messages(error, notice)}
<p>Link: <a href="{esc(view)}">{esc(view)}</a> · now <b>{esc(access.effective(d))}</b></p>
{_status(p)}
<h2>Who can see it</h2>
<form method="post" action="{a}/access">{h}
  {access_opts}
  {warn}
  <button type="submit">Save access</button>
</form>
<h3>Password</h3>
<p class="hint">{
        "A password is set. Setting a new one signs every viewer out."
        if d.password_hash
        else "No password yet."
    }</p>
<form method="post" action="{a}/password">{h}
  <label for="pw">New password</label>
  <input id="pw" name="password" type="password" autocomplete="new-password" required
         minlength="{access.MIN_PASSWORD}" maxlength="{access.MAX_PASSWORD}">
  <label for="pw2">Repeat it</label>
  <input id="pw2" name="confirm" type="password" autocomplete="new-password" required
         minlength="{access.MIN_PASSWORD}" maxlength="{access.MAX_PASSWORD}">
  <button type="submit">{"Change" if d.password_hash else "Set"} password</button>
</form>
<h3>The link</h3>
<form method="post" action="{a}/link">{h}
  <label class="check"><input type="checkbox" name="allow_indexing" value="1"
    {
        " checked" if conf.get("allow_indexing") else ""
    }> Let search engines list it (public only)</label>
  <label for="embed">Sites that may embed it (https origins, one per line)</label>
  <textarea id="embed" name="embed_origins" rows="3">{
        esc(chr(10).join(conf.get("embed_origins", [])))
    }</textarea>
  <button type="submit">Save</button>
</form>
<form method="post" action="{a}/new-link">{h}
  <button type="submit">Make a new link</button>
  <span class="hint">The current link stops working at once, for everyone.</span>
</form>
<h2>Updates</h2>
<form method="post" action="{a}/refresh-interval">{h}
  <label for="every">Check KoboToolbox for new data</label>
  <select id="every" name="refresh_seconds">{refresh_opts}</select>
  <button type="submit">Save</button>
</form>
<form method="post" action="{a}/refresh">{h}<button type="submit">Refresh now</button></form>
<h2>Presentation and data</h2>
{present}
{exposed}
<h3>Logo</h3>
{logo_html}
<form method="post" action="{a}/logo" enctype="multipart/form-data">{h}
  <input type="file" name="logo" accept="image/png,image/jpeg,image/webp" required>
  <button type="submit">Upload</button> <span class="hint">PNG, JPEG or WebP, under 200 KB.</span>
</form>
<h3>Map layers</h3>
{_layers(layers, a, h)}
<form method="post" action="{a}/boundaries" enctype="multipart/form-data">{h}
  <label for="bkey">Layer key (used in the layout, e.g. districts)</label>
  <input id="bkey" name="key" type="text" required pattern="[A-Za-z0-9_-]{{1,40}}">
  <label for="bprop">Property with the codes your choices use (e.g. ADM2_PCODE)</label>
  <input id="bprop" name="code_property" type="text" required>
  <input type="file" name="file" accept=".geojson,.json,application/geo+json" required>
  <button type="submit">Upload</button> <span class="hint">GeoJSON polygons, under 3 MB.</span>
</form>
<h2>History</h2>
<ul class="history">{history}</ul>
<h2>Delete</h2>
<form method="post" action="{a}/delete">{h}
  <button type="submit">Delete this dashboard…</button>
  <span class="hint">You'll be asked to confirm. KoboToolbox data is never touched.</span>
</form>"""
    return page(d.title, body, 400 if error else 200)


async def _dashboard_form(request: Request, apply, *, max_upload: int = 0) -> Response:
    """Run `apply` on the owner's dashboard; on success flash its message and redirect
    back. `max_upload` > 0 accepts a multipart file part up to that size."""
    form = (
        await request.form(max_part_size=max_upload + 1) if max_upload else (await request.form())
    )
    if not _csrf_ok(request, str(form.get("csrf", ""))):
        return await dashboard_page(request, error="This form expired. Try again.")
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            d, p = await dashboards.owned(s, owner.id, request.path_params["slug"])
            result = await apply(s, d, p, form)
            slug = d.slug
    except _NotSignedIn:
        return _to_login()
    except dashboards.InvalidRequest:
        return page("Not found", "<p>No such dashboard of yours.</p>", 404)
    except (access.PasswordProblem, settings.SettingProblem, dashboards.TooSoon) as exc:
        return await dashboard_page(request, error=str(exc))
    if isinstance(result, Response):
        return result
    request.session[FLASH] = result
    return RedirectResponse(f"/admin/d/{slug}", status_code=303, headers=PAGE_HEADERS)


async def set_access(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        await access.set_access(s, d, str(form.get("access", "")))
        return f"Access is now {access.effective(d)}."

    return await _dashboard_form(request, apply)


async def set_password(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        await access.set_password(s, d, str(form.get("password", "")), str(form.get("confirm", "")))
        return "Password saved. Anyone viewing with the old one is signed out."

    return await _dashboard_form(request, apply)


async def set_link(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        settings.set_link_options(
            d,
            allow_indexing=form.get("allow_indexing") == "1",
            embed_origins=str(form.get("embed_origins", "")),
        )
        return "Saved."

    return await _dashboard_form(request, apply)


async def new_link(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        await settings.new_link(s, d)
        return "Made a new link. The old one no longer works."

    return await _dashboard_form(request, apply)


async def set_refresh_interval(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        try:
            seconds = int(str(form.get("refresh_seconds", "")))
        except ValueError:
            raise settings.SettingProblem("Choose a refresh interval.") from None
        settings.set_refresh(d, seconds)
        if p is not None and seconds:
            await dashboards.request_refresh(s, p, force=True)
        return f"It now checks {settings.REFRESH_CHOICES[seconds].lower()}."

    return await _dashboard_form(request, apply)


async def set_presentation(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        raw_min = str(form.get("min_n", "")).strip()
        try:
            min_n = int(raw_min) if raw_min else None
        except ValueError:
            raise settings.SettingProblem("The minimum group size must be a number.") from None
        try:
            await settings.presentation(
                s,
                d,
                title=str(form.get("title", "")),
                language=str(form.get("language", "")) or None,
                preset=str(form.get("preset", "kobo")),
                accent=str(form.get("accent", "")).strip() or None,
                min_n=min_n,
                approved_only=form.get("approved_only") == "1",
            )
        except views.NotReady as exc:
            raise settings.SettingProblem(str(exc)) from None
        return "Saved as a new revision."

    return await _dashboard_form(request, apply)


async def upload_logo(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        upload = form.get("logo")
        if upload is None or isinstance(upload, str):
            raise settings.SettingProblem("Choose an image.")
        data = await upload.read(settings.MAX_LOGO + 1)
        settings.set_logo(d, data, upload.content_type or "")
        return "Logo saved."

    return await _dashboard_form(request, apply, max_upload=settings.MAX_LOGO)


async def remove_logo(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        settings.remove_logo(d)
        return "Logo removed."

    return await _dashboard_form(request, apply)


async def upload_boundary(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        upload = form.get("file")
        if upload is None or isinstance(upload, str):
            raise settings.SettingProblem("Choose a GeoJSON file.")
        raw = await upload.read(boundaries.MAX_BYTES + 1)
        try:
            layer = await boundaries.save(
                s, d, str(form.get("key", "")), raw, str(form.get("code_property", ""))
            )
        except boundaries.BoundaryProblem as exc:
            raise settings.SettingProblem(str(exc)) from None
        return f"Saved the {layer.key} layer: {layer.features} areas."

    return await _dashboard_form(request, apply, max_upload=boundaries.MAX_BYTES)


async def remove_boundary(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        key = str(form.get("key", ""))
        if not await boundaries.remove(s, d, key):
            raise settings.SettingProblem("No such map layer.")
        return f"Removed the {key} layer."

    return await _dashboard_form(request, apply)


async def restore(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        try:
            revision = int(str(form.get("revision", "")))
        except ValueError:
            raise settings.SettingProblem("No such revision.") from None
        new = await settings.restore(s, d, revision)
        return f"Restored revision {revision} as #{new.id}."

    return await _dashboard_form(request, apply)


async def delete(request: Request) -> Response:
    """Two steps: the first POST shows what goes and a token bound to the dashboard and
    its current revision; only a second POST with that token deletes."""

    async def apply(s, d, p, form):
        token = str(form.get("confirm", ""))
        if not token:
            others = 0
            if p is not None:
                others = len(
                    [
                        x
                        for x in await dashboards.for_owner(s, d.owner_id)
                        if x.project_id == p.id and x.id != d.id
                    ]
                )
            cache = (
                f"the cached copy of the project's {p.row_count} submissions"
                if p is not None and not others
                else "nothing else (another dashboard still uses the project's data)"
            )
            body = f"""<p><a href="/admin/d/{esc(d.slug)}">← Back</a></p>
<p>Delete <b>{esc(d.title)}</b>? Its link stops working at once, and its layout history
goes. Also deleted: {esc(cache)}.</p>
<p><b>Nothing in KoboToolbox is deleted.</b> To stop sharing the project with your
dashboard account, unshare it in KoboToolbox.</p>
<form method="post" action="/admin/d/{esc(d.slug)}/delete">
  {_hidden(esc(_csrf(request)))}
  <input type="hidden" name="confirm" value="{esc(settings.delete_token(d))}">
  <button type="submit">Yes, delete it</button>
</form>"""
            return page(f"Delete {d.title}?", body)
        if not settings.delete_token_ok(d, token):
            raise settings.SettingProblem(
                "That confirmation expired or the dashboard changed since. Start again."
            )
        title = d.title
        await settings.delete_dashboard(s, d)
        request.session[FLASH] = f"Deleted {title}."
        return RedirectResponse("/admin", status_code=303, headers=PAGE_HEADERS)

    return await _dashboard_form(request, apply)


async def landing(request: Request) -> Response:
    body = """
<p>Live dashboards from your KoboToolbox projects, designed through the KoboToolbox MCP
connector and refreshed from Kobo by themselves.</p>
<p><a href="/admin">Sign in as a project owner</a></p>"""
    return page("KoboToolbox Dashboards", body)
