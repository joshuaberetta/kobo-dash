"""Dashboards: creating and listing them, for the API and the admin page."""

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash.config import get_settings
from kobo_dash.models import Dashboard, Owner, Project

SLUG_BYTES = 8
MAX_TITLE = 200
ASSET_UID = re.compile(r"^a[A-Za-z0-9]{10,40}$")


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


def summary(d: Dashboard, project: Project | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "slug": d.slug,
        "title": d.title,
        "asset_uid": d.asset_uid,
        "access": d.access,
        "password_set": bool(d.password_hash),
        "refresh_seconds": d.refresh_seconds,
        "view_url": view_url(d),
        "admin_url": admin_url(d),
        "created_at": _iso(d.created_at),
    }
    if project is not None:
        out["data"] = {
            "status": project.status,
            "message": project.last_error,
            "project_name": project.name,
            "submissions": project.row_count,
            "last_poll_at": _iso(project.last_poll_at),
            "last_ok_at": _iso(project.last_ok_at),
            "next_poll_at": _iso(project.next_poll_at),
        }
    return out


async def _project(db: AsyncSession, owner: Owner, asset_uid: str) -> Project:
    """The project row, created on first use. A project has one Kobo owner; if
    ownership moved in Kobo, kobo-mcp has checked the new owner, so it moves here too."""
    # "Now" by the database's clock, which the worker compares with.
    stmt = insert(Project).values(
        owner_id=owner.id, server=owner.server, asset_uid=asset_uid, next_poll_at=func.now()
    )
    stmt = stmt.on_conflict_do_update(
        # A new dashboard polls its project now, even if the project was already cached.
        index_elements=["server", "asset_uid"],
        set_={"owner_id": owner.id, "next_poll_at": stmt.excluded.next_poll_at},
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
    d = Dashboard(
        slug=new_slug(),
        owner_id=owner.id,
        asset_uid=asset_uid,
        project_id=project.id,
        title=title,
    )
    db.add(d)
    await db.flush()
    await db.refresh(d)
    return d


async def for_owner(db: AsyncSession, owner_id: int) -> list[Dashboard]:
    rows = await db.scalars(
        select(Dashboard)
        .where(Dashboard.owner_id == owner_id, Dashboard.deleted_at.is_(None))
        .order_by(Dashboard.created_at.desc(), Dashboard.id.desc())
    )
    return list(rows)


async def owned(db: AsyncSession, owner_id: int, slug: str) -> tuple[Dashboard, Project | None]:
    d = await db.scalar(
        select(Dashboard).where(
            Dashboard.slug == slug, Dashboard.owner_id == owner_id, Dashboard.deleted_at.is_(None)
        )
    )
    if d is None:
        raise InvalidRequest("No such dashboard of yours.")
    project = await db.get(Project, d.project_id) if d.project_id else None
    return d, project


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
