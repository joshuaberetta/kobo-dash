"""The owner's admin pages: Kobo access (the dashboard account), and each dashboard's data
status with "refresh now". The other settings come in step 5.

Forms carry a CSRF token tied to the session. Pages have no scripts.
"""

import hmac
import secrets
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from kobo_dash import credentials, dashboards, db, owners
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
        f"<li><b>{esc(d.title)}</b> <span class='hint'>project {esc(d.asset_uid)} · "
        f"{esc(d.access)}</span>{_status(p)}"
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


async def landing(request: Request) -> Response:
    body = """
<p>Live dashboards from your KoboToolbox projects, designed through the KoboToolbox MCP
connector and refreshed from Kobo by themselves.</p>
<p><a href="/admin">Sign in as a project owner</a></p>"""
    return page("KoboToolbox Dashboards", body)
