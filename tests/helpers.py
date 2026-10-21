"""Rows for tests: an owner (bob on kf), his dashboard account, a dashboard and project."""

from sqlalchemy import select

from kobo_dash import assertions, credentials, dashboards, db, owners
from kobo_dash.models import Dashboard, Owner, Project
from tests.fake_kobo import GOOD, KF, UID


async def owner(username: str = "bob") -> Owner:
    async with db.session() as s:
        return await owners.upsert(s, assertions.Caller(KF, username, {}))


async def account(o: Owner, token: str = GOOD) -> None:
    async with db.session() as s:
        await credentials.save(s, o, token)


async def dashboard(o: Owner, refresh: int | None = None) -> tuple[Dashboard, int]:
    async with db.session() as s:
        d = await dashboards.create(s, o, UID, "Sports")
        if refresh is not None:
            d.refresh_seconds = refresh
        return d, d.sources[0].project_id


async def project(project_id: int) -> Project:
    async with db.session() as s:
        p = await s.scalar(select(Project).where(Project.id == project_id))
        assert p is not None
        return p
