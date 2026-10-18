"""Owners, created on first sign-in or first API call."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import assertions
from kobo_dash.models import Owner


async def upsert(db: AsyncSession, who: assertions.Caller, *, login: bool = False) -> Owner:
    values = {"server": who.server, "username": who.username}
    if login:
        values["last_login_at"] = datetime.now(UTC)
    stmt = insert(Owner).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["server", "username"],
        set_={"last_login_at": stmt.excluded.last_login_at} if login else {"server": who.server},
    )
    await db.execute(stmt)
    owner = await db.scalar(
        select(Owner).where(Owner.server == who.server, Owner.username == who.username)
    )
    assert owner is not None
    return owner


async def by_id(db: AsyncSession, owner_id: int) -> Owner | None:
    return await db.get(Owner, owner_id)
