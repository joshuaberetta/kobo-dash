"""The admin page's EspoCRM card (espo.py, plans/espo-source-plan.md): the owner's
connections, with their status, and the form that adds one, checks it again or removes
it. The key is entered here only, never through kobo-mcp. Server-rendered, no scripts."""

from datetime import UTC, datetime

from starlette.requests import Request
from starlette.responses import Response

from kobo_dash import admin, db, espo, feeds
from kobo_dash.pages import esc

STATUS = {espo.OK: "Working", espo.KEY_REFUSED: "Key refused", espo.UNREACHABLE: "Unreachable"}
FEED_STATUS = {
    feeds.OK: "Up to date",
    feeds.WAITING: "Waiting",
    feeds.KEY_REFUSED: "Key refused",
    feeds.NO_ACCESS: "No access",
    feeds.FAILING: "EspoCRM unreachable",
    feeds.TOO_LARGE: "Too large",
    feeds.NO_CONNECTION: "No connection",
}


def _feed(f) -> str:
    when = admin._when(f.last_success) if f.last_success else "never"
    problem = f" <span class='error'>{esc(f.last_error)}</span>" if f.last_error else ""
    return (
        f"<li><a href='/admin/tables/{esc(f.table.key)}'>{esc(f.table.key)}</a> "
        f"<span class='hint'>{esc(f.entity)} · {len(f.fields)} fields · {f.table.row_count} rows · "
        f"{esc(FEED_STATUS.get(f.status, f.status))} · read {esc(when)}</span>{problem}</li>"
    )


def _item(c, h: str, its: list) -> str:
    state = esc(STATUS.get(c.status, c.status))
    problem = f"<p class='error'>{esc(c.last_error)}</p>" if c.last_error else ""
    listed = (
        f"<ul class='rows'>{''.join(_feed(f) for f in its)}</ul>"
        if its
        else "<p class='hint'>No feeds yet: your assistant makes them with kobo-mcp.</p>"
    )
    return f"""<li><div><b>{esc(c.name)}</b>
<span class='hint'>{esc(c.base_url)} · API user {esc(c.api_user)} · {state}</span>
{problem}{listed}</div>
<form method="post" action="/admin/espo">{h}
<input type="hidden" name="name" value="{esc(c.name)}">
<button class="btn" type="submit" name="action" value="check">Check again</button>
<button class="btn danger" type="submit" name="action" value="remove">Remove</button></form></li>"""


def card(found: list, feeds_: list, csrf: str) -> str:
    """The home page's EspoCRM card: each connection with its feeds."""
    h = f"<input type='hidden' name='csrf' value='{csrf}'>"
    items = "".join(_item(c, h, [f for f in feeds_ if f.connection_id == c.id]) for c in found)
    listing = (
        f"<ul class='rows'>{items}</ul>"
        if items
        else "<p class='hint'>None yet. A connection reads an EspoCRM's records (sites, "
        "activities, organisations) for dashboards, through an API user whose role decides "
        "what they can show.</p>"
    )
    return f"""<section class="card" id="espo">
<h2>EspoCRM</h2>
{listing}
<form method="post" action="/admin/espo">
  {h}
  <div class="grid2">
    <div><label for="ename">Name</label>
    <input id="ename" name="name" type="text" required maxlength="60"
           placeholder="Hurricane Melissa ETC"></div>
    <div><label for="eurl">EspoCRM address</label>
    <input id="eurl" name="url" type="url" required placeholder="https://espo.example.org"></div>
  </div>
  <label for="ekey">The API user's key</label>
  <div class="field-row">
    <input id="ekey" name="key" type="password" autocomplete="off" spellcheck="false"
           maxlength="{espo.MAX_KEY}" required>
    <button class="btn primary" type="submit" name="action" value="save">Save</button>
  </div>
  <div class="hint">In EspoCRM, open the API user your assistant made for this dashboard
  (Administration → API users) and copy its API key. Not an administrator's key: the API
  user's role is what the dashboards can show. Stored encrypted; saving again with the same
  name replaces it.</div>
</form>
</section>"""


async def action(request: Request) -> Response:
    form = await request.form()
    if not admin._csrf_ok(request, str(form.get("csrf", ""))):
        return await admin.home(request, error="This form expired. Try again.")
    name = str(form.get("name", "")).strip()
    what = form.get("action")
    try:
        async with db.session() as s:
            owner = await admin._owner(request, s)
            if what == "save":
                conn = await espo.save(
                    s, owner, name, str(form.get("url", "")), str(form.get("key", ""))
                )
                notice = f"Saved {conn.name}: EspoCRM's API user {conn.api_user}."
            elif what == "check":
                conn = await espo.get(s, owner.id, name)
                use = espo.usable(conn)
                if use is None:
                    raise espo.EspoProblem(conn.last_error or "Add the key again.")
                try:
                    await espo.check(conn.base_url, use.key)
                    conn.status, conn.last_error = espo.OK, None
                    notice = f"{conn.name} works."
                except espo.EspoProblem as exc:
                    conn.status, conn.last_error = espo.KEY_REFUSED, str(exc)
                    notice = ""
                conn.checked_at = datetime.now(UTC)
                if not notice:
                    await s.commit()
                    raise espo.EspoProblem(conn.last_error)
            elif what == "remove":
                await espo.remove(s, await espo.get(s, owner.id, name))
                notice = f"Removed {name}. Its feeds stop updating; their tables stay."
            else:
                raise espo.EspoProblem("Choose save, check or remove.")
    except admin._NotSignedIn:
        return admin._to_login()
    except espo.EspoProblem as exc:
        return await admin.home(request, error=str(exc))
    return await admin.home(request, notice=notice)
