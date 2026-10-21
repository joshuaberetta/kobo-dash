"""Calculated fields (plan, "Calculated fields"): values the spec derives from each
submission's answers, used anywhere a question is, as `calc:<id>`.

They become questions of the form (`form`) and values of the rows (`rows`), so every
widget, filter and condition works on them unchanged: cases and bands are select_ones
whose choices are their categories, in order; the others are numbers. Each one sees
the questions and the calculated fields before it.
"""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from kobo_dash import engine, geo
from kobo_dash import form as forms
from kobo_dash import spec as specs

CALCULATED = "calculated"  # the Question.type of a calculated field
_UNITS = {"minutes": 60, "hours": 3600, "days": 86400}
_SOURCE_KINDS = {
    "bands": {forms.NUMBER},
    "sum": {forms.NUMBER},
    "difference": {forms.NUMBER},
    "ratio": {forms.NUMBER},
    "count_selected": {forms.SELECT_MULTIPLE},
    "duration": {forms.DATE},
    "area": {forms.GEO},
}
# Boundary layers' indexes by key, for area fields (views builds them per layer version).
Areas = dict[str, geo.Index]


def _defs(where: Any) -> list[Any]:
    """The calculated fields: a list of them, or a spec's top-level ones (for `main`)."""
    return where if isinstance(where, list) else where.calculated


def key(c: Any) -> str:
    return specs.CALC_PREFIX + c.id


def _band_names(c: specs.Bands) -> list[str]:
    return [b.value or str(i + 1) for i, b in enumerate(c.bands)]


def question(c: Any, language: str | None, areas: Areas | None = None) -> forms.Question:
    label = engine.text_for(c.label, language) or c.id
    if c.kind == "area":
        index = (areas or {}).get(c.boundary)
        choices = dict(index.names) if index else {}
    elif c.kind == "cases":
        choices = {x.value: engine.text_for(x.label, language) or x.value for x in c.cases}
        if c.otherwise is not None:
            choices[c.otherwise.value] = (
                engine.text_for(c.otherwise.label, language) or c.otherwise.value
            )
    elif c.kind == "bands":
        choices = {
            n: engine.text_for(b.label, language) or n
            for n, b in zip(_band_names(c), c.bands, strict=True)
        }
    else:
        return forms.Question(key(c), CALCULATED, forms.NUMBER, label)
    return forms.Question(key(c), CALCULATED, forms.SELECT_ONE, label, key(c), choices=choices)


def form(spec: Any, f: forms.Form, areas: Areas | None = None) -> forms.Form:
    """The form with the calculated fields (a list, or a spec's) as questions, in its
    language."""
    defs = _defs(spec)
    if not defs:
        return f
    questions = dict(f.questions)
    for c in defs:
        questions[key(c)] = question(c, f.language, areas)
    return replace(f, questions=questions)


def _sources(c: Any) -> list[str]:
    if c.kind == "cases":
        return [w.field for x in c.cases for w in x.when]
    if c.kind in ("sum", "difference", "ratio"):
        return list(c.fields)
    if c.kind == "duration":
        return [c.start, c.end]
    return [c.field]  # bands, count_selected, area


def check(
    spec: Any, f: forms.Form, boundaries: dict[str, Any] | None = None
) -> tuple[list[str], forms.Form]:
    """Problems with the calculated fields' sources (missing, in a repeat, the wrong
    type, a calculated field not defined before, a boundary layer that doesn't exist
    when `boundaries` is known), and the form with them added."""
    problems: list[str] = []
    questions = dict(f.questions)
    so_far = replace(f, questions=questions)
    for c in _defs(spec):
        where = f"calculated {c.id}"
        if c.kind == "area" and boundaries is not None and c.boundary not in boundaries:
            problems.append(f"{where}: there is no boundary layer {c.boundary!r}; add it first.")
        for x in _sources(c):
            q = so_far.get(x)
            if q is None and x.startswith(specs.CALC_PREFIX):
                problems.append(f"{where}: {x!r} isn't a calculated field defined before it.")
            elif q is None:
                problems.append(f"{where}: {x!r} isn't in the deployed form.")
            elif q.repeat:
                problems.append(f"{where}: {x!r} is inside a repeat, which isn't supported yet.")
            elif c.kind in _SOURCE_KINDS and q.kind not in _SOURCE_KINDS[c.kind]:
                problems.append(f"{where}: {x!r} is {q.type}, which doesn't fit `{c.kind}`.")
        questions[key(c)] = question(c, f.language)
    return problems, so_far


def _moment(value: Any) -> datetime | None:
    """A date-time answer; one without a zone (e.g. _submission_time) is UTC."""
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _round(x: float) -> float:
    return round(x, 6)


def value(c: Any, row: engine.Row, f: forms.Form, areas: Areas | None = None) -> Any:
    """One submission's value of a calculated field (None: no value)."""
    if c.kind == "area":
        index = (areas or {}).get(c.boundary)
        at = engine.point(engine.raw(row, c.field))
        return index.find(*at) if index is not None and at is not None else None
    if c.kind == "cases":
        for x in c.cases:
            if all(engine.matches(row, w, f) for w in x.when):
                return x.value
        return c.otherwise.value if c.otherwise else None
    if c.kind == "bands":
        n = engine.number(engine.raw(row, c.field))
        if n is None:
            return None
        for name, b in zip(_band_names(c), c.bands, strict=True):
            if (b.min is None or n >= b.min) and (b.max is None or n < b.max):
                return name
        return None
    if c.kind == "count_selected":
        answer = engine.raw(row, c.field)
        return len(engine.names(answer)) if engine.answered(answer) else None
    if c.kind == "duration":
        start = _moment(engine.raw(row, c.start))
        end = _moment(engine.raw(row, c.end))
        if start is None or end is None:
            return None
        return _round((end - start).total_seconds() / _UNITS[c.unit])
    nums = [engine.number(engine.raw(row, x)) for x in c.fields]
    if c.kind == "sum":
        given = [n for n in nums if n is not None]
        return _round(sum(given)) if given else None
    a, b = nums
    if a is None or b is None:
        return None
    if c.kind == "difference":
        return _round(a - b)
    if b == 0:
        return None
    return _round(a / b * (100 if c.percent else 1))


def rows(
    spec: Any, f: forms.Form, data: list[engine.Row], areas: Areas | None = None
) -> list[engine.Row]:
    """The rows with the calculated fields' values added (new dicts; the cached rows
    are shared). `f` is the form from `form()`."""
    defs = _defs(spec)
    if not defs:
        return data
    out = []
    for r in data:
        row = dict(r)
        for c in defs:
            v = value(c, row, f, areas)
            if v is not None:
                row[key(c)] = v
        out.append(row)
    return out
