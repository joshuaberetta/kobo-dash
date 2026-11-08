"""The admin pages for uploaded tables (tables.py): the library card on the home page,
a table's page (its columns' kinds and labels, its first rows, replace and delete),
and adding a table to a dashboard. Server-rendered, no scripts, as the rest of admin."""

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from kobo_dash import admin, dashboards, db, settings, tables
from kobo_dash import spec as specs
from kobo_dash.pages import PAGE_HEADERS, esc, page

KIND_LABELS = {
    "text": "Text",
    "number": "Number",
    "date": "Date",
    "select_one": "Categories",
    "select_multiple": "Several categories",
    "geo": "Map point",
}


def card(found: list, csrf: str) -> str:
    """The home page's Tables card: the library and an upload form."""
    items = "".join(
        f"<li><div><b><a href='/admin/tables/{esc(t.key)}'>{esc(t.name)}</a></b> "
        f"<span class='hint'>{esc(t.key)} · {t.row_count} rows · {len(t.columns)} columns · "
        f"version {t.version}</span></div></li>"
        for t in found
    )
    listing = (
        f"<ul class='rows'>{items}</ul>"
        if items
        else "<p class='hint'>None yet. A table can be a beneficiary list, targets per "
        "district, or an export from another server: a dashboard reads it like a project, "
        "and can join it to one by a shared id.</p>"
    )
    return f"""<section class="card" id="tables">
<h2>Tables</h2>
{listing}
<form method="post" action="/admin/tables" enctype="multipart/form-data">
  <input type="hidden" name="csrf" value="{csrf}">
  <div class="grid2">
    <div><label for="tkey">Key</label>
    <input id="tkey" name="key" type="text" required pattern="[a-z][a-z0-9_]{{0,39}}"
           placeholder="targets"></div>
    <div><label for="tname">Name</label>
    <input id="tname" name="name" type="text" maxlength="200"
           placeholder="Targets per district"></div>
  </div>
  <label for="tfile">CSV file (UTF-8; comma, semicolon or tab separated)</label>
  <input id="tfile" name="file" type="file" accept=".csv,.tsv,.txt,text/csv" required>
  <div class="hint">Up to {tables.MAX_BYTES // 1_000_000} MB, {tables.MAX_ROWS:,} rows and
  {tables.MAX_COLUMNS} columns, with a header row. Uploading again with the same key replaces
  the rows and keeps the column settings; open dashboards update.</div>
  <div class="form-actions"><button class="btn primary" type="submit">Upload</button></div>
</form>
</section>"""


async def upload(request: Request) -> Response:
    form = await request.form(max_part_size=tables.MAX_BYTES + 1)
    if not admin._csrf_ok(request, str(form.get("csrf", ""))):
        return await admin.home(request, error="This form expired. Try again.")
    file = form.get("file")
    key = str(form.get("key", "")).strip()
    try:
        if file is None or isinstance(file, str):
            raise tables.TableProblem("Choose a CSV file.")
        raw = await file.read(tables.MAX_BYTES + 1)
        columns, data = tables.parse(raw)
        async with db.session() as s:
            owner = await admin._owner(request, s)
            t = await tables.put(
                s, owner, key, str(form.get("name", "")).strip()[:200], columns, data
            )
            done = (
                f"Saved {t.name}: {t.row_count} rows, version {t.version}. "
                "Check each column's kind."
            )
    except admin._NotSignedIn:
        return admin._to_login()
    except tables.TableProblem as exc:
        return await admin.home(request, error=str(exc))
    request.session[admin.FLASH] = done
    return RedirectResponse(f"/admin/tables/{key}", status_code=303, headers=PAGE_HEADERS)


def _column_row(c: dict, n: int) -> str:
    kinds = "".join(
        f"<option value='{k}'{' selected' if c['kind'] == k else ''}>{v}</option>"
        for k, v in KIND_LABELS.items()
    )
    formats = "<option value=''>ISO (2026-03-01)</option>" + "".join(
        f"<option{' selected' if c.get('format') == f else ''}>{f}</option>"
        for f in specs.DATE_FORMATS
        if f != "yyyy-mm-dd"
    )
    # A date format only means something for a date column.
    date = (
        f"<select name='format_{n}' aria-label='Date format of {esc(c['id'])}'>{formats}</select>"
        if c["kind"] == "date"
        else f"<input type='hidden' name='format_{n}' value=''><span class='hint'>—</span>"
    )
    choices = c.get("choices") or {}
    shown = ", ".join(list(choices)[:8]) + (" …" if len(choices) > 8 else "")
    return f"""<tr><td><code>{esc(c["id"])}</code></td>
<td><input type="text" name="label_{n}" value="{esc(c.get("label") or "")}" maxlength="200"
     aria-label="Label of {esc(c["id"])}">
<input type="hidden" name="id_{n}" value="{esc(c["id"])}"></td>
<td><select name="kind_{n}" aria-label="Kind of {esc(c["id"])}">{kinds}</select></td>
<td>{date}</td>
<td class="hint">{esc(shown)}</td></tr>"""


async def show(request: Request, *, error: str = "") -> Response:
    notice = str(request.session.pop(admin.FLASH, ""))
    key = request.path_params["key"]
    try:
        async with db.session() as s:
            owner = await admin._owner(request, s)
            t = await tables.get(s, owner.id, key)
            first = [r for _, r in (await tables.rows(s, t))[:10]]
            using = await tables.readers(s, t)
    except admin._NotSignedIn:
        return admin._to_login()
    except tables.TableProblem:
        return page("Not found", "<p>No such table of yours.</p>", 404)
    csrf = esc(admin._csrf(request))
    h = admin._hidden(csrf)
    a = f"/admin/tables/{esc(t.key)}"
    columns = "".join(_column_row(c, n) for n, c in enumerate(t.columns))
    head = "".join(f"<th>{esc(c.get('label') or c['id'])}</th>" for c in t.columns)
    body_rows = "".join(
        "<tr>" + "".join(f"<td>{esc(str(r.get(c['id'], '')))}</td>" for c in t.columns) + "</tr>"
        for r in first
    )
    read_by = (
        "Read by " + ", ".join(esc(x) for x in using) + "."
        if using
        else "No dashboard reads it yet: add it in a dashboard's settings, under Projects."
    )
    body = f"""
{admin._messages(error, notice)}
<p class="crumbs"><a href="/admin#tables">← All tables</a></p>
<section class="card">
<h2>Columns</h2>
<p class="hint">Kinds were worked out from the values; change any that is wrong. Categories
are for a few repeated values (a district, yes or no); dates written another way than ISO
need their format. {read_by}</p>
<form method="post" action="{a}/columns">{h}
  <div class="table-scroll"><table class="grid">
  <thead><tr><th>Column</th><th>Label</th><th>Kind</th><th>Date format</th>
  <th>Values</th></tr></thead>
  <tbody>{columns}</tbody></table></div>
  <input type="hidden" name="count" value="{len(t.columns)}">
  <div class="form-actions"><button class="btn primary" type="submit">Save columns</button></div>
</form>
</section>
<section class="card">
<h2>First rows</h2>
<div class="table-scroll"><table class="grid"><thead><tr>{head}</tr></thead>
<tbody>{body_rows}</tbody></table></div>
<p class="hint">{t.row_count} rows in all, as uploaded. These values reach viewers only
through the widgets that use them; the settings page lists any shown as written.</p>
</section>
<section class="card">
<h2>Replace the rows</h2>
<form method="post" action="/admin/tables" enctype="multipart/form-data">{h}
  <input type="hidden" name="key" value="{esc(t.key)}">
  <input type="hidden" name="name" value="{esc(t.name)}">
  <label for="tfile">A new CSV file</label>
  <input id="tfile" name="file" type="file" accept=".csv,.tsv,.txt,text/csv" required>
  <div class="form-actions"><button class="btn" type="submit">Upload</button></div>
</form>
</section>
<section class="card card-danger">
<h2>Delete</h2>
<form method="post" action="{a}/delete" class="danger-row">{h}
  <button class="btn danger" type="submit">Delete this table</button>
  <span class="hint">Only once no dashboard reads it.</span>
</form>
</section>"""
    heading = f"""<div class="page-head"><div><h1>{esc(t.name)}</h1>
<p class="sub">Table {esc(t.key)} · {t.row_count} rows · version {t.version}</p></div></div>"""
    return page(t.name, body, 400 if error else 200, account=admin._bar(owner), heading=heading)


async def set_columns(request: Request) -> Response:
    form = await request.form()
    if not admin._csrf_ok(request, str(form.get("csrf", ""))):
        return await show(request, error="This form expired. Try again.")
    try:
        count = int(str(form.get("count", "0")))
    except ValueError:
        count = 0
    changes = []
    for n in range(min(count, tables.MAX_COLUMNS)):
        change = {
            "id": str(form.get(f"id_{n}", "")),
            "label": str(form.get(f"label_{n}", "")).strip(),
            "kind": str(form.get(f"kind_{n}", "")),
        }
        change["format"] = str(form.get(f"format_{n}", "")) or None
        changes.append(change)
    try:
        async with db.session() as s:
            owner = await admin._owner(request, s)
            t = await tables.get(s, owner.id, request.path_params["key"])
            await tables.set_columns(s, t, changes)
    except admin._NotSignedIn:
        return admin._to_login()
    except tables.TableProblem as exc:
        return await show(request, error=str(exc))
    request.session[admin.FLASH] = "Saved the columns. Open dashboards update."
    return RedirectResponse(
        f"/admin/tables/{request.path_params['key']}", status_code=303, headers=PAGE_HEADERS
    )


async def delete(request: Request) -> Response:
    form = await request.form()
    if not admin._csrf_ok(request, str(form.get("csrf", ""))):
        return await show(request, error="This form expired. Try again.")
    try:
        async with db.session() as s:
            owner = await admin._owner(request, s)
            t = await tables.get(s, owner.id, request.path_params["key"])
            name = t.name
            await tables.remove(s, t)
    except admin._NotSignedIn:
        return admin._to_login()
    except tables.TableProblem as exc:
        return await show(request, error=str(exc))
    request.session[admin.FLASH] = f"Deleted the table {name}."
    return RedirectResponse("/admin", status_code=303, headers=PAGE_HEADERS)


def add_form(found: list, d, h: str, a: str) -> str:
    """A dashboard's "Add a table" form, under Projects."""
    have = {x.table_id for x in d.sources}
    options = "".join(
        f"<option value='{esc(t.key)}'>{esc(t.name)} ({esc(t.key)})</option>"
        for t in found
        if t.id not in have
    )
    if not options:
        if found:
            return ""  # every table of the library is already here
        return (
            "<p class='hint'>To read a table here, upload it first under "
            "<a href='/admin#tables'>Tables</a>.</p>"
        )
    return f"""<form method="post" action="{a}/sources/table" class="field-row">{h}
  <label class="sr" for="addtable">Table</label>
  <select id="addtable" name="table">{options}</select>
  <input name="alias" required pattern="[a-z][a-z0-9_]{{0,39}}" placeholder="alias, e.g. targets"
         aria-label="Alias">
  <button class="btn" type="submit">Add a table</button>
</form>"""


async def add_to_dashboard(request: Request) -> Response:
    async def apply(s, d, p, form) -> str:
        owner = await admin._owner(request, s)
        alias = str(form.get("alias", "")).strip()
        try:
            await dashboards.add_table(s, d, owner, str(form.get("table", "")), alias)
        except dashboards.InvalidRequest as exc:
            raise settings.SettingProblem(str(exc)) from None
        return f"The dashboard now reads the table as {alias}."

    return await admin._dashboard_form(request, apply)
