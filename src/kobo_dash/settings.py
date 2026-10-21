"""Dashboard settings the owner changes in the admin page (plan, "Owner admin").

Settings that live in the spec (theme, language, minimum group size, the "approved
only" base condition, the title text) are saved as a new spec revision by "admin", so
they can be undone like any layout edit. The rest live on the dashboard row: refresh,
access, indexing, embedding, the logo and the link itself.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import access, dashboards, house, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.config import get_settings
from kobo_dash.models import (
    OFFLINE,
    PUBLIC,
    Boundary,
    Dashboard,
    DashboardImage,
    DashboardSource,
    FormVersion,
    NarrativeCitation,
    NarrativePublication,
    PollRun,
    Project,
    SpecRevision,
    Submission,
)

REFRESH_CHOICES = {
    0: "Manual only",
    300: "Every 5 minutes",
    900: "Every 15 minutes",
    3600: "Every hour",
    6 * 3600: "Every 6 hours",
    24 * 3600: "Once a day",
}
LOGO_TYPES = {"image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8\xff", "image/webp": b"RIFF"}
MAX_LOGO = 200_000
MAX_EMBED_ORIGINS = 10
APPROVED = specs.Condition(field="_validation_status", op="eq", value="validation_status_approved")
DELETE_TTL = timedelta(minutes=10)


class SettingProblem(Exception):
    """A setting that can't be applied; the message is safe to show."""


# -- what leaves the server as raw values ------------------------------------------


@dataclass
class Exposure:
    field: str
    label: str
    where: str
    sensitive: bool


def exposure(spec: specs.Spec, form: forms.Form | dict[str, forms.Form] | None) -> list[Exposure]:
    """Fields whose answers reach viewers as they were written, not as counts: table
    columns, free-text answers in bars (their top values), free-text select filters
    (their values become the choices), the enumerator's username, and tooltip values
    per map cell or as a free-text mode. `form`: main's, or each dataset's; a field
    on a dataset other than the spec's is named with it (`dataset.field`). Flagged
    besides: an uploaded table's columns (the owner's own data) and join keys (ids are
    personal data more often than not)."""
    found: dict[tuple[str, str], Exposure] = {}
    keys = {
        x
        for d in spec.datasets
        for st in [*d.steps, *(st for i in d.from_ for st in i.steps)]
        if st.op in ("lookup", "rollup")
        for pair in st.on
        for x in (pair.field, pair.other)
    }

    def form_of(dataset: str) -> forms.Form | None:
        return form.get(dataset) if isinstance(form, dict) else form

    def add(dataset: str, xpath: str, where: str, sensitive: bool = False) -> None:
        f = form_of(dataset)
        q = f.get(xpath) if f else None
        label = (q.label if q else None) or xpath
        sensitive = (
            sensitive
            or xpath == "_submitted_by"
            or xpath in keys
            or (q is not None and (q.kind in (forms.TEXT, forms.GEO) or q.origin == "table"))
        )
        name = xpath if dataset == spec.dataset else f"{dataset}.{xpath}"
        if (dataset, xpath) not in found:
            found[(dataset, xpath)] = Exposure(name, label, where, sensitive)
        elif sensitive:
            found[(dataset, xpath)].sensitive = True

    def kind(dataset: str, xpath: str | None) -> str | None:
        f = form_of(dataset)
        q = f.get(xpath) if f and xpath else None
        return q.kind if q else None

    for w in spec.widgets():
        ds = spec.dataset_of(w)
        if w.type == "table":
            for c in w.columns:
                add(ds, c, f"table {w.title or w.id}")
        elif w.type in ("bar", "donut") and kind(ds, w.field) == forms.TEXT:
            add(ds, w.field, f"chart {w.title or w.id}")
    for f in spec.filters:
        if f.kind != "select":
            continue
        for ds, xpath in ((f.dataset or spec.dataset, f.field), *f.also.items()):
            if kind(ds, xpath) == forms.TEXT:
                add(ds, xpath, f"filter {f.id}")
    for w in spec.widgets():
        if w.type == "map" and w.options.precision >= 4:
            # Grouped to about 10 m or finer: close to where each person was.
            where = f"map {w.title or w.id} (precision {w.options.precision})"
            add(spec.dataset_of(w), w.field, where, sensitive=True)
    for w in spec.widgets():
        # Tooltip extras: a free-text mode is an answer as written, and a value per map
        # cell can be one person's answer at their location (tooltips-plan, decision 5).
        ds = spec.dataset_of(w)
        tooltip = getattr(w, "tooltip", None)
        for x in tooltip.extra if tooltip else []:
            k = kind(ds, x.measure.field)
            if k is None:
                continue
            if w.type == "map" or (x.measure.op == "mode" and k == forms.TEXT):
                sensitive = w.type == "map" and w.options.precision >= 4
                add(ds, x.measure.field, f"tooltip on {w.title or w.id}", sensitive)
    return list(found.values())


# -- spec-held settings -------------------------------------------------------------


async def _revise(s: AsyncSession, d: Dashboard, change, note: str) -> list[str]:
    spec, _ = await views.current_spec(s, d)
    raw = spec.dump()
    change(raw)
    _, problems = await views.save_spec(s, d, raw, "admin", note)
    return problems


async def presentation(
    s: AsyncSession,
    d: Dashboard,
    *,
    title: str,
    language: str | None,
    style: str,
    mode: str,
    axes: dict[str, str | None],
    accent: str | None,
    min_n: int | None,
    approved_only: bool,
) -> None:
    title = title.strip()[: dashboards.MAX_TITLE]
    if not title:
        raise SettingProblem("A dashboard needs a title.")
    if style not in house.STYLES:
        raise SettingProblem("Choose a style.")
    if mode not in house.MODES:
        raise SettingProblem("Choose light, dark or the viewer's device.")
    for axis, value in axes.items():
        if axis not in house.AXES or (value and value not in house.AXES[axis]):
            raise SettingProblem(f"Choose a value for {axis} from the list.")
    if accent and not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise SettingProblem("The accent colour must look like #2f6fdf.")
    if min_n is not None and not 1 <= min_n <= 1000:
        raise SettingProblem("The minimum group size is between 1 and 1000.")
    d.title = title

    def change(raw: dict[str, Any]) -> None:
        if isinstance(raw.get("title"), dict):
            raw["title"]["default"] = title
        else:
            raw.pop("title", None)  # the dashboard's own title shows
        raw["language"] = language or None
        # The style, then only the axes that differ from it, as hum-comms' compactLook().
        kept = {k: v for k, v in raw.get("theme", {}).items() if k in ("logo",)}
        raw["theme"] = kept | {"style": style, "mode": mode, "accent": accent or None}
        raw["theme"] |= house.compact(style, axes)
        raw["min_n"] = min_n
        base = [c for c in raw.get("base", []) if c != APPROVED.model_dump(exclude_none=True)]
        raw["base"] = ([APPROVED.model_dump(exclude_none=True)] if approved_only else []) + base
        for key in ("language", "min_n"):
            if raw.get(key) is None:
                raw.pop(key, None)
        raw["theme"] = {k: v for k, v in raw["theme"].items() if v is not None}

    await _revise(s, d, change, "Presentation and data settings")


def approved_only(spec: specs.Spec) -> bool:
    return APPROVED in spec.base


async def restore(s: AsyncSession, d: Dashboard, revision_id: int) -> SpecRevision:
    rev = await s.get(SpecRevision, revision_id)
    if rev is None or rev.dashboard_id != d.id:
        raise SettingProblem("No such revision of this dashboard.")
    new, _ = await views.save_spec(s, d, rev.spec, "admin", f"Restored revision {rev.id}")
    return new


async def revisions(s: AsyncSession, d: Dashboard, limit: int = 20) -> list[SpecRevision]:
    rows = await s.scalars(
        select(SpecRevision)
        .where(SpecRevision.dashboard_id == d.id)
        .order_by(SpecRevision.id.desc())
        .limit(limit)
    )
    return list(rows)


# -- dashboard-held settings --------------------------------------------------------


def set_refresh(d: Dashboard, seconds: int) -> None:
    if seconds not in REFRESH_CHOICES:
        raise SettingProblem("Choose a refresh interval.")
    d.refresh_seconds = seconds


def _origin(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/"):
        raise SettingProblem(f"{value.strip()!r} isn't an https origin like https://example.org.")
    return f"https://{parts.netloc.lower()}"


def set_link_options(d: Dashboard, *, allow_indexing: bool, embed_origins: str) -> None:
    origins = [_origin(v) for v in re.split(r"[\s,]+", embed_origins) if v.strip()]
    if len(origins) > MAX_EMBED_ORIGINS:
        raise SettingProblem(f"At most {MAX_EMBED_ORIGINS} sites can embed a dashboard.")
    settings = dict(d.settings or {})
    settings["allow_indexing"] = allow_indexing
    settings["embed_origins"] = list(dict.fromkeys(origins))
    d.settings = settings


async def new_link(s: AsyncSession, d: Dashboard) -> None:
    """A new slug: the old link stops working, and open viewers of it are closed."""
    await s.execute(
        text("SELECT pg_notify(:c, :m)"),
        {"c": access.ACCESS_CHANNEL, "m": f"{d.id}:{d.password_version}:{OFFLINE}"},
    )
    d.slug = dashboards.new_slug()


def set_logo(d: Dashboard, data: bytes, content_type: str) -> None:
    magic = LOGO_TYPES.get(content_type)
    if magic is None or not data.startswith(magic):
        raise SettingProblem("The logo must be a PNG, JPEG or WebP image.")
    if len(data) > MAX_LOGO:
        raise SettingProblem(f"The logo must be under {MAX_LOGO // 1000} KB.")
    d.logo, d.logo_type = data, content_type
    d.logo_digest = hashlib.sha256(data).hexdigest()[:12]


def remove_logo(d: Dashboard) -> None:
    d.logo, d.logo_type, d.logo_digest = None, None, None


def logo_url(d: Dashboard) -> str | None:
    return f"/logo/{d.slug}/{d.logo_digest}" if d.logo_digest else None


# -- delete -----------------------------------------------------------------------


def _deletes() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="kobo-dash delete")


def delete_token(d: Dashboard) -> str:
    """The second step's token, bound to this dashboard and its current revision."""
    return _deletes().dumps({"d": d.id, "r": d.spec_revision_id})


def delete_token_ok(d: Dashboard, token: str) -> bool:
    try:
        value = _deletes().loads(token, max_age=int(DELETE_TTL.total_seconds()))
    except BadSignature:
        return False
    return value == {"d": d.id, "r": d.spec_revision_id}


async def delete_dashboard(s: AsyncSession, d: Dashboard) -> bool:
    """Delete the dashboard, its revisions and its sources; the cache of each of its
    projects that no other dashboard reads goes too. Kobo is never touched. Returns
    whether any cache went."""
    await s.execute(
        text("SELECT pg_notify(:c, :m)"),
        {"c": access.ACCESS_CHANNEL, "m": f"{d.id}:{d.password_version}:{OFFLINE}"},
    )
    project_ids = [x.project_id for x in d.sources if x.project_id]
    d.spec_revision_id = None
    await s.flush()
    gone = select(NarrativePublication.id).where(NarrativePublication.dashboard_id == d.id)
    await s.execute(delete(NarrativeCitation).where(NarrativeCitation.publication_id.in_(gone)))
    await s.execute(delete(NarrativePublication).where(NarrativePublication.dashboard_id == d.id))
    await s.execute(delete(SpecRevision).where(SpecRevision.dashboard_id == d.id))
    await s.execute(delete(Boundary).where(Boundary.dashboard_id == d.id))
    await s.execute(delete(DashboardImage).where(DashboardImage.dashboard_id == d.id))
    await s.delete(d)
    await s.flush()
    return any([await purge_unused(s, pid) for pid in project_ids])


async def purge_unused(s: AsyncSession, project_id: int) -> bool:
    """Delete a project's cache (submissions, form versions, poll runs) and its row if
    no dashboard reads it any more. Returns whether it went."""
    others = await s.scalar(
        select(func.count())
        .select_from(DashboardSource)
        .where(DashboardSource.project_id == project_id)
    )
    if others:
        return False
    for table in (Submission, FormVersion, PollRun):
        await s.execute(delete(table).where(table.project_id == project_id))
    await s.execute(delete(Project).where(Project.id == project_id))
    return True


def is_public(d: Dashboard) -> bool:
    return access.effective(d) == PUBLIC
