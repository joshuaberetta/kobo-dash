"""What the owner's agent reads before combining a dashboard's sources
(plans/datasets-plan.md, "The two aids"), worked out in plain code, not by a model:

- each source's fields (kind, choices, share answered), repeat groups and key
  candidates (fields at least 99% distinct and 95% answered);
- for every pair of sources, how their fields line up: the same name, then the same
  label (normalised), then choice lists that mostly overlap, each with its reason
  and the choice codes that differ; a field that could match more than one is
  flagged as ambiguous, for the agent to ask about;
- which fields could link them: the share of one side's values found in the other's
  after a default normalize (trim, upper case, no spaces, dashes or underscores),
  with a few values that didn't match.

The agent makes the decisions and the user confirms them. The samples are the
owner's own data, for the owner's agent only.
"""

import re
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from kobo_dash import datasets, engine
from kobo_dash import form as forms

KEY_DISTINCT = 0.99
KEY_ANSWERED = 0.95
LINK_ANSWERED = 0.5
SIMILAR_CHOICES = 0.5
MIN_LINK = 0.2
CHOICES = 30
# Under this many rows, a field can be unique by chance: key candidates say so.
FEW_ROWS = 20
SAMPLES = 5
MAX_LINKS = 10
# The normalize step `links` assumes, to put in the datasets as it is.
NORMALIZE = {"op": "normalize", "case": "upper", "remove": " -_"}
_LABEL = re.compile(r"[^\w]+")


@dataclass
class Source:
    alias: str
    kind: str  # "project" | "table"
    name: str | None
    form: forms.Form
    rows: list[engine.Row] | None  # None: not read yet, or not to be read


def _label(text: str | None) -> str:
    return _LABEL.sub(" ", (text or "").casefold()).strip()


def _top(f: forms.Form) -> dict[str, forms.Question]:
    """Questions at the top level (not inside a repeat), metadata aside."""
    return {x: q for x, q in f.questions.items() if not q.repeat and not x.startswith("_")}


def _answered(rows: list[engine.Row], xpath: str) -> list[Any]:
    return [v for v in (engine.raw(r, xpath) for r in rows) if engine.answered(v)]


def _pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _field(q: forms.Question, rows: list[engine.Row] | None) -> dict[str, Any]:
    out: dict[str, Any] = {"field": q.xpath, "label": q.label, "kind": q.kind, "type": q.type}
    if q.choices:
        out["choices"] = dict(list(q.choices.items())[:CHOICES])
        if len(q.choices) > CHOICES:
            out["more_choices"] = len(q.choices) - CHOICES
    if rows is not None:
        out["answered_pct"] = _pct(len(_answered(rows, q.xpath)), len(rows))
    return out


def keys(src: Source) -> list[dict[str, Any]]:
    """Fields that could identify a row: text or whole numbers (not decimals or
    ranges, which measure), nearly all answered and nearly all different."""
    if not src.rows or len(src.rows) < 2:
        return []
    out = []
    for x, q in _top(src.form).items():
        if q.kind not in (forms.TEXT, forms.NUMBER) or q.type in ("decimal", "range"):
            continue
        values = _answered(src.rows, x)
        if not values:
            continue
        distinct = len({str(v) for v in values})
        answered = len(values) / len(src.rows)
        if answered >= KEY_ANSWERED and distinct / len(values) >= KEY_DISTINCT:
            item = {
                "field": x,
                "answered_pct": _pct(len(values), len(src.rows)),
                "distinct_pct": _pct(distinct, len(values)),
            }
            if len(src.rows) < FEW_ROWS:
                item["caution"] = f"only {len(src.rows)} rows: it may be unique by chance"
            out.append(item)
    return out


def _repeats(src: Source) -> list[dict[str, Any]]:
    groups: dict[str, list[str]] = {}
    for x, q in src.form.questions.items():
        if q.repeat:
            groups.setdefault(q.repeat, []).append(x)
    out = []
    for path, fields in groups.items():
        item: dict[str, Any] = {"repeat": path, "fields": fields[:50]}
        if src.rows is not None:
            item["entries"] = sum(len(datasets.entries(r, path)) for r in src.rows)
        out.append(item)
    return out


def _choice_diff(a: forms.Question, b: forms.Question) -> dict[str, Any]:
    if not a.choices and not b.choices:
        return {}
    only_a = [c for c in a.choices if c not in b.choices]
    only_b = [c for c in b.choices if c not in a.choices]
    return {"only_a": only_a[:CHOICES], "only_b": only_b[:CHOICES]} if only_a or only_b else {}


def _overlap(a: forms.Question, b: forms.Question) -> float:
    if not a.choices or not b.choices:
        return 0.0
    names_a, names_b = set(a.choices), set(b.choices)
    labels_a = {_label(v) for v in a.choices.values()}
    labels_b = {_label(v) for v in b.choices.values()}
    by_name = len(names_a & names_b) / len(names_a | names_b)
    by_label = len(labels_a & labels_b) / len(labels_a | labels_b)
    return max(by_name, by_label)


def align(a: Source, b: Source) -> dict[str, Any]:
    """How the two sources' top-level fields line up (see the module's docstring)."""
    fa, fb = _top(a.form), _top(b.form)
    pairs: list[dict[str, Any]] = []
    left, right = dict(fa), dict(fb)

    def pair(x: str, y: str, reason: str, **extra: Any) -> None:
        qa, qb = fa[x], fb[y]
        item = {"a": x, "b": y, "reason": reason, "kind_a": qa.type, "kind_b": qb.type}
        if qa.kind != qb.kind:
            item["kinds_differ"] = True
        item.update(_choice_diff(qa, qb))
        item.update(extra)
        pairs.append(item)

    for x in sorted(set(left) & set(right), key=list(fa).index):
        pair(x, x, "same name")
        left.pop(x)
        right.pop(x)
    labels_b: dict[str, list[str]] = {}
    for y, q in right.items():
        if _label(q.label):
            labels_b.setdefault(_label(q.label), []).append(y)
    for x, q in list(left.items()):
        found = [y for y in labels_b.get(_label(q.label), []) if y in right]
        if not found:
            continue
        for y in found:
            pair(x, y, "same label", **({"ambiguous": True} if len(found) > 1 else {}))
        left.pop(x)
        if len(found) == 1:
            right.pop(found[0])
    for x, q in list(left.items()):
        scored = sorted(
            ((_overlap(q, r), y) for y, r in right.items() if q.choices and r.choices),
            reverse=True,
        )
        if not scored or scored[0][0] < SIMILAR_CHOICES:
            continue
        best = scored[0][0]
        close = [y for s, y in scored if best - s <= 0.1 and s >= SIMILAR_CHOICES]
        for y in close:
            extra = {"choices_shared_pct": round(100 * _overlap(q, right[y]))}
            if len(close) > 1:
                extra["ambiguous"] = True
            pair(x, y, "similar choices", **extra)
        left.pop(x)
        if len(close) == 1:
            right.pop(close[0])
    return {"pairs": pairs, "only_a": list(left), "only_b": list(right)}


def clean(value: Any) -> str:
    """A value as `NORMALIZE` would make it."""
    text = str(value).strip().upper()
    for ch in NORMALIZE["remove"]:
        text = text.replace(ch, "")
    return text


def _values(src: Source, x: str) -> tuple[set[str], dict[str, str]]:
    out, raw = set(), {}
    for v in _answered(src.rows or [], x):
        c = clean(v)
        if c:
            out.add(c)
            raw.setdefault(c, str(v))
    return out, raw


def _as_written(a: Source, x: str, b: Source, y: str) -> float | None:
    va = {str(v) for v in _answered(a.rows or [], x)}
    vb = {str(v) for v in _answered(b.rows or [], y)}
    return _pct(len(va & vb), len(va))


def links(a: Source, b: Source) -> list[dict[str, Any]]:
    """Field pairs whose values overlap enough to link the sources: one side should be
    a key (unique) for a lookup; both sides' shares and unmatched examples."""
    if not a.rows or not b.rows:
        return []
    keys_a = {k["field"] for k in keys(a)}
    keys_b = {k["field"] for k in keys(b)}

    def linkable(src: Source) -> list[str]:
        return [
            x
            for x, q in _top(src.form).items()
            if q.kind in (forms.TEXT, forms.NUMBER, forms.SELECT_ONE)
            and len(_answered(src.rows or [], x)) >= LINK_ANSWERED * len(src.rows or [])
        ]

    cache: dict[tuple[str, str], tuple[set[str], dict[str, str]]] = {}

    def values(src: Source, x: str) -> tuple[set[str], dict[str, str]]:
        if (src.alias, x) not in cache:
            cache[(src.alias, x)] = _values(src, x)
        return cache[(src.alias, x)]

    found = []
    for x in linkable(a):
        for y in linkable(b):
            if x not in keys_a and y not in keys_b:
                continue  # neither side identifies a row: no lookup either way
            va, raw_a = values(a, x)
            vb, raw_b = values(b, y)
            if not va or not vb:
                continue
            shared = va & vb
            a_in_b, b_in_a = len(shared) / len(va), len(shared) / len(vb)
            if max(a_in_b, b_in_a) < MIN_LINK:
                continue
            found.append(
                {
                    "a": x,
                    "b": y,
                    "a_found_in_b_pct": round(100 * a_in_b, 1),
                    "b_found_in_a_pct": round(100 * b_in_a, 1),
                    "a_unique": x in keys_a,
                    "b_unique": y in keys_b,
                    "a_unmatched_samples": sorted(raw_a[v] for v in va - vb)[:SAMPLES],
                    "b_unmatched_samples": sorted(raw_b[v] for v in vb - va)[:SAMPLES],
                    # Without the normalize: whether it is needed.
                    "as_written_match_pct": _as_written(a, x, b, y),
                }
            )
    found.sort(key=lambda f: -(f["a_found_in_b_pct"] + f["b_found_in_a_pct"]))
    return found[:MAX_LINKS]


def describe(sources: list[Source]) -> dict[str, Any]:
    out_sources = []
    for src in sources:
        item: dict[str, Any] = {"alias": src.alias, "kind": src.kind, "name": src.name}
        if src.rows is None:
            item["note"] = "Not read yet: its rows aren't known, only its form."
        else:
            item["rows"] = len(src.rows)
        item["fields"] = [_field(q, src.rows) for q in _top(src.form).values()]
        item["repeats"] = _repeats(src)
        item["keys"] = keys(src)
        out_sources.append(item)
    pairs = [
        {"a": a.alias, "b": b.alias, "alignment": align(a, b), "links": links(a, b)}
        for a, b in combinations(sources, 2)
    ]
    return {"sources": out_sources, "pairs": pairs, "links_assume": NORMALIZE}
