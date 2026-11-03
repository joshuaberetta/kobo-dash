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

from kobo_dash import (
    boundaries,
    calc,
    dashboards,
    datasets,
    describe,
    engine,
    evidence,
    geo,
    house,
    images,
    narrative,
    tables,
)
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.config import get_settings
from kobo_dash.models import (
    NOT_MANAGER,
    Boundary,
    Dashboard,
    EvidenceFinding,
    FormVersion,
    NarrativeCitation,
    NarrativePublication,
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
    for cache in (
        _rows,
        _calculated,
        _indexes,
        _forms,
        _payloads,
        _built,
        _built_forms,
        _revision_specs,
    ):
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
    problems += await evidence_problems(s, d, spec)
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
    problems, built = datasets.check(spec, aliases, found, await boundaries.keys(s, d))
    problems += specs.image_problems(spec, set(await images.listing(s, d)))
    return problems, built


async def evidence_problems(s: AsyncSession, d: Dashboard, spec: specs.Spec) -> list[str]:
    """Narratives' citations and reference markers against the owner's evidence
    library (secondary-evidence-plan.md); the map layers' codes for markers on them."""
    keys = narrative.cited_keys(spec)
    if not keys and not narrative.narratives(spec):
        return []
    library = await evidence.index(s, d.owner_id, keys)
    found = narrative.check_evidence(spec, library)
    layers = {w.boundary for w in narrative.referencing(spec) if w.type == "choropleth"}
    codes = {key: await boundaries.codes(s, d, key) for key in layers}
    return found + narrative.reference_problems(spec, library, codes)


async def spec_problems(s: AsyncSession, d: Dashboard, spec: specs.Spec) -> list[str]:
    """All of a spec's problems: against its sources' forms, and the evidence library."""
    return (await check(s, d, spec))[0] + await evidence_problems(s, d, spec)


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
        # A narrative's own values may read another dataset.
        want |= {
            v.dataset
            for w in spec.widgets()
            if w.type == "narrative"
            for v in w.values
            if v.dataset
        }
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
            "or that hasn't been confirmed recently, so its data isn't shown."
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


@dataclass
class _Page:
    """What computing a page's (or a story's) widgets needs: the spec (saved or a
    draft), its datasets, the language, the viewer's filters and cross-filter picks,
    whose view it is, the narratives' publications, and the dashboard's images."""

    d: Dashboard
    spec: specs.Spec
    rev_id: int | None
    got: Data
    language: str | None
    filters: dict[str, Any] | None
    picked: list[specs.Condition]
    owner_view: bool
    active: dict[str, NarrativePublication]
    images: dict[str, dict[str, Any]]
    image_base: str


async def _prepare(
    s: AsyncSession,
    d: Dashboard,
    language: str | None,
    draft: specs.Spec | None,
    filters: dict[str, Any] | None = None,
    cross: Any = None,
    owner_view: bool = False,
) -> _Page:
    if draft is None:
        spec, rev = await current_spec(s, d)
        rev_id: int | None = rev.id
    else:
        spec, rev_id = draft, None
    got = await data(s, d, spec, language or spec.language)
    # The form's own name for the language ("es" -> "Español (es)"), for spec texts.
    language = got.forms[spec.dataset].language
    picked = engine.cross_conditions(spec, got.forms, cross)
    has_story = any(w.type == "narrative" for w in spec.widgets())
    # A draft is the editor's, which reads images through the owner's route.
    where = "/api/d" if draft is None else "/admin/api/d"
    return _Page(
        d=d,
        spec=spec,
        rev_id=rev_id,
        got=got,
        language=language,
        filters=filters,
        picked=picked,
        owner_view=owner_view,
        active=await publications(s, d.id) if has_story else {},
        images=await images.listing(s, d),
        image_base=f"{where}/{d.slug}/images",
    )


def _one(pg: _Page, w: Any) -> dict[str, Any]:
    """A widget's computed payload, from the cache when it can be."""
    spec, got, language = pg.spec, pg.got, pg.language
    if w.type == "narrative":  # the same for every filter; it reads several datasets
        key = _key(got.versions, _version(spec, pg.rev_id, w), language)
        return _payloads.get_or(
            key, lambda: narrative.payload(w, got.rows, spec, got.forms, language)
        )
    ds = spec.dataset_of(w)
    selected = [c.model_dump(mode="json") for c in pg.picked]
    key = _key(got.versions, _version(spec, pg.rev_id, w), pg.filters or {}, language, selected)
    return _payloads.get_or(
        key,
        lambda: engine.compute(
            w, got.rows[ds], spec, got.forms[ds], pg.filters, language, pg.picked
        ),
    )


async def _shown(s: AsyncSession, pg: _Page, w: Any) -> dict[str, Any] | None:
    """A widget's payload as the page shows it; None when viewers don't get it (a
    narrative with no publication, or one that needs review on a dashboard that hides
    those)."""
    d, spec = pg.d, pg.spec
    if w.type == "narrative":
        # Drafts for the owner; for viewers, the active publication or nothing.
        pub = pg.active.get(w.id)
        if pg.owner_view:
            state = await publication_state(s, pub, w, d)
            payload = {**_one(pg, w), "draft": True, "publication": state}
        elif pub is not None:
            got_pub = await published_payload(s, d, pub, pg.language)
            if got_pub is None:
                return None
            checked = await review(s, pub, got_pub)
            if checked["needs_review"] and (d.settings or {}).get("hide_stale_narratives"):
                return None
            payload = {**got_pub, "draft": False, "published_at": _iso(pub.published_at)}
            if checked["needs_review"]:
                # Viewers get the note, not the reasons.
                payload["review"] = {
                    k: checked[k] for k in ("published_at", "responses_then", "responses_now")
                }
        else:
            return None
    elif w.type == "custom":
        # The frame's URL changes with the spec revision, so a new HTML reloads it;
        # its data is the payloads it uses (tables: their first page).
        payload = {
            **_one(pg, w),
            "frame": f"/frame/{d.slug}/{w.id}?r={pg.rev_id}" if pg.rev_id else None,
            "data": {u: _one(pg, spec.widget(u)) for u in w.uses},
        }
    elif w.type == "image":
        # Outside the payload cache: an image uploaded again under its key changes its
        # version, not the spec.
        payload = {**_one(pg, w), **_image(pg, w.image)}
    elif w.type == "about":
        payload = {**_one(pg, w), "as_of": _as_of(d), "refresh_seconds": d.refresh_seconds}
    else:
        payload = _one(pg, w)
    if getattr(w, "reference", None):
        payload = {
            **payload,
            "reference": [r.model_dump(mode="json", exclude_none=True) for r in w.reference],
        }
    return payload


async def _page_rows(
    s: AsyncSession, pg: _Page, chosen: specs.Page
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """A page's payloads row by row (rows left with nothing to show left out), and
    each row's id and width."""
    rows: list[list[dict[str, Any]]] = []
    options: list[dict[str, Any]] = []
    for row in chosen.rows:
        if row.scrolly is not None:
            found = await _scrolly(s, pg, row)
            out = [found] if found else []
        else:
            out = [p for w in row.widgets or [] if (p := await _shown(s, pg, w)) is not None]
        if out:
            rows.append(out)
            options.append({k: v for k, v in (("id", row.id), ("width", row.width)) if v})
    return rows, options


def _around(pg: _Page) -> dict[str, Any]:
    """What a page or a story carries besides its widgets."""
    d, spec, got, language = pg.d, pg.spec, pg.got, pg.language
    f = got.forms[spec.dataset]
    every = dashboards.projects(d)
    return {
        "format": spec.format,
        "title": engine.text_for(spec.title, language) or d.title,
        "language": f.language,
        "languages": f.languages,
        "pages": [_page_meta(p, language) for p in spec.pages],
        "filters": [
            _filter(fd, got.forms[own], got.rows[own], language)
            for fd in spec.filters
            for own in [fd.dataset or spec.dataset]
        ],
        "theme": house.payload(spec.theme),
        "cross_filter": spec.cross_filter,
        "data_version": dashboards.data_version(every, dashboards.tables(d)),
        "spec_revision": pg.rev_id,
        "narrative_version": narrative_version(d),
        "as_of": _as_of(d),
        "status": dashboards.status(every),
    }


def _page_meta(p: specs.Page, language: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": p.id, "title": engine.text_for(p.title, language)}
    for key in ("kicker", "intro"):
        value = engine.text_for(getattr(p, key), language)
        if value:
            out[key] = value
    if p.explore:
        out["explore"] = True
    return out


async def page(
    s: AsyncSession,
    d: Dashboard,
    page_id: str | None = None,
    filters: dict[str, Any] | None = None,
    language: str | None = None,
    draft: specs.Spec | None = None,
    cross: Any = None,
    owner_view: bool = False,
) -> dict[str, Any]:
    """Every widget on one page (the first if page_id is None), with what the page needs
    around them: the page list, filters with their choices, and the data's age.

    `draft` is an unsaved spec (the layout editor's preview): computed the same way,
    cached by its content rather than a revision, and with no frames for custom HTML.

    Narratives are drafts until published (secondary-evidence-plan.md): only the
    owner's views (`owner_view`: the owner API and the editor) include drafts; viewers
    get the active publication, if any."""
    pg = await _prepare(s, d, language, draft, filters, cross, owner_view)
    pages = pg.spec.pages
    chosen = next((p for p in pages if p.id == page_id), None) if page_id else pages[0]
    if chosen is None:
        raise NotReady(f"There is no page {page_id!r}.")
    rows, options = await _page_rows(s, pg, chosen)
    await _cite(s, d, rows, pg.language, owner_view)
    head = await _with_owner(s, pg)
    return {**head, "page": chosen.id, "rows": rows, "row_options": options}


async def story(
    s: AsyncSession,
    d: Dashboard,
    language: str | None = None,
    draft: specs.Spec | None = None,
    owner_view: bool = False,
) -> dict[str, Any]:
    """Every chapter of a story at once (plans/story-plan.md, "Loading"), with no viewer
    filters or cross-filters: an explore chapter refetches through page() when its
    filters change. Works on a dashboard too, which is then read as one. Citations are
    numbered across the whole story, which is one page to its reader, and a references
    block lists the sources of all of it."""
    pg = await _prepare(s, d, language, draft, owner_view=owner_view)
    chapters = []
    for p in pg.spec.pages:
        rows, options = await _page_rows(s, pg, p)
        chapters.append({**_page_meta(p, pg.language), "rows": rows, "row_options": options})
    await _cite(s, d, [r for c in chapters for r in c["rows"]], pg.language, owner_view)
    st = pg.spec.story or specs.Story()
    photo = None
    if st.cover is not None:
        photo = {**_image(pg, st.cover.image), "alt": engine.text_for(st.cover.alt, pg.language)}
    cover = {
        "cover": photo,
        "dek": engine.text_for(st.dek, pg.language),
        "byline": engine.text_for(st.byline, pg.language),
        "date": st.date,
        "toc": st.toc,
        "progress": st.progress,
    }
    return {**(await _with_owner(s, pg)), "story": cover, "chapters": chapters}


async def _with_owner(s: AsyncSession, pg: _Page) -> dict[str, Any]:
    owner = await s.get(Owner, pg.d.owner_id)
    return {**_around(pg), "owner": owner.username if owner else None}


def flat(row: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A row's payloads, a scrolly row's graphic and step texts standing in for it."""
    if len(row) == 1 and row[0]["type"] == "scrolly":
        return [*row[0]["graphic"], *(st["text"] for st in row[0]["steps"])]
    return row


def _image(pg: _Page, key: str) -> dict[str, Any]:
    """Where to fetch an image and its size, or that it's missing."""
    found = pg.images.get(key)
    if found is None:
        return {"missing": True}
    return {
        "src": f"{pg.image_base}/{key}?v={found['version']}",
        "width": found["width"],
        "height": found["height"],
    }


def _as_of(d: Dashboard) -> str | None:
    stamp = dashboards.as_of(dashboards.projects(d))
    return stamp.isoformat() if stamp else None


async def announce_layout(s: AsyncSession, d: Dashboard) -> None:
    """Tell open viewers the page changed without a new revision (an image uploaded
    again under its key), so they fetch it again."""
    await s.execute(
        text("SELECT pg_notify(:c, :m)"),
        {"c": LAYOUT_CHANNEL, "m": f"{d.id}:{d.spec_revision_id or 0}"},
    )


async def _scrolly(s: AsyncSession, pg: _Page, row: specs.Row) -> dict[str, Any] | None:
    """A scrolly row as one payload: its graphic widgets, and for each step its text,
    the graphic widget it shows and what that marks, worked out here from the payload
    (a `top` follows the data), so the browser only applies it. For viewers, a step
    whose narrative isn't published is left out, graphic state and all; a row with no
    steps left is left out too."""
    sc = row.scrolly
    assert sc is not None
    graphic = [p for w in sc.graphic if (p := await _shown(s, pg, w)) is not None]
    by_id = {p["id"]: p for p in graphic}
    current = sc.graphic[0].id
    steps = []
    # A map stays where a step put it until another step moves it.
    focused: dict[str, Any] = {}
    for st in sc.steps:
        current = st.show or current
        if isinstance(st.focus, specs.AreaFocus):
            focused[current] = {"areas": [st.focus.area]}
        elif isinstance(st.focus, specs.AreasFocus):
            focused[current] = {"areas": list(st.focus.areas)}
        elif isinstance(st.focus, specs.BoundsFocus):
            focused[current] = {"bounds": list(st.focus.bounds)}
        elif st.focus == "all":
            focused[current] = "all"
        text_payload = await _shown(s, pg, st.text)
        if text_payload is None or current not in by_id:
            continue
        out: dict[str, Any] = {"id": st.id, "show": current, "text": text_payload}
        h, p = st.highlight, by_id[current]
        if isinstance(h, specs.RefHighlight):
            out["reference"] = h.reference
            # The answer the source's figure compares with, marked beside it.
            shown = next(w for w in sc.graphic if w.id == current)
            choice = next(
                (r.choice for r in shown.reference or [] if r.finding == h.reference), None
            )
            if choice:
                out["marks"] = [choice]
        elif isinstance(h, specs.Span):
            out["span"] = {"from": h.from_, "to": h.to}
        elif h is not None:
            out["marks"] = _top(p, h.top) if isinstance(h, specs.Top) else list(h)
        if current in focused:
            out["focus"] = focused[current]
        out["alt"] = engine.text_for(st.alt, pg.language) or _alt(p, out)
        steps.append(out)
    if not steps:
        return None
    return {"id": row.id, "type": "scrolly", "side": sc.side, "graphic": graphic, "steps": steps}


def _items(p: dict[str, Any]) -> list[tuple[str, str, float]]:
    """A graphic payload's named marks: (name, label, size), largest first."""
    if p["type"] == "ranking":
        found = [(i["name"], i["label"], i["score"]) for i in p.get("items", [])]
    elif p["type"] == "matrix":
        found = [(r["field"], r["label"], r["n"]) for r in p.get("rows", [])]
    elif p["type"] == "choropleth":
        # Shaded by a measure, the top areas are the highest values.
        size = "value" if p.get("measure") == "value" else "count"
        found = [
            (a["code"], a["label"], a[size]) for a in p.get("areas", []) if a.get(size) is not None
        ]
    elif p["type"] == "heatmap":
        found = [(r["field"], r["label"], r["n"]) for r in p.get("rows", [])] + [
            (c["name"], c["label"], c["n"] or 0) for c in p.get("columns", [])
        ]
    else:
        found = [
            (c["name"], c["label"], c["count"])
            for c in p.get("categories", [])
            if c.get("count") is not None and not c.get("missing")
        ]
    return sorted(found, key=lambda x: -x[2])


def _top(p: dict[str, Any], n: int) -> list[str]:
    return [name for name, _, _ in _items(p)[:n]]


def _alt(p: dict[str, Any], step: dict[str, Any]) -> str:
    """What the graphic shows at this step, in words, for screen readers."""
    what = p.get("title") or p["type"]
    labels = {name: label for name, label, _ in _items(p)}
    said = []
    if "span" in step:
        said.append(f"{step['span']['from']} to {step['span']['to']} highlighted")
    elif step.get("marks"):
        said.append(f"{', '.join(labels.get(m, m) for m in step['marks'])} highlighted")
    if step.get("reference"):
        mark = next(
            (r for r in p.get("reference", []) if r.get("finding") == step["reference"]), None
        )
        said.append(f"{(mark or {}).get('label') or 'a source'}'s figure beside it")
    focus = step.get("focus")
    if focus == "all":
        said.append("the whole map")
    elif isinstance(focus, dict) and "areas" in focus:
        said.append(f"zoomed to {', '.join(labels.get(a, a) for a in focus['areas'])}")
    elif isinstance(focus, dict):
        said.append("zoomed in")
    return f"{what}: {'; '.join(said)}." if said else f"{what}."


# -- narratives as published (secondary-evidence-plan.md, "Publication") ---------------

# Specs parsed per revision id: a revision never changes.
_revision_specs: Lru = Lru(64)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def narrative_version(d: Dashboard) -> int:
    """Bumped on every publish and withdraw, so a polling viewer sees the change."""
    return int((d.settings or {}).get("narrative_version", 0))


async def publications(s: AsyncSession, dashboard_id: int) -> dict[str, NarrativePublication]:
    """The active publication of each narrative, by widget id."""
    found = await s.scalars(
        select(NarrativePublication).where(
            NarrativePublication.dashboard_id == dashboard_id,
            NarrativePublication.withdrawn_at.is_(None),
        )
    )
    return {p.widget_id: p for p in found}


async def revision_spec(s: AsyncSession, revision_id: int) -> specs.Spec:
    if revision_id not in _revision_specs:
        raw = await s.scalar(select(SpecRevision.spec).where(SpecRevision.id == revision_id))
        _revision_specs.get_or(revision_id, lambda: specs.parse(raw))
    return _revision_specs.get_or(revision_id, lambda: None)


async def published_widget(s: AsyncSession, pub: NarrativePublication) -> Any:
    w = (await revision_spec(s, pub.spec_revision_id)).widget(pub.widget_id)
    return w if w is not None and w.type == "narrative" else None


async def publication_state(
    s: AsyncSession,
    pub: NarrativePublication | None,
    w: specs.Narrative,
    d: Dashboard | None = None,
) -> dict[str, Any]:
    """draft (never published), published (viewers see this text), or changed (viewers
    see the text as last published, not this draft). With `d`, also whether the
    published text needs review (`review`)."""
    if pub is None:
        return {"state": "draft"}
    then = await published_widget(s, pub)
    same = then is not None and then.model_dump(mode="json") == w.model_dump(mode="json")
    out = {
        "state": "published" if same else "changed",
        "published_at": _iso(pub.published_at),
        "published_by": pub.published_by,
        "published_revision": pub.spec_revision_id,
    }
    if d is not None:
        try:
            got = await published_payload(s, d, pub, None)
        except NotReady:
            got = None
        if got is not None:
            out["review"] = await review(s, pub, got)
    return out


def _then(pub: NarrativePublication) -> tuple[dict[str, Any], int | None]:
    snap = pub.snapshot or {}
    if "values" in snap:
        return snap["values"], snap.get("responses")
    return snap, None  # the shape before responses were kept


async def review(
    s: AsyncSession, pub: NarrativePublication, payload: dict[str, Any]
) -> dict[str, Any]:
    """Whether a published text needs a person to read it again (secondary-evidence-
    plan.md, "Drift"): its numbers moved past the thresholds, or a finding it cites was
    edited since it was published."""
    cfg = get_settings()
    values, responses = _then(pub)
    reasons = narrative.drift(values, payload["values"], cfg.drift_pct_points, cfg.drift_relative)
    edited = list(
        await s.scalars(
            select(EvidenceFinding.key)
            .join(NarrativeCitation, NarrativeCitation.finding_id == EvidenceFinding.id)
            .where(
                NarrativeCitation.publication_id == pub.id,
                EvidenceFinding.updated_at > pub.published_at,
            )
            .order_by(EvidenceFinding.key)
        )
    )
    reasons += [f"[[{k}]] was edited after this was published." for k in edited]
    return {
        "needs_review": bool(reasons),
        "reasons": reasons,
        "published_at": _iso(pub.published_at),
        "responses_then": responses,
        "responses_now": payload.get("responses"),
    }


async def published_payload(
    s: AsyncSession, d: Dashboard, pub: NarrativePublication, language: str | None
) -> dict[str, Any] | None:
    """A publication's payload: its text and placeholders as in the revision it was
    published from (with that revision's datasets), computed on today's data."""
    then = await revision_spec(s, pub.spec_revision_id)
    w = await published_widget(s, pub)
    if w is None:
        return None
    got = await data(s, d, then, language or then.language)
    lang = got.forms[then.dataset].language if then.dataset in got.forms else language
    key = _key(got.versions, ["published", pub.id], lang)
    return _payloads.get_or(key, lambda: narrative.payload(w, got.rows, then, got.forms, lang))


async def _cite(
    s: AsyncSession,
    d: Dashboard,
    rows: list[list[dict[str, Any]]],
    language: str | None,
    owner_view: bool = False,
) -> None:
    """_cite_rows over the page's rows, a scrolly row's step texts (then its graphic)
    standing in for it, in reading order."""
    flat: list[list[dict[str, Any]]] = []
    for r in rows:
        if len(r) == 1 and r[0]["type"] == "scrolly":
            sc = r[0]
            flat.append([st["text"] for st in sc["steps"]] + list(sc["graphic"]))
        else:
            flat.append(r)
    await _cite_rows(s, d, flat, language, owner_view)
    for r, done in zip(rows, flat, strict=True):
        if len(r) == 1 and r[0]["type"] == "scrolly":
            sc = r[0]
            n = len(sc["steps"])
            sc["steps"] = [{**st, "text": done[i]} for i, st in enumerate(sc["steps"])]
            sc["graphic"] = done[n:]


async def _cite_rows(
    s: AsyncSession,
    d: Dashboard,
    rows: list[list[dict[str, Any]]],
    language: str | None,
    owner_view: bool = False,
) -> None:
    """Number the page's citations in order of first use (narratives' and reference
    markers'), fill them in from the library, and give a references block the sources
    they come from. Viewers don't get a marker whose finding can't be cited."""
    keys = {k for r in rows for p in r for k in p.get("cites", [])} | {
        x["finding"] for r in rows for p in r for x in p.get("reference", [])
    }
    library = await evidence.index(s, d.owner_id, keys) if keys else {}
    numbers: dict[str, int] = {}
    cited: list[dict[str, Any]] = []
    has_references = any(p["type"] == "references" for r in rows for p in r)
    for r in rows:
        for i, p in enumerate(r):
            if p.get("reference"):
                marks = []
                for x in p["reference"]:
                    f = library.get(x["finding"])
                    if not owner_view and (f is None or not f["citable"]):
                        continue
                    c = narrative.citation(x["finding"], f, numbers, language)
                    cited.append(c)
                    marks.append(narrative.marker(x, c, f, language))
                p = r[i] = {**p, "reference": marks}
            if p["type"] != "narrative":
                continue
            found = [narrative.citation(k, library.get(k), numbers, language) for k in p["cites"]]
            cited += found
            r[i] = {**p, "citations": found, "sources_below": not has_references}
    for r in rows:
        for i, p in enumerate(r):
            if p["type"] == "references":
                r[i] = {**p, "sources": narrative.references(cited)}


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


MAX_PATHS = 60
CONTEXT_HELP = (
    "Placeholders: {{<widget>.n}}, {{<kpi>.value}}, {{<bar>.pct:<choice>}}, "
    "{{<bar>.count:<choice>}}, {{<bar>.top1.label|pct|count}} (to top3), "
    "{{<bar with by>.group:<g>.n|pct:<choice>|count:<choice>}}, "
    "{{<choropleth>.area:<code>.count|pct}} (and .value when it is shaded by a measure), "
    "{{<heatmap>.cell:<field>:<group>.value|n}}, and {{v.<id>}} for a narrative's own `values` "
    "(a measure with conditions, for a number no widget shows). Cite findings as [[key]] in "
    "the sentence that uses their figures. Every other number written in the text is a "
    "problem (years excepted). Values are over all the data, never the viewer's filters."
)


async def narrative_context(
    s: AsyncSession,
    d: Dashboard,
    page_id: str | None = None,
    theme: str | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    """What the owner's agent needs to write a narrative: each widget's placeholders
    with their values now, the narratives with their problems, and the library."""
    spec, rev = await current_spec(s, d)
    got = await data(s, d, spec, language or spec.language)
    f = got.forms[spec.dataset]
    pages = [p for p in spec.pages if page_id in (None, p.id)]
    if not pages:
        raise NotReady(f"There is no page {page_id!r}.")
    widgets: list[dict[str, Any]] = []
    stories: list[dict[str, Any]] = []
    active = await publications(s, d.id)
    for p in pages:
        for w in (w for r in p.rows for w in r.all_widgets()):
            if w.type == "narrative":
                stories.append(
                    {
                        "id": w.id,
                        "page": p.id,
                        "kind": w.kind,
                        "title": w.title,
                        **await publication_state(s, active.get(w.id), w, d),
                        "body": w.body,
                        "values": [v.id for v in w.values],
                        "placeholders": {
                            k: _short(v)
                            for k, v in narrative.resolve(
                                w, got.rows, spec, got.forms, f.language
                            ).items()
                        },
                    }
                )
                continue
            if w.type in ("text", "custom", "references"):
                continue
            ds = spec.dataset_of(w)
            if ds not in got.rows:
                continue
            found = narrative.widget_values(w, got.rows[ds], spec, got.forms[ds], f.language)
            entry: dict[str, Any] = {
                "id": w.id,
                "type": w.type,
                "page": p.id,
                "dataset": ds,
                "title": engine.text_for(getattr(w, "title", None), f.language),
            }
            for k in ("field", "by", "boundary"):
                if getattr(w, k, None):
                    entry[k] = getattr(w, k)
            if w.type == "kpi":
                entry["measure"] = w.measure.model_dump(mode="json", exclude_none=True)
            paths = list(found.items())
            entry["placeholders"] = {k: _short(v) for k, v in paths[:MAX_PATHS]}
            if len(paths) > MAX_PATHS:
                entry["more_placeholders"] = len(paths) - MAX_PATHS
            widgets.append(entry)
    ids = {x["id"] for x in stories}
    found_problems = await spec_problems(s, d, spec)
    lib = await evidence.library(s, d.owner_id, theme=theme)
    return {
        "dashboard": d.slug,
        "spec_revision": rev.id,
        "data_version": dashboards.data_version(dashboards.projects(d), dashboards.tables(d)),
        "language": f.language,
        "languages": f.languages,
        "help": CONTEXT_HELP,
        "widgets": widgets,
        "narratives": stories,
        "problems": [x for x in found_problems if any(x.startswith(f"widget {i}") for i in ids)],
        "evidence": {
            "sources": [
                {k: src[k] for k in ("key", "title", "org", "published", "url")}
                for src in lib["sources"]
            ],
            "findings": [
                {
                    k: fd[k]
                    for k in ("key", "source", "claim", "value", "unit", "area", "period", "themes")
                    if fd[k] not in (None, [])
                }
                for fd in lib["findings"]
            ],
        },
    }


def _short(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: entry[k] for k in ("value", "kind", "label", "n") if entry.get(k) is not None} | (
        {"missing": True} if entry.get("missing") else {}
    )
