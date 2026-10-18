"""Widget payloads from cached submissions (plan, "Computation").

Pure functions: rows (Kobo's flat submission JSON), the form, the spec and the viewer's
filters in; JSON-ready payloads out. Every payload carries `n` and its denominator, so
each number can be traced (Chart / Table / Details in step 4).

The numbers follow kobo-mcp's summarize_submissions, so the agent and the dashboard
agree: a choice's percentage is its count over the respondents who answered; for
select_multiple that is the share of respondents choosing it, so the shares can add
up to more than 100. Means are rounded to 4 places, percentages to 1.
"""

import statistics
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from typing import Any

from kobo_dash import form as forms
from kobo_dash import spec as specs

VALUE_CHARS = 100
CELL_CHARS = 500
# The validated categorical palette has 8 slots; a 9th hue can't be told apart.
MAX_SERIES = 8
MAX_PERIODS = 1000
Row = dict[str, Any]


class BadFilter(Exception):
    """A viewer filter value that doesn't fit its filter; the message is safe to show."""


# -- values ---------------------------------------------------------------------


def raw(row: Row, xpath: str) -> Any:
    value = row.get(xpath)
    if xpath == "_validation_status":
        return value.get("uid") if isinstance(value, dict) else None
    return value


def answered(value: Any) -> bool:
    return value not in (None, "", [], {})


def names(value: Any) -> list[str]:
    """select_multiple answers are space-separated choice names."""
    return value.split() if isinstance(value, str) else []


def number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if n == n and abs(n) != float("inf") else None


def day(value: Any) -> date | None:
    """The date part of a date or datetime answer, as written (no time-zone shift)."""
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _clip(text: str, limit: int = VALUE_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def text_for(value: specs.Text | None, language: str | None) -> str | None:
    """Plain text, or the entry for `language`. Keys may be the form's language names
    ("Español (es)"), codes ("es") or bare names ("Español"); then "default"; then any."""
    if value is None or isinstance(value, str):
        return value
    if language:
        if language in value:
            return value[language]
        wanted = {language.lower(), language.lower().split(" (")[0]}
        code = language.rsplit("(", 1)[-1].rstrip(")").lower() if "(" in language else None
        for key, text in value.items():
            k = key.lower()
            if k in wanted or k.split(" (")[0] in wanted or (code and k == code):
                return text
    return value.get("default") or next(iter(value.values()), None)


# -- conditions and filters --------------------------------------------------------


def _compare(a: Any, b: Any) -> tuple[Any, Any]:
    na, nb = number(a), number(b)
    if na is not None and nb is not None:
        return na, nb
    return str(a), str(b)


def matches(row: Row, c: specs.Condition, form: forms.Form) -> bool:
    value = raw(row, c.field)
    if c.op == "exists":
        return answered(value)
    if c.op == "missing":
        return not answered(value)
    if not answered(value):
        return c.op in ("ne", "nin")
    if c.op == "has":
        q = form.get(c.field)
        if q is not None and q.kind == forms.SELECT_MULTIPLE:
            return str(c.value) in names(value)
        return str(value) == str(c.value)
    if c.op in ("in", "nin"):
        found = any(_compare(value, v)[0] == _compare(value, v)[1] for v in c.value or [])
        return found if c.op == "in" else not found
    if c.op in ("gt", "gte", "lt", "lte"):
        q = form.get(c.field)
        numeric = (q is not None and q.kind == forms.NUMBER) or (
            isinstance(c.value, int | float) and not isinstance(c.value, bool)
        )
        # A number test never matches an answer that isn't a number ("x" > 3 is no).
        if numeric and (number(value) is None or number(c.value) is None):
            return False
    a, b = _compare(value, c.value)
    return {
        "eq": a == b,
        "ne": a != b,
        "gt": a > b,
        "gte": a >= b,
        "lt": a < b,
        "lte": a <= b,
    }[c.op]


def _filter_test(f: specs.FilterDef, value: Any, form: forms.Form) -> Callable[[Row], bool]:
    q = form.get(f.field)
    if f.kind == "select":
        wanted = {str(v) for v in (value if isinstance(value, list) else [value])}
        multiple = q is not None and q.kind == forms.SELECT_MULTIPLE

        def test(row: Row) -> bool:
            v = raw(row, f.field)
            got = set(names(v)) if multiple else {str(v)} if answered(v) else set()
            return bool(got & wanted)

        return test
    if not isinstance(value, dict):
        raise BadFilter(f"Filter {f.id} takes a range.")
    if f.kind == "date_range":
        lo, hi = day(value.get("from") or "0001-01-01"), day(value.get("to") or "9999-12-31")
        if lo is None or hi is None:
            raise BadFilter(f"Filter {f.id} takes dates as YYYY-MM-DD.")

        def test(row: Row) -> bool:
            d = day(raw(row, f.field))
            return d is not None and lo <= d <= hi

        return test
    lo_n = number(value.get("min")) if value.get("min") is not None else None
    hi_n = number(value.get("max")) if value.get("max") is not None else None

    def test(row: Row) -> bool:
        n = number(raw(row, f.field))
        return n is not None and (lo_n is None or n >= lo_n) and (hi_n is None or n <= hi_n)

    return test


def select_rows(
    rows: Iterable[Row],
    spec: specs.Spec,
    form: forms.Form,
    filters: dict[str, Any] | None = None,
    where: list[specs.Condition] | None = None,
) -> list[Row]:
    """The base conditions, then the viewer's filters, then the widget's own `where`."""
    by_id = {f.id: f for f in spec.filters}
    tests: list[Callable[[Row], bool]] = []
    for fid, value in (filters or {}).items():
        if fid not in by_id:
            raise BadFilter(f"There is no filter {fid!r}.")
        if value in (None, "", [], {}):
            continue
        tests.append(_filter_test(by_id[fid], value, form))
    conds = [*spec.base, *(where or [])]
    return [r for r in rows if all(matches(r, c, form) for c in conds) and all(t(r) for t in tests)]


# -- labels ----------------------------------------------------------------------


def _choices(form: forms.Form, xpath: str) -> dict[str, str]:
    q = form.get(xpath)
    return dict(q.choices) if q else {}


def _key(form: forms.Form, xpath: str, value: Any) -> list[str]:
    """The category names one answer counts towards."""
    q = form.get(xpath)
    if q is not None and q.kind == forms.SELECT_MULTIPLE:
        return names(value)
    return [_clip(str(value))]


def cell(form: forms.Form, xpath: str, value: Any) -> Any:
    """A table cell: choice labels instead of names, everything else as Kobo has it."""
    if xpath == "_validation_status":
        value = raw({xpath: value}, xpath)
    if not answered(value):
        return None
    q = form.get(xpath)
    if q is not None and q.choices:
        if q.kind == forms.SELECT_MULTIPLE:
            return ", ".join(q.choices.get(n, n) for n in names(value))
        return q.choices.get(str(value), str(value))
    if isinstance(value, int | float) and not isinstance(value, bool):
        return value
    return _clip(str(value), CELL_CHARS)


# -- widgets -----------------------------------------------------------------------


def _envelope(w: Any, language: str | None, **body: Any) -> dict[str, Any]:
    out = {"id": w.id, "type": w.type, "title": text_for(getattr(w, "title", None), language)}
    note = text_for(getattr(w, "note", None), language)
    if note:
        out["note"] = note
    out.update(body)
    return out


def _pct(count: int, total: int) -> float | None:
    return round(100 * count / total, 1) if total else None


def _hide(entry: dict[str, Any], min_n: int | None) -> dict[str, Any]:
    if min_n and entry["count"] is not None and 0 < entry["count"] < min_n:
        entry.update(count=None, pct=None, suppressed=True)
    return entry


def categories(
    rows: list[Row], xpath: str, form: forms.Form, options: specs.BarOptions, min_n: int | None
) -> dict[str, Any]:
    labels = _choices(form, xpath)
    answered_rows = [r for r in rows if answered(raw(r, xpath))]
    counts: Counter[str] = Counter()
    for r in answered_rows:
        counts.update(_key(form, xpath, raw(r, xpath)))
    total = len(answered_rows)
    order = list(labels) + [n for n in counts if n not in labels]
    if options.sort == "count":
        rank = {n: i for i, n in enumerate(order)}
        order.sort(key=lambda n: (-counts[n], rank[n]))
    elif options.sort == "label":
        order.sort(key=lambda n: labels.get(n, n).casefold())
    shown = order[: options.top] if options.top else order
    # A colour slot that follows the answer, not its rank: its place in the form.
    slots = {
        n: i
        for i, n in enumerate(
            order if not labels else list(labels) + [x for x in counts if x not in labels]
        )
    }
    cats = [
        _hide(
            {
                "name": n,
                "label": labels.get(n, n),
                "slot": slots[n],
                "count": counts[n],
                "pct": _pct(counts[n], total),
                **({} if n in labels or not labels else {"not_in_form": True}),
            },
            min_n,
        )
        for n in shown
    ]
    q = form.get(xpath)
    single = q is None or q.kind != forms.SELECT_MULTIPLE
    return {
        "categories": cats,
        "more": len(order) - len(shown),
        # Answers in the categories not shown; part-to-whole only for single answers.
        "other": total - sum(counts[n] for n in shown) if single else None,
        "n": total,
        "missing": len(rows) - total,
        "denominator": {"kind": "respondents", "value": total},
    }


def bar(
    w: specs.Bar | specs.Donut,
    rows: list[Row],
    form: forms.Form,
    language: str | None,
    min_n: int | None,
) -> dict[str, Any]:
    body = categories(rows, w.field, form, w.options, min_n)
    if min_n and body["n"] < min_n:
        return _envelope(
            w,
            language,
            categories=[],
            suppressed=True,
            n=body["n"],
            denominator=body["denominator"],
        )
    by = getattr(w, "by", None)
    if by:
        by_labels = _choices(form, by)
        groups: dict[str, list[Row]] = {}
        for r in rows:
            v = raw(r, by)
            if answered(v):
                groups.setdefault(_clip(str(v)), []).append(r)
        order = list(by_labels) + [g for g in groups if g not in by_labels]
        order = [g for g in order if g in groups]
        if not by_labels:
            order.sort(key=lambda g: -len(groups[g]))
        series = order[:MAX_SERIES]
        body["series"] = []
        per = {}
        for g in series:
            got = categories(groups[g], w.field, form, specs.BarOptions(top=None), min_n)
            per[g] = {c["name"]: c for c in got["categories"]}
            slot = list(by_labels).index(g) if g in by_labels else len(by_labels) + order.index(g)
            body["series"].append(
                {"name": g, "label": by_labels.get(g, g), "n": got["n"], "slot": slot}
            )
        for cat in body["categories"]:
            cat["segments"] = [
                {k: per[g].get(cat["name"], {}).get(k) for k in ("count", "pct", "suppressed")}
                | {"name": g}
                for g in series
            ]
        body["more_series"] = len(order) - len(series)
    body["options"] = {"label": w.options.label, "stack": w.options.stack}
    return _envelope(w, language, **body)


def kpi(
    w: specs.Kpi, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    m = w.measure
    if m.field is None:
        n, value = len(rows), len(rows)
        return _envelope(
            w,
            language,
            measure=m.op,
            value=value,
            n=n,
            denominator={"kind": "submissions", "value": n},
        )
    values = [raw(r, m.field) for r in rows if answered(raw(r, m.field))]
    n = len(values)
    value: Any = None
    if m.op == "count":
        value = n
    elif m.op == "distinct":
        value = len({str(v) for v in values})
    elif m.op == "pct_of_respondents":
        hits = sum(1 for v in values if str(m.value) in _key(form, m.field, v))
        value = _pct(hits, n)
    else:
        q = form.get(m.field)
        if q is not None and q.kind == forms.DATE and m.op in ("min", "max"):
            days = [d for d in (day(v) for v in values) if d]
            pick = min if m.op == "min" else max
            value = pick(days).isoformat() if days else None
        else:
            nums = [x for x in (number(v) for v in values) if x is not None]
            n = len(nums)
            if nums:
                value = {
                    "mean": lambda: round(statistics.fmean(nums), 4),
                    "median": lambda: statistics.median(nums),
                    "sum": lambda: sum(nums),
                    "min": lambda: min(nums),
                    "max": lambda: max(nums),
                }[m.op]()
    out = {
        "measure": m.op,
        "value": value,
        "n": n,
        "denominator": {"kind": "respondents", "value": n},
    }
    if min_n and n < min_n:
        out.update(value=None, suppressed=True)
    return _envelope(w, language, **out)


def histogram(
    w: specs.Histogram, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    values = [raw(r, w.field) for r in rows if answered(raw(r, w.field))]
    nums = [x for x in (number(v) for v in values) if x is not None]
    body: dict[str, Any] = {
        "n": len(nums),
        "not_numeric": len(values) - len(nums),
        "denominator": {"kind": "respondents", "value": len(nums)},
    }
    if not nums:
        return _envelope(w, language, bins=[], **body)
    lo, hi = min(nums), max(nums)
    k = w.options.bins
    # Whole numbers spanning no more values than bins: one bar per value.
    per_value = all(x.is_integer() for x in nums) and hi - lo + 1 <= k
    if per_value:
        edges = [(v, v) for v in range(int(lo), int(hi) + 1)]
        width = 1.0
    else:
        width = (hi - lo) / k or 1.0
        edges = [(lo + i * width, lo + (i + 1) * width) for i in range(k)]
    counts = [0] * len(edges)
    for x in nums:
        # The last bin includes its upper edge.
        counts[min(int((x - lo) / width), len(edges) - 1)] += 1
    body["bins"] = [
        _hide({"from": a, "to": b, "count": c, "pct": _pct(c, len(nums))}, min_n)
        for (a, b), c in zip(edges, counts, strict=True)
    ]
    body["stats"] = {
        "min": lo,
        "max": hi,
        "mean": round(statistics.fmean(nums), 4),
        "median": statistics.median(nums),
    }
    return _envelope(w, language, **body)


def _period(d: date, period: str) -> date:
    if period == "week":
        return d - timedelta(days=d.weekday())
    if period == "month":
        return d.replace(day=1)
    return d


def _step(d: date, period: str) -> date:
    if period == "month":
        return (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return d + timedelta(days=7 if period == "week" else 1)


def timeline(
    w: specs.Timeline, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    period = w.options.period
    counts: Counter[date] = Counter()
    for r in rows:
        d = day(raw(r, w.field))
        if d:
            counts[_period(d, period)] += 1
    n = sum(counts.values())
    points: list[dict[str, Any]] = []
    if counts:
        current, last, running = min(counts), max(counts), 0
        while current <= last and len(points) < MAX_PERIODS:
            running += counts[current]
            point: dict[str, Any] = {"start": current.isoformat(), "count": counts[current]}
            if w.options.cumulative:
                point["cumulative"] = running
            if min_n and 0 < point["count"] < min_n:
                point.update(count=None, suppressed=True)
            points.append(point)
            current = _step(current, period)
    return _envelope(
        w,
        language,
        period=period,
        points=points,
        n=n,
        undated=len(rows) - n,
        denominator={"kind": "submissions", "value": n},
    )


def table(
    w: specs.Table,
    rows: list[Row],
    form: forms.Form,
    language: str | None,
    min_n: int | None,
    *,
    page: int = 1,
    search: str = "",
    sort: str | None = None,
    descending: bool | None = None,
) -> dict[str, Any]:
    cols = w.columns
    cells = [[cell(form, c, r.get(c)) for c in cols] for r in rows]
    if search and w.options.search:
        needle = search.casefold()
        cells = [row for row in cells if any(needle in str(v).casefold() for v in row if v)]
    key = sort if sort in cols else w.options.sort if w.options.sort in cols else None
    desc = w.options.descending if descending is None else descending
    if key is not None:
        i = cols.index(key)
        q = form.get(key)
        numeric = q is not None and q.kind == forms.NUMBER

        def order(row: list[Any]) -> Any:
            v = row[i]
            return (number(v) or 0.0) if numeric else str(v).casefold()

        # Blanks last, whichever way it sorts.
        filled = sorted((r for r in cells if r[i] is not None), key=order, reverse=desc)
        cells = filled + [r for r in cells if r[i] is None]
    elif desc:
        cells.reverse()  # newest first: rows come in `_id` order
    total = len(cells)
    size = w.options.page_size
    page = max(1, page)
    body: dict[str, Any] = {
        "columns": [
            {"field": c, "label": (form.get(c).label if form.get(c) else None) or c} for c in cols
        ],
        "total": total,
        "page": page,
        "page_size": size,
        "n": total,
        "denominator": {"kind": "submissions", "value": total},
    }
    if min_n and total < min_n:
        return _envelope(w, language, rows=[], suppressed=True, **body)
    return _envelope(w, language, rows=cells[(page - 1) * size : page * size], **body)


def text(w: specs.TextBlock, language: str | None) -> dict[str, Any]:
    return {"id": w.id, "type": "text", "markdown": text_for(w.markdown, language) or ""}


def compute(
    w: Any,
    rows: list[Row],
    spec: specs.Spec,
    form: forms.Form,
    filters: dict[str, Any] | None = None,
    language: str | None = None,
    **table_args: Any,
) -> dict[str, Any]:
    """One widget's payload. Raises BadFilter for filter values that don't fit."""
    if w.type == "text":
        return text(w, language)
    chosen = select_rows(rows, spec, form, filters, w.where)
    min_n = w.min_n or spec.min_n
    if w.type in ("bar", "donut"):
        return bar(w, chosen, form, language, min_n)
    if w.type == "kpi":
        return kpi(w, chosen, form, language, min_n)
    if w.type == "histogram":
        return histogram(w, chosen, form, language, min_n)
    if w.type == "timeline":
        return timeline(w, chosen, form, language, min_n)
    return table(w, chosen, form, language, min_n, **table_args)
