"""One poll of one Kobo project (plan, "Polling").

1. Read the asset. Store a new deployed form version when it changes.
2. Stop early if no submission arrived and no reconcile is due.
3. Incremental pull: `_id > cursor`, sorted by `_id`, each page committed as it comes,
   so a long first load resumes where it stopped. Not `_submission_time`: it has
   one-second resolution (KB §5.1).
4. Reconcile: a projection scan of every `_id`, `meta/instanceID` and validation status.
   Edits keep `_id` and change `meta/instanceID` (KB §5.1), so they are refetched;
   validation changes are refetched too; missing `_id`s are deleted from the cache.
5. If anything changed, bump `data_version` and NOTIFY `dash_updates`.

Errors never lose cached data. A refused token or a removed share stops polling until
the owner fixes it (or, for a share, slowly retries); Kobo being down retries as normal.

The project is read for one dashboard owner, through their dashboard account. Each run
checks that they still own the project in Kobo or hold `manage_asset` on it
(plans/datasets-plan.md, "Managed projects"); if not, its data stops being shown, it is
retried slowly, and after NOT_MANAGER_PURGE its cache is deleted. A view-only account
may not see other users' permissions (eu, 2026-11-03), so a manager's role also holds
for ROLE_CONFIRMED_FOR after kobo-mcp last confirmed it (`role_confirmed_at`).
"""

import random
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import credentials, db, kobo
from kobo_dash.config import get_settings
from kobo_dash.models import (
    FAILING,
    NEEDS_ACCOUNT,
    NO_ACCESS,
    NOT_MANAGER,
    OK,
    TOKEN_REFUSED,
    TOO_LARGE,
    Dashboard,
    DashboardSource,
    FormVersion,
    Owner,
    PollRun,
    Project,
    Submission,
)

CHANNEL = "dash_updates"
PROJECTION = ["_id", "meta/instanceID", "_validation_status"]
REFETCH_BATCH = 100
# How often to look again at a project whose share was removed.
NO_ACCESS_RETRY = 6 * 3600
# How long a former owner or manager's cache is kept before it is deleted.
NOT_MANAGER_PURGE = timedelta(days=7)
# How long kobo-mcp's confirmation of the owner's role holds when the dashboard
# account's view of the project doesn't show it. Each MCP call on the dashboard renews it.
ROLE_CONFIRMED_FOR = timedelta(days=30)


@dataclass
class Result:
    fetched: int = 0
    updated: int = 0
    deleted: int = 0
    reconciled: bool = False
    form_changed: bool = False
    # Whether viewers may see the data changed (to or from not_manager), or it was
    # deleted: open pages refetch.
    shown_changed: bool = False
    error: str | None = None
    status: str = OK
    notes: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(
            self.fetched or self.updated or self.deleted or self.form_changed or self.shown_changed
        )


def _validation(row: dict[str, Any]) -> str | None:
    value = row.get("_validation_status")
    uid = value.get("uid") if isinstance(value, dict) else None
    return uid if isinstance(uid, str) and uid else None


def _values(project_id: int, row: dict[str, Any]) -> dict[str, Any]:
    instance = row.get("meta/instanceID")
    when = row.get("_submission_time")
    return {
        "project_id": project_id,
        "kobo_id": int(row["_id"]),
        "instance_id": instance if isinstance(instance, str) else None,
        "submission_time": when if isinstance(when, str) else None,
        "validation_status": _validation(row),
        "data": row,
    }


async def _upsert(s: AsyncSession, project_id: int, rows: list[dict[str, Any]]) -> int:
    values = [_values(project_id, r) for r in rows if isinstance(r.get("_id"), int)]
    if not values:
        return 0
    stmt = insert(Submission).values(values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["project_id", "kobo_id"],
        set_={
            "instance_id": stmt.excluded.instance_id,
            "submission_time": stmt.excluded.submission_time,
            "validation_status": stmt.excluded.validation_status,
            "data": stmt.excluded.data,
        },
    )
    await s.execute(stmt)
    return len(values)


async def interval(s: AsyncSession, project_id: int) -> int | None:
    """The shortest refresh among the project's dashboards; None if all are manual."""
    shortest = await s.scalar(
        select(func.min(Dashboard.refresh_seconds))
        .join(DashboardSource, DashboardSource.dashboard_id == Dashboard.id)
        .where(
            DashboardSource.project_id == project_id,
            Dashboard.deleted_at.is_(None),
            Dashboard.refresh_seconds > 0,
        )
    )
    if shortest is None:
        return None
    return max(int(shortest), get_settings().min_poll_seconds)


def _last(url: Any) -> str:
    """The last path segment of a Kobo URL (`…/users/bob/?format=json` -> bob)."""
    return str(url or "").split("?")[0].rstrip("/").rsplit("/", 1)[-1]


def may_read(
    asset: dict[str, Any],
    username: str,
    confirmed_at: datetime | None = None,
    now: datetime | None = None,
) -> bool:
    """Whether `username` owns the project or holds manage_asset on it (KB §10: matched
    on the exact username from the user URL), or kobo-mcp confirmed that within
    ROLE_CONFIRMED_FOR: a view-only account may see only its own and the owner's rows."""
    if asset.get("owner__username") == username:
        return True
    if confirmed_at and (now or datetime.now(UTC)) - confirmed_at < ROLE_CONFIRMED_FOR:
        return True
    return any(
        isinstance(p, dict)
        and _last(p.get("user")) == username
        and _last(p.get("permission")) == "manage_asset"
        for p in asset.get("permissions") or []
    )


def _next(now: datetime, seconds: int | None) -> datetime | None:
    if seconds is None:
        return None
    return now + timedelta(seconds=seconds * random.uniform(0.9, 1.1))


async def _incremental(k: kobo.Kobo, project: Project, result: Result) -> None:
    path = f"/api/v2/assets/{project.asset_uid}/data/"
    params = {"query": {"_id": {"$gt": project.cursor}}, "sort": {"_id": 1}}
    async for page in k.pages(path, params):
        if not page:
            continue
        async with db.session() as s:
            result.fetched += await _upsert(s, project.id, page)
            top = max(int(r["_id"]) for r in page if isinstance(r.get("_id"), int))
            await s.execute(update(Project).where(Project.id == project.id).values(cursor=top))
        project.cursor = top


async def _reconcile(k: kobo.Kobo, project: Project, result: Result) -> None:
    path = f"/api/v2/assets/{project.asset_uid}/data/"
    remote: dict[int, tuple[str | None, str | None]] = {}
    async for page in k.pages(path, {"fields": PROJECTION}):
        for r in page:
            if isinstance(r.get("_id"), int):
                instance = r.get("meta/instanceID")
                remote[r["_id"]] = (instance if isinstance(instance, str) else None, _validation(r))
    async with db.session() as s:
        local = {
            row.kobo_id: (row.instance_id, row.validation_status)
            for row in await s.execute(
                select(
                    Submission.kobo_id, Submission.instance_id, Submission.validation_status
                ).where(Submission.project_id == project.id)
            )
        }
    # Rows past the cursor arrived after the incremental pull; the next poll takes them.
    remote = {i: v for i, v in remote.items() if i <= project.cursor}
    gone = sorted(set(local) - set(remote))
    # New to us, edited (new instanceID) or re-validated: fetch the whole row again, so
    # the cached JSON (with its full `_validation_status`) is exactly Kobo's.
    refetch = sorted(i for i, v in remote.items() if local.get(i) != v)
    for start in range(0, len(refetch), REFETCH_BATCH):
        ids = refetch[start : start + REFETCH_BATCH]
        rows: list[dict[str, Any]] = []
        async for page in k.pages(path, {"query": {"_id": {"$in": ids}}}):
            rows += page
        async with db.session() as s:
            result.updated += await _upsert(s, project.id, rows)
    if gone:
        async with db.session() as s:
            await s.execute(
                delete(Submission).where(
                    Submission.project_id == project.id, Submission.kobo_id.in_(gone)
                )
            )
        result.deleted = len(gone)
    result.reconciled = True


async def _store_form(project: Project, asset: dict[str, Any], result: Result) -> None:
    version = asset.get("deployed_version_id")
    content = asset.get("content")
    if not isinstance(version, str) or version == project.deployed_version_id:
        return
    if isinstance(content, dict):
        async with db.session() as s:
            await s.execute(
                insert(FormVersion)
                .values(project_id=project.id, version_id=version, content=content)
                .on_conflict_do_nothing()
            )
    result.form_changed = True


async def poll(project_id: int, *, force: bool = False) -> Result:
    """Poll one project now and record the run. `force` always reconciles."""
    settings = get_settings()
    started = datetime.now(UTC)
    t0 = time.monotonic()
    result = Result()
    async with db.session() as s:
        project = await s.get(Project, project_id)
        if project is None:
            return Result(status="missing", error="No such project.")
        usable = await credentials.usable(s, project.owner_id, project.server)
        every = await interval(s, project.id)
        owner = await s.get(Owner, project.owner_id)
        username = owner.username if owner else ""
        confirmed_at = project.role_confirmed_at
    next_at = _next(started, every)
    asset: dict[str, Any] = {}
    if usable is None:
        result.status, result.error = (
            NEEDS_ACCOUNT,
            (
                "Add your dashboard account's token in Kobo access, and share the project with "
                "it as view-only."
            ),
        )
        next_at = None
    else:
        try:
            async with kobo.Kobo(project.server, usable.token) as k:
                asset = await k.get(f"/api/v2/assets/{project.asset_uid}/")
                if not isinstance(asset, dict):
                    raise kobo.KoboError("Kobo sent an unexpected project.")
                count = asset.get("deployment__submission_count")
                if not may_read(asset, username, confirmed_at, started):
                    result.status = NOT_MANAGER
                    result.error = (
                        f"{username} no longer owns or manages this project in KoboToolbox, "
                        "or that hasn't been confirmed for "
                        f"{ROLE_CONFIRMED_FOR.days} days, so its data isn't shown. To "
                        "confirm it, ask your assistant to refresh the dashboard."
                    )
                    next_at = started + timedelta(seconds=max(NO_ACCESS_RETRY, every or 0))
                elif isinstance(count, int) and count > settings.max_submissions:
                    result.status = TOO_LARGE
                    result.error = (
                        f"The project has {count} submissions; dashboards handle up to "
                        f"{settings.max_submissions}."
                    )
                else:
                    await _store_form(project, asset, result)
                    last_time = asset.get("deployment__last_submission_time")
                    due = (
                        force
                        or project.row_count < settings.reconcile_always_below
                        or project.runs_since_reconcile + 1 >= settings.reconcile_every
                    )
                    if due or last_time != project.last_submission_time or not project.cursor:
                        await _incremental(k, project, result)
                    if due:
                        await _reconcile(k, project, result)
        except kobo.TokenRefused as exc:
            result.status, result.error, next_at = TOKEN_REFUSED, str(exc), None
        except kobo.NoAccess as exc:
            result.status, result.error = NO_ACCESS, str(exc)
            next_at = started + timedelta(seconds=max(NO_ACCESS_RETRY, every or 0))
        except kobo.KoboError as exc:
            result.status, result.error = FAILING, str(exc)
    await _finish(project, asset, result, started, t0, next_at, usable)
    return result


async def _finish(
    project: Project,
    asset: dict[str, Any],
    result: Result,
    started: datetime,
    t0: float,
    next_at: datetime | None,
    usable: credentials.Usable | None,
) -> None:
    now = datetime.now(UTC)
    async with db.session() as s:
        p = await s.get(Project, project.id, with_for_update=True)
        assert p is not None
        if p.not_manager_since and result.status not in (OK, TOO_LARGE, NOT_MANAGER):
            # The role couldn't be checked (Kobo down, a refused token): the data stays
            # withdrawn until a poll confirms the role again.
            result.status, result.error = NOT_MANAGER, p.last_error
        status_changed = p.status != result.status
        if status_changed and NOT_MANAGER in (p.status, result.status):
            # Open pages refetch: the note instead of the figures, or the figures again.
            result.shown_changed = True
        if result.status == NOT_MANAGER:
            p.not_manager_since = p.not_manager_since or now
            if now - p.not_manager_since >= NOT_MANAGER_PURGE and p.row_count:
                await _purge(s, p)
                result.shown_changed = True
        elif result.status in (OK, TOO_LARGE):  # the role was checked, and holds
            p.not_manager_since = None
        p.status, p.last_error, p.last_poll_at = result.status, result.error, now
        p.next_poll_at = next_at
        if result.status == OK:
            p.last_ok_at = now
            if isinstance(asset.get("name"), str):
                p.name = asset["name"]
            if isinstance(asset.get("deployed_version_id"), str):
                p.deployed_version_id = asset["deployed_version_id"]
            last_time = asset.get("deployment__last_submission_time")
            p.last_submission_time = last_time if isinstance(last_time, str) else None
            p.runs_since_reconcile = 0 if result.reconciled else p.runs_since_reconcile + 1
            p.row_count = int(
                await s.scalar(
                    select(func.count())
                    .select_from(Submission)
                    .where(Submission.project_id == p.id)
                )
                or 0
            )
        if result.changed:
            p.data_version += 1
        if result.changed or status_changed:
            # "project:data_version:status"; open browsers refetch or show the state.
            await s.execute(
                text("SELECT pg_notify(:c, :m)"),
                {"c": CHANNEL, "m": f"{p.id}:{p.data_version}:{p.status}"},
            )
        if usable is not None:
            cred = await credentials.for_owner(s, p.owner_id, p.server)
            if cred is not None:
                cred.last_used_at = now
                cred.last_error = result.error if result.status == TOKEN_REFUSED else None
        s.add(
            PollRun(
                project_id=p.id,
                started_at=started,
                duration_ms=int((time.monotonic() - t0) * 1000),
                fetched=result.fetched,
                updated=result.updated,
                deleted=result.deleted,
                reconciled=result.reconciled,
                error=result.error,
            )
        )


async def _purge(s: AsyncSession, p: Project) -> None:
    """Forget a former owner or manager's copy of the data; if they get the role back,
    the next poll reads it all again."""
    for table in (Submission, FormVersion):
        await s.execute(delete(table).where(table.project_id == p.id))
    p.cursor, p.row_count, p.runs_since_reconcile = 0, 0, 0
    p.deployed_version_id = p.last_submission_time = None
