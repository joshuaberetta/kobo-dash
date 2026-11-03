"""Dashboards: creating and listing them, for the API and the admin page."""

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash.config import get_settings
from kobo_dash.models import (
    FAILING,
    NEEDS_ACCOUNT,
    NO_ACCESS,
    NOT_MANAGER,
    OK,
    TOKEN_REFUSED,
    TOO_LARGE,
    WAITING,
    Dashboard,
    DashboardSource,
    Owner,
    Project,
    Table,
)

SLUG_BYTES = 8
MAX_TITLE = 200
ASSET_UID = re.compile(r"^a[A-Za-z0-9]{10,40}$")
ALIAS = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAIN = "main"
MAX_SOURCES = 10


class InvalidRequest(Exception):
    """A bad argument; the message is safe to show."""


class TooSoon(Exception):
    """ "Refresh now" was asked for again within REFRESH_NOW_SECONDS."""


def new_slug() -> str:
    return secrets.token_urlsafe(SLUG_BYTES).replace("_", "x").replace("-", "y").lower()


def view_url(d: Dashboard) -> str:
    return f"{get_settings().public_url.rstrip('/')}/d/{d.slug}"


def admin_url(d: Dashboard) -> str:
    return f"{get_settings().public_url.rstrip('/')}/admin/d/{d.slug}"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def main(d: Dashboard) -> Project | None:
    """The implicit `main` dataset's project: the first project source's."""
    return next((x.project for x in d.sources if x.project is not None), None)


def main_alias(d: Dashboard) -> str | None:
    return next((x.alias for x in d.sources if x.project is not None), None)


def projects(d: Dashboard) -> list[Project]:
    return [x.project for x in d.sources if x.project is not None]


def tables(d: Dashboard) -> list[Table]:
    return [x.table for x in d.sources if x.table is not None]


# The state a dashboard shows is its worst project's: lower ranks first.
_RANK = {
    state: i
    for i, state in enumerate(
        (NOT_MANAGER, TOKEN_REFUSED, NEEDS_ACCOUNT, NO_ACCESS, TOO_LARGE, FAILING, WAITING, OK)
    )
}


def data_version(found: list[Project], read: list[Table] = ()) -> int:  # type: ignore[assignment]
    """One number for the data of all the projects and tables: each version only goes
    up, so their sum changes whenever any of them does (and is the version itself for
    one project)."""
    return sum(p.data_version for p in found) + sum(t.version for t in read)


def worst(states: list[str]) -> str | None:
    return min(states, key=lambda x: _RANK.get(x, -1)) if states else None


def status(found: list[Project]) -> str | None:
    return worst([p.status for p in found])


def as_of(found: list[Project]) -> datetime | None:
    """The oldest last success, so "Updated … ago" never overstates freshness; None
    until every project has been read once."""
    times = [p.last_ok_at for p in found if p.last_ok_at]
    return min(times) if times and len(times) == len(found) else None


def shown(d: Dashboard) -> Project | None:
    """The project whose state the dashboard shows: the worst, else the main one."""
    found = projects(d)
    return min(found, key=lambda p: _RANK.get(p.status, -1)) if found else None


def _data(project: Project) -> dict[str, Any]:
    return {
        "status": project.status,
        "message": project.last_error,
        "project_name": project.name,
        "submissions": project.row_count,
        "last_poll_at": _iso(project.last_poll_at),
        "last_ok_at": _iso(project.last_ok_at),
        "next_poll_at": _iso(project.next_poll_at),
    }


def summary(d: Dashboard, project: Project | None = None) -> dict[str, Any]:
    """`project`, the main one, adds its data status (from `owned`)."""
    first = main(d)
    out: dict[str, Any] = {
        "slug": d.slug,
        "title": d.title,
        "asset_uid": first.asset_uid if first else None,
        "access": d.access,
        "password_set": bool(d.password_hash),
        "refresh_seconds": d.refresh_seconds,
        "view_url": view_url(d),
        "admin_url": admin_url(d),
        "created_at": _iso(d.created_at),
        "sources": [_source(x, False) for x in d.sources],
    }
    if project is not None:
        out["data"] = _data(project)
        out["sources"] = [_source(x, True) for x in d.sources]
    return out


def _source(x: DashboardSource, full: bool) -> dict[str, Any]:
    if x.table is not None:
        t = x.table
        return {"alias": x.alias, "table": t.key, "rows": t.row_count, "version": t.version}
    assert x.project is not None
    out: dict[str, Any] = {"alias": x.alias, "asset_uid": x.project.asset_uid}
    return {**out, **_data(x.project)} if full else out


async def _project(db: AsyncSession, owner: Owner, asset_uid: str) -> Project:
    """The owner's row for the project, created on first use. kobo-mcp has checked that
    they own or manage it in Kobo (the `asset` claim), so that is recorded; the poller
    checks again on every run."""
    # "Now" by the database's clock, which the worker compares with.
    stmt = insert(Project).values(
        owner_id=owner.id,
        server=owner.server,
        asset_uid=asset_uid,
        next_poll_at=func.now(),
        role_confirmed_at=func.now(),
    )
    stmt = stmt.on_conflict_do_update(
        # A new dashboard polls its project now, even if the project was already cached.
        index_elements=["server", "asset_uid", "owner_id"],
        set_={
            "next_poll_at": stmt.excluded.next_poll_at,
            "role_confirmed_at": stmt.excluded.role_confirmed_at,
        },
    ).returning(Project.id)
    project_id = (await db.execute(stmt)).scalar_one()
    project = await db.get(Project, project_id, populate_existing=True)
    assert project is not None
    return project


async def create(db: AsyncSession, owner: Owner, asset_uid: str, title: str) -> Dashboard:
    if not ASSET_UID.match(asset_uid):
        raise InvalidRequest("asset_uid doesn't look like a Kobo project uid.")
    title = title.strip()[:MAX_TITLE]
    if not title:
        raise InvalidRequest("A dashboard needs a title.")
    project = await _project(db, owner, asset_uid)
    d = Dashboard(slug=new_slug(), owner_id=owner.id, title=title)
    d.sources = [DashboardSource(alias=MAIN, project=project, position=0)]
    db.add(d)
    await db.flush()
    await db.refresh(d)
    return d


async def add_source(db: AsyncSession, d: Dashboard, owner: Owner, asset_uid: str, alias: str):
    """Another of the owner's projects for the dashboard to read, polled from now on."""
    if not ASSET_UID.match(asset_uid):
        raise InvalidRequest("asset_uid doesn't look like a Kobo project uid.")
    if any(x.project and x.project.asset_uid == asset_uid for x in d.sources):
        raise InvalidRequest("The dashboard already reads that project.")
    _room(d, alias)
    project = await _project(db, owner, asset_uid)
    return await _append(db, d, DashboardSource(alias=alias, project=project))


def _room(d: Dashboard, alias: str) -> None:
    if not ALIAS.match(alias):
        raise InvalidRequest(
            "An alias is up to 40 lower-case letters, digits and underscores, starting "
            "with a letter (e.g. round2)."
        )
    if any(x.alias == alias for x in d.sources):
        raise InvalidRequest(f"The dashboard already has a source {alias!r}.")
    if len(d.sources) >= MAX_SOURCES:
        raise InvalidRequest(f"A dashboard reads at most {MAX_SOURCES} sources.")


async def _append(db: AsyncSession, d: Dashboard, source: DashboardSource) -> DashboardSource:
    source.position = max((x.position for x in d.sources), default=-1) + 1
    d.sources.append(source)
    await db.flush()
    return source


async def add_table(db: AsyncSession, d: Dashboard, owner: Owner, key: str, alias: str):
    """A table from the owner's library for the dashboard to read."""
    table = await db.scalar(select(Table).where(Table.owner_id == owner.id, Table.key == key))
    if table is None:
        raise InvalidRequest(f"You have no table {key!r}; upload it first.")
    if any(x.table_id == table.id for x in d.sources):
        raise InvalidRequest("The dashboard already reads that table.")
    _room(d, alias)
    return await _append(db, d, DashboardSource(alias=alias, table=table))


async def remove_source(db: AsyncSession, d: Dashboard, alias: str) -> DashboardSource:
    """Stop reading a source. A project's cache goes too when nothing else reads it
    (settings.purge_unused); a table stays in the library. The last project can't go:
    delete the dashboard instead."""
    source = next((x for x in d.sources if x.alias == alias), None)
    if source is None:
        raise InvalidRequest(f"The dashboard has no source {alias!r}.")
    if source.project is not None and len(projects(d)) == 1:
        raise InvalidRequest("A dashboard reads at least one project; delete it instead.")
    d.sources.remove(source)
    await db.flush()
    return source


async def for_owner(db: AsyncSession, owner_id: int) -> list[Dashboard]:
    rows = await db.scalars(
        select(Dashboard)
        .where(Dashboard.owner_id == owner_id, Dashboard.deleted_at.is_(None))
        .order_by(Dashboard.created_at.desc(), Dashboard.id.desc())
    )
    return list(rows)


async def owned(db: AsyncSession, owner_id: int, slug: str) -> tuple[Dashboard, Project | None]:
    """The owner's dashboard by slug, with its main project."""
    d = await db.scalar(
        select(Dashboard).where(
            Dashboard.slug == slug, Dashboard.owner_id == owner_id, Dashboard.deleted_at.is_(None)
        )
    )
    if d is None:
        raise InvalidRequest("No such dashboard of yours.")
    return d, main(d)


async def confirm_roles(db: AsyncSession, d: Dashboard, asset_uids: list[str]) -> list[str]:
    """kobo-mcp has just confirmed, with the owner's own token, that they own or manage
    these projects: record it on the dashboard's projects among them, and poll now any
    whose data was withdrawn for want of that. Returns the aliases confirmed."""
    wanted = set(asset_uids)
    done = []
    for x in d.sources:
        p = x.project
        if p is None or p.asset_uid not in wanted:
            continue
        p.role_confirmed_at = func.now()
        if p.status == NOT_MANAGER:
            p.next_poll_at = func.now()
        done.append(x.alias)
    await db.flush()
    return done


async def request_refresh(db: AsyncSession, project: Project, *, force: bool = False) -> None:
    """Poll now (the worker picks it up within a tick), at most once a minute unless
    `force` (a settings change, which re-schedules)."""
    now = datetime.now(UTC)
    wait = timedelta(seconds=get_settings().refresh_now_seconds)
    recent = project.refresh_requested_at and now - project.refresh_requested_at < wait
    if recent and not force:
        raise TooSoon("A refresh was asked for less than a minute ago.")
    project.refresh_requested_at = now
    project.next_poll_at = func.now()
    await db.flush()
    await db.refresh(project, ["next_poll_at"])


async def refresh_all(db: AsyncSession, d: Dashboard, *, force: bool = False) -> None:
    """ "Refresh now" for every project the dashboard reads. TooSoon only if the main
    one was asked for within the minute (they are asked for together)."""
    first = main(d)
    if first is None:
        return
    await request_refresh(db, first, force=force)
    for p in projects(d)[1:]:
        await request_refresh(db, p, force=True)
