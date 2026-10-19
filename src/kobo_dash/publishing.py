"""Publishing narratives (secondary-evidence-plan.md, "Publication").

A narrative is a draft in the spec until it is published. Publishing records the spec
revision it came from, so viewers keep seeing that text, with live values, until it is
published again or withdrawn. It is refused while the narrative has any problem, or
when the layout changed since the preview the owner read (`revision`).

kobo-mcp's publish_narrative reaches `publish` only behind its confirmation gate: the
owner API requires an assertion whose `publish` claim is this dashboard's slug.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import engine, narrative, views
from kobo_dash import form as forms
from kobo_dash import spec as specs
from kobo_dash.models import (
    Dashboard,
    EvidenceFinding,
    NarrativeCitation,
    NarrativePublication,
    Project,
)


class PublishProblem(Exception):
    """Why publishing can't go ahead; safe to show. `status` is the HTTP status."""

    def __init__(self, message: str, problems: list[str] | None = None, status: int = 400):
        super().__init__(message)
        self.problems = problems or []
        self.status = status


def _own(problem: str, widget_id: str) -> bool:
    return problem.startswith((f"widget {widget_id}:", f"widget {widget_id} ("))


def _number(v: Any, kind: str) -> str:
    if v is None:
        return "—"
    if isinstance(v, str):
        return v
    if kind == "pct":
        return f"{v:.1f}%"
    if kind == "count":
        return f"{v:,.0f}"
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def preview_text(payload: dict[str, Any]) -> str:
    """A narrative as a reader sees it, in plain text for a chat: values filled in,
    citations as [n], and the sources listed under it."""
    values = payload.get("values") or {}
    numbers = {c["key"]: c["n"] for c in payload.get("citations", [])}

    def value(m: Any) -> str:
        v = values.get(m.group(1).strip()) or {}
        return _number(v.get("value"), v.get("kind", "number"))

    body = narrative.TOKEN.sub(value, payload.get("body", ""))
    body = narrative.CITE.sub(lambda m: f"[{numbers.get(m.group(1).strip(), '?')}]", body)
    lines = [body]
    seen: set[int] = set()
    for c in payload.get("citations", []):
        if c["n"] in seen:
            continue
        seen.add(c["n"])
        if c.get("missing"):
            lines.append(f"[{c['n']}] {c['key']}: not in the evidence library")
            continue
        s = c["source"]
        when = f" ({s['published']})" if s.get("published") else ""
        where = f", {c['locator']}" if c.get("locator") else ""
        lines.append(
            f"[{c['n']}] {s['org']}, {s['title']}{when}{where}. {s['url']} (read {s['accessed']})"
        )
    return "\n".join(lines)


async def _setup(
    s: AsyncSession, d: Dashboard
) -> tuple[specs.Spec, int, Project, forms.Form, list[Any]]:
    spec, rev = await views.current_spec(s, d)
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is None:
        raise views.NotReady("This dashboard has no project.")
    f, data = await views.computed(s, d, project, spec, spec.language)
    return spec, rev.id, project, f, data


async def listing(s: AsyncSession, d: Dashboard, language: str | None = None) -> dict[str, Any]:
    """Every narrative in the layout: its state, its problems, and how it reads now."""
    spec, rev_id, project, f, _ = await _setup(s, d)
    problems = await views.spec_problems(s, d, spec, f)
    active = await views.publications(s, d.id)
    out = []
    for p in spec.pages:
        page = await views.page(s, d, p.id, language=language, owner_view=True)
        for row in page["rows"]:
            for payload in row:
                if payload["type"] != "narrative":
                    continue
                w = spec.widget(payload["id"])
                mine = [x for x in problems if _own(x, w.id)]
                missing = sorted(k for k, v in payload["values"].items() if v.get("missing"))
                mine += [f"widget {w.id}: {{{{{k}}}}} has no value now." for k in missing]
                out.append(
                    {
                        "id": w.id,
                        "page": p.id,
                        "title": payload.get("title"),
                        "kind": w.kind,
                        **await views.publication_state(s, active.get(w.id), w, d, project),
                        "problems": mine,
                        "preview": preview_text(payload),
                    }
                )
    return {"revision": rev_id, "data_version": project.data_version, "narratives": out}


async def announce(s: AsyncSession, d: Dashboard) -> None:
    """What viewers see of the narratives changed: open pages refetch."""
    await _notify(s, d)


async def _notify(s: AsyncSession, d: Dashboard) -> None:
    settings = dict(d.settings or {})
    settings["narrative_version"] = views.narrative_version(d) + 1
    d.settings = settings
    await s.execute(
        text("SELECT pg_notify(:c, :m)"),
        {"c": views.LAYOUT_CHANNEL, "m": f"{d.id}:{d.spec_revision_id or 0}"},
    )


def _chosen(spec: specs.Spec, widgets: Any) -> list[specs.Narrative]:
    stories = narrative.narratives(spec)
    if widgets is None:
        if not stories:
            raise PublishProblem("This layout has no narratives.")
        return stories
    if not isinstance(widgets, list) or not all(isinstance(x, str) for x in widgets) or not widgets:
        raise PublishProblem("widgets is a list of narrative ids.")
    by_id = {n.id: n for n in stories}
    unknown = [x for x in widgets if x not in by_id]
    if unknown:
        raise PublishProblem(f"No narratives {', '.join(unknown)} in the layout.")
    return [by_id[x] for x in dict.fromkeys(widgets)]


async def publish(
    s: AsyncSession, d: Dashboard, widgets: Any, revision: Any, by: str
) -> dict[str, Any]:
    """Publish narratives (all of them if `widgets` is None) from the current layout,
    which must be `revision`, the one the owner previewed."""
    # One publish at a time per dashboard.
    await s.execute(select(Dashboard.id).where(Dashboard.id == d.id).with_for_update())
    spec, rev_id, project, f, data = await _setup(s, d)
    if revision != rev_id:
        raise PublishProblem(
            "The layout changed since that preview; look at it again before publishing.",
            status=409,
        )
    chosen = _chosen(spec, widgets)
    problems = await views.spec_problems(s, d, spec, f)
    blocking: list[str] = []
    resolved: dict[str, dict[str, Any]] = {}
    for n in chosen:
        blocking += [x for x in problems if _own(x, n.id)]
        resolved[n.id] = narrative.resolve(n, data, spec, f, f.language)
        blocking += [
            f"widget {n.id}: {{{{{k}}}}} has no value now."
            for k, v in sorted(resolved[n.id].items())
            if v.get("missing")
        ]
    if blocking:
        raise PublishProblem("Nothing was published: fix these first.", blocking)

    now = datetime.now(UTC)
    active = await views.publications(s, d.id)
    keys = {k for n in chosen for k in narrative.cited_keys_of(n)}
    ids = (
        dict(
            (
                await s.execute(
                    select(EvidenceFinding.key, EvidenceFinding.id).where(
                        EvidenceFinding.owner_id == d.owner_id, EvidenceFinding.key.in_(keys)
                    )
                )
            ).all()
        )
        if keys
        else {}
    )
    for n in chosen:
        if (old := active.get(n.id)) is not None:
            old.withdrawn_at = now
        pub = NarrativePublication(
            dashboard_id=d.id,
            widget_id=n.id,
            spec_revision_id=rev_id,
            snapshot={
                "values": {
                    k: {"value": v.get("value"), "n": v.get("n"), "kind": v.get("kind")}
                    for k, v in resolved[n.id].items()
                },
                "responses": len(engine.select_rows(data, spec, f, None, [])),
            },
            data_version=project.data_version,
            published_by=by,
        )
        s.add(pub)
        await s.flush()
        for key in narrative.cited_keys_of(n):
            s.add(NarrativeCitation(publication_id=pub.id, finding_id=ids[key]))
    await _notify(s, d)
    return {"published": [n.id for n in chosen], "revision": rev_id}


async def withdraw(s: AsyncSession, d: Dashboard, widgets: Any) -> dict[str, Any]:
    """Take narratives off the dashboard; their drafts stay in the layout."""
    if not isinstance(widgets, list) or not widgets or not all(isinstance(x, str) for x in widgets):
        raise PublishProblem("widgets is a list of narrative ids.")
    active = await views.publications(s, d.id)
    unknown = [x for x in widgets if x not in active]
    if unknown:
        raise PublishProblem(f"Not published: {', '.join(unknown)}.")
    now = datetime.now(UTC)
    for x in dict.fromkeys(widgets):
        active[x].withdrawn_at = now
    await _notify(s, d)
    return {"withdrawn": list(dict.fromkeys(widgets))}


async def needing_review(s: AsyncSession, d: Dashboard) -> list[dict[str, Any]]:
    """The dashboard's published texts that need review, with why."""
    project = await s.get(Project, d.project_id) if d.project_id else None
    if project is None:
        return []
    out = []
    for wid, pub in sorted((await views.publications(s, d.id)).items()):
        got = await views.published_payload(s, d, project, pub, None)
        if got is None:
            continue
        checked = await views.review(s, pub, got)
        if checked["needs_review"]:
            out.append({"id": wid, "title": got.get("title"), **checked})
    return out
