"""Tables the owner uploads (plans/datasets-plan.md, "Uploaded tables"): a library per
owner, which any of their dashboards can read as a source, like a project.

A CSV or TSV file (UTF-8, BOM or not; the separator sniffed among `,`, `;` and tab,
so a Kobo export works) becomes columns with safe ids, the header kept as the label,
and a kind inferred from the values, which the owner can change. The rows are kept
as written; they are read typed by kind (`typed`), with `_id` as the row number, so
datasets treat them as they do submissions. Agents can put small tables through the
API (`MAX_AGENT_ROWS`). A new upload replaces the rows in one transaction and bumps
the version, which open pages hear on `dash_updates` as `table:<id>:<version>`.
"""

import csv
import io
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import datasets, engine
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.models import Dashboard, DashboardSource, Owner, Table, TableRow

MAX_BYTES = 10_000_000
MAX_ROWS = 50_000
MAX_COLUMNS = 200
MAX_AGENT_ROWS = 5_000
MAX_VALUE = 2_000
MAX_CHOICES = 50
CHANNEL = "dash_updates"  # poller.CHANNEL: open pages refetch on it
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
COLUMN = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
KINDS = {
    "text": forms.TEXT,
    "number": forms.NUMBER,
    "date": forms.DATE,
    "select_one": forms.SELECT_ONE,
    # Space-separated choice names, as Kobo writes select_multiple answers
    "select_multiple": forms.SELECT_MULTIPLE,
    # "lat lon" (and Kobo's altitude and accuracy after them), as a geopoint answer
    "geo": forms.GEO,
}
_CHOICE_KINDS = ("select_one", "select_multiple")
_SEPARATORS = (",", ";", "\t")
_BATCH = 1000


class TableProblem(Exception):
    """A table that can't be used; the message is safe to show."""


# -- reading a file ------------------------------------------------------------------


def decode(raw: bytes) -> str:
    if raw.startswith(b"PK\x03\x04"):
        raise TableProblem("Excel files aren't supported yet: save it as “CSV UTF-8” first.")
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    if b"\x00" in raw:
        raise TableProblem("This isn't a CSV file in UTF-8: save it as “CSV UTF-8” first.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise TableProblem(
            "This file isn't UTF-8 text (it may be in a Windows encoding): save it as "
            "“CSV UTF-8” and upload it again."
        ) from None


def _separator(text: str) -> str:
    """The one of , ; and tab that splits the header into the most columns."""
    first = text.split("\n", 1)[0]
    widths = {sep: len(next(csv.reader([first], delimiter=sep), [])) for sep in _SEPARATORS}
    return max(_SEPARATORS, key=lambda sep: (widths[sep], -_SEPARATORS.index(sep)))


def column_id(header: str) -> str:
    """`Household ID` -> `household_id`; `_submission_time` -> `submission_time`."""
    out = re.sub(r"[^a-z0-9]+", "_", header.strip().lower()).strip("_")
    if out and out[0].isdigit():
        out = f"c_{out}"
    return out[:60]


def parse(raw: bytes) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """A CSV or TSV file's columns (inferred) and rows (values as written)."""
    if len(raw) > MAX_BYTES:
        raise TableProblem(f"The file must be under {MAX_BYTES // 1_000_000} MB.")
    text_ = decode(raw)
    if not text_.strip():
        raise TableProblem("The file is empty.")
    reader = csv.reader(io.StringIO(text_), delimiter=_separator(text_))
    try:
        header = [h.strip() for h in next(reader)]
    except csv.Error as exc:
        raise TableProblem(f"The file couldn't be read as CSV: {exc}.") from None
    if len(header) > MAX_COLUMNS:
        raise TableProblem(f"At most {MAX_COLUMNS} columns; this file has {len(header)}.")
    ids: dict[str, str] = {}
    for n, h in enumerate(header, 1):
        if not h:
            raise TableProblem(f"Column {n} has no header; every column needs one.")
        cid = column_id(h)
        if not cid:
            raise TableProblem(f"The header {h!r} has no letters or digits.")
        if cid in ids:
            raise TableProblem(f"The headers {ids[cid]!r} and {h!r} are the same column name.")
        ids[cid] = h
    names = list(ids)
    rows = []
    try:
        for line, record in enumerate(reader, 2):
            if not any(v.strip() for v in record):
                continue
            if len(record) > len(names):
                raise TableProblem(f"Row {line} has more values than there are headers.")
            if len(rows) >= MAX_ROWS:
                raise TableProblem(f"At most {MAX_ROWS} rows per table.")
            rows.append(
                {c: v.strip()[:MAX_VALUE] for c, v in zip(names, record, strict=False) if v.strip()}
            )
    except csv.Error as exc:
        raise TableProblem(f"The file couldn't be read as CSV: {exc}.") from None
    return infer([(c, ids[c]) for c in names], rows), rows


# -- kinds -------------------------------------------------------------------------


def _numeric(value: str) -> bool:
    # Leading zeros ("007") mean an id or a code, not a number.
    if len(value) > 1 and value[0] == "0" and value[1] != ".":
        return False
    return engine.number(value) is not None


def _date_format(values: list[str]) -> str | None | bool:
    """None: ISO; a format name; False: not dates."""
    if all(len(v) >= 10 and engine.day(v) is not None for v in values):
        return None
    for fmt in specs.DATE_FORMATS:
        if all(datasets._parse_date(v, fmt) for v in values):
            return fmt
    return False


def _geo(value: str) -> bool:
    parts = value.split()
    return (
        2 <= len(parts) <= 4
        and all(engine.number(x) is not None for x in parts)
        and bool(engine.point(value))
    )


def _seen(kind: str, values: list[str]) -> list[str]:
    """The choice names in a column's values: each value, or each of a select_multiple's."""
    if kind == "select_multiple":
        return sorted({n for v in values for n in engine.names(v)})
    return sorted(set(values))


def infer(headers: list[tuple[str, str]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each column's kind from its values: number if all are, geo if all are geopoints
    ("lat lon", up to Kobo's four numbers), date if all are ISO or fit one format,
    select_one if at most 50 distinct values repeat, text otherwise. select_multiple is
    never inferred (a space can be part of a name): the owner or the agent says so."""
    out = []
    for cid, label in headers:
        values = [str(r[cid]) for r in rows if cid in r]
        col: dict[str, Any] = {"id": cid, "label": label, "kind": "text"}
        if values and all(_numeric(v) for v in values):
            col["kind"] = "number"
        elif values and all(_geo(v) for v in values):
            col["kind"] = "geo"
        elif values and (fmt := _date_format(values)) is not False:
            col["kind"] = "date"
            if fmt:
                col["format"] = fmt
        else:
            distinct = sorted(set(values))
            if values and len(distinct) <= MAX_CHOICES and len(distinct) < len(values):
                col["kind"] = "select_one"
                col["choices"] = {v: v for v in distinct}
        out.append(col)
    return out


def merge(before: list[dict[str, Any]], now: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A new upload's columns, keeping what the owner set on the ones it had: kind,
    label, date format and choice labels."""
    old = {c["id"]: c for c in before}
    out = []
    for c in now:
        if c["id"] not in old:
            out.append(c)
            continue
        kept = {
            **c,
            **{k: old[c["id"]][k] for k in ("kind", "label", "format") if k in old[c["id"]]},
        }
        if kept["kind"] in _CHOICE_KINDS:
            labels = old[c["id"]].get("choices") or {}
            kept["choices"] = {k: labels.get(k, v) for k, v in (c.get("choices") or {}).items()}
            kept["choices"].update({k: v for k, v in labels.items() if k not in kept["choices"]})
        elif "format" in kept and kept["kind"] != "date":
            kept.pop("format")
        out.append(kept)
    return out


def form(table: Table) -> forms.Form:
    """The table's columns as questions, for datasets and the engine."""
    questions = {}
    for c in table.columns:
        kind = KINDS[c["kind"]]
        questions[c["id"]] = forms.Question(
            c["id"],
            c["kind"],
            kind,
            c.get("label") or c["id"],
            choices=dict(c.get("choices") or {}) if c["kind"] in _CHOICE_KINDS else {},
            origin="table",
        )
    return forms.Form(None, [None], questions)


def typed(table: Table, raw: list[tuple[int, dict[str, Any]]]) -> list[engine.Row]:
    """Rows read by their columns' kinds; a value that doesn't fit is left out. `_id`
    is the row's number, so datasets give each row a `_row` as they do submissions."""
    kinds = {c["id"]: (c["kind"], c.get("format")) for c in table.columns}
    out = []
    for n, r in raw:
        row: dict[str, Any] = {"_id": n}
        for cid, value in r.items():
            kind, fmt = kinds.get(cid, ("text", None))
            if kind == "number":
                num = engine.number(value)
                v: Any = None if num is None else (int(num) if num.is_integer() else num)
            elif kind == "date":
                v = datasets._parse_date(str(value), fmt)
            elif kind == "geo":
                v = str(value).strip() if engine.point(str(value)) else None
            elif kind == "select_multiple":
                v = " ".join(engine.names(str(value))) or None
            else:
                v = str(value)
            if v is not None:
                row[cid] = v
        out.append(row)
    return out


# -- the library -----------------------------------------------------------------------


async def library(s: AsyncSession, owner_id: int) -> list[Table]:
    return list(
        await s.scalars(select(Table).where(Table.owner_id == owner_id).order_by(Table.key))
    )


async def get(s: AsyncSession, owner_id: int, key: str) -> Table:
    t = await s.scalar(select(Table).where(Table.owner_id == owner_id, Table.key == key))
    if t is None:
        raise TableProblem(f"You have no table {key!r}.")
    return t


async def rows(s: AsyncSession, t: Table) -> list[tuple[int, dict[str, Any]]]:
    found = await s.execute(
        select(TableRow.n, TableRow.data).where(TableRow.table_id == t.id).order_by(TableRow.n)
    )
    return [(n, data) for n, data in found]


async def readers(s: AsyncSession, t: Table) -> list[str]:
    """The titles of the dashboards reading the table."""
    found = await s.scalars(
        select(Dashboard.title)
        .join(DashboardSource, DashboardSource.dashboard_id == Dashboard.id)
        .where(DashboardSource.table_id == t.id)
        .order_by(Dashboard.title)
    )
    return list(found)


async def _notify(s: AsyncSession, t: Table) -> None:
    await s.execute(
        text("SELECT pg_notify(:c, :m)"), {"c": CHANNEL, "m": f"table:{t.id}:{t.version}"}
    )


async def put(
    s: AsyncSession,
    owner: Owner,
    key: str,
    name: str,
    columns: list[dict[str, Any]],
    data: list[dict[str, Any]],
    source: str = "upload",
) -> Table:
    """Create the table, or replace its rows (a new version), keeping the columns the
    owner set before. A feed's table (source espo) is replaced only by its feed."""
    if not KEY.match(key):
        raise TableProblem("A table's key is lower-case letters, digits and _ (e.g. targets).")
    t = await s.scalar(
        select(Table).where(Table.owner_id == owner.id, Table.key == key).with_for_update()
    )
    if t is not None and (t.source == "espo") != (source == "espo"):
        raise TableProblem(
            f"{key} is an EspoCRM feed's table: it changes with EspoCRM. Use another key."
            if t.source == "espo"
            else f"There is a table {key} already: an EspoCRM feed needs a key of its own."
        )
    if t is None:
        t = Table(
            owner_id=owner.id, key=key, name=name or key, columns=columns, version=1, source=source
        )
        s.add(t)
    else:
        t.columns = merge(t.columns, columns)
        t.name = name or t.name
        t.version += 1
        t.updated_at = datetime.now(UTC)
        await s.execute(delete(TableRow).where(TableRow.table_id == t.id))
    t.row_count = len(data)
    await s.flush()
    for start in range(0, len(data), _BATCH):
        batch = data[start : start + _BATCH]
        await s.execute(
            insert(TableRow).values(
                [{"table_id": t.id, "n": start + i + 1, "data": r} for i, r in enumerate(batch)]
            )
        )
    await _notify(s, t)
    return t


def declared(columns: Any, data: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """An agent's table, {columns: [{id, label?, kind?, format?, choices?}], rows: [[...]]
    or [{id: value}]}, checked; kinds not given are inferred."""
    if not isinstance(columns, list) or not columns or len(columns) > MAX_COLUMNS:
        raise TableProblem(f"columns is a list of 1 to {MAX_COLUMNS} columns.")
    if not isinstance(data, list) or len(data) > MAX_AGENT_ROWS:
        raise TableProblem(
            f"rows is a list of at most {MAX_AGENT_ROWS} rows; upload larger tables in the "
            "admin page."
        )
    cols = []
    for c in columns:
        c = {"id": c} if isinstance(c, str) else c
        if not isinstance(c, dict) or not COLUMN.match(str(c.get("id", ""))):
            raise TableProblem(
                f"Each column has an id of lower-case letters, digits and _ ({c!r})."
            )
        if c.get("kind") is not None and c["kind"] not in KINDS:
            raise TableProblem(f"Column {c['id']}: kind is one of {sorted(KINDS)}.")
        cols.append(c)
    ids = [c["id"] for c in cols]
    if len(set(ids)) != len(ids):
        raise TableProblem("Column ids must be unique.")
    out = []
    for n, r in enumerate(data, 1):
        if isinstance(r, list):
            if len(r) > len(ids):
                raise TableProblem(f"Row {n} has more values than columns.")
            r = dict(zip(ids, r, strict=False))
        if not isinstance(r, dict) or set(r) - set(ids):
            raise TableProblem(f"Row {n} is a list of values or an object of the columns.")
        out.append({k: str(v)[:MAX_VALUE] for k, v in r.items() if engine.answered(v)})
    guessed = {c["id"]: c for c in infer([(c["id"], c.get("label") or c["id"]) for c in cols], out)}
    final = []
    for c in cols:
        g = guessed[c["id"]]
        kind = c.get("kind") or g["kind"]
        col = {"id": c["id"], "label": c.get("label") or c["id"], "kind": kind}
        if kind == "date" and (c.get("format") or g.get("format")):
            col["format"] = c.get("format") or g.get("format")
        if kind in _CHOICE_KINDS:
            seen = _seen(kind, [str(r[c["id"]]) for r in out if c["id"] in r])
            col["choices"] = {**{v: v for v in seen}, **(c.get("choices") or {})}
        final.append(col)
    return final, out


async def set_columns(s: AsyncSession, t: Table, changes: Any) -> Table:
    """Change columns' labels, kinds, date formats or choice labels: [{id, label?,
    kind?, format?, choices?}]. A new version, as the rows read differently."""
    if not isinstance(changes, list) or not changes:
        raise TableProblem("Send a list of column changes, [{id, kind?, label?, ...}].")
    by_id = {c["id"]: dict(c) for c in t.columns}
    raw = None
    for ch in changes:
        if not isinstance(ch, dict) or ch.get("id") not in by_id:
            raise TableProblem(
                f"There is no column {ch.get('id') if isinstance(ch, dict) else ch!r}."
            )
        col = by_id[ch["id"]]
        if "label" in ch:
            col["label"] = str(ch["label"])[:200] or col["id"]
        if "kind" in ch:
            if ch["kind"] not in KINDS:
                raise TableProblem(f"Column {col['id']}: kind is one of {sorted(KINDS)}.")
            col["kind"] = ch["kind"]
            if col["kind"] in _CHOICE_KINDS and not col.get("choices"):
                raw = raw if raw is not None else await rows(s, t)
                seen = _seen(col["kind"], [str(r[col["id"]]) for _, r in raw if col["id"] in r])
                col["choices"] = {v: v for v in seen[:500]}
        if "format" in ch:
            if ch["format"] is not None and ch["format"] not in specs.DATE_FORMATS:
                raise TableProblem(f"format is one of {list(specs.DATE_FORMATS)}.")
            col["format"] = ch["format"]
            if col["format"] is None:
                col.pop("format")
        if "choices" in ch:
            if not isinstance(ch["choices"], dict):
                raise TableProblem("choices is {value: label}.")
            col["choices"] = {
                **(col.get("choices") or {}),
                **{str(k): str(v) for k, v in ch["choices"].items()},
            }
        if col["kind"] not in _CHOICE_KINDS:
            col.pop("choices", None)
        if col["kind"] != "date":
            col.pop("format", None)
    t.columns = [by_id[c["id"]] for c in t.columns]
    t.version += 1
    t.updated_at = datetime.now(UTC)
    await s.flush()
    await _notify(s, t)
    return t


async def remove(s: AsyncSession, t: Table) -> None:
    """Delete a table no dashboard reads."""
    using = await readers(s, t)
    if using:
        raise TableProblem(
            f"Dashboards read this table: {', '.join(using)}. Remove it from them first."
        )
    await s.execute(delete(TableRow).where(TableRow.table_id == t.id))
    await s.delete(t)
    await s.flush()


def summary(t: Table) -> dict[str, Any]:
    return {
        "key": t.key,
        "name": t.name,
        "rows": t.row_count,
        "version": t.version,
        "columns": t.columns,
        "source": t.source,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }
