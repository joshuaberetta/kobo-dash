"""Dashboards: creating and listing them, for the API and the admin page."""

import re
import secrets
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash.config import get_settings
from kobo_dash.models import Dashboard, Owner

SLUG_BYTES = 8
MAX_TITLE = 200
ASSET_UID = re.compile(r"^a[A-Za-z0-9]{10,40}$")


class InvalidRequest(Exception):
    """A bad argument; the message is safe to show."""


def new_slug() -> str:
    return secrets.token_urlsafe(SLUG_BYTES).replace("_", "x").replace("-", "y").lower()


def view_url(d: Dashboard) -> str:
    return f"{get_settings().public_url.rstrip('/')}/d/{d.slug}"


def admin_url(d: Dashboard) -> str:
    return f"{get_settings().public_url.rstrip('/')}/admin/d/{d.slug}"


def summary(d: Dashboard) -> dict[str, Any]:
    return {
        "slug": d.slug,
        "title": d.title,
        "asset_uid": d.asset_uid,
        "access": d.access,
        "refresh_seconds": d.refresh_seconds,
        "view_url": view_url(d),
        "admin_url": admin_url(d),
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


async def create(db: AsyncSession, owner: Owner, asset_uid: str, title: str) -> Dashboard:
    if not ASSET_UID.match(asset_uid):
        raise InvalidRequest("asset_uid doesn't look like a Kobo project uid.")
    title = title.strip()[:MAX_TITLE]
    if not title:
        raise InvalidRequest("A dashboard needs a title.")
    d = Dashboard(slug=new_slug(), owner_id=owner.id, asset_uid=asset_uid, title=title)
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
