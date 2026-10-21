"""Running the engine for a dashboard: its spec, its project's cached rows and form.

Rows are cached in memory per (project, data_version), forms per (project, version)
and payloads per (data_version, spec revision, widget, filters, language, table args),
so many viewers of one dashboard cost one computation. A poll that changes data bumps
data_version, which makes new keys; old entries age out of the LRUs. Cached payloads are
shared: callers must not change them.
"""

import json
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import boundaries, calc, engine, geo, house, images
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.models import (
    Boundary,
    Dashboard,
    FormVersion,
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
    for cache in (_rows, _calculated, _indexes, _forms, _payloads):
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
    keys = set(await images.listing(s, d))
    problems: list[str] = specs.story_problems(spec) + specs.image_problems(spec, keys)
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is not None:
        content = await form_content(s, project)
        if content is not None:
            problems = specs.check(  # (story_problems and image_problems included)
                spec, forms.build(content, spec.language), await boundaries.keys(s, d), keys
            )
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


async def announce_layout(s: AsyncSession, d: Dashboard) -> None:
    """Tell open viewers the page changed without a new revision (an image uploaded
    again under its key), so they fetch it again."""
    await s.execute(
        text("SELECT pg_notify(:c, :m)"),
        {"c": LAYOUT_CHANNEL, "m": f"{d.id}:{d.spec_revision_id or 0}"},
    )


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


@dataclass
class _Context:
    """What computing a dashboard's widgets needs: the spec (saved or a draft), the
    project, the form and rows with calculated fields, the language and the owner."""

    spec: specs.Spec
    rev_id: int | None
    project: Project
    form: forms.Form
    data: list[engine.Row]
    language: str | None
    owner: str | None
    # The dashboard's images by key, and where the page fetches them (images.py).
    images: dict[str, dict[str, Any]]
    image_base: str


async def _context(
    s: AsyncSession, d: Dashboard, language: str | None, draft: specs.Spec | None
) -> _Context:
    if draft is None:
        spec, rev = await current_spec(s, d)
        rev_id: int | None = rev.id
    else:
        spec, rev_id = draft, None
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is None:
        raise NotReady("This dashboard has no project.")
    f, data = await computed(s, d, project, spec, language or spec.language)
    owner = await s.get(Owner, d.owner_id)
    # A draft is the editor's, which reads images through the owner's route.
    where = "/api/d" if draft is None else "/admin/api/d"
    # f.language: the form's own name for the language ("es" -> "Español (es)").
    return _Context(
        images=await images.listing(s, d),
        image_base=f"{where}/{d.slug}/images",
        spec=spec,
        rev_id=rev_id,
        project=project,
        form=f,
        data=data,
        language=f.language,
        owner=owner.username if owner else None,
    )


def _widget_rows(
    c: _Context, d: Dashboard, chosen: specs.Page, filters: dict[str, Any] | None, cross: Any
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """A page's widget payloads, row by row, and each row's id and width."""
    spec, project, language = c.spec, c.project, c.language
    picked = engine.cross_conditions(spec, c.form, cross)
    selected = [x.model_dump(mode="json") for x in picked]

    def one(w: Any) -> dict[str, Any]:
        key = _key(
            project.data_version, _version(spec, c.rev_id, w), filters or {}, language, selected
        )
        return _payloads.get_or(
            key, lambda: engine.compute(w, c.data, spec, c.form, filters, language, picked)
        )

    def shown(w: Any) -> dict[str, Any]:
        payload = one(w)
        if w.type == "image":
            # Outside the payload cache: an image uploaded again under its key changes
            # its version, not the spec.
            payload = {**payload, **_image(c, w.image)}
        elif w.type == "about":
            payload = {**payload, "as_of": _as_of(project), "refresh_seconds": d.refresh_seconds}
        if w.type == "custom":
            # The frame's URL changes with the spec revision, so a new HTML reloads it;
            # its data is the payloads it uses (tables: their first page).
            payload = {
                **payload,
                "frame": f"/frame/{d.slug}/{w.id}?r={c.rev_id}" if c.rev_id else None,
                "data": {u: one(spec.widget(u)) for u in w.uses},
            }
        return payload

    widgets = []
    for row in chosen.rows:
        if row.scrolly is not None:
            widgets.append([_scrolly(row, shown, language)])
        else:
            widgets.append([shown(w) for w in row.widgets or []])
    options = [{k: v for k, v in (("id", r.id), ("width", r.width)) if v} for r in chosen.rows]
    return widgets, options


def _image(c: _Context, key: str) -> dict[str, Any]:
    """Where to fetch an image and its size, or that it's missing."""
    found = c.images.get(key)
    if found is None:
        return {"missing": True}
    return {
        "src": f"{c.image_base}/{key}?v={found['version']}",
        "width": found["width"],
        "height": found["height"],
    }


def _as_of(project: Project) -> str | None:
    return project.last_ok_at.isoformat() if project.last_ok_at else None


def _scrolly(row: specs.Row, shown: Any, language: str | None) -> dict[str, Any]:
    """A scrolly row as one payload: its graphic widgets, and for each step its text,
    the graphic widget it shows and what that marks, worked out here from the payload
    (a `top` follows the data), so the browser only applies it."""
    sc = row.scrolly
    assert sc is not None
    graphic = [shown(w) for w in sc.graphic]
    by_id = {p["id"]: p for p in graphic}
    current = graphic[0]["id"]
    steps = []
    # A map stays where a step put it until another step moves it.
    focused: dict[str, Any] = {}
    for st in sc.steps:
        current = st.show or current
        out: dict[str, Any] = {"id": st.id, "show": current, "text": shown(st.text)}
        h, p = st.highlight, by_id[current]
        if isinstance(h, specs.Span):
            out["span"] = {"from": h.from_, "to": h.to}
        elif h is not None:
            out["marks"] = _top(p, h.top) if isinstance(h, specs.Top) else list(h)
        if isinstance(st.focus, specs.AreaFocus):
            focused[current] = {"areas": [st.focus.area]}
        elif isinstance(st.focus, specs.AreasFocus):
            focused[current] = {"areas": list(st.focus.areas)}
        elif isinstance(st.focus, specs.BoundsFocus):
            focused[current] = {"bounds": list(st.focus.bounds)}
        elif st.focus == "all":
            focused[current] = "all"
        if current in focused:
            out["focus"] = focused[current]
        out["alt"] = engine.text_for(st.alt, language) or _alt(p, out)
        steps.append(out)
    return {"id": row.id, "type": "scrolly", "side": sc.side, "graphic": graphic, "steps": steps}


def _items(p: dict[str, Any]) -> list[tuple[str, str, float]]:
    """A graphic payload's named marks: (name, label, size), largest first."""
    if p["type"] == "ranking":
        found = [(i["name"], i["label"], i["score"]) for i in p.get("items", [])]
    elif p["type"] == "matrix":
        found = [(r["field"], r["label"], r["n"]) for r in p.get("rows", [])]
    elif p["type"] == "choropleth":
        found = [
            (a["code"], a["label"], a["count"])
            for a in p.get("areas", [])
            if a.get("count") is not None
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
    focus = step.get("focus")
    if focus == "all":
        said.append("the whole map")
    elif isinstance(focus, dict) and "areas" in focus:
        said.append(f"zoomed to {', '.join(labels.get(a, a) for a in focus['areas'])}")
    elif isinstance(focus, dict):
        said.append("zoomed in")
    return f"{what}: {'; '.join(said)}." if said else f"{what}."


def _around(c: _Context, d: Dashboard) -> dict[str, Any]:
    """What a page or a story carries besides its widgets."""
    spec, project, language = c.spec, c.project, c.language
    return {
        "format": spec.format,
        "title": engine.text_for(spec.title, language) or d.title,
        "language": c.form.language,
        "languages": c.form.languages,
        "pages": [_page_meta(p, language) for p in spec.pages],
        "filters": [_filter(fd, c.form, c.data, language) for fd in spec.filters],
        "theme": house.payload(spec.theme),
        "cross_filter": spec.cross_filter,
        "owner": c.owner,
        "data_version": project.data_version,
        "spec_revision": c.rev_id,
        "as_of": project.last_ok_at.isoformat() if project.last_ok_at else None,
        "status": project.status,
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
) -> dict[str, Any]:
    """Every widget on one page (the first if page_id is None), with what the page needs
    around them: the page list, filters with their choices, and the data's age.

    `draft` is an unsaved spec (the layout editor's preview): computed the same way,
    cached by its content rather than a revision, and with no frames for custom HTML."""
    c = await _context(s, d, language, draft)
    pages = c.spec.pages
    chosen = next((p for p in pages if p.id == page_id), None) if page_id else pages[0]
    if chosen is None:
        raise NotReady(f"There is no page {page_id!r}.")
    rows, options = _widget_rows(c, d, chosen, filters, cross)
    return {**_around(c, d), "page": chosen.id, "rows": rows, "row_options": options}


async def story(
    s: AsyncSession, d: Dashboard, language: str | None = None, draft: specs.Spec | None = None
) -> dict[str, Any]:
    """Every chapter of a story at once (plans/story-plan.md, "Loading"), with no viewer
    filters or cross-filters: an explore chapter refetches through page() when its
    filters change. Works on a dashboard too, which is then read as one."""
    c = await _context(s, d, language, draft)
    chapters = []
    for p in c.spec.pages:
        rows, options = _widget_rows(c, d, p, None, None)
        chapters.append({**_page_meta(p, c.language), "rows": rows, "row_options": options})
    st = c.spec.story or specs.Story()
    photo = None
    if st.cover is not None:
        photo = {**_image(c, st.cover.image), "alt": engine.text_for(st.cover.alt, c.language)}
    cover = {
        "cover": photo,
        "dek": engine.text_for(st.dek, c.language),
        "byline": engine.text_for(st.byline, c.language),
        "date": st.date,
        "toc": st.toc,
        "progress": st.progress,
    }
    return {**_around(c, d), "story": cover, "chapters": chapters}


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
