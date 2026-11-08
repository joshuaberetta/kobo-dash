"""Tables (plan, "Data model")."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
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
    # The current spec; None until the first one is saved. use_alter: the two tables
    # point at each other.
    spec_revision_id: Mapped[int | None] = mapped_column(
        ForeignKey("spec_revisions.id", use_alter=True, name="dashboards_spec_revision_fkey")
    )
    title: Mapped[str] = mapped_column(Text)
    # New dashboards are offline until the owner chooses (plan, "Viewer access").
    access: Mapped[str] = mapped_column(String(16), server_default=OFFLINE)
    # argon2id (access.py), set only in the admin page. Bumping the version signs every
    # viewer out; a "password" dashboard with no hash yet is served as offline.
    password_hash: Mapped[str | None] = mapped_column(Text)
    password_version: Mapped[int] = mapped_column(Integer, server_default="0")
    # The owner's logo (settings.py): PNG, JPEG or WebP, at most 200 KB.
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    logo_type: Mapped[str | None] = mapped_column(String(32))
    # Part of the logo's URL, so browsers can cache it and a new logo gets a new URL.
    logo_digest: Mapped[str | None] = mapped_column(String(16))
    refresh_seconds: Mapped[int] = mapped_column(Integer, server_default=str(DEFAULT_REFRESH))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Loaded with the dashboard, each with its project: the first is `main`.
    sources: Mapped[list["DashboardSource"]] = relationship(
        order_by="DashboardSource.position, DashboardSource.id",
        lazy="selectin",
        cascade="all, delete-orphan",
    )


class UsedAssertion(Base):
    """Assertion ids already accepted, kept until they expire, so each is used once."""

    __tablename__ = "used_assertions"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class KoboCredential(Base):
    """An owner's dashboard account on one server ("bob_dash"): its token, encrypted
    (crypto.py). Entered only in the admin page."""

    __tablename__ = "kobo_credentials"
    __table_args__ = (UniqueConstraint("owner_id", "server"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id"))
    server: Mapped[str] = mapped_column(Text)
    username: Mapped[str] = mapped_column(Text)
    key_id: Mapped[str] = mapped_column(String(16))
    token_ciphertext: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class EspoConnection(Base):
    """An owner's EspoCRM API user (plans/espo-source-plan.md): its URL and key, the key
    encrypted (crypto.py), entered only in the admin page. Feeds read through it."""

    __tablename__ = "espo_connections"
    __table_args__ = (UniqueConstraint("owner_id", "name"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    base_url: Mapped[str] = mapped_column(Text)
    api_user: Mapped[str] = mapped_column(Text)
    key_id: Mapped[str] = mapped_column(String(16))
    key_ciphertext: Mapped[str] = mapped_column(Text)
    # ok | key_refused | unreachable
    status: Mapped[str] = mapped_column(String(16), server_default="ok")
    last_error: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class EspoFeed(Base):
    """One EspoCRM entity's records, some of their fields and a filter, kept as a library
    table (`table_id`) that the poller replaces when EspoCRM changes (feeds.py)."""

    __tablename__ = "espo_feeds"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    table_id: Mapped[int] = mapped_column(
        ForeignKey("tables.id", ondelete="CASCADE"), unique=True, index=True
    )
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("espo_connections.id", ondelete="SET NULL"), index=True
    )
    entity: Mapped[str] = mapped_column(String(60))
    fields: Mapped[list[str]] = mapped_column(JSONB)
    where: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    refresh_seconds: Mapped[int] = mapped_column(Integer, server_default="300")
    # waiting | ok | key_refused | no_access | failing | too_large | no_connection
    status: Mapped[str] = mapped_column(String(16), server_default="waiting")
    last_error: Mapped[str | None] = mapped_column(Text)
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failures: Mapped[int] = mapped_column(Integer, server_default="0")
    # What EspoCRM had at the last poll: its records' count and newest change
    seen: Mapped[str | None] = mapped_column(Text)
    next_poll_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    created_at: Mapped[datetime] = _now()
    table: Mapped["Table"] = relationship(lazy="selectin")
    connection: Mapped["EspoConnection | None"] = relationship(lazy="selectin")


# Project states, shown to the owner.
OK, WAITING, NEEDS_ACCOUNT, TOKEN_REFUSED, NO_ACCESS, NOT_MANAGER, TOO_LARGE, FAILING = (
    "ok",
    "waiting",
    "needs_account",
    "token_refused",
    "no_access",
    "not_manager",
    "too_large",
    "failing",
)


class Project(Base):
    """One Kobo project as one dashboard owner reads it, through their own dashboard
    account, polled once for all of their dashboards on it. That owner owns or manages
    the project in Kobo (plans/datasets-plan.md, "Managed projects"); two owners with
    dashboards on one project have a row each, so one account's view of the data is
    never served on another owner's dashboard."""

    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("server", "asset_uid", "owner_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # The dashboard owner whose dashboard account reads the project; not necessarily
    # its owner in Kobo.
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id"), index=True)
    server: Mapped[str] = mapped_column(Text)
    asset_uid: Mapped[str] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(Text)
    deployed_version_id: Mapped[str | None] = mapped_column(Text)
    last_submission_time: Mapped[str | None] = mapped_column(Text)
    # The highest `_id` cached: the incremental pull asks for `_id > cursor`.
    cursor: Mapped[int] = mapped_column(BigInteger, server_default="0")
    # Bumped whenever the cached data changes; open browsers listen for it (step 4).
    data_version: Mapped[int] = mapped_column(BigInteger, server_default="0")
    row_count: Mapped[int] = mapped_column(Integer, server_default="0")
    runs_since_reconcile: Mapped[int] = mapped_column(Integer, server_default="0")
    status: Mapped[str] = mapped_column(String(32), server_default=WAITING)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the worker should poll next; None means manual only. The worker also uses it
    # as a lease while a poll runs.
    next_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    refresh_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Since when the owner has neither owned nor managed the project in Kobo; its cache
    # is deleted after poller.NOT_MANAGER_PURGE.
    not_manager_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When kobo-mcp last confirmed, with the owner's own Kobo token, that they own or
    # manage the project (an `asset` or `assets` claim). The dashboard account's view of
    # the project may not list other users' permissions, so the poller accepts this for
    # poller.ROLE_CONFIRMED_FOR when the permission list doesn't show the role.
    role_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class Table(Base):
    """A table the owner uploaded (tables.py), in their library: any of their
    dashboards can read it as a source. `columns`: [{id, label, kind, choices?}]."""

    __tablename__ = "tables"
    __table_args__ = (UniqueConstraint("owner_id", "key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(Text)
    columns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Bumped by every upload (the rows) and column change: caches and open pages follow.
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    # Where its rows come from: upload (the admin page), agent (kobo-mcp), espo (a feed's
    # poll; nothing else may replace them)
    source: Mapped[str] = mapped_column(String(8), server_default="upload")
    row_count: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class TableRow(Base):
    """One row of a table, by its place (n, from 1); replaced whole on each upload."""

    __tablename__ = "table_rows"

    table_id: Mapped[int] = mapped_column(ForeignKey("tables.id"), primary_key=True)
    n: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)


class DashboardSource(Base):
    """What a dashboard reads, by an alias the spec can name: one of its owner's Kobo
    projects, or a table from their library (plans/datasets-plan.md, "Sources"). The
    first, by position, is `main`, always a project."""

    __tablename__ = "dashboard_sources"
    __table_args__ = (
        UniqueConstraint("dashboard_id", "alias"),
        CheckConstraint("(project_id IS NULL) <> (table_id IS NULL)", name="one_source"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(ForeignKey("dashboards.id"), index=True)
    alias: Mapped[str] = mapped_column(String(40))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    table_id: Mapped[int | None] = mapped_column(ForeignKey("tables.id"), index=True)
    position: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = _now()
    project: Mapped[Project | None] = relationship(lazy="selectin")
    table: Mapped[Table | None] = relationship(lazy="selectin")


class FormVersion(Base):
    __tablename__ = "form_versions"

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    version_id: Mapped[str] = mapped_column(Text, primary_key=True)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = _now()


class Submission(Base):
    __tablename__ = "submissions"

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    kobo_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instance_id: Mapped[str | None] = mapped_column(Text)
    submission_time: Mapped[str | None] = mapped_column(Text)
    validation_status: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)


class PollRun(Base):
    __tablename__ = "poll_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int] = mapped_column(Integer)
    fetched: Mapped[int] = mapped_column(Integer, server_default="0")
    updated: Mapped[int] = mapped_column(Integer, server_default="0")
    deleted: Mapped[int] = mapped_column(Integer, server_default="0")
    reconciled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    error: Mapped[str | None] = mapped_column(Text)


class SpecRevision(Base):
    """Every saved spec, so an edit (often an agent's) can be undone."""

    __tablename__ = "spec_revisions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(ForeignKey("dashboards.id"), index=True)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # "mcp" or "admin"
    author: Mapped[str] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class DashboardImage(Base):
    """An image the owner uploaded for a story (images.py): re-encoded on the way in, so
    no EXIF (a phone photo's GPS) is kept. Keyed for specs to name."""

    __tablename__ = "dashboard_images"
    __table_args__ = (UniqueConstraint("dashboard_id", "key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(ForeignKey("dashboards.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    mime: Mapped[str] = mapped_column(String(20))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = _now()


class Boundary(Base):
    """A map layer the owner uploaded (GeoJSON), keyed for specs to name. Only each
    feature's join code, an optional name and its geometry are kept."""

    __tablename__ = "boundaries"
    __table_args__ = (UniqueConstraint("dashboard_id", "key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(ForeignKey("dashboards.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    code_property: Mapped[str] = mapped_column(Text)
    features: Mapped[int] = mapped_column(Integer)
    geojson: Mapped[dict[str, Any]] = mapped_column(JSONB, deferred=True)
    created_at: Mapped[datetime] = _now()


class EvidenceSource(Base):
    """A document the owner's agent read for desk research: the citation target
    (secondary-evidence-plan.md, "Evidence library"). One library per owner."""

    __tablename__ = "evidence_sources"
    __table_args__ = (UniqueConstraint("owner_id", "key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id"), index=True)
    key: Mapped[str] = mapped_column(String(60))
    # report | dataset | article | web | other
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(Text)
    org: Mapped[str] = mapped_column(Text)
    # As the source gives it: YYYY, YYYY-MM or YYYY-MM-DD.
    published: Mapped[str | None] = mapped_column(String(10))
    url: Mapped[str] = mapped_column(Text)
    accessed: Mapped[str] = mapped_column(String(10))
    publisher: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    archived: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class EvidenceFinding(Base):
    """One claim from a source, with the verbatim quote it rests on. Figures in the
    claim must be the quote's (evidence.py), so none is the model's own."""

    __tablename__ = "evidence_findings"
    __table_args__ = (UniqueConstraint("owner_id", "key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id"), index=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("evidence_sources.id", ondelete="RESTRICT"), index=True
    )
    key: Mapped[str] = mapped_column(String(60))
    # A spec Text: a plain string, or one per language.
    claim: Mapped[Any] = mapped_column(JSONB)
    quote: Mapped[str] = mapped_column(Text)
    locator: Mapped[str | None] = mapped_column(Text)
    value: Mapped[float | None] = mapped_column(Double)
    # count | people | households | pct | ratio | other | currency:XXX
    unit: Mapped[str | None] = mapped_column(String(16))
    area_code: Mapped[str | None] = mapped_column(String(60))
    area_name: Mapped[str | None] = mapped_column(Text)
    period: Mapped[str | None] = mapped_column(String(40))
    themes: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    archived: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class NarrativePublication(Base):
    """A narrative as published: the spec revision it was published from (revisions never
    change, so the text and the widgets it names keep their meaning), and its values
    then, for drift. Viewers see the active one; a later draft doesn't change it."""

    __tablename__ = "narrative_publications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(ForeignKey("dashboards.id"), index=True)
    widget_id: Mapped[str] = mapped_column(String(40))
    spec_revision_id: Mapped[int] = mapped_column(ForeignKey("spec_revisions.id"))
    # Each placeholder's value and n at publish (secondary-evidence-plan.md, "Drift").
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    data_version: Mapped[int] = mapped_column(BigInteger, server_default="0")
    # "mcp" or "admin"
    published_by: Mapped[str] = mapped_column(String(16))
    published_at: Mapped[datetime] = _now()
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NarrativeCitation(Base):
    """A finding a publication cites: what cites a finding, and what blocks its delete."""

    __tablename__ = "narrative_citations"

    publication_id: Mapped[int] = mapped_column(
        ForeignKey("narrative_publications.id", ondelete="CASCADE"), primary_key=True
    )
    finding_id: Mapped[int] = mapped_column(
        ForeignKey("evidence_findings.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
