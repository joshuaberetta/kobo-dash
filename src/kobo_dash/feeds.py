"""EspoCRM feeds (plans/espo-source-plan.md, step 3): one entity's records, some of their
fields and a filter, kept as a library table (source espo) that dashboards read like any
table, through a connection's API user (espo.py).

Columns come from EspoCRM's metadata, made again on each change: text, numbers, dates,
enums as categories with EspoCRM's labels, multi-enums as several categories, a link as
its record's name (and `<link>_id`), latitude and longitude as one map point (`location`),
plus `id` and `modified_at`. Files, passwords and JSON are refused.

A poll asks EspoCRM for the records' count and newest change; only when they differ from
the last poll's does it read them all (200 a page, at most tables.MAX_ROWS) and replace the
table's rows: a new version, which open pages follow. So edits, additions and deletions
all show, and an unchanged feed costs one small request.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import db, espo, tables
from kobo_dash.models import EspoFeed, Owner, Table

PAGE = 200  # EspoCRM's most
MIN_REFRESH, MAX_BACKOFF = 60, 6 * 3600
ENTITY = re.compile(r"^[A-Z][A-Za-z0-9]{1,59}$")
FIELD = re.compile(r"^[a-zA-Z][a-zA-Z0-9]{0,59}$")
TEXT = {"varchar", "text", "email", "url", "phone", "wysiwyg", "personName", "number", "barcode"}
NUMBER = {"int", "float", "currency", "autoincrement"}
DATE = {"date", "datetime", "datetimeOptional"}
SEVERAL = {"multiEnum", "array", "checklist"}
WHERE = {
    "equals",
    "notEquals",
    "in",
    "notIn",
    "isTrue",
    "isFalse",
    "after",
    "before",
    "isNull",
    "isNotNull",
}
OK, WAITING, KEY_REFUSED, NO_ACCESS, FAILING, TOO_LARGE, NO_CONNECTION = (
    "ok",
    "waiting",
    "key_refused",
    "no_access",
    "failing",
    "too_large",
    "no_connection",
)


class FeedProblem(espo.EspoProblem):
    """A feed that can't be made or read as asked; the message is safe to show."""


def column_id(attr: str) -> str:
    """An EspoCRM attribute as a table column: peopleReached -> people_reached."""
    cid = re.sub(r"[^a-z0-9_]", "", re.sub(r"(?<!^)(?=[A-Z])", "_", attr).lower())
    return cid if cid[:1].isalpha() else f"f_{cid}"


def plan(
    fields: dict[str, Any], labels: dict[str, dict[str, str]], chosen: list[str]
) -> tuple[list[dict[str, Any]], list[tuple[str, str, str]], list[str]]:
    """(columns, how each is read: (column, kind, attribute), the attributes to select)."""
    cols: list[dict[str, Any]] = [{"id": "id", "label": "EspoCRM id", "kind": "text"}]
    reads: list[tuple[str, str, str]] = [("id", "text", "id")]
    attrs = ["id", "modifiedAt"]
    for f in chosen:
        if not FIELD.match(str(f)) or f not in fields:
            raise FeedProblem(f"There is no field {f!r} (or the API user can't read it).")
        kind, defs = fields[f].get("type"), fields[f]
        label = defs.get("label") or f
        cid = column_id(f)
        if kind in TEXT:
            cols.append({"id": cid, "label": label, "kind": "text"})
        elif kind in NUMBER:
            cols.append({"id": cid, "label": label, "kind": "number"})
        elif kind in DATE:
            cols.append({"id": cid, "label": label, "kind": "date"})
        elif kind == "enum" or kind in SEVERAL:
            names = [o for o in defs.get("options") or [] if o not in (None, "")]
            shown = labels.get(f) or {}
            cols.append(
                {
                    "id": cid,
                    "label": label,
                    "kind": "select_one" if kind == "enum" else "select_multiple",
                    "choices": {str(o): str(shown.get(o) or o) for o in names},
                }
            )
            kind = "enum" if kind == "enum" else "several"
        elif kind == "bool":
            cols.append(
                {
                    "id": cid,
                    "label": label,
                    "kind": "select_one",
                    "choices": {"yes": "Yes", "no": "No"},
                }
            )
        elif kind == "link":
            cols.append({"id": cid, "label": label, "kind": "text"})
            cols.append({"id": f"{cid}_id", "label": f"{label} (id)", "kind": "text"})
            reads.append((f"{cid}_id", "text", f"{f}Id"))
            attrs += [f"{f}Id", f"{f}Name"]
            reads.append((cid, "text", f"{f}Name"))
            continue
        else:
            raise FeedProblem(f"{f} is a {kind} field: a feed can't carry it.")
        reads.append((cid, kind, f))
        attrs.append(f)
    if "latitude" in chosen and "longitude" in chosen:
        cols.append({"id": "location", "label": "Location", "kind": "geo"})
        reads.append(("location", "geo", "latitude longitude"))
    cols.append({"id": "modified_at", "label": "Changed in EspoCRM", "kind": "date"})
    reads.append(("modified_at", "datetime", "modifiedAt"))
    ids = [c["id"] for c in cols]
    if len(set(ids)) != len(ids):
        raise FeedProblem("Two fields give the same column; leave one out.")
    if len(cols) > tables.MAX_COLUMNS:
        raise FeedProblem(f"At most {tables.MAX_COLUMNS} columns.")
    return cols, reads, sorted(set(attrs))


def to_row(record: dict[str, Any], reads: list[tuple[str, str, str]]) -> dict[str, Any]:
    """A record as a table row: its values as text, as an upload's are."""
    row: dict[str, Any] = {}
    for cid, kind, attr in reads:
        if kind == "geo":
            lat, lon = record.get("latitude"), record.get("longitude")
            value: Any = f"{lat} {lon}" if lat is not None and lon is not None else None
        else:
            value = record.get(attr)
        if value in (None, "", []):
            continue
        if kind == "several":
            value = " ".join(str(v) for v in value) if isinstance(value, list) else str(value)
        elif kind == "bool":
            value = "yes" if value else "no"
        elif kind in ("datetime", "datetimeOptional"):
            value = str(value).replace(" ", "T")
        row[cid] = str(value)[: tables.MAX_VALUE]
    return row


def where_params(where: list[dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for i, w in enumerate(where):
        out[f"where[{i}][type]"] = str(w["type"])
        out[f"where[{i}][attribute]"] = str(w["attribute"])
        value = w.get("value")
        if isinstance(value, list):
            out.update({f"where[{i}][value][{j}]": str(v) for j, v in enumerate(value)})
        elif value is not None:
            out[f"where[{i}][value]"] = str(value)
    return out


def checked_where(where: Any) -> list[dict[str, Any]]:
    if where in (None, []):
        return []
    if not isinstance(where, list) or len(where) > 10:
        raise FeedProblem("where is a list of up to 10 conditions: {type, attribute, value}.")
    out = []
    for w in where:
        if (
            not isinstance(w, dict)
            or w.get("type") not in WHERE
            or not FIELD.match(str(w.get("attribute", "")))
        ):
            raise FeedProblem(f"A condition's type is one of {sorted(WHERE)}, on a field ({w!r}).")
        out.append({k: w[k] for k in ("type", "attribute", "value") if k in w})
    return out


async def describe(c: espo.Espo, entity: str) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """The entity's fields and its options' labels, as the API user may read them."""
    fields = await c.get("Metadata", {"key": f"entityDefs.{entity}.fields"})
    if not isinstance(fields, dict) or not fields:
        raise FeedProblem(
            f"The API user can't read {entity} in EspoCRM (or there is no such entity)."
        )
    i18n = await c.get("I18n")
    mine = ((i18n or {}).get(entity) or {}) if isinstance(i18n, dict) else {}
    labels = mine.get("options") or {}
    # A column's label is the field's, as EspoCRM shows it ("Type", not "csoType"): it's in
    # EspoCRM's labels (I18n), not in the entity's definitions
    for f, label in (mine.get("fields") or {}).items():
        if f in fields and isinstance(fields[f], dict) and not fields[f].get("label") and label:
            fields[f] = {**fields[f], "label": str(label)}
    return fields, labels


async def signature(c: espo.Espo, entity: str, where: list[dict[str, Any]]) -> str:
    """The records' count and newest change: the poll reads them all only when it moves."""
    found = await c.get(
        entity,
        {
            "maxSize": 1,
            "select": "id,modifiedAt",
            "orderBy": "modifiedAt",
            "order": "desc",
            **where_params(where),
        },
    )
    newest = (found.get("list") or [{}])[0].get("modifiedAt") if isinstance(found, dict) else None
    return f"{found.get('total')}|{newest}"


async def fetch(
    c: espo.Espo, entity: str, attrs: list[str], where: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    while True:
        found = await c.get(
            entity,
            {
                "maxSize": PAGE,
                "offset": len(out),
                "select": ",".join(attrs),
                "orderBy": "createdAt",
                "order": "asc",
                **where_params(where),
            },
        )
        page = found.get("list") or [] if isinstance(found, dict) else []
        out += page
        if len(out) > tables.MAX_ROWS:
            raise FeedProblem(
                f"{entity} has more than {tables.MAX_ROWS:,} records: filter the feed (where)."
            )
        if len(page) < PAGE:
            return out


async def _refresh(s: AsyncSession, feed: EspoFeed, owner: Owner, c: espo.Espo) -> bool:
    """Read the records again if EspoCRM changed since the last poll; True if it did."""
    sig = await signature(c, feed.entity, feed.where)
    if sig == feed.seen:
        return False
    fields, labels = await describe(c, feed.entity)
    cols, reads, attrs = plan(fields, labels, feed.fields)
    rows = [to_row(r, reads) for r in await fetch(c, feed.entity, attrs, feed.where)]
    await tables.put(s, owner, feed.table.key, feed.table.name, cols, rows, source="espo")
    feed.seen = sig
    return True


async def create(
    s: AsyncSession,
    owner: Owner,
    connection: str,
    key: str,
    entity: str,
    fields: list[str],
    where: Any = None,
    name: str = "",
    refresh: int = 300,
) -> EspoFeed:
    """A feed and its table, read once now."""
    if not ENTITY.match(str(entity)):
        raise FeedProblem("entity is EspoCRM's name for it, e.g. CActivityLocation.")
    if not isinstance(fields, list) or not fields or len(fields) > 150:
        raise FeedProblem("fields is a list of EspoCRM field names (1 to 150).")
    if not tables.KEY.match(str(key)):
        raise FeedProblem("A feed's key is lower-case letters, digits and _ (e.g. etc_sites).")
    if await s.scalar(select(Table).where(Table.owner_id == owner.id, Table.key == key)):
        raise FeedProblem(
            f"There is a table {key} already: choose another key, or update that feed."
        )
    conn = await espo.get(s, owner.id, connection)
    use = espo.usable(conn)
    if use is None:
        raise FeedProblem(conn.last_error or "Add the connection's key again in the admin page.")
    feed = EspoFeed(
        connection_id=conn.id,
        entity=entity,
        fields=list(dict.fromkeys(fields)),
        where=checked_where(where),
        refresh_seconds=max(int(refresh), MIN_REFRESH),
    )
    async with use.client() as c:
        fields_meta, labels = await describe(c, entity)
        cols, reads, attrs = plan(fields_meta, labels, feed.fields)
        rows = [to_row(r, reads) for r in await fetch(c, entity, attrs, feed.where)]
        feed.seen = await signature(c, entity, feed.where)
    t = await tables.put(s, owner, key, name or f"{conn.name}: {entity}", cols, rows, source="espo")
    feed.table_id = t.id
    feed.status, feed.last_success = OK, datetime.now(UTC)
    feed.next_poll_at = datetime.now(UTC) + timedelta(seconds=feed.refresh_seconds)
    s.add(feed)
    await s.flush()
    await s.refresh(feed)
    return feed


async def for_owner(s: AsyncSession, owner_id: int) -> list[EspoFeed]:
    return list(
        await s.scalars(
            select(EspoFeed)
            .join(Table, Table.id == EspoFeed.table_id)
            .where(Table.owner_id == owner_id)
            .order_by(Table.key)
        )
    )


async def get(s: AsyncSession, owner_id: int, key: str) -> EspoFeed:
    feed = await s.scalar(
        select(EspoFeed)
        .join(Table, Table.id == EspoFeed.table_id)
        .where(Table.owner_id == owner_id, Table.key == key)
    )
    if feed is None:
        raise FeedProblem(f"No EspoCRM feed {key!r}.")
    return feed


async def update(
    s: AsyncSession,
    owner: Owner,
    key: str,
    *,
    fields: Any = None,
    where: Any = None,
    refresh: Any = None,
) -> EspoFeed:
    """Change what a feed reads; it's read again now."""
    feed = await get(s, owner.id, key)
    if fields is not None:
        if not isinstance(fields, list) or not fields:
            raise FeedProblem("fields is a list of EspoCRM field names.")
        feed.fields = list(dict.fromkeys(fields))
    if where is not None:
        feed.where = checked_where(where)
    if refresh is not None:
        feed.refresh_seconds = max(int(refresh), MIN_REFRESH)
    feed.seen = None
    if feed.connection is None:
        raise FeedProblem("Its EspoCRM connection was removed: make the feed again.")
    use = espo.usable(feed.connection)
    if use is None:
        raise FeedProblem(feed.connection.last_error or "Add the connection's key again.")
    async with use.client() as c:
        await _refresh(s, feed, owner, c)
    feed.status, feed.last_error, feed.last_success = OK, None, datetime.now(UTC)
    return feed


async def remove(s: AsyncSession, owner: Owner, key: str) -> None:
    """The feed and its table (no dashboard may read it)."""
    feed = await get(s, owner.id, key)
    await tables.remove(s, feed.table)


def summary(feed: EspoFeed) -> dict[str, Any]:
    return {
        "key": feed.table.key,
        "name": feed.table.name,
        "connection": feed.connection.name if feed.connection else None,
        "entity": feed.entity,
        "fields": feed.fields,
        "where": feed.where,
        "refresh_seconds": feed.refresh_seconds,
        "status": feed.status,
        "error": feed.last_error,
        "rows": feed.table.row_count,
        "version": feed.table.version,
        "columns": feed.table.columns,
        "last_success": feed.last_success.isoformat() if feed.last_success else None,
    }


# -- the poller --------------------------------------------------------------------------

_CLAIM = text(
    """
    UPDATE espo_feeds SET next_poll_at = now() + make_interval(secs => :lease)
    WHERE id IN (
        SELECT id FROM espo_feeds WHERE next_poll_at <= now()
        ORDER BY next_poll_at LIMIT :n FOR UPDATE SKIP LOCKED
    )
    RETURNING id
    """
)


async def claim(n: int, lease: int) -> list[int]:
    async with db.session() as s:
        return [r[0] for r in await s.execute(_CLAIM, {"lease": lease, "n": n})]


async def poll(feed_id: int) -> str:
    """One feed's poll: its status after it. Never raises for EspoCRM's answers."""
    async with db.session() as s:
        feed = await s.get(EspoFeed, feed_id)
        if feed is None:
            return "gone"
        now = datetime.now(UTC)
        wait = feed.refresh_seconds
        if feed.connection is None:
            feed.status, feed.last_error = NO_CONNECTION, "Its EspoCRM connection was removed."
        elif (use := espo.usable(feed.connection)) is None:
            feed.status, feed.last_error = KEY_REFUSED, feed.connection.last_error
        else:
            owner = await s.get(Owner, feed.table.owner_id)
            try:
                async with use.client() as c:
                    await _refresh(s, feed, owner, c)
                feed.status, feed.last_error, feed.failures, feed.last_success = OK, None, 0, now
            except espo.KeyRefused as exc:
                feed.status, feed.last_error = KEY_REFUSED, str(exc)
                feed.connection.status, feed.connection.last_error = espo.KEY_REFUSED, str(exc)
                wait = max(wait, 3600)
            except espo.Unavailable as exc:
                feed.failures += 1
                feed.status, feed.last_error = FAILING, str(exc)
                wait = min(wait * 2**feed.failures, MAX_BACKOFF)
            except tables.TableProblem as exc:
                feed.status, feed.last_error = TOO_LARGE, str(exc)
            except espo.EspoProblem as exc:
                feed.status = TOO_LARGE if "more than" in str(exc) else NO_ACCESS
                feed.last_error = str(exc)
        feed.next_poll_at = now + timedelta(seconds=wait)
        return feed.status
