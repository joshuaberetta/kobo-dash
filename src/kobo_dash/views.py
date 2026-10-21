"""Running the engine for a dashboard: its spec, its project's cached rows and form.

Rows are cached in memory per (project, data_version), forms per (project, version)
and payloads per (data_version, spec revision, widget, filters, language, table args),
so many viewers of one dashboard cost one computation. A poll that changes data bumps
data_version, which makes new keys; old entries age out of the LRUs. Cached payloads are
shared: callers must not change them.
"""

import json
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import boundaries, calc, dashboards, datasets, describe, engine, geo, house, tables
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.models import (
    NOT_MANAGER,
    Boundary,
    Dashboard,
    FormVersion,
    Owner,
    Project,
    SpecRevision,
    Submission,
    Table,
)

LAYOUT_CHANNEL = "dash_layout"
ROW_SETS = 8
FORMS = 32
PAYLOADS = 4096


class Lru(OrderedDict):
    def __init__(self, size: int) -> None:
        super().__init__()
        self.size = size

    def get_or(self, key: Any, make: Any) -> Any:
        if key in self:
            self.move_to_end(key)
            return self[key]
        value = self[key] = make()
        if len(self) > self.size:
            self.popitem(last=False)
        return value


_rows: Lru = Lru(ROW_SETS)
# Rows with a spec's calculated fields added, per (project, data_version, definitions).
_calculated: Lru = Lru(ROW_SETS)
# Point-in-polygon indexes of boundary layers, per layer version (a Boundary row id:
# saving a layer again makes a new row).
_indexes: Lru = Lru(16)
_forms: Lru = Lru(FORMS)
_payloads: Lru = Lru(PAYLOADS)
# Built datasets (rows and report), per (definition, the versions of what they read),
# and their forms per language.
_built: Lru = Lru(ROW_SETS)
_built_forms: Lru = Lru(FORMS)


class NotReady(Exception):
    """No spec yet, or no data/form yet; the message is safe to show."""


def clear_caches() -> None:
    for cache in (_rows, _calculated, _indexes, _forms, _payloads, _built, _built_forms):
        cache.clear()


async def rows(s: AsyncSession, project: Project) -> list[engine.Row]:
    key = (project.id, project.data_version)
    if key in _rows:
        return _rows.get_or(key, list)
    found = list(
        await s.scalars(
            select(Submission.data)
            .where(Submission.project_id == project.id)
            .order_by(Submission.kobo_id)
        )
    )
    return _rows.get_or(key, lambda: found)


async def form_content(s: AsyncSession, project: Project) -> dict[str, Any] | None:
    if not project.deployed_version_id:
        return None
    return await s.scalar(
        select(FormVersion.content).where(
            FormVersion.project_id == project.id,
            FormVersion.version_id == project.deployed_version_id,
        )
    )


async def form(s: AsyncSession, project: Project, language: str | None) -> forms.Form:
    key = (project.id, project.deployed_version_id, language)
    if key in _forms:
        return _forms.get_or(key, lambda: None)
    content = await form_content(s, project)
    if content is None:
        raise NotReady("The project hasn't been read from Kobo yet.")
    return _forms.get_or(key, lambda: forms.build(content, language))


async def current_spec(s: AsyncSession, d: Dashboard) -> tuple[specs.Spec, SpecRevision]:
    if d.spec_revision_id is None:
        raise NotReady("This dashboard has no layout yet.")
    rev = await s.get(SpecRevision, d.spec_revision_id)
    assert rev is not None
    return specs.parse(rev.spec), rev


async def save_spec(
    s: AsyncSession, d: Dashboard, raw: Any, author: str, note: str | None = None
) -> tuple[SpecRevision, list[str]]:
    """Validate and store a new revision. Returns it with the problems found against
    the deployed form (empty if it fits, or if the form isn't known yet). Raises
    pydantic.ValidationError for a spec that isn't valid at all."""
    spec = specs.parse(raw)
    problems, _ = await check(s, d, spec)
    rev = SpecRevision(dashboard_id=d.id, spec=spec.dump(), author=author, note=note)
    s.add(rev)
    await s.flush()
    d.spec_revision_id = rev.id
    d.updated_at = datetime.now(UTC)
    # Open viewers re-render on this (step 4).
    await s.execute(
        text("SELECT pg_notify(:c, :m)"), {"c": LAYOUT_CHANNEL, "m": f"{d.id}:{rev.id}"}
    )
    return rev, problems


async def areas(s: AsyncSession, d: Dashboard, spec: specs.Spec) -> tuple[calc.Areas, list[int]]:
    """Indexes of the boundary layers the spec's area fields use, and their versions."""
    wanted = {c.boundary for c in spec.every_calculated() if c.kind == "area"}
    if not wanted:
        return {}, []
    found = (
        await s.execute(
            select(Boundary.key, Boundary.id).where(
                Boundary.dashboard_id == d.id, Boundary.key.in_(wanted)
            )
        )
    ).all()
    out: calc.Areas = {}
    for key, bid in found:
        if bid not in _indexes:
            geojson = await s.scalar(select(Boundary.geojson).where(Boundary.id == bid))
            _indexes.get_or(bid, lambda g=geojson: geo.Index((g or {}).get("features", [])))
        out[key] = _indexes.get_or(bid, lambda: geo.Index([]))
    return out, sorted(bid for _, bid in found)


async def check(
    s: AsyncSession, d: Dashboard, spec: specs.Spec
) -> tuple[list[str], dict[str, forms.Form]]:
    """Problems with the spec against its projects' deployed forms, and each dataset's
    form in the spec's language (datasets.check). Projects not read yet aren't
    checked."""
    found: dict[str, forms.Form] = {}
    for x in d.sources:
        if x.table is not None:
            found[x.alias] = tables.form(x.table)
            continue
        content = await form_content(s, x.project)
        if content is not None:
            found[x.alias] = forms.build(content, spec.language)
    first = dashboards.main_alias(d)
    aliases = [first, *(x.alias for x in d.sources if x.alias != first)]
    return datasets.check(spec, aliases, found, await boundaries.keys(s, d))


@dataclass
class Data:
    """What the engine reads for a spec: each dataset's form (in one language) and
    rows, with the data reports of the explicit ones."""

    forms: dict[str, forms.Form]
    rows: dict[str, list[engine.Row]]
    # Every source's (alias, project id, data_version): payload cache keys.
    versions: list[Any]
    reports: dict[str, dict[str, Any]] = field(default_factory=dict)
    problems: dict[str, list[str]] = field(default_factory=dict)


def used(spec: specs.Spec, wanted: list[str] | None = None) -> list[str]:
    """The datasets a spec's widgets and filters read (or `wanted`), with those their
    lookups and rollups read, in definition order (so each comes after what it reads)."""
    want = set(wanted) if wanted is not None else {spec.dataset}
    if wanted is None:
        want |= {spec.dataset_of(w) for w in spec.widgets()}
        want |= {f.dataset or spec.dataset for f in spec.filters}
    for x in reversed(spec.datasets):
        if x.id in want:
            want |= set(x.uses())
    order = [specs.MAIN, *(x.id for x in spec.datasets)]
    return [x for x in order if x in want]


async def data(
    s: AsyncSession,
    d: Dashboard,
    spec: specs.Spec,
    language: str | None,
    only: list[str] | None = None,
) -> Data:
    """Build the datasets the spec uses (or `only` these), and what they read. Each is
    cached per its definition and the versions of what it reads; its form per
    language."""
    sources: dict[str, Project | Table] = {
        x.alias: x.project or x.table  # type: ignore[misc]
        for x in d.sources
    }
    if not sources:
        raise NotReady("This dashboard has no project.")
    found, area_versions = await areas(s, d, spec)
    out = Data({}, {}, [_version_of(x) for x in d.sources])
    # What lookups and rollups read, as built (in the spec's language) and by language.
    ctx = _Context({}, {}, {}, dashboards.main_alias(d) or "")
    for ds in used(spec, only):
        defn = spec.definition(ds)
        if defn is None:
            main = dashboards.main(d)
            out.forms[ds], out.rows[ds] = await computed(
                s, d, main, spec, language, found, area_versions
            )
            base = out.forms[ds]
            if language != spec.language:
                base, _ = await computed(s, d, main, spec, spec.language, found, area_versions)
            ctx.built[ds] = datasets.Other(base, out.rows[ds], ctx.first)
            ctx.keys[ds] = _key(main.id, main.data_version, spec.calculated, area_versions)  # type: ignore[union-attr]
        else:
            built, out.forms[ds] = await _explicit(
                s, defn, sources, spec, language, found, area_versions, ctx
            )
            ctx.built[ds] = datasets.Other(built.form, built.rows)
            out.rows[ds] = built.rows or []
            out.reports[ds] = built.report
            out.problems[ds] = built.problems
        ctx.forms[ds] = out.forms[ds]
    return out


@dataclass
class _Context:
    """The datasets built so far, for those after them: as built (form in the spec's
    language, and rows), their forms in the requested language, and their cache keys."""

    built: dict[str, datasets.Other]
    forms: dict[str, forms.Form]
    keys: dict[str, str]
    first: str

    def others(self, uses: list[str], by_language: bool) -> dict[str, datasets.Other]:
        alias = {specs.MAIN: self.first}
        if by_language:
            return {x: datasets.Other(self.forms[x], None, alias.get(x)) for x in uses}
        return {x: self.built[x] for x in uses}


def _version_of(x: Any) -> list[Any]:
    if x.table is not None:
        return [x.alias, "table", x.table_id, x.table.version]
    return [x.alias, x.project_id, x.project.data_version]


async def table_rows(s: AsyncSession, t: Table) -> list[engine.Row]:
    """A table's rows, typed by its columns, cached per version."""
    key = ("table", t.id, t.version)
    if key in _rows:
        return _rows.get_or(key, list)
    typed = tables.typed(t, await tables.rows(s, t))
    return _rows.get_or(key, lambda: typed)


async def _inputs(
    s: AsyncSession,
    defn: specs.DatasetDef,
    read: list[Project | Table],
    language: str | None,
    with_rows: bool,
) -> dict[str, datasets.Input]:
    got = {}
    for i, p in zip(defn.from_, read, strict=True):
        if isinstance(p, Table):
            data = await table_rows(s, p) if with_rows else None
            got[i.source] = datasets.Input(i.source, tables.form(p), data)
            continue
        try:
            f = await form(s, p, language)
        except NotReady:
            raise NotReady(f"The project {i.source!r} hasn't been read yet.") from None
        found = await rows(s, p) if with_rows else None
        got[i.source] = datasets.Input(i.source, f, found, p.status == NOT_MANAGER)
    return got


async def _explicit(
    s: AsyncSession,
    defn: specs.DatasetDef,
    sources: dict[str, Project | Table],
    spec: specs.Spec,
    language: str | None,
    found: calc.Areas,
    area_versions: list[int],
    ctx: _Context,
) -> tuple[datasets.Built, forms.Form]:
    """A defined dataset, built (cached) and its form in `language`."""
    missing = [i.source for i in defn.from_ if i.source not in sources]
    if missing:
        raise NotReady(f"Dataset {defn.id} reads {missing[0]!r}, which the dashboard doesn't.")
    read = [sources[i.source] for i in defn.from_]
    total = sum(p.row_count for p in read)
    if total > datasets.MAX_INPUT_ROWS:
        raise NotReady(
            f"Dataset {defn.id} reads {total} rows; datasets read up to {datasets.MAX_INPUT_ROWS}."
        )
    versions = [
        ["table", p.id, p.version]
        if isinstance(p, Table)
        else [p.id, p.data_version, p.deployed_version_id]
        for p in read
    ]
    uses = defn.uses()
    key = _key(
        defn.model_dump(mode="json", by_alias=True),
        versions,
        area_versions,
        [ctx.keys[x] for x in uses],
    )
    ctx.keys[defn.id] = key
    if key not in _built:
        given = await _inputs(s, defn, read, spec.language, True)
        try:
            made = datasets.run(defn, given, others=ctx.others(uses, False), areas=found)
        except datasets.TooLarge as exc:
            raise NotReady(str(exc)) from None
        _built.get_or(key, lambda: made)
    built: datasets.Built = _built.get_or(key, lambda: None)
    lang_key = _key(key, language)
    if lang_key not in _built_forms:
        given = await _inputs(s, defn, read, language, False)
        schema = datasets.run(
            defn, given, others=ctx.others(uses, True), areas=found, learned=built.learned
        ).form
        _built_forms.get_or(lang_key, lambda: schema)
    return built, _built_forms.get_or(lang_key, lambda: built.form)


async def computed(
    s: AsyncSession,
    d: Dashboard,
    project: Project | None,
    spec: specs.Spec,
    language: str | None,
    found: calc.Areas | None = None,
    versions: list[int] | None = None,
) -> tuple[forms.Form, list[engine.Row]]:
    """The implicit main dataset: the first project's form in `language` and its
    cached rows, both with the spec's top-level calculated fields added."""
    if project is None:
        raise NotReady("This dashboard has no project.")
    if project.status == NOT_MANAGER:
        raise NotReady(
            "The dashboard's owner no longer owns or manages this project in KoboToolbox, "
            "so its data isn't shown."
        )
    if found is None or versions is None:
        found, versions = await areas(s, d, spec)
    f = calc.form(spec, await form(s, project, language), found)
    data = await rows(s, project)
    if not spec.calculated:
        return f, data
    defs = [c.model_dump(mode="json") for c in spec.calculated]
    key = _key(project.id, project.data_version, defs, versions)
    return f, _calculated.get_or(key, lambda: calc.rows(spec, f, data, found))


def _key(*parts: Any) -> str:
    return json.dumps(parts, sort_keys=True, default=str)


def _version(spec: specs.Spec, rev_id: int | None, w: Any) -> Any:
    """What a widget's payload depends on besides data, filters and language: a saved
    revision and the widget's id, or for a draft, the widget and the spec-wide settings."""
    if rev_id is not None:
        return [rev_id, w.id]
    wide = spec.model_dump(
        mode="json",
        by_alias=True,
        include={"min_n", "base", "filters", "calculated", "dataset", "datasets"},
    )
    return ["draft", w.model_dump(mode="json"), wide]


async def page(
    s: AsyncSession,
    d: Dashboard,
    page_id: str | None = None,
    filters: dict[str, Any] | None = None,
    language: str | None = None,
    draft: specs.Spec | None = None,
    cross: Any = None,
) -> dict[str, Any]:
    """Every widget on one page (the first if page_id is None), with what the page needs
    around them: the page list, filters with their choices, and the data's age.

    `draft` is an unsaved spec (the layout editor's preview): computed the same way,
    cached by its content rather than a revision, and with no frames for custom HTML."""
    if draft is None:
        spec, rev = await current_spec(s, d)
        rev_id: int | None = rev.id
    else:
        spec, rev_id = draft, None
    got = await data(s, d, spec, language or spec.language)
    f = got.forms[spec.dataset]
    # The form's own name for the language ("es" -> "Español (es)"), for spec texts.
    language = f.language
    every = dashboards.projects(d)
    owner = await s.get(Owner, d.owner_id)
    owner_name = owner.username if owner else None
    chosen = next((p for p in spec.pages if p.id == page_id), None) if page_id else spec.pages[0]
    if chosen is None:
        raise NotReady(f"There is no page {page_id!r}.")

    picked = engine.cross_conditions(spec, got.forms, cross)
    selected = [c.model_dump(mode="json") for c in picked]

    def one(w: Any) -> dict[str, Any]:
        ds = spec.dataset_of(w)
        key = _key(got.versions, _version(spec, rev_id, w), filters or {}, language, selected)
        return _payloads.get_or(
            key,
            lambda: engine.compute(w, got.rows[ds], spec, got.forms[ds], filters, language, picked),
        )

    widgets = []
    for row in chosen.rows:
        out_row = []
        for w in row.widgets:
            payload = one(w)
            if w.type == "custom":
                # The frame's URL changes with the spec revision, so a new HTML reloads it;
                # its data is the payloads it uses (tables: their first page).
                payload = {
                    **payload,
                    "frame": f"/frame/{d.slug}/{w.id}?r={rev_id}" if rev_id else None,
                    "data": {u: one(spec.widget(u)) for u in w.uses},
                }
            out_row.append(payload)
        widgets.append(out_row)
    return {
        "title": engine.text_for(spec.title, language) or d.title,
        "language": f.language,
        "languages": f.languages,
        "pages": [{"id": p.id, "title": engine.text_for(p.title, language)} for p in spec.pages],
        "page": chosen.id,
        "filters": [
            _filter(fd, got.forms[own], got.rows[own], language)
            for fd in spec.filters
            for own in [fd.dataset or spec.dataset]
        ],
        "rows": widgets,
        "theme": house.payload(spec.theme),
        "cross_filter": spec.cross_filter,
        "owner": owner_name,
        "data_version": dashboards.data_version(every, dashboards.tables(d)),
        "spec_revision": rev_id,
        "as_of": stamp.isoformat() if (stamp := dashboards.as_of(every)) else None,
        "status": dashboards.status(every),
    }


def _filter(fd: specs.FilterDef, f: forms.Form, data: list[engine.Row], language: str | None):
    out: dict[str, Any] = {
        "id": fd.id,
        "kind": fd.kind,
        "field": fd.field,
        "label": engine.text_for(fd.label, language)
        or (f.get(fd.field).label if f.get(fd.field) else None)
        or fd.field,
    }
    if fd.kind == "select":
        q = f.get(fd.field)
        choices = dict(q.choices) if q and q.choices else {}
        if not choices:  # free text or metadata: the values that occur, most common first
            seen: dict[str, int] = {}
            for r in data:
                v = engine.raw(r, fd.field)
                if engine.answered(v):
                    seen[str(v)] = seen.get(str(v), 0) + 1
            choices = {v: v for v in sorted(seen, key=lambda v: -seen[v])[:200]}
        out["choices"] = [{"name": k, "label": v} for k, v in choices.items()]
    return out


async def table_page(
    s: AsyncSession,
    d: Dashboard,
    widget_id: str,
    *,
    filters: dict[str, Any] | None = None,
    language: str | None = None,
    page_no: int = 1,
    search: str = "",
    sort: str | None = None,
    descending: bool | None = None,
    draft: specs.Spec | None = None,
    cross: Any = None,
) -> dict[str, Any]:
    if draft is None:
        spec, rev = await current_spec(s, d)
        rev_id: int | None = rev.id
    else:
        spec, rev_id = draft, None
    w = spec.widget(widget_id)
    if w is None or w.type != "table":
        raise NotReady(f"There is no table {widget_id!r}.")
    ds = spec.dataset_of(w)
    got = await data(s, d, spec, language or spec.language, only=[ds])
    f, found = got.forms[ds], got.rows[ds]
    language = f.language
    args = {"page": page_no, "search": search[:200], "sort": sort, "descending": descending}
    picked = engine.cross_conditions(spec, got.forms, cross)
    selected = [c.model_dump(mode="json") for c in picked]
    key = _key(got.versions, _version(spec, rev_id, w), filters or {}, language, args, selected)
    return _payloads.get_or(
        key, lambda: engine.compute(w, found, spec, f, filters, language, picked, **args)
    )


async def preview_dataset(s: AsyncSession, d: Dashboard, raw: Any) -> dict[str, Any]:
    """An unsaved dataset definition, built from the dashboard's sources and the saved
    spec's other datasets (as if it came after them): its fields, rows, data report
    and problems (for the owner's agent; nothing is saved). Raises
    pydantic.ValidationError for a definition that isn't valid at all."""
    defn = specs.DatasetDef.model_validate(raw)
    try:
        saved = (await current_spec(s, d))[0]
        language, before = saved.language, saved.datasets
    except NotReady:
        language, before = None, []
    others = [x.dump() for x in before if x.id != defn.id]
    spec = specs.parse(
        {"pages": [{"id": "p"}], "language": language, "datasets": [*others, defn.dump()]}
    )
    problems, _ = await check(s, d, spec)
    got = await data(s, d, spec, language, only=[defn.id])
    f = got.forms[defn.id]
    fields = []
    for xpath in f.questions:
        q = f.questions[xpath]
        item: dict[str, Any] = {"field": xpath, "label": q.label, "kind": q.kind}
        if q.choices:
            item["choices"] = dict(list(q.choices.items())[:30])
            if len(q.choices) > 30:
                item["more_choices"] = len(q.choices) - 30
        fields.append(item)
    # Submission metadata the rows carry (a table's rows have none).
    sample = got.rows[defn.id][:50]
    for xpath, kind in forms.META.items():
        if xpath not in f.questions and any(xpath in r for r in sample):
            fields.append({"field": xpath, "label": None, "kind": kind, "metadata": True})
    return {
        "dataset": defn.id,
        "rows": len(got.rows[defn.id]),
        "fields": fields,
        "report": got.reports[defn.id],
        "problems": problems,
    }


async def describe_sources(s: AsyncSession, d: Dashboard) -> dict[str, Any]:
    """The dashboard's sources for the owner's agent (describe.py): fields, repeat
    groups, key candidates, how fields line up and which could link them."""
    try:
        language = (await current_spec(s, d))[0].language
    except NotReady:
        language = None
    found = []
    for x in d.sources:
        if x.table is not None:
            t = x.table
            found.append(
                describe.Source(x.alias, "table", t.name, tables.form(t), await table_rows(s, t))
            )
            continue
        p = x.project
        try:
            f = await form(s, p, language)
        except NotReady:
            continue
        readable = p.status != NOT_MANAGER
        found.append(
            describe.Source(x.alias, "project", p.name, f, await rows(s, p) if readable else None)
        )
    return describe.describe(found)


async def dataset_reports(s: AsyncSession, d: Dashboard, spec: specs.Spec) -> list[dict[str, Any]]:
    """Each defined dataset's rows and report as sentences (datasets.report_lines), or
    why it can't be built: the settings page's Data card."""
    out = []
    for x in spec.datasets:
        label = engine.text_for(x.label, spec.language) if x.label else None
        item: dict[str, Any] = {"id": x.id, "label": label or x.id}
        try:
            got = await data(s, d, spec, spec.language, only=[x.id])
        except NotReady as exc:
            item["error"] = str(exc)
        else:
            item["rows"] = len(got.rows[x.id])
            item["lines"] = datasets.report_lines(got.reports[x.id])
        out.append(item)
    return out
