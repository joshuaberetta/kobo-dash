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


def _filter_test(
    f: specs.FilterDef, value: Any, form: forms.Form, field: str | None = None
) -> Callable[[Row], bool]:
    """`field`: the one the filter tests on this dataset (spec.filter_field)."""
    xpath = field or f.field
    q = form.get(xpath)
    if f.kind == "select":
        wanted = {str(v) for v in (value if isinstance(value, list) else [value])}
        multiple = q is not None and q.kind == forms.SELECT_MULTIPLE

        def test(row: Row) -> bool:
            v = raw(row, xpath)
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
            d = day(raw(row, xpath))
            return d is not None and lo <= d <= hi

        return test
    lo_n = number(value.get("min")) if value.get("min") is not None else None
    hi_n = number(value.get("max")) if value.get("max") is not None else None

    def test(row: Row) -> bool:
        n = number(raw(row, xpath))
        return n is not None and (lo_n is None or n >= lo_n) and (hi_n is None or n <= hi_n)

    return test


def select_rows(
    rows: Iterable[Row],
    spec: specs.Spec,
    form: forms.Form,
    filters: dict[str, Any] | None = None,
    where: list[specs.Condition] | None = None,
    dataset: str | None = None,
) -> list[Row]:
    """The base conditions (on the spec's dataset only), then the viewer's filters
    that reach `dataset` (default the spec's), then the widget's own `where`."""
    dataset = dataset or spec.dataset
    by_id = {f.id: f for f in spec.filters}
    tests: list[Callable[[Row], bool]] = []
    for fid, value in (filters or {}).items():
        if fid not in by_id:
            raise BadFilter(f"There is no filter {fid!r}.")
        field = spec.filter_field(by_id[fid], dataset)
        if value in (None, "", [], {}) or field is None:
            continue
        tests.append(_filter_test(by_id[fid], value, form, field))
    conds = [*(spec.base if dataset == spec.dataset else []), *(where or [])]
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


def scale_order(form: forms.Form, xpath: str, order: list[str] | None) -> list[str] | None:
    """An ordered scale's choices, low to high: as given, or in the form's order."""
    if order:
        return list(order)
    labels = _choices(form, xpath)
    return list(labels) or None


# -- widgets -----------------------------------------------------------------------


def _envelope(w: Any, language: str | None, **body: Any) -> dict[str, Any]:
    out = {"id": w.id, "type": w.type, "title": text_for(getattr(w, "title", None), language)}
    for key in ("subtitle", "note"):
        value = text_for(getattr(w, key, None), language)
        if value:
            out[key] = value
    tooltip = getattr(w, "tooltip", None)
    if tooltip is not None:
        out["tooltip"] = _tooltip(tooltip, language)
    out.update(body)
    return out


_PERCENT_OPS = ("pct_of_respondents", "pct_of_answers")


def _tooltip(t: specs.Tooltip, language: str | None) -> dict[str, Any]:
    """The spec's tooltip in the viewer's language; tips.ts lays it out."""
    out: dict[str, Any] = {}
    if t.show is not None:
        out["show"] = t.show
    if t.labels:
        out["labels"] = {k: text_for(v, language) for k, v in t.labels.items()}
    if t.extra:
        out["extra"] = [
            {
                "id": x.id,
                "label": text_for(x.label, language),
                "decimals": x.decimals,
                "percent": x.measure.op in _PERCENT_OPS
                or (x.measure.op == "ratio" and x.measure.percent),
            }
            for x in t.extra
        ]
    caption = text_for(t.caption, language)
    if caption:
        out["caption"] = caption
    if t.off:
        out["off"] = True
    return out


Tip = Callable[[list[Row], bool], dict[str, Any]]


def tips(w: Any, form: forms.Form, min_n: int | None) -> Tip | None:
    """A mark's extra tooltip values from its own submissions, or None when the widget
    has none (so no builder groups rows for nothing). A suppressed mark hides them
    all; an extra over fewer than min_n answers within the mark is hidden on its own."""
    tooltip = getattr(w, "tooltip", None)
    if tooltip is None or not tooltip.extra:
        return None

    def tip(rows: list[Row], hidden: bool = False) -> dict[str, Any]:
        values: dict[str, Any] = {}
        hide: list[str] = []
        for x in tooltip.extra:
            got = None if hidden else measure(x.measure, rows, form)
            if got is None or (min_n and got["n"] < min_n):
                values[x.id] = None
                hide.append(x.id)
            else:
                values[x.id] = got["value"]
        return {"tip": values, **({"tip_hidden": hide} if hide else {})}

    return tip


def _pct(count: int, total: int) -> float | None:
    return round(100 * count / total, 1) if total else None


def _hide(entry: dict[str, Any], min_n: int | None) -> dict[str, Any]:
    if min_n and entry["count"] is not None and 0 < entry["count"] < min_n:
        entry.update(count=None, pct=None, suppressed=True)
    return entry


TIP_KEYS = ("tip", "tip_hidden")
MISSING = "__missing__"  # the category of no answer, with options.missing_label


def categories(
    rows: list[Row],
    xpath: str,
    form: forms.Form,
    options: specs.BarOptions,
    min_n: int | None,
    language: str | None = None,
    tip: Tip | None = None,
) -> dict[str, Any]:
    labels = _choices(form, xpath)
    in_form = bool(labels)
    answered_rows = [r for r in rows if answered(raw(r, xpath))]
    counts: Counter[str] = Counter()
    members: dict[str, list[Row]] = {}
    for r in answered_rows:
        keys = _key(form, xpath, raw(r, xpath))
        counts.update(keys)
        if tip is not None:
            for k in keys:
                members.setdefault(k, []).append(r)
    if options.missing_label is not None and len(rows) > len(answered_rows):
        # No answer as a category of its own, last in the form's order.
        labels[MISSING] = text_for(options.missing_label, language) or "No answer"
        counts[MISSING] = len(rows) - len(answered_rows)
        if tip is not None:
            members[MISSING] = [r for r in rows if not answered(raw(r, xpath))]
        answered_rows = rows
    total = len(answered_rows)
    order = list(labels) + [n for n in counts if n not in labels]
    scale = scale_order(form, xpath, options.order) if options.ordinal else None
    if scale is not None:
        order = scale + [n for n in order if n not in scale]
    elif options.sort == "count":
        rank = {n: i for i, n in enumerate(order)}
        order.sort(key=lambda n: (-counts[n], rank[n]))
    elif options.sort == "label":
        order.sort(key=lambda n: labels.get(n, n).casefold())
    if MISSING in counts:  # no answer comes last, whatever the order
        order = [n for n in order if n != MISSING] + [MISSING]
    shown = order[: options.top] if options.top else order
    # A colour slot that follows the answer, not its rank: its place in the form.
    slots = {
        n: i
        for i, n in enumerate(
            order if not in_form else list(labels) + [x for x in counts if x not in labels]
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
                **({} if n in labels or not in_form else {"not_in_form": True}),
                **({"missing": True} if n == MISSING else {}),
            },
            min_n,
        )
        for n in shown
    ]
    if tip is not None:
        for c in cats:
            c.update(tip(members.get(c["name"], []), bool(c.get("suppressed"))))
    q = form.get(xpath)
    single = q is None or q.kind != forms.SELECT_MULTIPLE
    return {
        "categories": cats,
        "more": len(order) - len(shown),
        # Answers in the categories not shown; part-to-whole only for single answers.
        "other": total - sum(counts[n] for n in shown) if single else None,
        # For an ordered scale: how many levels, so the viewer can shade by position.
        **({"levels": len(scale)} if scale is not None else {}),
        "n": total,
        "missing": len(rows) - total,
        "denominator": {"kind": "respondents", "value": total},
    }


def bar(
    w: specs.Bar | specs.Donut | specs.Tiles,
    rows: list[Row],
    form: forms.Form,
    language: str | None,
    min_n: int | None,
) -> dict[str, Any]:
    tip = tips(w, form, min_n)
    body = categories(rows, w.field, form, w.options, min_n, language, tip)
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
        # An answer that isn't a choice (e.g. a code only one round used) is a 0 in
        # the groups without it, as a choice is, not a missing (hidden-looking) value.
        none: dict[str, dict[str, Any]] = {}
        for g in series:
            got = categories(groups[g], w.field, form, specs.BarOptions(top=None), min_n, tip=tip)
            per[g] = {c["name"]: c for c in got["categories"]}
            none[g] = {"count": 0, "pct": _pct(0, got["n"]), "suppressed": None}
            slot = list(by_labels).index(g) if g in by_labels else len(by_labels) + order.index(g)
            body["series"].append(
                {"name": g, "label": by_labels.get(g, g), "n": got["n"], "slot": slot}
            )
        for cat in body["categories"]:
            cat["segments"] = [
                {k: per[g].get(cat["name"], none[g]).get(k) for k in ("count", "pct", "suppressed")}
                | {k: per[g][cat["name"]][k] for k in TIP_KEYS if k in per[g].get(cat["name"], {})}
                | {"name": g}
                for g in series
            ]
        body["more_series"] = len(order) - len(series)
    body["options"] = {"label": w.options.label, "stack": w.options.stack}
    return _envelope(w, language, **body)


def measure(m: specs.Measure, rows: list[Row], form: forms.Form) -> dict[str, Any]:
    """A measure over `rows`: its value, its n, and what else it says (a KPI's body,
    and a tooltip's extra values)."""
    if m.field is None:
        n = len(rows)
        return {
            "measure": m.op,
            "value": n,
            "n": n,
            "denominator": {"kind": "submissions", "value": n},
        }
    if m.op == "ratio":
        assert m.denominator is not None
        pairs = [
            (a, b)
            for a, b in ((number(raw(r, m.field)), number(raw(r, m.denominator))) for r in rows)
            if a is not None and b is not None
        ]
        below = sum(b for _, b in pairs)
        ratio = sum(a for a, _ in pairs) / below * (100 if m.percent else 1) if below else None
        return {
            "measure": m.op,
            "value": round(ratio, 4) if ratio is not None else None,
            "percent": m.percent,
            "n": len(pairs),
            "denominator": {"kind": "respondents", "value": len(pairs)},
        }
    values = [raw(r, m.field) for r in rows if answered(raw(r, m.field))]
    n = len(values)
    value: Any = None
    extra: dict[str, Any] = {}
    if m.op == "count":
        value = n
    elif m.op == "distinct":
        value = len({str(v) for v in values})
    elif m.op == "pct_of_respondents":
        hits = sum(1 for v in values if str(m.value) in _key(form, m.field, v))
        value = _pct(hits, n)
    elif m.op == "pct_of_answers":
        answers = [k for v in values for k in _key(form, m.field, v)]
        value = _pct(sum(1 for k in answers if k == str(m.value)), len(answers))
        extra["answers"] = len(answers)
    elif m.op == "mode":
        tally = Counter(k for v in values for k in _key(form, m.field, v))
        if tally:
            top = max(tally.values())
            labels = _choices(form, m.field)
            order = list(labels) + sorted(k for k in tally if k not in labels)
            name = next(k for k in order if tally.get(k) == top)
            value = labels.get(name, name)
            extra["mode_count"] = top
    elif m.op == "ordinal_mean":
        scale = scale_order(form, m.field, m.order) or []
        rank = {name: i + 1 for i, name in enumerate(scale)}
        levels = [rank[str(v)] for v in values if str(v) in rank]
        n = len(levels)
        if levels:
            mean = statistics.fmean(levels)
            value = round(mean, 2)
            labels = _choices(form, m.field)
            nearest = scale[min(len(scale), max(1, round(mean))) - 1]
            extra.update(levels=len(scale), nearest=labels.get(nearest, nearest))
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
    kind = "answers" if m.op == "pct_of_answers" else "respondents"
    return {
        "measure": m.op,
        "value": value,
        "n": n,
        **extra,
        "denominator": {"kind": kind, "value": extra.get("answers", n)},
    }


def kpi(
    w: specs.Kpi, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    out = measure(w.measure, rows, form)
    if w.target is not None:
        out["target"] = w.target
    # A count of every submission is never hidden: it is the dashboard's own size.
    if w.measure.field is not None and min_n and out["n"] < min_n:
        out.update(value=None, suppressed=True)
    return _envelope(w, language, **out)


def histogram(
    w: specs.Histogram, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    values = [raw(r, w.field) for r in rows if answered(raw(r, w.field))]
    pairs = [(x, r) for x, r in ((number(raw(r, w.field)), r) for r in rows) if x is not None]
    nums = [x for x, _ in pairs]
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
    members: list[list[Row]] = [[] for _ in edges]
    for x, r in pairs:
        # The last bin includes its upper edge.
        i = min(int((x - lo) / width), len(edges) - 1)
        counts[i] += 1
        members[i].append(r)
    body["bins"] = [
        _hide({"from": a, "to": b, "count": c, "pct": _pct(c, len(nums))}, min_n)
        for (a, b), c in zip(edges, counts, strict=True)
    ]
    tip = tips(w, form, min_n)
    if tip is not None:
        for b, group in zip(body["bins"], members, strict=True):
            b.update(tip(group, bool(b.get("suppressed"))))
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
    tip = tips(w, form, min_n)
    counts: Counter[date] = Counter()
    members: dict[date, list[Row]] = {}
    for r in rows:
        d = day(raw(r, w.field))
        if d:
            counts[_period(d, period)] += 1
            if tip is not None:
                members.setdefault(_period(d, period), []).append(r)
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
            if tip is not None:  # the period's own submissions, never the running total
                point.update(tip(members.get(current, []), bool(point.get("suppressed"))))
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
    # A submission that answered none of the columns (an "other" text the form's logic
    # skipped) would be a row of dashes.
    cells = [row for row in cells if any(v is not None for v in row)]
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
    out = {"id": w.id, "type": "text", "markdown": text_for(w.markdown, language) or ""}
    if w.style and w.style != "body":
        out["style"] = w.style
    return out


CROSS_TYPES = ("bar", "donut", "tiles", "choropleth")
MAX_CROSS = 5


def cross_conditions(
    spec: specs.Spec, form: forms.Form | dict[str, forms.Form], cross: Any
) -> list[specs.Condition]:
    """A viewer's cross-filter selections, [{field, value}], as conditions. Only fields
    the dashboard charts in a clickable widget are accepted, so a request can't filter
    by a question the dashboard doesn't show."""
    if not cross:
        return []
    if not spec.cross_filter:
        raise BadFilter("This dashboard has no cross-filtering.")
    if not isinstance(cross, list) or len(cross) > MAX_CROSS:
        raise BadFilter(f"cross is a list of at most {MAX_CROSS} {{field, value}}.")
    shown = {w.field for w in spec.widgets() if w.type in CROSS_TYPES}
    shown |= {w.by for w in spec.widgets() if w.type == "heatmap"}
    out = []
    for c in cross:
        if not isinstance(c, dict) or not isinstance(c.get("value"), str):
            raise BadFilter("Each cross selection is {field, value}.")
        field = c.get("field")
        if field not in shown:
            raise BadFilter(f"Can't cross-filter by {field!r}.")
        value = c["value"][:VALUE_CHARS]
        # With datasets, `form` is each one's: the first that charts the field says
        # whether it is a select_multiple.
        if isinstance(form, dict):
            charted = sorted(spec.cross_datasets(field))
            q = next((form[x].get(field) for x in charted if x in form), None)
        else:
            q = form.get(field)
        if value == MISSING:
            out.append(specs.Condition(field=field, op="missing"))
        elif q is not None and q.kind == forms.SELECT_MULTIPLE:
            out.append(specs.Condition(field=field, op="has", value=value))
        else:
            out.append(specs.Condition(field=field, op="eq", value=value))
    return out


def compute(
    w: Any,
    rows: list[Row],
    spec: specs.Spec,
    form: forms.Form,
    filters: dict[str, Any] | None = None,
    language: str | None = None,
    cross: list[specs.Condition] | None = None,
    **table_args: Any,
) -> dict[str, Any]:
    """One widget's payload. Raises BadFilter for filter values that don't fit.
    `cross` (cross_conditions) applies to every widget but the ones charting that same
    field, which stay whole so the viewer sees what they picked among the rest."""
    if w.type == "text":
        return text(w, language)
    if w.type == "image":
        return image(w, language)
    if w.type == "about":
        return about(w, rows, spec, form, language)
    if w.type == "custom":
        return custom(w, language)
    if w.type == "references":  # views.page fills in the sources
        return {"id": w.id, "type": "references", "title": text_for(w.title, language)}
    if w.type == "narrative":  # it reads several datasets: views.page uses narrative.payload
        raise ValueError("narratives are computed by narrative.payload")
    dataset = spec.dataset_of(w)
    own = w.field if w.type in CROSS_TYPES else (w.by if w.type == "heatmap" else None)
    # A pick applies to widgets on the datasets that chart its field.
    picks = [c for c in cross or [] if c.field != own and dataset in spec.cross_datasets(c.field)]
    where = [*w.where, *picks]
    payload = _compute(w, rows, spec, form, filters, language, where, dataset, **table_args)
    if own is not None and spec.cross_filter:
        payload["cross"] = own
    unreached = [f.id for f in spec.filters if spec.filter_field(f, dataset) is None]
    if unreached:
        payload["not_filtered"] = unreached
    return payload


def _compute(
    w: Any,
    rows: list[Row],
    spec: specs.Spec,
    form: forms.Form,
    filters: dict[str, Any] | None,
    language: str | None,
    where: list[specs.Condition],
    dataset: str | None = None,
    **table_args: Any,
) -> dict[str, Any]:
    chosen = select_rows(rows, spec, form, filters, where, dataset)
    min_n = w.min_n or spec.min_n
    if w.type in ("bar", "donut", "tiles"):
        return bar(w, chosen, form, language, min_n)
    if w.type == "kpi":
        return kpi(w, chosen, form, language, min_n)
    if w.type == "histogram":
        return histogram(w, chosen, form, language, min_n)
    if w.type == "timeline":
        return timeline(w, chosen, form, language, min_n)
    if w.type == "matrix":
        return matrix(w, chosen, form, language, min_n)
    if w.type == "ranking":
        return ranking(w, chosen, form, language, min_n)
    if w.type == "map":
        return geo_map(w, chosen, form, language, min_n)
    if w.type == "choropleth":
        return choropleth(w, chosen, form, language, min_n)
    if w.type == "heatmap":
        return heatmap(w, chosen, form, language, min_n)
    return table(w, chosen, form, language, min_n, **table_args)


def matrix(
    w: specs.Matrix, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    scale = scale_order(form, w.fields[0], w.options.order) or []
    labels = _choices(form, w.fields[0])
    tip = tips(w, form, min_n)
    out_rows = []
    for xpath in w.fields:
        q = form.get(xpath)
        values = [str(raw(r, xpath)) for r in rows if answered(raw(r, xpath))]
        tally = Counter(values)
        total = len(values)
        segments = [
            _hide(
                {
                    "name": c,
                    "label": labels.get(c, c),
                    "count": tally[c],
                    "pct": _pct(tally[c], total),
                },
                min_n,
            )
            for c in scale
        ]
        if tip is not None:
            for seg in segments:
                group = [r for r in rows if str(raw(r, xpath)) == seg["name"]]
                seg.update(tip(group, bool(seg.get("suppressed"))))
        out_rows.append(
            {
                "field": xpath,
                "label": (q.label if q else None) or xpath,
                "n": total,
                "segments": segments,
                "not_on_scale": total - sum(tally[c] for c in scale),
            }
        )
    return _envelope(
        w,
        language,
        scale=[{"name": c, "label": labels.get(c, c)} for c in scale],
        diverging=w.options.diverging,
        rows=out_rows,
        n=len(rows),
        denominator={"kind": "respondents", "value": len(rows)},
    )


def ranking(
    w: specs.Ranking, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    weights = w.weights or [float(len(w.fields) - i) for i in range(len(w.fields))]
    labels: dict[str, str] = {}
    for xpath in w.fields:
        labels.update(_choices(form, xpath))
    place = {k: i for i, k in enumerate(labels)}
    score: Counter[str] = Counter()
    first: Counter[str] = Counter()
    ranked = 0
    for r in rows:
        picked = False
        for i, xpath in enumerate(w.fields):
            v = raw(r, xpath)
            if answered(v):
                score[str(v)] += weights[i]
                picked = True
                if i == 0:
                    first[str(v)] += 1
        ranked += picked
    order = sorted(score, key=lambda k: (-score[k], place.get(k, len(place)), k))
    shown = order[: w.top] if w.top else order
    hidden = bool(min_n and ranked < min_n)
    items = (
        []
        if hidden
        else [
            {"name": k, "label": labels.get(k, k), "score": round(score[k], 2), "first": first[k]}
            for k in shown
        ]
    )
    return _envelope(
        w,
        language,
        items=items,
        weights=weights,
        more=len(order) - len(shown),
        n=ranked,
        suppressed=hidden,
        denominator={"kind": "respondents", "value": ranked},
    )


def point(value: Any) -> tuple[float, float] | None:
    """A geopoint answer ("lat lon alt acc") or `_geolocation` ([lat, lon]), if valid."""
    if isinstance(value, list) and len(value) >= 2:
        lat, lon = number(value[0]), number(value[1])
    elif isinstance(value, str):
        parts = value.split()
        lat, lon = (number(parts[0]), number(parts[1])) if len(parts) >= 2 else (None, None)
    else:
        return None
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    if lat == 0 and lon == 0:  # an unset GPS fix, not a place in the Gulf of Guinea
        return None
    return lat, lon


def geo_map(
    w: specs.Map, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    """Points grouped into cells of `precision` decimal places, with counts: a map of
    where answers came from without placing any one respondent exactly."""
    p = w.options.precision
    tip = tips(w, form, min_n)
    cells: Counter[tuple[float, float]] = Counter()
    members: dict[tuple[float, float], list[Row]] = {}
    invalid = 0
    for r in rows:
        v = raw(r, w.field)
        if not answered(v):
            continue
        pt = point(v)
        if pt is None:
            invalid += 1
            continue
        cell_ = (round(pt[0], p), round(pt[1], p))
        cells[cell_] += 1
        if tip is not None:
            members.setdefault(cell_, []).append(r)
    n = sum(cells.values())
    small = {k for k, c in cells.items() if min_n and c < min_n}
    points = [
        {"lat": la, "lon": lo, "count": c, **(tip(members[(la, lo)], False) if tip else {})}
        for (la, lo), c in cells.items()
        if (la, lo) not in small
    ]
    box = None
    if points:
        lats, lons = [x["lat"] for x in points], [x["lon"] for x in points]
        box = {"south": min(lats), "west": min(lons), "north": max(lats), "east": max(lons)}
    return _envelope(
        w,
        language,
        points=points,
        bounds=box,
        precision=p,
        n=n,
        invalid=invalid,
        hidden=sum(cells[k] for k in small),
        boundary=w.options.boundary,
        basemap=w.options.basemap,
        denominator={"kind": "submissions", "value": n},
    )


def choropleth(
    w: specs.Choropleth,
    rows: list[Row],
    form: forms.Form,
    language: str | None,
    min_n: int | None,
) -> dict[str, Any]:
    labels = _choices(form, w.field)
    values = [str(raw(r, w.field)) for r in rows if answered(raw(r, w.field))]
    tally = Counter(values)
    total = len(values)
    tip = tips(w, form, min_n)
    shade = w.measure if isinstance(w.measure, specs.Measure) else None
    areas = [
        _hide(
            {"code": code, "label": labels.get(code, code), "count": c, "pct": _pct(c, total)},
            min_n,
        )
        for code, c in tally.items()
    ]
    if tip is not None or shade is not None:
        members: dict[str, list[Row]] = {}
        for r in rows:
            if answered(raw(r, w.field)):
                members.setdefault(str(raw(r, w.field)), []).append(r)
        for a in areas:
            if shade is not None:
                a.update(_shaded(shade, members[a["code"]], form, min_n, a.get("suppressed")))
            if tip is not None:
                a.update(tip(members[a["code"]], bool(a.get("suppressed"))))
    return _envelope(
        w,
        language,
        areas=areas,
        boundary=w.boundary,
        basemap=w.basemap,
        measure="value" if shade is not None else w.measure,
        **({"shade": _shade(shade, [shade.field or ""], form)} if shade is not None else {}),
        n=total,
        missing=len(rows) - total,
        denominator={"kind": "respondents", "value": total},
    )


def _shaded(
    m: specs.Measure, rows: list[Row], form: forms.Form, min_n: int | None, hidden: Any = False
) -> dict[str, Any]:
    """A measure that colours an area or a cell: its value, how many answered, and for
    an ordinal mean the nearest level's label. Hidden with its group, or when fewer
    than min_n answered."""
    if hidden:
        return {"value": None, "answered": None}
    got = measure(m, rows, form)
    if min_n and 0 < got["n"] < min_n:
        return {"value": None, "answered": None, "suppressed": True}
    out = {"value": got["value"], "answered": got["n"]}
    if got["value"] is not None and "nearest" in got:
        out["nearest"] = got["nearest"]
    return out


def _shade(m: Any, fields: list[str], form: forms.Form) -> dict[str, Any]:
    """How the viewer colours a measure (plans/shading-plan.md): an ordinal mean by its
    place on the scale, so a colour is the same level everywhere; the rest from 0 (or
    the lowest value, when negative) to the highest."""
    out: dict[str, Any] = {
        "op": m.op,
        "percent": m.op in _PERCENT_OPS or (m.op == "ratio" and getattr(m, "percent", False)),
    }
    if m.op == "ordinal_mean" and len(fields) == 1:
        labels = _choices(form, fields[0])
        scale = scale_order(form, fields[0], m.order) or []
        out["scale"] = [{"name": c, "label": labels.get(c, c)} for c in scale]
    return out


ALL = "__all__"  # a heatmap's "All" column (options.total)


def heatmap(
    w: specs.Heatmap, rows: list[Row], form: forms.Form, language: str | None, min_n: int | None
) -> dict[str, Any]:
    """Each question's measure per group of `by`: rows are the questions, columns the
    groups, in the form's choice order (then other answers), or sorted."""
    by_labels = _choices(form, w.by)
    groups: dict[str, list[Row]] = {}
    for r in rows:
        v = raw(r, w.by)
        if answered(v):
            groups.setdefault(_clip(str(v)), []).append(r)
    order = [g for g in by_labels if g in groups] + [g for g in groups if g not in by_labels]
    small = {g for g in order if min_n and len(groups[g]) < min_n}
    tip = tips(w, form, min_n)
    per = {x: w.measure.on(x) for x in w.fields}
    scales = (
        {x: scale_order(form, x, w.measure.order) or [] for x in w.fields}
        if w.measure.op == "ordinal_mean"
        else {}
    )

    def cell(x: str, members: list[Row], hidden: bool) -> dict[str, Any]:
        got = _shaded(per[x], members, form, min_n, hidden)
        out = {"value": got["value"], "n": got["answered"]}
        if hidden or got.get("suppressed"):
            out["suppressed"] = True
        if "nearest" in got:
            out["nearest"] = got["nearest"]
        if tip is not None:
            out.update(
                tip([r for r in members if answered(raw(r, x))], bool(out.get("suppressed")))
            )
        return out

    cells = {(x, g): cell(x, groups[g], g in small) for x in w.fields for g in order}

    def position(x: str, v: Any) -> float | None:
        """A value for sorting: an ordinal mean's place on its scale, 0 to 1."""
        if not isinstance(v, int | float):
            return None
        if x not in scales:
            return float(v)
        k = len(scales[x])
        return (v - 1) / (k - 1) if k > 1 else 0.0

    if w.options.sort == "count":
        order.sort(key=lambda g: -len(groups[g]))  # stable: ties keep the form's order
    elif w.options.sort == "value":

        def score(g: str) -> float:
            got = [p for x in w.fields if (p := position(x, cells[(x, g)]["value"])) is not None]
            return statistics.fmean(got) if got else float("-inf")

        order.sort(key=lambda g: -score(g))
    shown = order[: w.options.top] if w.options.top else order
    out_rows = []
    for x in w.fields:
        q = form.get(x)
        row: dict[str, Any] = {
            "field": x,
            "label": (q.label if q else None) or x,
            "n": sum(1 for r in rows if answered(raw(r, x))),
            "cells": [{"name": g, **cells[(x, g)]} for g in shown],
        }
        if x in scales:
            labels = _choices(form, x)
            row["scale"] = [{"name": c, "label": labels.get(c, c)} for c in scales[x]]
        if w.options.total:
            row["total"] = cell(x, rows, False)
        out_rows.append(row)
    columns = [
        {"name": g, "label": by_labels.get(g, g), "n": None if g in small else len(groups[g])}
        | ({"suppressed": True} if g in small else {})
        for g in shown
    ]
    return _envelope(
        w,
        language,
        columns=columns,
        rows=out_rows,
        shade=_shade(w.measure, w.fields, form),
        **({"total": {"n": len(rows)}} if w.options.total else {}),
        more=len(order) - len(shown),
        n=len(rows),
        missing=len(rows) - sum(len(v) for v in groups.values()),
        denominator={"kind": "respondents", "value": len(rows)},
    )


def custom(w: specs.Custom, language: str | None) -> dict[str, Any]:
    """The frame's own payload; views.page adds the frame URL and the used payloads."""
    return {
        "id": w.id,
        "type": "custom",
        "title": text_for(w.title, language),
        "height": w.height,
        "uses": list(w.uses),
    }


def image(w: specs.ImageWidget, language: str | None) -> dict[str, Any]:
    """The image's texts; views.page adds where to fetch it and its size."""
    out = {"id": w.id, "type": "image", "image": w.image, "alt": text_for(w.alt, language) or ""}
    for key in ("caption", "credit"):
        value = text_for(getattr(w, key), language)
        if value:
            out[key] = value
    return out


_OPS = {
    "eq": "is",
    "ne": "is not",
    "in": "is one of",
    "nin": "is none of",
    "gt": "is more than",
    "gte": "is at least",
    "lt": "is less than",
    "lte": "is at most",
    "exists": "is answered",
    "missing": "is not answered",
    "has": "includes",
}


def _label(form: forms.Form, xpath: str) -> str:
    if xpath in forms.META_LABELS:
        return forms.META_LABELS[xpath]
    q = form.get(xpath)
    return q.label if q and q.label else xpath


def in_words(c: specs.Condition, form: forms.Form) -> str:
    """A condition as a sentence: "Validation status is Approved"."""
    labels = _choices(form, c.field)
    shown = lambda v: labels.get(str(v), str(v))  # noqa: E731
    value = c.value
    if isinstance(value, list):
        said = ", ".join(shown(v) for v in value)
    elif value is None:
        said = ""
    else:
        said = shown(value)
    return f"{_label(form, c.field)} {_OPS[c.op]}{' ' + said if said else ''}"


def _calc_words(c: Any, form: forms.Form) -> str:
    """What a calculated field is, in words."""
    if c.kind == "cases":
        return "a category, from conditions on the answers"
    if c.kind == "bands":
        return f"{_label(form, c.field)} in ranges"
    if c.kind == "sum":
        return "the sum of " + ", ".join(_label(form, f) for f in c.fields)
    if c.kind == "difference":
        return f"{_label(form, c.fields[0])} minus {_label(form, c.fields[1])}"
    if c.kind == "ratio":
        per = " as a percentage" if c.percent else ""
        return f"{_label(form, c.fields[0])} over {_label(form, c.fields[1])}{per}"
    if c.kind == "count_selected":
        return f"how many answers were chosen in {_label(form, c.field)}"
    if c.kind == "duration":
        return f"the time from {_label(form, c.start)} to {_label(form, c.end)}, in {c.unit}"
    return f"the area of the {c.boundary} layer each {_label(form, c.field)} lies in"


def about(
    w: specs.About, rows: list[Row], spec: specs.Spec, form: forms.Form, language: str | None
) -> dict[str, Any]:
    """Where the numbers come from (plans/story-plan.md, "about"): how many submissions
    the dashboard counts after its base conditions, which those are, the smallest group
    shown, and what its calculated fields mean. views.page adds the data's age and how
    often it is read."""
    counted = select_rows(rows, spec, form)
    return {
        "id": w.id,
        "type": "about",
        "title": text_for(w.title, language),
        "n": len(counted),
        "total": len(list(rows)),
        "base": [in_words(c, form) for c in spec.base],
        "min_n": spec.min_n,
        "calculated": [
            {"label": text_for(c.label, language) or c.id, "what": _calc_words(c, form)}
            for c in spec.calculated
        ],
    }
