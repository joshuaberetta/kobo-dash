"""Tables. Step 1 has owners, dashboards and the assertion replay set; the submission
cache comes with the poller (plan, "Data model")."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func

OFFLINE, PUBLIC, PASSWORD = "offline", "public", "password"
ACCESS_MODES = (OFFLINE, PUBLIC, PASSWORD)
DEFAULT_REFRESH = 3600


class Base(DeclarativeBase):
    pass


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Owner(Base):
    """A Kobo project owner, known by server and username (from a kobo-mcp assertion)."""

    __tablename__ = "owners"
    __table_args__ = (UniqueConstraint("server", "username"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    server: Mapped[str] = mapped_column(Text)
    username: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Dashboard(Base):
    __tablename__ = "dashboards"
    __table_args__ = (
        CheckConstraint("access IN ('offline', 'public', 'password')", name="access_mode"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    slug: Mapped[str] = mapped_column(String(32), unique=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id"), index=True)
    asset_uid: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(Text)
    # New dashboards are offline until the owner chooses (plan, "Viewer access").
    access: Mapped[str] = mapped_column(String(16), server_default=OFFLINE)
    refresh_seconds: Mapped[int] = mapped_column(Integer, server_default=str(DEFAULT_REFRESH))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UsedAssertion(Base):
    """Assertion ids already accepted, kept until they expire, so each is used once."""

    __tablename__ = "used_assertions"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
