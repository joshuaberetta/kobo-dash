"""Datasets (plans/datasets-plan.md): typed pipelines that build one (form, rows) pair
for widgets from the dashboard's sources, so the engine needs no other change.

A dataset reads one input or appends several (rounds), each with steps of its own,
then runs its own steps and calculated fields. Every step works on a form and, when
there are rows, on them too: with rows=None it only works out the form, which is
what checking a spec against the deployed forms needs.

Rows from the cache are shared: an input's rows are copied once (adding `_source`,
`_row` and, when appending, `_round`), and steps change only the copies. Questions
are never changed in place either: cached forms are shared too.

Spec problems (a field that isn't there at that point, a kind that doesn't fit) are
collected, and their steps skipped. What the data says (rows dropped or merged,
answers a recode didn't cover, values a cast couldn't read) goes in the report,
which only the owner and their agent see: it may hold sample values.
"""

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from kobo_dash import calc, engine
from kobo_dash import form as forms
from kobo_dash import spec as specs

MAX_INPUT_ROWS = 300_000
MAX_ROWS = 200_000
SAMPLES = 20
_LEADING_ZEROS = re.compile(r"(?<!\d)0+(?=\d)")
MAX_LEARNED = 500
_DATE_FORMATS = {
    "yyyy-mm-dd": "%Y-%m-%d",
    "dd/mm/yyyy": "%d/%m/%Y",
    "mm/dd/yyyy": "%m/%d/%Y",
    "dd-mm-yyyy": "%d-%m-%Y",
    "dd.mm.yyyy": "%d.%m.%Y",
}
_CAST_TYPES = {
    "number": (forms.NUMBER, "decimal"),
    "date": (forms.DATE, "date"),
    "text": (forms.TEXT, "text"),
    "select_one": (forms.SELECT_ONE, "select_one"),
}
# Fields every dataset row has, besides the source's own metadata; and a repeat
# entry's parent submission and place in it.
SOURCE, ROW, ROUND, PARENT, INDEX = "_source", "_row", "_round", "_parent", "_index"


@dataclass
class Input:
    """One source as a dataset reads it. rows=None: only its form is known."""

    alias: str
    form: forms.Form
    rows: list[engine.Row] | None
    # The owner no longer owns or manages the project: its rows aren't read.
    withdrawn: bool = False


@dataclass
class Other:
    """A dataset a lookup or rollup reads: its form, and its rows (None: form only).
    `alias` is set for the implicit main, whose rows have no `_row`: it is worked out
    as `<alias>:<_id>`, so repeats' `_parent` can join it."""

    form: forms.Form
    rows: list[engine.Row] | None
    alias: str | None = None

    def has(self, xpath: str) -> bool:
        return self.form.get(xpath) is not None or (xpath == ROW and self.alias is not None)

    def value(self, row: engine.Row, xpath: str) -> Any:
        if xpath == ROW and self.alias is not None and ROW not in row:
            return f"{self.alias}:{row.get('_id')}"
        return engine.raw(row, xpath)


@dataclass
class Built:
    form: forms.Form
    rows: list[engine.Row] | None
    problems: list[str] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)
    # Choices that cast-to-select_one found in the data, by field: forms built later
    # in another language (without rows) reuse them.
    learned: dict[str, list[str]] = field(default_factory=dict)


class TooLarge(Exception):
    """Over MAX_INPUT_ROWS or MAX_ROWS; the message is safe to show."""


@dataclass
class _Run:
    dataset: str
    language: str | None
    problems: list[str]
    report: list[dict[str, Any]]
    learned: dict[str, list[str]]
    known: dict[str, list[str]]  # learned choices from an earlier run, by field
    others: dict[str, Other]  # the datasets lookups and rollups may read

    def problem(self, where: str, text: str) -> None:
        self.problems.append(f"dataset {self.dataset}, {where}: {text}")


# -- forms ---------------------------------------------------------------------------


def _with(f: forms.Form, questions: dict[str, forms.Question]) -> forms.Form:
    return replace(f, questions=questions)


def _text(value: Any, language: str | None) -> str | None:
    return engine.text_for(value, language) if value is not None else None


def _missing(f: forms.Form, run: _Run, where: str, xpath: str) -> bool:
    if f.get(xpath) is None:
        run.problem(where, f"{xpath!r} isn't in the data at that point.")
        return True
    return False


# -- one step ------------------------------------------------------------------------


def _rename(st: specs.Rename, f: forms.Form, rows, run: _Run, where: str):
    questions = dict(f.questions)
    moves = []
    for old, new in st.fields.items():
        if old.startswith("_") or new.startswith("_"):
            run.problem(where, f"metadata ({old!r} → {new!r}) can't be renamed; use coalesce.")
        elif old not in questions:
            run.problem(where, f"{old!r} isn't in the data at that point.")
        elif new in questions and new not in st.fields:
            run.problem(where, f"{new!r} is already a field; drop it first, or coalesce.")
        else:
            moves.append((old, new))
    taken = {old: questions.pop(old) for old, _ in moves}
    for old, new in moves:
        questions[new] = replace(taken[old], xpath=new)
    if rows is not None and moves:
        for r in rows:
            values = {new: r.pop(old) for old, new in moves if old in r}
            r.update(values)
    return _with(f, questions), rows


def _keep_drop(st: specs.KeepDrop, f: forms.Form, rows, run: _Run, where: str):
    named = set(st.fields)
    for x in st.fields:
        if f.get(x) is None:
            run.problem(where, f"{x!r} isn't in the data at that point.")
    if st.op == "keep":
        gone = {x for x in f.questions if x not in named and not x.startswith("_")}
    else:
        gone = named & set(f.questions)
    questions = {x: q for x, q in f.questions.items() if x not in gone}
    if rows is not None and gone:
        for r in rows:
            for x in gone & r.keys():
                del r[x]
    return _with(f, questions), rows


def _recode(st: specs.Recode, f: forms.Form, rows, run: _Run, where: str):
    if _missing(f, run, where, st.field):
        return f, rows
    q = f.get(st.field)
    assert q is not None
    if q.kind not in (forms.SELECT_ONE, forms.SELECT_MULTIPLE, forms.TEXT):
        run.problem(where, f"{st.field!r} is {q.type}; recode works on choices and text.")
        return f, rows
    other = st.other

    def new_name(old: str) -> str | None:
        if old in st.map:
            return st.map[old]
        if other == "keep":
            return old
        return None if other == "missing" else other

    choices: dict[str, str] = {}
    for old, label in q.choices.items():
        new = new_name(old)
        if new is not None and new not in choices:
            # A choice keeps its own label; one recoded into it lends its label otherwise.
            choices[new] = q.choices.get(new, label)
    for new in st.map.values():
        choices.setdefault(new, new)
    for new, label in st.labels.items():
        choices[new] = _text(label, run.language) or new
    questions = dict(f.questions)
    questions[st.field] = replace(q, choices=choices)

    if rows is not None:
        uncovered: Counter = Counter()
        multiple = q.kind == forms.SELECT_MULTIPLE
        for r in rows:
            v = engine.raw(r, st.field)
            if not engine.answered(v):
                continue
            parts = engine.names(v) if multiple else [str(v)]
            out: list[str] = []
            for part in parts:
                if part not in st.map and part not in q.choices:
                    uncovered[part] += 1
                new = new_name(part)
                if new is not None and new not in out:
                    out.append(new)
            if not out:
                r.pop(st.field, None)
            else:
                r[st.field] = " ".join(out) if multiple else out[0]
        run.report.append(
            {
                "where": where,
                "op": "recode",
                "field": st.field,
                "uncovered": [{"value": v, "count": n} for v, n in uncovered.most_common(SAMPLES)],
                "uncovered_rows": sum(uncovered.values()),
            }
        )
    return _with(f, questions), rows


def _choices(st: specs.SetChoices, f: forms.Form, rows, run: _Run, where: str):
    if _missing(f, run, where, st.field):
        return f, rows
    q = f.get(st.field)
    assert q is not None
    if q.kind not in (forms.SELECT_ONE, forms.SELECT_MULTIPLE):
        run.problem(where, f"{st.field!r} is {q.type}, which has no choices.")
        return f, rows
    choices = {name: q.choices.get(name, name) for name in st.order}
    choices.update({k: v for k, v in q.choices.items() if k not in choices})
    for name, label in st.labels.items():
        choices[name] = _text(label, run.language) or name
    return _with(f, {**f.questions, st.field: replace(q, choices=choices)}), rows


def _parse_date(value: Any, fmt: str | None) -> str | None:
    if fmt and isinstance(value, str):
        try:
            return datetime.strptime(value.strip(), _DATE_FORMATS[fmt]).date().isoformat()
        except ValueError:
            pass
    found = engine.day(value)
    return found.isoformat() if isinstance(found, date) else None


def _cast(st: specs.Cast, f: forms.Form, rows, run: _Run, where: str):
    if _missing(f, run, where, st.field):
        return f, rows
    q = f.get(st.field)
    assert q is not None
    kind, qtype = _CAST_TYPES[st.to]
    if rows is not None:
        unread: Counter = Counter()
        seen: dict[str, None] = {}
        for r in rows:
            v = engine.raw(r, st.field)
            if not engine.answered(v):
                continue
            if st.to == "number":
                n = engine.number(v)
                new: Any = None if n is None else (int(n) if n.is_integer() else n)
            elif st.to == "date":
                new = _parse_date(v, st.format)
            else:
                new = str(v)
                if st.to == "select_one":
                    seen[new] = None
            if new is None:
                unread[str(v)[:100]] += 1
                r.pop(st.field, None)
            else:
                r[st.field] = new
        if st.to == "select_one":
            learned = sorted(seen)[:MAX_LEARNED]
            run.learned[st.field] = learned
        run.report.append(
            {
                "where": where,
                "op": "cast",
                "field": st.field,
                "to": st.to,
                "unread_rows": sum(unread.values()),
                "unread": [{"value": v, "count": n} for v, n in unread.most_common(SAMPLES)],
            }
        )
    choices: dict[str, str] = {}
    if st.to == "select_one":
        names = run.learned.get(st.field) or run.known.get(st.field) or []
        choices = {n: q.choices.get(n, n) for n in names}
    new_q = replace(q, type=qtype, kind=kind, choices=choices, list_name=None)
    return _with(f, {**f.questions, st.field: new_q}), rows


def _set(st: specs.SetValue, f: forms.Form, rows, run: _Run, where: str):
    if isinstance(st.value, str):
        label = _text(st.label, run.language) or st.value
        q = forms.Question(
            st.field, "select_one", forms.SELECT_ONE, None, choices={st.value: label}
        )
    else:
        q = forms.Question(st.field, "decimal", forms.NUMBER, _text(st.label, run.language))
    if rows is not None:
        for r in rows:
            r[st.field] = st.value
    return _with(f, {**f.questions, st.field: q}), rows


def _coalesce(st: specs.Coalesce, f: forms.Form, rows, run: _Run, where: str):
    present = [x for x in st.from_ if f.get(x) is not None]
    if not present:
        run.problem(where, f"none of {st.from_} is in the data at that point.")
        return f, rows
    first = f.get(present[0])
    assert first is not None
    kinds = {f.get(x).kind for x in present}  # type: ignore[union-attr]
    if len(kinds) > 1:
        run.problem(where, f"{present} are of different kinds; cast them to one first.")
        return f, rows
    choices: dict[str, str] = {}
    for x in present:
        for k, v in f.get(x).choices.items():  # type: ignore[union-attr]
            choices.setdefault(k, v)
    q = replace(first, xpath=st.field, choices=choices)
    if rows is not None:
        for r in rows:
            got = next((r[x] for x in present if engine.answered(r.get(x))), None)
            if got is None:
                r.pop(st.field, None)
            else:
                r[st.field] = got
    return _with(f, {**f.questions, st.field: q}), rows


def cleaned(st: specs.Normalize, value: str) -> str:
    if st.trim:
        value = value.strip()
    if st.collapse_spaces:
        value = " ".join(value.split())
    for ch in st.remove:
        value = value.replace(ch, "")
    if st.case == "upper":
        value = value.upper()
    elif st.case == "lower":
        value = value.lower()
    if st.strip_leading_zeros:
        # In every run of digits: "HH0012" -> "HH12", "007" -> "7", "0" stays.
        value = _LEADING_ZEROS.sub("", value)
    return value


def _normalize(st: specs.Normalize, f: forms.Form, rows, run: _Run, where: str):
    questions = dict(f.questions)
    fields = []
    for x in st.fields:
        q = f.get(x)
        if _missing(f, run, where, x):
            continue
        assert q is not None
        if q.kind not in (forms.TEXT, forms.SELECT_ONE, forms.SELECT_MULTIPLE):
            run.problem(where, f"{x!r} is {q.type}; normalize works on text and choices.")
            continue
        fields.append(x)
        if q.choices:
            choices: dict[str, str] = {}
            for k, v in q.choices.items():
                choices.setdefault(cleaned(st, k), v)
            questions[x] = replace(q, choices=choices)
    if rows is not None:
        for r in rows:
            for x in fields:
                v = r.get(x)
                if isinstance(v, str):
                    r[x] = cleaned(st, v)
    return _with(f, questions), rows


def _where(st: specs.KeepWhere, f: forms.Form, rows, run: _Run, where: str):
    conditions = [c for c in st.conditions if not _missing(f, run, where, c.field)]
    if rows is not None:
        kept = [r for r in rows if all(engine.matches(r, c, f) for c in conditions)]
        run.report.append({"where": where, "op": "where", "dropped": len(rows) - len(kept)})
        rows = kept
    return f, rows


def _order(value: Any) -> tuple[int, Any]:
    n = engine.number(value)
    if n is not None:
        return (2, n)
    return (1, str(value)) if engine.answered(value) else (0, "")


def _dedupe(st: specs.Dedupe, f: forms.Form, rows, run: _Run, where: str):
    by = [x for x in st.by if not _missing(f, run, where, x)]
    if len(by) != len(st.by) or (
        st.keep in ("latest", "earliest") and _missing(f, run, where, st.order)
    ):
        return f, rows
    if rows is not None:
        chosen: dict[tuple, int] = {}
        repeated: set[tuple] = set()
        keyless = []
        for i, r in enumerate(rows):
            values = [engine.raw(r, x) for x in by]
            if not all(engine.answered(v) for v in values):
                keyless.append(i)
                continue
            key = tuple(str(v) for v in values)
            if key not in chosen:
                chosen[key] = i
                continue
            repeated.add(key)
            best = chosen[key]
            if st.keep == "last":
                chosen[key] = i
            elif st.keep in ("latest", "earliest"):
                a, b = _order(engine.raw(r, st.order)), _order(engine.raw(rows[best], st.order))
                if (a > b) if st.keep == "latest" else (a < b):
                    chosen[key] = i
        keep = set(chosen.values()) | set(keyless)
        kept = [r for i, r in enumerate(rows) if i in keep]
        run.report.append(
            {
                "where": where,
                "op": "dedupe",
                "removed": len(rows) - len(kept),
                "keys_repeated": len(repeated),
                "without_key": len(keyless),
            }
        )
        rows = kept
    return f, rows


def keyed(value: Any) -> str | None:
    """A join key: answered values as text, whole numbers without a decimal point, so
    12, 12.0 and "12" all match. Text is compared as it is: normalize it first."""
    if not engine.answered(value) or isinstance(value, list | dict):
        return None
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(int(value)) if float(value).is_integer() else str(value)
    return str(value)


def _other(st: Any, f: forms.Form, run: _Run, where: str) -> Other | None:
    """The dataset a lookup or rollup reads, if it and the keys are there."""
    other = run.others.get(st.dataset)
    if other is None:
        run.problem(where, f"dataset {st.dataset!r} isn't available here.")
        return None
    ok = True
    for pair in st.on:
        if f.get(pair.field) is None:
            run.problem(where, f"{pair.field!r} isn't in the data at that point.")
            ok = False
        if not other.has(pair.other):
            run.problem(where, f"{pair.other!r} isn't in dataset {st.dataset!r}.")
            ok = False
    return other if ok else None


def _index(st: Any, other: Other) -> tuple[dict[tuple, list[engine.Row]], int]:
    """The other dataset's rows by key, and how many had no key."""
    by: dict[tuple, list[engine.Row]] = {}
    keyless = 0
    for o in other.rows or []:
        key = tuple(keyed(other.value(o, p.other)) for p in st.on)
        if None in key:
            keyless += 1
            continue
        by.setdefault(key, []).append(o)
    return by, keyless


def _own_key(st: Any, r: engine.Row) -> tuple | None:
    key = tuple(keyed(engine.raw(r, p.field)) for p in st.on)
    return None if None in key else key


def _samples(keys: Any) -> list[str]:
    return [" + ".join(k) for k in list(keys)[:SAMPLES]]


def _lookup(st: specs.Lookup, f: forms.Form, rows, run: _Run, where: str):
    other = _other(st, f, run, where)
    if other is None:
        return f, rows
    brought = {}
    for x in st.fields:
        q = other.form.get(x)
        if q is None:
            run.problem(where, f"{x!r} isn't in dataset {st.dataset!r}.")
        elif q.repeat:
            run.problem(where, f"{x!r} is inside a repeat in {st.dataset!r}; read it there.")
        else:
            brought[x] = replace(q, xpath=f"{st.as_}:{x}")
    if st.duplicates == "latest" and not other.has(st.order):
        run.problem(where, f"{st.order!r} isn't in dataset {st.dataset!r}.")
        return f, rows
    questions = {**f.questions, **{q.xpath: q for q in brought.values()}}
    if rows is not None:
        by, _ = _index(st, other)
        repeated = {k for k, v in by.items() if len(v) > 1}
        matched = unmatched = ambiguous = keyless = 0
        missed: dict[tuple, None] = {}
        used: set[tuple] = set()
        kept = []
        for r in rows:
            key = _own_key(st, r)
            found = by.get(key) if key is not None else None
            if key is None:
                keyless += 1
            elif not found:
                unmatched += 1
                missed[key] = None
            elif len(found) > 1 and st.duplicates == "refuse":
                ambiguous += 1
                used.add(key)
                found = None
            if found:
                if len(found) > 1 and st.duplicates == "latest":
                    one = max(found, key=lambda o: _order(other.value(o, st.order)))
                else:
                    one = found[0]
                matched += 1
                used.add(key)  # type: ignore[arg-type]
                for x in brought:
                    v = other.value(one, x)
                    if engine.answered(v):
                        r[f"{st.as_}:{x}"] = v
            if found or st.keep == "all":
                kept.append(r)
        with_key = len(rows) - keyless
        run.report.append(
            {
                "where": where,
                "op": "lookup",
                "dataset": st.dataset,
                "matched": matched,
                "unmatched": unmatched,
                "ambiguous": ambiguous,
                "without_key": keyless,
                "matched_pct": round(100 * matched / with_key, 1) if with_key else None,
                "duplicate_keys": len(repeated),
                "duplicate_samples": _samples(repeated),
                "unmatched_samples": _samples(missed),
                # Keys of the other dataset no row asked for.
                "unused": len(set(by) - used),
                "unused_samples": _samples(k for k in by if k not in used),
                "dropped": len(rows) - len(kept),
            }
        )
        rows = kept
    return _with(f, questions), rows


def _aggregate(m: specs.RollupMeasure, found: list[engine.Row], other: Other, order: str):
    chosen = [o for o in found if all(engine.matches(o, c, other.form) for c in m.where)]
    if m.op == "count":
        return len(chosen)
    if m.op == "any":
        return 1 if chosen else 0
    if m.op == "all":
        return (1 if len(chosen) == len(found) else 0) if found else None
    if m.op == "latest":
        dated = [o for o in chosen if engine.answered(other.value(o, m.field))]
        if not dated:
            return None
        return other.value(max(dated, key=lambda o: _order(other.value(o, order))), m.field)
    values = [other.value(o, m.field) for o in chosen]
    if m.op == "distinct":
        return len({str(v) for v in values if engine.answered(v)})
    nums = [n for n in (engine.number(v) for v in values) if n is not None]
    if not nums:
        return None
    if m.op == "sum":
        out = sum(nums)
    elif m.op == "mean":
        out = sum(nums) / len(nums)
    else:
        out = min(nums) if m.op == "min" else max(nums)
    return int(out) if float(out).is_integer() else round(out, 6)


def _rollup(st: specs.Rollup, f: forms.Form, rows, run: _Run, where: str):
    other = _other(st, f, run, where)
    if other is None:
        return f, rows
    questions = dict(f.questions)
    measures = []
    for m in st.measures:
        fields = [m.field] if m.field else []
        fields += [c.field for c in m.where]
        missing = [x for x in fields if not other.has(x)]
        if missing:
            run.problem(where, f"measure {m.id}: {missing[0]!r} isn't in dataset {st.dataset!r}.")
            continue
        name = f"{st.as_}:{m.id}"
        if m.op == "latest":
            q = other.form.get(m.field)  # type: ignore[arg-type]
            questions[name] = replace(q, xpath=name, repeat=None)  # type: ignore[arg-type]
        else:
            questions[name] = forms.Question(name, "decimal", forms.NUMBER, m.id)
        measures.append(m)
    if rows is not None:
        by, keyless_other = _index(st, other)
        seen: set[tuple] = set()
        with_children = keyless = 0
        for r in rows:
            key = _own_key(st, r)
            if key is None:
                keyless += 1
                continue
            seen.add(key)
            found = by.get(key, [])
            with_children += bool(found)
            for m in measures:
                v = _aggregate(m, found, other, st.order)
                if v is not None:
                    r[f"{st.as_}:{m.id}"] = v
        orphans = {k: None for k in by if k not in seen}
        run.report.append(
            {
                "where": where,
                "op": "rollup",
                "dataset": st.dataset,
                "with_rows": with_children,
                "without_rows": len(rows) - keyless - with_children,
                "without_key": keyless,
                # Rows of the other dataset that belong to no row here.
                "orphans": sum(len(by[k]) for k in orphans),
                "orphan_samples": _samples(orphans),
                "other_without_key": keyless_other,
            }
        )
    return _with(f, questions), rows


_STEPS = {
    "rename": _rename,
    "keep": _keep_drop,
    "drop": _keep_drop,
    "recode": _recode,
    "choices": _choices,
    "cast": _cast,
    "set": _set,
    "coalesce": _coalesce,
    "normalize": _normalize,
    "where": _where,
    "dedupe": _dedupe,
    "lookup": _lookup,
    "rollup": _rollup,
}


def _steps(steps: list[Any], f: forms.Form, rows, run: _Run, place: str):
    for n, st in enumerate(steps, 1):
        f, rows = _STEPS[st.op](st, f, rows, run, f"{place}step {n} ({st.op})")
    return f, rows


# -- inputs and the append ----------------------------------------------------------


def entries(row: engine.Row, path: str) -> list[dict[str, Any]]:
    """A repeat group's entries in a submission, also when it sits inside other
    repeats (KB §5.4: `"grp/rep": [{"grp/rep/q": ...}]`, nested the same way)."""
    value = row.get(path)
    if isinstance(value, list):
        return [e for e in value if isinstance(e, dict)]
    out: list[dict[str, Any]] = []
    for k, v in row.items():
        if isinstance(v, list) and path.startswith(f"{k}/"):
            for e in v:
                if isinstance(e, dict):
                    out += entries(e, path)
    return out


def _repeat_form(f: forms.Form, path: str, run: _Run, where: str) -> forms.Form | None:
    """The questions of one repeat group (not of repeats inside it), as top-level
    fields of their own dataset."""
    inside = {x: replace(q, repeat=None) for x, q in f.questions.items() if q.repeat == path}
    if not inside:
        run.problem(where, f"{path!r} isn't a repeat group with questions in the form.")
        return None
    return _with(f, inside)


def _start(src: Input, inp: specs.Input, appending: bool, run: _Run):
    """The input's form and a copy of its rows, with the dataset metadata added: one
    row per submission, or per entry of a repeat group."""
    f = src.form
    if inp.repeat:
        f = _repeat_form(f, inp.repeat, run, f"input {src.alias}")
        if f is None:
            return None, None
    questions = dict(f.questions)
    questions[SOURCE] = forms.Question(SOURCE, SOURCE, forms.TEXT, "Source")
    questions[ROW] = forms.Question(ROW, ROW, forms.TEXT, "Row")
    if inp.repeat:
        questions[PARENT] = forms.Question(PARENT, PARENT, forms.TEXT, "Submission")
        questions[INDEX] = forms.Question(INDEX, INDEX, forms.NUMBER, "Entry")
    rows = None
    if src.rows is not None:
        rows = []
        for r in [] if src.withdrawn else src.rows:
            parent = f"{src.alias}:{r.get('_id')}"
            if inp.repeat:
                # The submission's metadata goes with each entry (its date, status...).
                meta = {k: r[k] for k in forms.META if k in r}
                made = [
                    {**meta, **e, PARENT: parent, INDEX: i, ROW: f"{parent}:{inp.repeat}:{i}"}
                    for i, e in enumerate(entries(r, inp.repeat), 1)
                ]
            else:
                made = [{**r, ROW: parent}]
            for row in made:
                row[SOURCE] = src.alias
                if appending:
                    row[ROUND] = src.alias
                rows.append(row)
    return _with(f, questions), rows


def _merge(parts: list[tuple[str, forms.Form]], run: _Run) -> tuple[forms.Form, dict]:
    """One form for appended inputs: fields in order of first appearance, choices
    merged in order, a label from the first input with one. A kind that differs is a
    problem, and the first input's kind is kept."""
    questions: dict[str, forms.Question] = {}
    kinds: dict[str, tuple[str, str]] = {}
    languages: list[str | None] = []
    for alias, f in parts:
        for name in f.languages:
            if name not in languages:
                languages.append(name)
        for x, q in f.questions.items():
            if x not in questions:
                questions[x], kinds[x] = q, (alias, q.type)
                continue
            have = questions[x]
            if have.kind != q.kind:
                first_alias, first_type = kinds[x]
                run.problem(
                    f"input {alias}",
                    f"{x!r} is {q.type} here but {first_type} in {first_alias}; cast or "
                    "rename it in one of them.",
                )
                continue
            choices = {
                **have.choices,
                **{k: v for k, v in q.choices.items() if k not in have.choices},
            }
            questions[x] = replace(have, label=have.label or q.label, choices=choices)
    missing = {
        alias: [x for x in questions if x not in f.questions and not x.startswith("_")]
        for alias, f in parts
    }
    first = parts[0][1]
    return forms.Form(first.language, languages, questions), {a: m for a, m in missing.items() if m}


def run(
    d: specs.DatasetDef,
    sources: dict[str, Input],
    *,
    others: dict[str, Other] | None = None,
    areas: calc.Areas | None = None,
    boundaries: dict[str, Any] | None = None,
    learned: dict[str, list[str]] | None = None,
) -> Built:
    """Build a dataset from its sources (each an Input by alias) and the datasets its
    lookups and rollups read (`others`, by id). With rows=None in the inputs, only the
    form and the problems. `learned` is an earlier run's, for cast-to-select_one
    choices when building a form without rows."""
    first = next(iter(sources.values()), None)
    language = first.form.language if first else None
    r = _Run(d.id, language, [], [], {}, learned or {}, others or {})
    appending = len(d.from_) > 1
    parts: list[tuple[str, forms.Form]] = []
    all_rows: list[engine.Row] | None = None
    counts: dict[str, int] = {}
    withdrawn = []
    for inp in d.from_:
        src = sources.get(inp.source)
        if src is None:
            r.problem(f"input {inp.source}", "there is no such source on the dashboard.")
            continue
        if src.withdrawn:
            withdrawn.append(inp.source)
        f, rows = _start(src, inp, appending, r)
        if f is None:
            continue
        f, rows = _steps(inp.steps, f, rows, r, f"input {inp.source}, ")
        parts.append((inp.source, f))
        if rows is not None:
            all_rows = [*(all_rows or []), *rows]
            counts[inp.source] = len(rows)
    if not parts:
        empty = forms.Form(language, [language], {})
        return Built(empty, [] if first and first.rows is not None else None, r.problems)
    f, missing = _merge(parts, r)
    if appending:
        names = {inp.source: _text(inp.round, language) or inp.source for inp in d.from_}
        f = _with(
            f,
            {
                **f.questions,
                ROUND: forms.Question(ROUND, ROUND, forms.SELECT_ONE, "Round", choices=names),
            },
        )
    if first is not None and first.rows is not None and all_rows is None:
        all_rows = []
    f, all_rows = _steps(d.steps, f, all_rows, r, "")
    problems, f = calc.check(d.calculated, f, boundaries)
    r.problems += [f"dataset {d.id}, {p}" for p in problems]
    f = calc.form(d.calculated, f, areas)
    if all_rows is not None:
        if len(all_rows) > MAX_ROWS:
            raise TooLarge(
                f"Dataset {d.id} has {len(all_rows)} rows; datasets hold up to {MAX_ROWS}."
            )
        all_rows = calc.rows(d.calculated, f, all_rows, areas)
    report = {
        "rows": len(all_rows) if all_rows is not None else None,
        "inputs": counts,
        "missing_fields": missing,
        "withdrawn": withdrawn,
        "steps": r.report,
    }
    return Built(f, all_rows, r.problems, report, r.learned)


def check(
    spec: specs.Spec,
    aliases: list[str],
    sources: dict[str, forms.Form],
    boundaries: dict[str, Any] | None = None,
) -> tuple[list[str], dict[str, forms.Form]]:
    """Problems with a spec against its sources' deployed forms, and each dataset's
    form. `aliases`: the dashboard's sources, main's first; `sources`: the forms of
    those read so far. A dataset whose sources aren't all read yet is left out, and so
    is what reads it."""
    problems: list[str] = []
    found: dict[str, forms.Form] = {}
    first = aliases[0] if aliases else None
    if spec.definition(specs.MAIN) is None and first in sources:
        problems, found[specs.MAIN] = calc.check(spec, sources[first], boundaries)
    for d in spec.datasets:
        unknown = [i.source for i in d.from_ if i.source not in aliases]
        problems += [f"dataset {d.id}: there is no source {x!r} on the dashboard." for x in unknown]
        if unknown or any(i.source not in sources for i in d.from_):
            continue
        inputs = {i.source: Input(i.source, sources[i.source], None) for i in d.from_}
        others = {x: Other(f, None, first if x == specs.MAIN else None) for x, f in found.items()}
        if any(x not in others for x in d.uses()):
            continue  # what it reads isn't known yet
        built = run(d, inputs, others=others, boundaries=boundaries)
        problems += built.problems
        found[d.id] = built.form
    problems += specs.check(spec, None, boundaries, found)
    return problems, found


def report_lines(report: dict[str, Any] | None) -> list[str]:
    """A data report as short sentences for the owner (the editor's Data panel and the
    settings page): what to know before trusting the numbers."""
    if not report:
        return []

    def n(count: int, one: str, many: str | None = None) -> str:
        return f"{count} {one if count == 1 else many or one + 's'}"

    def values(xs: list[dict[str, Any]]) -> str:
        return ", ".join(f"{x['value']} ({x['count']})" for x in xs[:5])

    out = []
    inputs = report.get("inputs") or {}
    if len(inputs) > 1:
        out.append("Rows per input: " + ", ".join(f"{k} {c}" for k, c in inputs.items()) + ".")
    for alias, missing in (report.get("missing_fields") or {}).items():
        more = " …" if len(missing) > 5 else ""
        out.append(f"Not in {alias}: {', '.join(missing[:5])}{more}.")
    for alias in report.get("withdrawn") or []:
        out.append(f"{alias} isn't read: you no longer own or manage it.")
    for st in report.get("steps") or []:
        op = st.get("op")
        if op == "recode" and st.get("uncovered_rows"):
            out.append(
                f"{st['field']}: {n(st['uncovered_rows'], 'answer')} the recode didn't cover: "
                f"{values(st['uncovered'])}."
            )
        elif op == "cast" and st.get("unread_rows"):
            out.append(
                f"{st['field']}: {n(st['unread_rows'], 'value')} couldn't be read as "
                f"{st['to']}: {values(st['unread'])}."
            )
        elif op == "where" and st.get("dropped"):
            out.append(f"{n(st['dropped'], 'row')} left out by a condition.")
        elif op == "dedupe" and st.get("removed"):
            out.append(
                f"{n(st['removed'], 'duplicate row')} merged "
                f"({n(st['keys_repeated'], 'key')} seen more than once)."
            )
        elif op == "lookup":
            line = f"Linked to {st['dataset']}: {st.get('matched_pct') or 0}% matched"
            if st.get("unmatched"):
                line += (
                    f"; {st['unmatched']} not found (e.g. {', '.join(st['unmatched_samples'][:3])})"
                )
            if st.get("ambiguous"):
                line += f"; {n(st['ambiguous'], 'row')} with a key found twice there"
            out.append(line + ".")
        elif op == "rollup" and st.get("orphans"):
            out.append(
                f"{n(st['orphans'], 'row')} of {st['dataset']} belong to no row here "
                f"(e.g. {', '.join(st['orphan_samples'][:3])})."
            )
    return out
