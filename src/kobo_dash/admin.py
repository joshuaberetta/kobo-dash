"""The owner's admin pages: the dashboard list, Kobo access (the dashboard account), and
each dashboard's settings (plan, "Owner admin"; the logic is in settings.py).

Forms carry a CSRF token tied to the session. These pages have no scripts; the layout
editor (editor.py) is the one admin page that runs the frontend app.
"""

import hmac
import re
import secrets
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from kobo_dash import (
    access,
    boundaries,
    credentials,
    dashboards,
    db,
    espo,
    evidence,
    feeds,
    house,
    images,
    owners,
    publishing,
    settings,
    tables,
    views,
)
from kobo_dash.login import owner_id
from kobo_dash.models import (
    FAILING,
    NEEDS_ACCOUNT,
    NO_ACCESS,
    NOT_MANAGER,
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
    NOT_MANAGER: "You no longer own or manage the project",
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


STATUS_TONES = {OK: "ok", WAITING: "idle", FAILING: "warn", TOO_LARGE: "warn"}
ACCESS_BADGES = {"public": "Public", "password": "Password", "offline": "Offline"}


def _badge(d) -> str:
    mode = access.effective(d)
    return f"<span class='badge badge-{esc(mode)}'>{esc(ACCESS_BADGES.get(mode, mode))}</span>"


def _status(project: Project | None) -> str:
    if project is None:
        return ""
    label = STATUS_LABELS.get(project.status, project.status)
    tone = STATUS_TONES.get(project.status, "bad")
    detail = f" — {esc(project.last_error)}" if project.last_error and project.status != OK else ""
    return (
        f"<span class='status status-{tone}'>{esc(label)}{detail}</span>"
        f"<span class='sep'>·</span>{project.row_count} submissions"
        f"<span class='sep'>·</span>updated {esc(_when(project.last_ok_at))}"
    )


def _bar(owner: Owner) -> str:
    """The app bar's right-hand side: who is signed in, and signing out."""
    return (
        f"<div class='account'><span class='who'><b>{esc(owner.username)}</b>"
        f"<small>{esc(owner.server.split('://', 1)[-1])}</small></span>"
        "<form method='post' action='/auth/logout'>"
        "<button class='btn ghost' type='submit'>Sign out</button></form></div>"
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
        problem = f"<p class='error'>{esc(cred.last_error)}</p>" if cred.last_error else ""
        current = (
            "<div class='kv'><span>Dashboard account</span>"
            f"<b>{esc(cred.username)}</b></div>"
            "<div class='kv'><span>Last used</span>"
            f"{esc(_when(cred.last_used_at))}</div>{problem}"
        )
        remove = (
            "<form method='post' action='/admin/kobo-access' class='danger-row'>"
            f"<input type='hidden' name='csrf' value='{csrf}'>"
            "<button class='btn danger' type='submit' name='action' value='remove'>"
            "Remove the dashboard account</button>"
            "<span class='hint'>Its dashboards stop updating.</span></form>"
        )
    return f"""<section class="card">
<h2>Kobo access</h2>
{current}
<form method="post" action="/admin/kobo-access">
  <input type="hidden" name="csrf" value="{csrf}">
  <label for="token">{"Replace the" if cred else "The"} dashboard account's API token</label>
  <div class="field-row">
    <input id="token" name="token" type="password" autocomplete="off" spellcheck="false"
           maxlength="{credentials.MAX_TOKEN}" required>
    <button class="btn primary" type="submit" name="action" value="save">Save</button>
  </div>
  <div class="hint">Sign in to KoboToolbox as the dashboard account (not your own) and copy
  its token from Account Settings → Security. It is stored encrypted and used only to read
  the projects you share with that account.</div>
</form>
{remove}
</section>"""


def _stale_note(d, stale: int) -> str:
    if not stale:
        return ""
    texts = "text needs" if stale == 1 else "texts need"
    return (
        f"<div class='status status-warn'><a href='/admin/d/{esc(d.slug)}#narratives'>"
        f"{stale} published {texts} review</a>: their numbers moved, or a source changed.</div>"
    )


def _dashboard_card(d, p, csrf: str, stale: int = 0) -> str:
    slug = esc(d.slug)
    view = (
        f"<a class='btn' href='{esc(dashboards.view_url(d))}' target='_blank' "
        "rel='noopener'>Open ↗</a>"
        if access.effective(d) != "offline"
        else ""
    )
    return f"""<li class="dash-card">
  <div class="dash-card-main">
    <a class="dash-card-title" href="/admin/d/{slug}">{esc(d.title)}</a>
    <div class="meta">{_badge(d)}{_status(dashboards.shown(d))}</div>
    <div class="hint">{_projects_line(d)}</div>
    {_stale_note(d, stale)}
  </div>
  <div class="dash-card-actions">
    <a class="btn primary" href="/admin/d/{slug}/layout">Edit layout</a>
    <a class="btn" href="/admin/d/{slug}">Settings</a>
    {view}
    <form method="post" action="/admin/d/{slug}/refresh">
      <input type="hidden" name="csrf" value="{csrf}">
      <button class="btn" type="submit">Refresh now</button></form>
  </div>
</li>"""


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
            stale = {d.id: len(await publishing.needing_review(s, d)) for d, _ in items}
            n_sources, n_findings = await evidence.counts(s, owner.id)
            library = await tables.library(s, owner.id)
            connections = await espo.for_owner(s, owner.id)
            espo_feeds = await feeds.for_owner(s, owner.id)
    except _NotSignedIn:
        return _to_login()
    from kobo_dash import espo_admin, tables_admin  # they use this module's helpers

    csrf = esc(_csrf(request))
    rows = "".join(_dashboard_card(d, p, csrf, stale.get(d.id, 0)) for d, p in items)
    listing = (
        f"<ul class='dash-list'>{rows}</ul>"
        if rows
        else "<div class='card empty'><p><b>No dashboards yet.</b></p><p>Ask your AI "
        "assistant to make one with the KoboToolbox connector, e.g. “make me a dashboard "
        "of my survey”.</p></div>"
    )
    count = f"{len(items)} dashboard{'s' if len(items) != 1 else ''}" if items else ""
    heading = f"""<div class="page-head"><div><h1>Your dashboards</h1>
<p class="sub">Live dashboards from your KoboToolbox projects{f" · {count}" if count else ""}.
</p></div></div>"""
    body = f"""
{_messages(error, notice)}
{listing}
{_evidence_card(n_sources, n_findings)}
{_account(cred, csrf)}
{tables_admin.card(library, csrf)}
{espo_admin.card(connections, espo_feeds, csrf)}"""
    return page("Dashboards", body, 400 if error else 200, account=_bar(owner), heading=heading)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def _evidence_card(n_sources: int, n_findings: int) -> str:
    if n_sources or n_findings:
        text = (
            f"{_plural(n_sources, 'source')} and {_plural(n_findings, 'finding')} your "
            "assistant saved from its desk research, for cited narratives."
        )
    else:
        text = (
            "Sources and findings your assistant saves from desk research (reports, datasets, "
            "articles), with the passages they quote, for cited narratives. None yet."
        )
    return f"""<section class="card">
<div class="card-head"><h2>Evidence</h2><a class="btn" href="/admin/evidence">Open</a></div>
<p>{esc(text)}</p>
</section>"""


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
            d, _ = await dashboards.owned(s, owner.id, request.path_params["slug"])
            await dashboards.refresh_all(s, d)
    except _NotSignedIn:
        return _to_login()
    except (dashboards.InvalidRequest, dashboards.TooSoon) as exc:
        return await home(request, error=str(exc))
    return await home(request, notice="Refreshing; reload the page in a moment.")


ACCESS_LABELS = {
    "offline": ("Offline", "Nobody can open it."),
    "public": ("Public", "Anyone with the link."),
    "password": ("Password", "Anyone with the link and the password."),
}


def _images(found: dict, a: str, h: str) -> str:
    out = "".join(
        f"<li><div class='image-row'><img src='/admin/api{a[6:]}/images/{esc(k)}?v={v['version']}' "
        f"alt='' height='48'><div><b>{esc(k)}</b> <span class='hint'>{v['width']} × "
        f"{v['height']} px, {v['size'] // 1000} KB</span></div></div>"
        f"<form method='post' action='{a}/images/remove'>{h}"
        f"<input type='hidden' name='key' value='{esc(k)}'>"
        "<button class='btn small' type='submit'>Remove</button></form></li>"
        for k, v in found.items()
    )
    none = "<p class='hint'>None yet. A story's cover and image widgets name them by key.</p>"
    return f"<ul class='rows'>{out}</ul>" if out else none


def _layers(layers: list, a: str, h: str) -> str:
    out = "".join(
        f"<li><div><b>{esc(b.key)}</b> <span class='hint'>{b.features} areas, codes from "
        f"{esc(b.code_property)}</span></div>"
        f"<form method='post' action='{a}/boundaries/remove'>{h}"
        f"<input type='hidden' name='key' value='{esc(b.key)}'>"
        "<button class='btn small' type='submit'>Remove</button></form></li>"
        for b in layers
    )
    none = "<p class='hint'>None yet. Upload area boundaries to shade a map by an answer.</p>"
    return f"<ul class='rows'>{out}</ul>" if out else none


STORY_STATES = {
    "draft": ("Draft", "badge"),
    "published": ("Published", "badge badge-public"),
    "changed": ("Changed since publishing", "badge badge-password"),
}


def _narratives(
    stories: list[dict], revision: int | None, a: str, h: str, hide: bool = False
) -> str:
    """The narratives in the layout: how each reads now, its problems, publish and
    withdraw (secondary-evidence-plan.md, "Publication")."""
    if not stories:
        return (
            "<p class='hint'>None yet. Ask your assistant to do a desk review and write a "
            "narrative: text whose survey numbers come from the live data and whose other "
            "figures cite the sources they come from.</p>"
        )
    out = []
    for n in stories:
        label, badge = STORY_STATES[n["state"]]
        rev = n.get("review") or {}
        stale = (
            "<div class='review'><span class='badge badge-password'>Needs review</span>"
            "<ul>" + "".join(f"<li>{esc(x)}</li>" for x in rev["reasons"]) + "</ul>"
            "<p class='hint'>Read it again: publish it again if it still holds (that keeps "
            "today's numbers as its new reference), change it, or withdraw it.</p></div>"
            if rev.get("needs_review")
            else ""
        )
        when = (
            f" · {esc(n['published_at'][:16].replace('T', ' '))} UTC"
            if n.get("published_at")
            else ""
        )
        problems = (
            "<ul class='error problems'>"
            + "".join(f"<li>{esc(x)}</li>" for x in n["problems"])
            + "</ul>"
            if n["problems"]
            else ""
        )
        widget = f"<input type='hidden' name='widget' value='{esc(n['id'])}'>"
        publish = (
            f"<form method='post' action='{a}/narratives/publish'>{h}{widget}"
            f"<input type='hidden' name='revision' value='{revision}'>"
            "<button class='btn primary small' type='submit'>"
            f"{'Publish' if n['state'] == 'draft' else 'Publish again'}</button></form>"
            if not n["problems"] and (n["state"] != "published" or rev.get("needs_review"))
            else ""
        )
        withdraw = (
            f"<form method='post' action='{a}/narratives/withdraw'>{h}{widget}"
            "<button class='btn small' type='submit'>Withdraw</button></form>"
            if n["state"] != "draft"
            else ""
        )
        title = esc(n["title"] or n["id"])
        out.append(
            f"""<div class="story">
  <div class="card-head"><h3>{title}</h3>
    <span class="{badge}">{esc(label)}</span></div>
  <div class="meta"><code>{esc(n["id"])}</code><span class="sep">·</span>page
    {esc(n["page"])}{when}</div>
  {stale}
  {problems}
  <pre class="preview">{esc(n["preview"])}</pre>
  <div class="form-actions">{publish}{withdraw}</div>
</div>"""
        )
    hint = (
        "<p class='hint'>Viewers see a narrative only once it is published, and keep seeing "
        "that text, with its numbers kept up to date, until you publish it again or withdraw "
        "it. Your assistant can publish too, after showing you this preview.</p>"
    )
    hiding = (
        f"<form method='post' action='{a}/narratives/hide-stale' class='field-row'>{h}"
        f"<label class='check'><input type='checkbox' name='hide' value='1'"
        f"{' checked' if hide else ''}> Hide published texts that need review from viewers"
        "</label><button class='btn small' type='submit'>Save</button></form>"
        "<p class='hint'>Otherwise viewers see them with a note saying when they were "
        "written and how many responses there were then.</p>"
    )
    return hint + "".join(out) + hiding


def _source_line(x) -> str:
    if x.table is not None:
        t = x.table
        return (
            f"table <a href='/admin/tables/{esc(t.key)}'>{esc(t.name)}</a> "
            f"<span class='hint'>{t.row_count} rows, version {t.version}</span>"
        )
    return (
        f"{esc(x.project.name or 'Not read yet')} "
        f"<span class='hint'>{esc(x.project.asset_uid)}</span>"
        f"<div class='meta'>{_status(x.project)}</div>"
    )


def _data_card(reports: list, a: str) -> str:
    """The layout's datasets and what each found in the data (datasets.report_lines)."""
    if not reports:
        return ""
    items = "".join(
        f"<li><div><b>{esc(r['label'])}</b> <span class='hint'>{esc(r['id'])} · "
        + (esc(r["error"]) if "error" in r else f"{r['rows']} rows")
        + "</span>"
        + (
            "<ul class='report'>" + "".join(f"<li>{esc(x)}</li>" for x in r["lines"]) + "</ul>"
            if r.get("lines")
            else ""
        )
        + "</div></li>"
        for r in reports
    )
    return f"""<section class="card" id="data">
<h2>Data</h2>
<p class="hint">The layout's datasets combine its projects and tables. Here is what each
found in the data: check it before trusting the numbers. Change them in the
<a href="{a}/layout">layout editor</a>'s Data panel, or ask your assistant.</p>
<ul class="rows">{items}</ul>
</section>"""


def _projects_line(d) -> str:
    names = [
        esc(x.project.name or x.project.asset_uid) if x.project else esc(f"table {x.table.key}")
        for x in d.sources
    ]
    return ("Project " if len(names) == 1 else "Projects: ") + ", ".join(names)


def _sources(d, a: str, h: str, library: list) -> str:
    """Each project and table the dashboard reads, with its state; all but the last
    project can go."""
    from kobo_dash import tables_admin

    projects = len(dashboards.projects(d))
    out = "".join(
        f"<li><div><b>{esc(x.alias)}</b> {_source_line(x)}</div>"
        + (
            f"<form method='post' action='{a}/sources/remove'>{h}"
            f"<input type='hidden' name='alias' value='{esc(x.alias)}'>"
            "<button class='btn small' type='submit'>Remove</button></form>"
            if x.table is not None or projects > 1
            else ""
        )
        + "</li>"
        for x in d.sources
    )
    return f"""<section class="card" id="sources">
<h2>Projects</h2>
<ul class="rows">{out}</ul>
<p class="hint">To add another project you own or manage in KoboToolbox, ask your
assistant: it shares the project with your dashboard account first. Widgets read the
first project unless the layout combines projects into a dataset (rounds appended,
questions matched up). Removing one never changes anything in KoboToolbox.</p>
{tables_admin.add_form(library, d, h, a)}
</section>"""


def _messages(error: str, notice: str) -> str:
    return (f'<p class="flash error">{esc(error)}</p>' if error else "") + (
        f'<p class="flash notice">{esc(notice)}</p>' if notice else ""
    )


def _hidden(csrf: str) -> str:
    return f'<input type="hidden" name="csrf" value="{csrf}">'


SECTIONS = (
    ("layout", "Layout"),
    ("narratives", "Narratives"),
    ("access", "Who can see it"),
    ("updates", "Updates"),
    ("sources", "Projects"),
    ("data", "Data"),
    ("presentation", "Presentation and data"),
    ("branding", "Logo, images and map layers"),
    ("history", "History"),
    ("delete", "Delete"),
)


async def dashboard_page(
    request: Request, *, error: str = "", notice: str = "", slug: str | None = None
) -> Response:
    notice = notice or str(request.session.pop(FLASH, ""))
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            d, p = await dashboards.owned(s, owner.id, slug or request.path_params["slug"])
            try:
                spec, current = await views.current_spec(s, d)
            except views.NotReady:
                spec, current = None, None
            f = None
            if spec is not None and p is not None:
                try:
                    f = await views.form(s, p, spec.language)
                except views.NotReady:
                    f = None
            checked = (await views.check(s, d, spec))[1] if spec is not None else {}
            library = await tables.library(s, owner.id)
            reports = await views.dataset_reports(s, d, spec) if spec is not None else []
            revs = await settings.revisions(s, d)
            layers = await boundaries.layers(s, d)
            uploaded = await images.listing(s, d)
            try:
                stories = (await publishing.listing(s, d))["narratives"] if spec else []
                story_rev = current.id if current else None
            except views.NotReady:
                stories, story_rev = [], None
    except _NotSignedIn:
        return _to_login()
    except dashboards.InvalidRequest:
        return page("Not found", "<p>No such dashboard of yours.</p>", 404)
    csrf = esc(_csrf(request))
    h = _hidden(csrf)
    a = f"/admin/d/{esc(d.slug)}"
    view = dashboards.view_url(d)
    access_opts = "".join(
        f"<label class='option'><input type='radio' name='access' value='{m}'"
        f"{' checked' if d.access == m else ''}><span><b>{esc(name)}</b>"
        f"<small>{esc(desc)}</small></span></label>"
        for m, (name, desc) in ACCESS_LABELS.items()
    )
    warn = ""
    if d.access == "password" and not d.password_hash:
        warn = "<p class='error'>Set a password below: until then the dashboard is offline.</p>"
    refresh_opts = "".join(
        f"<option value='{v}'{' selected' if d.refresh_seconds == v else ''}>{esc(label)}</option>"
        for v, label in settings.REFRESH_CHOICES.items()
    )
    conf = d.settings or {}

    # The layout at a glance, with the way into the editor.
    if spec is None:
        layout_summary = "<p>No layout yet. Build one here, or ask your assistant to design it.</p>"
    else:
        n_widgets = len(spec.widgets())
        n_pages = len(spec.pages)
        edited = (
            f" Last changed {esc(_when(current.created_at))} by "
            f"{'you, here' if current.author == 'admin' else 'your assistant'}."
            if current
            else ""
        )
        layout_summary = (
            f"<p>{n_widgets} widget{'s' if n_widgets != 1 else ''}"
            f"{f' on {n_pages} pages' if n_pages > 1 else ''}.{edited}</p>"
        )

    # Presentation and data: from the spec, once there is one.
    if spec is None:
        present = (
            "<p class='hint'>These come once the layout exists: build it in the layout editor, "
            "or ask your assistant to design it.</p>"
        )
        exposed = ""
    else:
        langs = [n for n in (f.languages if f else []) if n]
        lang_opts = "<option value=''>The form's default</option>" + "".join(
            f"<option{' selected' if spec.language == n else ''}>{esc(n)}</option>" for n in langs
        )
        mode_opts = "".join(
            f"<option value='{m}'{' selected' if spec.theme.mode == m else ''}>{label}</option>"
            for m, label in (
                ("auto", "Light, dark when the viewer's device is"),
                ("light", "Always light"),
                ("dark", "Always dark"),
            )
        )
        style_cards = "".join(
            f"<label class='option style-option'>"
            f"<input type='radio' name='style' value='{n}'"
            f"{' checked' if spec.theme.style == n else ''}>"
            f"<span class='swatch sw-{n}' aria-hidden='true'><span class='sw-head'>"
            f"<span class='sw-title'></span></span><span class='sw-card'><span class='sw-1'></span>"
            f"<span class='sw-2'></span><span class='sw-3'></span></span></span>"
            f"<span><b>{esc(st['label'])}</b><small>{esc(st['description'])}</small></span></label>"
            for n, st in house.STYLES.items()
        )
        overrides = {a: getattr(spec.theme, a) for a in house.AXIS_NAMES}
        axis_selects = "".join(
            f"<div><label for='ax-{a}'>{AXIS_LABELS[a]}</label><select id='ax-{a}' name='{a}'>"
            "<option value=''>From the style</option>"
            + "".join(
                f"<option value='{v}'{' selected' if overrides[a] == v else ''}>"
                f"{esc(AXIS_VALUES[a][v])}</option>"
                for v in house.AXES[a]
            )
            + "</select></div>"
            for a in house.AXIS_NAMES
        )
        adjusted = any(overrides.values())
        present = f"""
<form method="post" action="{a}/presentation">{h}
  <label for="title">Title</label>
  <input id="title" name="title" type="text" required maxlength="{dashboards.MAX_TITLE}"
         value="{esc(d.title)}">
  <link rel="stylesheet" href="/house.css?v={house.SWATCH_DIGEST}">
  <fieldset class="styles"><legend>Style</legend>
  <div class="options style-options">{style_cards}</div>
  <details class="adjust"{" open" if adjusted else ""}><summary>Adjust the style</summary>
  <p class="hint">Change one part of the style and keep the rest.</p>
  <div class="grid3 axes">{axis_selects}</div></details>
  </fieldset>
  <div class="grid2">
    <div><label for="language">Default language</label>
    <select id="language" name="language">{lang_opts}</select></div>
    <div><label for="mode">Light or dark</label>
    <select id="mode" name="mode">{mode_opts}</select></div>
  </div>
  <div class="grid2">
    <div><label for="accent">Accent colour</label>
    <input id="accent" name="accent" type="text" pattern="#[0-9a-fA-F]{{6}}"
           placeholder="the style's" value="{esc(spec.theme.accent or "")}">
    <div class="hint">Overrides the style's accent on the header and links; charts keep
    their palette.</div></div>
    <div><label for="min_n">Hide groups smaller than</label>
    <input id="min_n" name="min_n" type="text" inputmode="numeric" placeholder="off"
           value="{esc(spec.min_n or "")}">
    <div class="hint">Small groups can identify people; 5 is a common choice for public
    dashboards.</div></div>
  </div>
  <label class="check"><input type="checkbox" name="approved_only" value="1"
    {" checked" if settings.approved_only(spec) else ""}> Only approved submissions</label>
  <div class="form-actions"><button class="btn primary" type="submit">Save</button></div>
</form>"""
        items = settings.exposure(spec, checked)
        if items:
            flag = " <span class='badge badge-bad'>free text or identifying</span>"
            rows_ = "".join(
                f"<li><div><b>{esc(e.label)}</b> "
                f"<span class='hint'>{esc(e.field)} · {esc(e.where)}</span></div>"
                f"{flag if e.sensitive else ''}</li>"
                for e in items
            )
            caution = (
                "<p class='error'>This dashboard is public: anyone with the link sees "
                "these answers as written.</p>"
                if settings.is_public(d) and any(e.sensitive for e in items)
                else ""
            )
            exposed = (
                f"<div class='subsection'><h3>Answers shown as written</h3>{caution}"
                f"<ul class='rows'>{rows_}</ul></div>"
            )
        else:
            exposed = "<p class='hint subsection'>Only counts and summaries leave the server.</p>"

    logo = settings.logo_url(d)
    logo_html = (
        f"<div class='logo-row'><img src='{esc(logo)}' alt='Logo' height='40'>"
        f"<form method='post' action='{a}/logo/remove'>{h}"
        "<button class='btn small' type='submit'>Remove the logo</button></form></div>"
        if logo
        else ""
    )
    history = (
        "".join(
            f"<li><div><b>#{r.id}</b> <span class='hint'>{esc(_when(r.created_at))} · "
            f"{'you' if r.author == 'admin' else 'assistant'}</span>"
            f"{' · ' + esc(r.note) if r.note else ''}</div>"
            + (
                "<span class='badge badge-public'>current</span>"
                if r.id == d.spec_revision_id
                else f"<form method='post' action='{a}/restore'>{h}"
                f"<input type='hidden' name='revision' value='{r.id}'>"
                "<button class='btn small' type='submit'>Restore</button></form>"
            )
            + "</li>"
            for r in revs
        )
        or "<li class='hint'>No layout saved yet.</li>"
    )
    toc = "".join(
        f"<a href='#{k}'{' class=danger' if k == 'delete' else ''}>{esc(label)}</a>"
        for k, label in SECTIONS
        if k != "data" or reports
    )
    view_link = (
        f"<a class='btn' href='{esc(view)}' target='_blank' rel='noopener'>Open ↗</a>"
        if access.effective(d) != "offline"
        else ""
    )
    heading = f"""<p class="crumbs"><a href="/admin">← All dashboards</a></p>
<div class="page-head">
  <div>
    <h1>{esc(d.title)}</h1>
    <div class="meta">{_badge(d)}{_status(dashboards.shown(d))}</div>
    <p class="link">Link: <a href="{esc(view)}">{esc(view)}</a></p>
  </div>
  <div class="actions">{view_link}
    <a class="btn primary" href="{a}/layout">Edit layout</a></div>
</div>"""
    body = f"""
{_messages(error, notice)}
<div class="settings">
<nav class="toc" aria-label="Sections">{toc}</nav>
<div class="sections">
<section class="card" id="layout">
  <div class="card-head"><h2>Layout</h2>
    <a class="btn primary" href="{a}/layout">Edit layout</a></div>
  {layout_summary}
  <p class="hint">Drag widgets around, add or remove them, add pages and filters, with a
  live preview. Changes reach viewers when you save, and History can undo them.</p>
</section>

<section class="card" id="narratives">
<h2>Narratives</h2>
{_narratives(stories, story_rev, a, h, bool(conf.get("hide_stale_narratives")))}
</section>

<section class="card" id="access">
<h2>Who can see it</h2>
<form method="post" action="{a}/access">{h}
  <div class="options">{access_opts}</div>
  {warn}
  <div class="form-actions"><button class="btn primary" type="submit">Save access</button></div>
</form>
<div class="subsection">
<h3>Password</h3>
<p class="hint">{
        "A password is set. Setting a new one signs every viewer out."
        if d.password_hash
        else "No password yet."
    }</p>
<form method="post" action="{a}/password">{h}
  <div class="grid2">
    <div><label for="pw">New password</label>
    <input id="pw" name="password" type="password" autocomplete="new-password" required
           minlength="{access.MIN_PASSWORD}" maxlength="{access.MAX_PASSWORD}"></div>
    <div><label for="pw2">Repeat it</label>
    <input id="pw2" name="confirm" type="password" autocomplete="new-password" required
           minlength="{access.MIN_PASSWORD}" maxlength="{access.MAX_PASSWORD}"></div>
  </div>
  <div class="form-actions"><button class="btn" type="submit">{
        "Change" if d.password_hash else "Set"
    } password</button></div>
</form>
</div>
<div class="subsection">
<h3>The link</h3>
<form method="post" action="{a}/link">{h}
  <label class="check"><input type="checkbox" name="allow_indexing" value="1"
    {
        " checked" if conf.get("allow_indexing") else ""
    }> Let search engines list it (public only)</label>
  <label for="embed">Sites that may embed it</label>
  <textarea id="embed" name="embed_origins" rows="3" placeholder="https://example.org">{
        esc(chr(10).join(conf.get("embed_origins", [])))
    }</textarea>
  <div class="hint">https origins, one per line.</div>
  <div class="form-actions"><button class="btn" type="submit">Save</button></div>
</form>
<form method="post" action="{a}/new-link" class="danger-row">{h}
  <button class="btn" type="submit">Make a new link</button>
  <span class="hint">The current link stops working at once, for everyone.</span>
</form>
</div>
</section>

<section class="card" id="updates">
<h2>Updates</h2>
<form method="post" action="{a}/refresh-interval">{h}
  <label for="every">Check KoboToolbox for new data</label>
  <div class="field-row">
    <select id="every" name="refresh_seconds">{refresh_opts}</select>
    <button class="btn" type="submit">Save</button>
  </div>
</form>
<form method="post" action="{a}/refresh" class="danger-row">{h}
  <button class="btn" type="submit">Refresh now</button>
  <span class="hint">Open dashboards update by themselves.</span>
</form>
</section>

{_sources(d, a, h, library)}
{_data_card(reports, a)}

<section class="card" id="presentation">
<h2>Presentation and data</h2>
{present}
{exposed}
</section>

<section class="card" id="branding">
<h2>Logo, images and map layers</h2>
<h3>Logo</h3>
{logo_html}
<form method="post" action="{a}/logo" enctype="multipart/form-data">{h}
  <div class="field-row">
    <input type="file" name="logo" accept="image/png,image/jpeg,image/webp" required>
    <button class="btn" type="submit">Upload</button>
  </div>
  <div class="hint">PNG, JPEG or WebP, under 200 KB.</div>
</form>
<div class="subsection">
<h3>Images</h3>
<p class="hint">Photos and pictures for a story's cover and its image widgets, which name
them by key. Each is re-encoded here on upload, so what the camera recorded, a phone
photo's location included, is not kept. Don't upload photos of respondents without
their consent.</p>
{_images(uploaded, a, h)}
<form method="post" action="{a}/images" enctype="multipart/form-data">{h}
  <div class="grid3">
    <div><label for="ifile">Image</label>
    <input id="ifile" type="file" name="image" required
           accept="image/png,image/jpeg,image/webp"></div>
    <div><label for="ikey">Key</label>
    <input id="ikey" name="key" type="text" placeholder="From the file's name" maxlength="40"
           pattern="[a-z0-9_-]{{1,40}}"></div>
    <div class="align-end"><button class="btn" type="submit">Upload</button></div>
  </div>
  <div class="hint">JPEG, PNG or WebP, under 5 MB; up to {images.MAX_IMAGES} per dashboard.
  The same key replaces the image.</div>
</form>
</div>
<div class="subsection">
<h3>Map layers</h3>
<p class="hint">Area boundaries, to shade maps and to find the area each submission's
location lies in (a calculated field of kind <code>area</code>), on this server: no
location leaves it.</p>
{_layers(layers, a, h)}
<form method="post" action="{a}/boundaries/fetch">{h}
  <h3 class="h-small">Get a country's administrative areas</h3>
  <div class="grid3">
    <div><label for="gcountries">Countries</label>
    <input id="gcountries" name="countries" type="text" required placeholder="KEN, UGA"
           pattern="[A-Za-z]{{3}}([ ,]+[A-Za-z]{{3}})*"></div>
    <div><label for="glevel">Level</label>
    <select id="glevel" name="level">
      <option value="ADM0">Country</option>
      <option value="ADM1" selected>ADM1 (e.g. regions, provinces)</option>
      <option value="ADM2">ADM2 (e.g. districts)</option>
      <option value="ADM3">ADM3 (e.g. sub-districts)</option>
      <option value="ADM4">ADM4</option>
    </select></div>
    <div><label for="gkey">Layer key</label>
    <input id="gkey" name="key" type="text" required pattern="[A-Za-z0-9_-]{{1,40}}"
           placeholder="regions"></div>
  </div>
  <div class="form-actions"><button class="btn" type="submit">Get the boundaries</button></div>
  <div class="hint">From <a href="https://www.geoboundaries.org">geoBoundaries</a> (open
  licences): only the country codes are sent.</div>
</form>
<form method="post" action="{a}/boundaries/fetch">{h}
  <h3 class="h-small">Or the countries of the world</h3>
  <input type="hidden" name="countries" value="WORLD">
  <input type="hidden" name="level" value="ADM0">
  <div class="grid2">
    <div><label for="wcodes">Your choices' codes</label>
    <select id="wcodes" name="codes">
      <option value="iso3">Three letters (KEN)</option>
      <option value="iso2">Two letters (KE)</option>
    </select></div>
    <div><label for="wkey">Layer key</label>
    <input id="wkey" name="key" type="text" required pattern="[A-Za-z0-9_-]{{1,40}}"
           value="world"></div>
  </div>
  <div class="form-actions"><button class="btn" type="submit">Add the world map</button></div>
  <div class="hint">Every country but Antarctica, from <a
  href="https://www.naturalearthdata.com">Natural Earth</a> (public domain), kept on this
  server: nothing is fetched.</div>
</form>
<h3 class="h-small">Or upload your own</h3>
<form method="post" action="{a}/boundaries" enctype="multipart/form-data">{h}
  <div class="grid2">
    <div><label for="bkey">Layer key</label>
    <input id="bkey" name="key" type="text" required pattern="[A-Za-z0-9_-]{{1,40}}"
           placeholder="districts"></div>
    <div><label for="bprop">Property with your choices' codes</label>
    <input id="bprop" name="code_property" type="text" required placeholder="ADM2_PCODE"></div>
  </div>
  <div class="field-row">
    <input type="file" name="file" accept=".geojson,.json,application/geo+json" required>
    <button class="btn" type="submit">Upload</button>
  </div>
  <div class="hint">GeoJSON polygons, under 3 MB.</div>
</form>
</div>
</section>

<section class="card" id="history">
<h2>History</h2>
<p class="hint">Every layout change, from here or from your assistant. Restoring makes a
new revision, so it can be undone too.</p>
<ul class="rows">{history}</ul>
</section>

<section class="card card-danger" id="delete">
<h2>Delete</h2>
<form method="post" action="{a}/delete" class="danger-row">{h}
  <button class="btn danger" type="submit">Delete this dashboard…</button>
  <span class="hint">You'll be asked to confirm. KoboToolbox data is never touched.</span>
</form>
</section>
</div>
</div>"""
    return page(
        d.title, body, 400 if error else 200, account=_bar(owner), wide=True, heading=heading
    )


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
        if seconds:
            await dashboards.refresh_all(s, d, force=True)
        return f"It now checks {settings.REFRESH_CHOICES[seconds].lower()}."

    return await _dashboard_form(request, apply)


AXIS_LABELS = {
    "palette": "Colours",
    "header": "Header",
    "type": "Type",
    "pills": "Chips and tabs",
    "series": "First chart colour",
}
AXIS_VALUES = {
    "palette": {
        "neutral": "Neutral greys",
        "navy": "Navy",
        "blue": "Kobo blue",
        "teal": "Dark teal",
        "light": "Light blue",
    },
    "header": {"rule": "A rule under it", "band": "A coloured band"},
    "type": {"system": "The device's font", "inter": "Inter", "light": "Inter, lighter headings"},
    "pills": {"outline": "Outlined", "tint": "Tinted", "solid": "Solid"},
    "series": {"default": "Blue", "kobo": "Kobo blue"},
}


async def house_css(request: Request) -> Response:
    """The style cards' swatches (house.SWATCH_CSS). Its URL carries the digest."""
    return Response(
        house.SWATCH_CSS,
        media_type="text/css",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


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
                style=str(form.get("style", "standard")),
                mode=str(form.get("mode", "auto")),
                axes={a: str(form.get(a, "")) or None for a in house.AXIS_NAMES},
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


async def upload_image(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        upload = form.get("image")
        if upload is None or isinstance(upload, str):
            raise settings.SettingProblem("Choose an image.")
        raw = await upload.read(images.MAX_IN + 1)
        try:
            key = images.key_from(str(form.get("key", "")), upload.filename or "")
            found = await images.save(s, d, key, raw)
        except images.ImageProblem as exc:
            raise settings.SettingProblem(str(exc)) from None
        await views.announce_layout(s, d)
        return f"Saved the image {key} ({found.width} × {found.height} px)."

    return await _dashboard_form(request, apply, max_upload=images.MAX_IN)


async def remove_image(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        key = str(form.get("key", ""))
        if not await images.remove(s, d, key):
            raise settings.SettingProblem("There is no such image.")
        await views.announce_layout(s, d)
        return f"Removed the image {key}."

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


async def fetch_boundary(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        countries = re.split(r"[\s,]+", str(form.get("countries", "")))
        try:
            layer = await boundaries.fetch(
                s,
                d,
                str(form.get("key", "")).strip(),
                countries,
                str(form.get("level", "")),
                str(form["codes"]) if form.get("codes") else None,
            )
        except boundaries.BoundaryProblem as exc:
            raise settings.SettingProblem(str(exc)) from None
        return (
            f"Saved the {layer.key} layer: {layer.features} areas, codes from "
            f"{layer.code_property}."
        )

    return await _dashboard_form(request, apply)


async def remove_boundary(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        key = str(form.get("key", ""))
        if not await boundaries.remove(s, d, key):
            raise settings.SettingProblem("No such map layer.")
        return f"Removed the {key} layer."

    return await _dashboard_form(request, apply)


async def remove_source(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        alias = str(form.get("alias", ""))
        try:
            gone = await dashboards.remove_source(s, d, alias)
        except dashboards.InvalidRequest as exc:
            raise settings.SettingProblem(str(exc)) from None
        if gone.project_id:
            await settings.purge_unused(s, gone.project_id)
        return f"Removed {alias}. Nothing in KoboToolbox changed."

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
            mine = {x.project_id for x in d.sources if x.project_id}
            shared = {
                x.project_id
                for other in await dashboards.for_owner(s, d.owner_id)
                if other.id != d.id
                for x in other.sources
            }
            going = [x.project for x in d.sources if x.project and x.project_id not in shared]
            cache = (
                "the cached copy of "
                + ", ".join(
                    f"{(x.name or x.asset_uid)!r}'s {x.row_count} submissions" for x in going
                )
                if going
                else "nothing else (another dashboard still uses the data)"
            )
            if going and len(going) < len(mine):
                cache += " (another dashboard still uses the rest)"
            body = f"""<div class="card card-danger">
<p>Delete <b>{esc(d.title)}</b>? Its link stops working at once, and its layout history
goes. Also deleted: {esc(cache)}.</p>
<p><b>Nothing in KoboToolbox is deleted.</b> To stop sharing the project with your
dashboard account, unshare it in KoboToolbox.</p>
<form method="post" action="/admin/d/{esc(d.slug)}/delete" class="danger-row">
  {_hidden(esc(_csrf(request)))}
  <input type="hidden" name="confirm" value="{esc(settings.delete_token(d))}">
  <button class="btn danger-solid" type="submit">Yes, delete it</button>
  <a class="btn" href="/admin/d/{esc(d.slug)}">Cancel</a>
</form></div>"""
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


# -- the evidence library (secondary-evidence-plan.md, "Evidence library") -------------

KIND_LABELS = {
    "report": "Report",
    "dataset": "Dataset",
    "article": "Article",
    "web": "Web page",
    "other": "Other",
}


def _claim(claim) -> str:
    parts = evidence.claims(claim)
    if len(parts) == 1:
        return f"<p class='claim'>{esc(parts[0][1])}</p>"
    return "".join(
        f"<p class='claim'><span class='lang'>{esc(lang)}</span>{esc(text)}</p>"
        for lang, text in parts
    )


def _archive_form(kind: str, key: str, archived: bool, h: str) -> str:
    return (
        f"<form method='post' action='/admin/evidence/archive'>{h}"
        f"<input type='hidden' name='kind' value='{kind}'>"
        f"<input type='hidden' name='key' value='{esc(key)}'>"
        f"<input type='hidden' name='archived' value='{'0' if archived else '1'}'>"
        f"<button class='btn small' type='submit'>{'Restore' if archived else 'Archive'}"
        "</button></form>"
    )


def _delete_form(kind: str, key: str, h: str, label: str = "Delete") -> str:
    return (
        f"<form method='post' action='/admin/evidence/delete'>{h}"
        f"<input type='hidden' name='kind' value='{kind}'>"
        f"<input type='hidden' name='key' value='{esc(key)}'>"
        f"<button class='btn small danger' type='submit'>{esc(label)}</button></form>"
    )


def _finding_item(f: dict, h: str) -> str:
    facts = [f"<code>{esc(f['key'])}</code>"]
    if f["locator"]:
        facts.append(esc(f["locator"]))
    if f["value"] is not None:
        unit = "%" if f["unit"] == "pct" else f" {f['unit']}"
        facts.append(f"value {esc(f'{f["value"]:.15g}')}{esc(unit)}")
    if f["area"]:
        name = f" ({f['area']['name']})" if f["area"]["name"] else ""
        facts.append(f"area {esc(f['area']['code'] + name)}")
    if f["period"]:
        facts.append(esc(f["period"]))
    facts += [f"<span class='badge'>{esc(th)}</span>" for th in f["themes"]]
    if f["archived"]:
        facts.append("<span class='badge badge-bad'>Archived</span>")
    sep = "<span class='sep'>·</span>"
    return f"""<li class="finding">
  <div class="finding-main">
    {_claim(f["claim"])}
    <blockquote>{esc(f["quote"])}</blockquote>
    <div class="meta">{sep.join(facts)}</div>
  </div>
  <div class="finding-actions">{_archive_form("finding", f["key"], f["archived"], h)}
  {_delete_form("finding", f["key"], h)}</div>
</li>"""


def _source_card(src: dict, items: list[dict], h: str) -> str:
    facts = [esc(src["org"])]
    if src["publisher"] and src["publisher"] != src["org"]:
        facts.append(esc(src["publisher"]))
    if src["published"]:
        facts.append(f"published {esc(src['published'])}")
    facts.append(f"read {esc(src['accessed'])}")
    if src["lang"]:
        facts.append(esc(src["lang"]))
    facts.append(f"<code>{esc(src['key'])}</code>")
    sep = "<span class='sep'>·</span>"
    archived = " <span class='badge badge-bad'>Archived</span>" if src["archived"] else ""
    notes = f"<p class='hint'>{esc(src['notes'])}</p>" if src["notes"] else ""
    findings = (
        f"<ul class='findings'>{''.join(_finding_item(f, h) for f in items)}</ul>"
        if items
        else "<p class='hint'>No findings from this source.</p>"
    )
    gone = f"Delete with its {_plural(len(items), 'finding')}" if items else "Delete"
    return f"""<section class="card source">
<div class="card-head"><h2>{esc(src["title"])}</h2>
<span><span class="badge">{esc(KIND_LABELS.get(src["kind"], src["kind"]))}</span>{archived}</span>
</div>
<div class="meta">{sep.join(facts)}</div>
<p class="source-link"><a href="{esc(src["url"])}" target="_blank"
  rel="noopener noreferrer">{esc(src["url"])}</a></p>
{notes}
{findings}
<div class="form-actions">{_archive_form("source", src["key"], src["archived"], h)}
{_delete_form("source", src["key"], h, gone)}</div>
</section>"""


async def evidence_page(request: Request, *, error: str = "", notice: str = "") -> Response:
    notice = notice or str(request.session.pop(FLASH, ""))
    show_archived = request.query_params.get("archived") == "1"
    theme = request.query_params.get("theme") or None
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            lib = await evidence.library(s, owner.id, theme=theme, archived=show_archived)
            everything = await evidence.library(s, owner.id, archived=True)
    except _NotSignedIn:
        return _to_login()
    h = _hidden(esc(_csrf(request)))
    by_source: dict[str, list[dict]] = {}
    for f in lib["findings"]:
        by_source.setdefault(f["source"], []).append(f)
    cards = "".join(_source_card(src, by_source.get(src["key"], []), h) for src in lib["sources"])
    if not cards:
        cards = (
            "<div class='card empty'><p><b>No evidence here yet.</b></p><p>Ask your AI "
            "assistant to do a desk review for a dashboard, e.g. “find recent OCHA and DTM "
            "figures on water and shelter for my flood survey”. It saves each source with "
            "the passages it quotes, and every figure is checked against its quote.</p></div>"
        )
    themes = sorted({th for f in everything["findings"] for th in f["themes"]})
    query = "&archived=1" if show_archived else ""
    chips = "".join(
        f"<a class='badge{' badge-public' if th == theme else ''}' "
        f"href='/admin/evidence?theme={esc(th)}{query}'>{esc(th)}</a>"
        for th in themes
    )
    toggle = (
        f"<a href='/admin/evidence{f'?theme={esc(theme)}' if theme else ''}'>Hide archived</a>"
        if show_archived
        else f"<a href='/admin/evidence?archived=1{f'&theme={esc(theme)}' if theme else ''}'>"
        "Show archived</a>"
    )
    clear = f"<a href='/admin/evidence{query.replace('&', '?')}'>All themes</a>" if theme else ""
    n_s, n_f = len(everything["sources"]), len(everything["findings"])
    heading = f"""<p class="crumbs"><a href="/admin">← All dashboards</a></p>
<div class="page-head"><div><h1>Evidence</h1>
<p class="sub">What your assistant found in desk research: {_plural(n_s, "source")},
{_plural(n_f, "finding")}. Each finding quotes its source, and its figures must be the
quote's. Your assistant adds and edits these; archive what shouldn't be cited.</p>
</div></div>"""
    filters = f"<div class='meta filters'>{chips}{clear}<span class='sep'>·</span>{toggle}</div>"
    body = f"""{_messages(error, notice)}
{filters if n_f or n_s else ""}
{cards}"""
    return page(
        "Evidence", body, 400 if error else 200, account=_bar(owner), heading=heading, wide=True
    )


async def _evidence_form(request: Request, apply) -> Response:
    form = await request.form()
    if not _csrf_ok(request, str(form.get("csrf", ""))):
        return await evidence_page(request, error="This form expired. Try again.")
    kind, key = str(form.get("kind", "")), str(form.get("key", ""))
    if kind not in ("source", "finding"):
        return await evidence_page(request, error="Choose a source or a finding.")
    try:
        async with db.session() as s:
            owner = await _owner(request, s)
            result = await apply(s, owner, kind, key, form)
    except _NotSignedIn:
        return _to_login()
    except evidence.EvidenceProblem as exc:
        return await evidence_page(request, error=str(exc))
    request.session[FLASH] = result
    back = "/admin/evidence?archived=1" if form.get("archived") == "1" else "/admin/evidence"
    return RedirectResponse(back, status_code=303, headers=PAGE_HEADERS)


async def evidence_archive(request: Request) -> Response:
    async def apply(s, owner, kind, key, form) -> str:
        archived = str(form.get("archived", "1")) == "1"
        keys = {"sources": [key]} if kind == "source" else {"findings": [key]}
        await evidence.set_archived(
            s, owner.id, keys.get("sources"), keys.get("findings"), archived
        )
        if archived:
            return f"Archived {key}: it can't be cited in new texts. Restore it any time."
        return f"Restored {key}."

    return await _evidence_form(request, apply)


async def evidence_delete(request: Request) -> Response:
    async def apply(s, owner, kind, key, form) -> str:
        if kind == "source":
            n = await evidence.delete_source(s, owner.id, key)
            return f"Deleted {key}" + (f" and its {_plural(n, 'finding')}." if n else ".")
        await evidence.delete_finding(s, owner.id, key)
        return f"Deleted {key}."

    return await _evidence_form(request, apply)


async def publish_narrative(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        widget = str(form.get("widget", ""))
        try:
            revision = int(str(form.get("revision", "")))
            await publishing.publish(s, d, [widget], revision, "admin")
        except ValueError:
            raise settings.SettingProblem("Reload the page and try again.") from None
        except publishing.PublishProblem as exc:
            raise settings.SettingProblem(" ".join([str(exc), *exc.problems])) from None
        except views.NotReady as exc:
            raise settings.SettingProblem(str(exc)) from None
        return f"Published {widget}: viewers see it now."

    return await _dashboard_form(request, apply)


async def withdraw_narrative(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        widget = str(form.get("widget", ""))
        try:
            await publishing.withdraw(s, d, [widget])
        except publishing.PublishProblem as exc:
            raise settings.SettingProblem(str(exc)) from None
        return f"Withdrew {widget}: viewers no longer see it. Its draft is still in the layout."

    return await _dashboard_form(request, apply)


async def hide_stale_narratives(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        hide = form.get("hide") == "1"
        d.settings = {**(d.settings or {}), "hide_stale_narratives": hide}
        await publishing.announce(s, d)
        return (
            "Published texts that need review are hidden from viewers."
            if hide
            else "Published texts that need review are shown, with a note."
        )

    return await _dashboard_form(request, apply)
