"""Running the engine for a dashboard: its spec, its project's cached rows and form.

Rows are cached in memory per (project, data_version), forms per (project, version)
and payloads per (data_version, spec revision, widget, filters, language, table args),
so many viewers of one dashboard cost one computation. A poll that changes data bumps
data_version, which makes new keys; old entries age out of the LRUs. Cached payloads are
shared: callers must not change them.
"""

import json
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import boundaries, calc, engine, evidence, geo, house, narrative
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.config import get_settings
from kobo_dash.models import (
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


class NotReady(Exception):
    """No spec yet, or no data/form yet; the message is safe to show."""


def clear_caches() -> None:
    for cache in (_rows, _calculated, _indexes, _forms, _payloads, _revision_specs):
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


async def spec_problems(
    s: AsyncSession, d: Dashboard, spec: specs.Spec, f: forms.Form
) -> list[str]:
    """A spec's problems against the form, its map layers and, for narratives, the
    owner's evidence library."""
    found = specs.check(spec, f, await boundaries.keys(s, d))
    keys = narrative.cited_keys(spec)
    if not keys and not narrative.narratives(spec):
        return found
    library = await evidence.index(s, d.owner_id, keys)
    found += narrative.check_evidence(spec, library)
    layers = {w.boundary for w in narrative.referencing(spec) if w.type == "choropleth"}
    codes = {key: await boundaries.codes(s, d, key) for key in layers}
    return found + narrative.reference_problems(spec, library, codes)


async def save_spec(
    s: AsyncSession, d: Dashboard, raw: Any, author: str, note: str | None = None
) -> tuple[SpecRevision, list[str]]:
    """Validate and store a new revision. Returns it with the problems found against
    the deployed form (empty if it fits, or if the form isn't known yet). Raises
    pydantic.ValidationError for a spec that isn't valid at all."""
    spec = specs.parse(raw)
    problems: list[str] = []
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is not None:
        content = await form_content(s, project)
        if content is not None:
            problems = await spec_problems(s, d, spec, forms.build(content, spec.language))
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
    wanted = {c.boundary for c in spec.calculated if c.kind == "area"}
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


async def computed(
    s: AsyncSession, d: Dashboard, project: Project, spec: specs.Spec, language: str | None
) -> tuple[forms.Form, list[engine.Row]]:
    """The form in `language` and the cached rows, both with the spec's calculated
    fields added."""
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
    wide = spec.model_dump(mode="json", include={"min_n", "base", "filters", "calculated"})
    return ["draft", w.model_dump(mode="json"), wide]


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

    Narratives are drafts until published (secondary-evidence-plan.md step 3): only the
    owner's views (`owner_view`: the owner API and the editor) include them."""
    if draft is None:
        spec, rev = await current_spec(s, d)
        rev_id: int | None = rev.id
    else:
        spec, rev_id = draft, None
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is None:
        raise NotReady("This dashboard has no project.")
    f, data = await computed(s, d, project, spec, language or spec.language)
    # The form's own name for the language ("es" -> "Español (es)"), for spec texts.
    language = f.language
    owner = await s.get(Owner, d.owner_id)
    owner_name = owner.username if owner else None
    chosen = next((p for p in spec.pages if p.id == page_id), None) if page_id else spec.pages[0]
    if chosen is None:
        raise NotReady(f"There is no page {page_id!r}.")

    picked = engine.cross_conditions(spec, f, cross)
    selected = [c.model_dump(mode="json") for c in picked]

    def one(w: Any) -> dict[str, Any]:
        if w.type == "narrative":  # the same for every filter
            key = _key(project.data_version, _version(spec, rev_id, w), language)
            return _payloads.get_or(key, lambda: engine.compute(w, data, spec, f, None, language))
        key = _key(
            project.data_version, _version(spec, rev_id, w), filters or {}, language, selected
        )
        return _payloads.get_or(
            key, lambda: engine.compute(w, data, spec, f, filters, language, picked)
        )

    widgets: list[list[dict[str, Any]]] = []
    has_story = any(w.type == "narrative" for r in chosen.rows for w in r.widgets)
    active = await publications(s, d.id) if has_story else {}
    for row in chosen.rows:
        out_row = []
        for w in row.widgets:
            if w.type == "narrative":
                # Drafts for the owner; for viewers, the active publication or nothing.
                pub = active.get(w.id)
                if owner_view:
                    state = await publication_state(s, pub, w, d, project)
                    payload = {**one(w), "draft": True, "publication": state}
                elif pub is not None:
                    got = await published_payload(s, d, project, pub, language)
                    if got is None:
                        continue
                    checked = await review(s, pub, got)
                    if checked["needs_review"] and (d.settings or {}).get("hide_stale_narratives"):
                        continue
                    payload = {**got, "draft": False, "published_at": _iso(pub.published_at)}
                    if checked["needs_review"]:
                        # Viewers get the note, not the reasons.
                        payload["review"] = {
                            k: checked[k]
                            for k in ("published_at", "responses_then", "responses_now")
                        }
                else:
                    continue
            elif w.type == "custom":
                # The frame's URL changes with the spec revision, so a new HTML reloads it;
                # its data is the payloads it uses (tables: their first page).
                payload = {
                    **one(w),
                    "frame": f"/frame/{d.slug}/{w.id}?r={rev_id}" if rev_id else None,
                    "data": {u: one(spec.widget(u)) for u in w.uses},
                }
            else:
                payload = one(w)
            if getattr(w, "reference", None):
                payload = {
                    **payload,
                    "reference": [
                        r.model_dump(mode="json", exclude_none=True) for r in w.reference
                    ],
                }
            out_row.append(payload)
        if out_row:
            widgets.append(out_row)
    await _cite(s, d, widgets, language, owner_view)
    return {
        "title": engine.text_for(spec.title, language) or d.title,
        "language": f.language,
        "languages": f.languages,
        "pages": [{"id": p.id, "title": engine.text_for(p.title, language)} for p in spec.pages],
        "page": chosen.id,
        "filters": [_filter(fd, f, data, language) for fd in spec.filters],
        "rows": widgets,
        "theme": house.payload(spec.theme),
        "cross_filter": spec.cross_filter,
        "owner": owner_name,
        "data_version": project.data_version,
        "spec_revision": rev_id,
        "narrative_version": narrative_version(d),
        "as_of": project.last_ok_at.isoformat() if project.last_ok_at else None,
        "status": project.status,
    }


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
    project: Project | None = None,
) -> dict[str, Any]:
    """draft (never published), published (viewers see this text), or changed (viewers
    see the text as last published, not this draft). With `d` and `project`, also
    whether the published text needs review (`review`)."""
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
    if d is not None and project is not None:
        got = await published_payload(s, d, project, pub, None)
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
    s: AsyncSession,
    d: Dashboard,
    project: Project,
    pub: NarrativePublication,
    language: str | None,
) -> dict[str, Any] | None:
    """A publication's payload: its text and placeholders as in the revision it was
    published from, computed on today's data."""
    then = await revision_spec(s, pub.spec_revision_id)
    w = await published_widget(s, pub)
    if w is None:
        return None
    f, data = await computed(s, d, project, then, language)
    key = _key(project.data_version, ["published", pub.id], f.language)
    return _payloads.get_or(key, lambda: engine.compute(w, data, then, f, None, f.language))


async def _cite(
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
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is None:
        raise NotReady("This dashboard has no project.")
    f, data = await computed(s, d, project, spec, language or spec.language)
    language = f.language
    args = {"page": page_no, "search": search[:200], "sort": sort, "descending": descending}
    picked = engine.cross_conditions(spec, f, cross)
    selected = [c.model_dump(mode="json") for c in picked]
    key = _key(
        project.data_version, _version(spec, rev_id, w), filters or {}, language, args, selected
    )
    return _payloads.get_or(
        key, lambda: engine.compute(w, data, spec, f, filters, language, picked, **args)
    )


MAX_PATHS = 60
CONTEXT_HELP = (
    "Placeholders: {{<widget>.n}}, {{<kpi>.value}}, {{<bar>.pct:<choice>}}, "
    "{{<bar>.count:<choice>}}, {{<bar>.top1.label|pct|count}} (to top3), "
    "{{<bar with by>.group:<g>.n|pct:<choice>|count:<choice>}}, "
    "{{<choropleth>.area:<code>.count|pct}}, and {{v.<id>}} for a narrative's own `values` "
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
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is None:
        raise NotReady("This dashboard has no project.")
    f, data = await computed(s, d, project, spec, language or spec.language)
    pages = [p for p in spec.pages if page_id in (None, p.id)]
    if not pages:
        raise NotReady(f"There is no page {page_id!r}.")
    widgets: list[dict[str, Any]] = []
    stories: list[dict[str, Any]] = []
    active = await publications(s, d.id)
    for p in pages:
        for w in (w for r in p.rows for w in r.widgets):
            if w.type == "narrative":
                stories.append(
                    {
                        "id": w.id,
                        "page": p.id,
                        "kind": w.kind,
                        "title": w.title,
                        **await publication_state(s, active.get(w.id), w, d, project),
                        "body": w.body,
                        "values": [v.id for v in w.values],
                        "placeholders": {
                            k: _short(v)
                            for k, v in narrative.resolve(w, data, spec, f, f.language).items()
                        },
                    }
                )
                continue
            if w.type in ("text", "custom", "references"):
                continue
            found = narrative.widget_values(w, data, spec, f, f.language)
            entry: dict[str, Any] = {
                "id": w.id,
                "type": w.type,
                "page": p.id,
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
    found_problems = await spec_problems(s, d, spec, f)
    lib = await evidence.library(s, d.owner_id, theme=theme)
    return {
        "dashboard": d.slug,
        "spec_revision": rev.id,
        "data_version": project.data_version,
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
