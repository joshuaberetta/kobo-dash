"""The owner's admin pages. Step 1 lists dashboards; settings come in step 5."""

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from kobo_dash import dashboards, db, owners
from kobo_dash.login import owner_id
from kobo_dash.pages import PAGE_HEADERS, esc, page


async def home(request: Request) -> Response:
    oid = owner_id(request)
    if oid is None:
        return RedirectResponse("/auth/login", status_code=303, headers=PAGE_HEADERS)
    async with db.session() as s:
        owner = await owners.by_id(s, oid)
        if owner is None:
            request.session.clear()
            return RedirectResponse("/auth/login", status_code=303, headers=PAGE_HEADERS)
        items = await dashboards.for_owner(s, owner.id)
    rows = "".join(
        f"<li><b>{esc(d.title)}</b> <span class='hint'>project {esc(d.asset_uid)} · "
        f"{esc(d.access)}</span></li>"
        for d in items
    )
    listing = (
        f"<ul>{rows}</ul>"
        if rows
        else "<p>None yet. Ask your AI assistant to make one with the KoboToolbox connector.</p>"
    )
    body = f"""
<p>Signed in as <b>{esc(owner.username)}</b> on {esc(owner.server)}.</p>
<form method="post" action="/auth/logout"><button type="submit">Sign out</button></form>
<h2>Your dashboards</h2>
{listing}"""
    return page("Dashboards", body)


async def landing(request: Request) -> Response:
    body = """
<p>Live dashboards from your KoboToolbox projects, designed through the KoboToolbox MCP
connector and refreshed from Kobo by themselves.</p>
<p><a href="/admin">Sign in as a project owner</a></p>"""
    return page("KoboToolbox Dashboards", body)
