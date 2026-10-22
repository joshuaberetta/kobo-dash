"""Narratives (secondary-evidence-plan.md, "Narrative widgets"): prose the owner's agent
writes, whose numbers are placeholders filled from the live data and whose secondary
claims cite findings in the owner's evidence library.

    {{w4.pct:none}} of households report no safe water ({{w4.n}} responses). OCHA counts
    4.1 million people in need of WASH assistance [[hno_wash_pin]].

Placeholders are typed paths into a widget's payload, computed over the dashboard's
`base` only, never a viewer's filters: the text describes all the data. Each widget
reads its own dataset (datasets-plan.md), and so does each of the narrative's `values`;
the functions here take the rows and forms by dataset.

    <widget>.n                         any widget whose payload counts its data
    <widget>.value                     kpi
    <widget>.pct:<choice>, .count:<choice>          bar, donut, tiles
    <widget>.top1.label|pct|count  (to top3)        bar, donut, tiles: most common first
    <widget>.group:<g>.n|pct:<choice>|count:<choice>  bar with `by`
    <widget>.area:<code>.count|pct                  choropleth
    <widget>.area:<code>.value                      choropleth shaded by a measure
    <widget>.cell:<field>:<group>.value|n           heatmap
    v.<id>, v.<id>.n                   the narrative's own typed `values`

The checks:
- `check` (with the form): placeholder paths, and the same placeholders and citations in
  every language of a body;
- `check_evidence` (with the owner's library): every citation is a citable finding, and
  every number written in the text is a figure of a finding cited in that sentence. Our
  own numbers must come from placeholders; years are allowed.
"""

import re
from collections import Counter
from typing import Any

from kobo_dash import engine, evidence
from kobo_dash import form as forms
from kobo_dash import spec as specs

TOKEN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
CITE = re.compile(r"\[\[\s*([^\[\]]*?)\s*\]\]")
CITE_KEY = re.compile(r"^[a-z0-9][a-z0-9_]{0,59}$")
VALUES = "v"
BAR_LIKE = ("bar", "donut", "tiles")
NO_NUMBERS = ("narrative", "references", "text", "custom")
TOP = 3
_W = r"[A-Za-z0-9_-]{1,40}"
_NAME = r"[^\s{}.]+"
_PATH = re.compile(
    rf"^(?P<w>{_W})\.(?:"
    r"(?P<n>n)|(?P<value>value)"
    rf"|(?P<cat_op>pct|count):(?P<cat>[^\s{{}}]+)"
    r"|top(?P<top>[1-9])\.(?P<top_part>label|pct|count)"
    rf"|group:(?P<group>{_NAME})\.(?:(?P<group_n>n)|(?P<group_op>pct|count):(?P<group_cat>[^\s{{}}]+))"
    rf"|area:(?P<area>{_NAME})\.(?P<area_op>count|pct|value)"
    r"|cell:(?P<cell_f>(?:calc:)?[^\s{}:]+):(?P<cell_g>[^\s{}]+)\.(?P<cell_op>value|n)"
    r")$"
)
_VALUE_PATH = re.compile(rf"^{VALUES}\.(?P<id>{_W})(?:\.(?P<n>n))?$")


def bodies(body: specs.Text) -> list[tuple[str | None, str]]:
    """(language, text) for each language of a body; None for a plain string."""
    return list(body.items()) if isinstance(body, dict) else [(None, body)]


def tokens(text: str) -> list[str]:
    return [m.strip() for m in TOKEN.findall(text)]


def citations(text: str) -> list[str]:
    return [m.strip() for m in CITE.findall(text)]


def narratives(spec: specs.Spec) -> list[specs.Narrative]:
    return [w for w in spec.widgets() if w.type == "narrative"]


# -- what a widget offers -------------------------------------------------------------


def _entry(value: Any, kind: str, n: Any, widget: str, **more: Any) -> dict[str, Any]:
    out = {"value": value, "kind": kind, "n": n, "widget": widget, **more}
    if value is None:
        out["missing"] = True
    return out


def _kpi_kind(m: specs.Measure, form: forms.Form) -> str:
    if m.op in ("pct_of_respondents", "pct_of_answers") or (m.op == "ratio" and m.percent):
        return "pct"
    if m.op == "mode":
        return "label"
    if m.op in ("count", "distinct"):
        return "count"
    q = form.get(m.field) if m.field else None
    if q is not None and q.kind == forms.DATE and m.op in ("min", "max"):
        return "date"
    return "number"


def available(w: Any, payload: dict[str, Any], form: forms.Form) -> dict[str, dict[str, Any]]:
    """Every placeholder path `w` offers, with its value now. `payload` is the widget's
    whole payload (bars computed with no `top`)."""
    out: dict[str, dict[str, Any]] = {}
    wid = w.id
    n = payload.get("n")
    if isinstance(n, int):
        out[f"{wid}.n"] = _entry(n, "count", n, wid)
    if w.type == "kpi":
        value = None if payload.get("suppressed") else payload.get("value")
        out[f"{wid}.value"] = _entry(value, _kpi_kind(w.measure, form), n, wid)
    if w.type in BAR_LIKE:
        cats = [c for c in payload.get("categories", []) if not c.get("missing")]
        for c in cats:
            for op in ("pct", "count"):
                out[f"{wid}.{op}:{c['name']}"] = _entry(
                    c.get(op), "pct" if op == "pct" else "count", n, wid, label=c["label"]
                )
        ranked = sorted(
            (c for c in cats if c.get("count")), key=lambda c: -(c.get("count") or 0)
        )  # sorted() is stable: ties keep the payload's (form) order
        for i, c in enumerate(ranked[:TOP], start=1):
            out[f"{wid}.top{i}.label"] = _entry(c["label"], "label", n, wid)
            out[f"{wid}.top{i}.pct"] = _entry(c.get("pct"), "pct", n, wid, label=c["label"])
            out[f"{wid}.top{i}.count"] = _entry(c.get("count"), "count", n, wid, label=c["label"])
        for gi, s in enumerate(payload.get("series") or []):
            g = s["name"]
            out[f"{wid}.group:{g}.n"] = _entry(
                s.get("n"), "count", s.get("n"), wid, label=s["label"]
            )
            for c in payload.get("categories", []):
                seg = (c.get("segments") or [{}] * (gi + 1))[gi]
                for op in ("pct", "count"):
                    out[f"{wid}.group:{g}.{op}:{c['name']}"] = _entry(
                        seg.get(op),
                        "pct" if op == "pct" else "count",
                        s.get("n"),
                        wid,
                        label=f"{c['label']} ({s['label']})",
                    )
    if w.type == "choropleth":
        shade = w.measure if isinstance(w.measure, specs.Measure) else None
        for a in payload.get("areas", []):
            for op in ("count", "pct"):
                out[f"{wid}.area:{a['code']}.{op}"] = _entry(
                    a.get(op), "pct" if op == "pct" else "count", n, wid, label=a["label"]
                )
            if shade is not None:
                out[f"{wid}.area:{a['code']}.value"] = _entry(
                    a.get("value"), _kpi_kind(shade, form), a.get("answered"), wid, label=a["label"]
                )
    if w.type == "heatmap":
        columns = {c["name"]: c["label"] for c in payload.get("columns", [])}
        for r in payload.get("rows", []):
            kind = _kpi_kind(w.measure.on(r["field"]), form)
            for c in r["cells"]:
                label = f"{r['label']} ({columns.get(c['name'], c['name'])})"
                key = f"{wid}.cell:{r['field']}:{c['name']}"
                out[f"{key}.value"] = _entry(c.get("value"), kind, c.get("n"), wid, label=label)
                out[f"{key}.n"] = _entry(c.get("n"), "count", c.get("n"), wid, label=label)
    title = payload.get("title")
    if title:
        for entry in out.values():
            entry["title"] = title
    return out


def _whole(w: Any) -> Any:
    """A bar-like widget with every category (a heatmap with every group), so a
    placeholder can name any answer."""
    if w.type in (*BAR_LIKE, "heatmap") and w.options.top is not None:
        return w.model_copy(update={"options": w.options.model_copy(update={"top": None})})
    return w


Rows = dict[str, list[engine.Row]]
Forms = dict[str, forms.Form]


def widget_values(
    w: Any, rows: list[engine.Row], spec: specs.Spec, form: forms.Form, language: str | None
) -> dict[str, dict[str, Any]]:
    """`available` for a widget, computed over `base` alone, on its dataset's rows."""
    payload = engine.compute(_whole(w), rows, spec, form, None, language, None)
    return available(w, payload, form)


def own_values(
    n: specs.Narrative, rows: Rows, spec: specs.Spec, forms_by: Forms
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    min_n = n.min_n or spec.min_n
    for v in n.values:
        ds = v.dataset or spec.dataset
        if ds not in rows or ds not in forms_by:
            continue  # resolve marks them missing
        form = forms_by[ds]
        chosen = engine.select_rows(rows[ds], spec, form, None, v.where, dataset=ds)
        got = engine.measure(v.measure, chosen, form)
        value = got["value"]
        hidden = v.measure.field is not None and bool(min_n) and got["n"] < (min_n or 0)
        kind = _kpi_kind(v.measure, form)
        out[f"{VALUES}.{v.id}"] = _entry(
            None if hidden else value,
            kind,
            got["n"],
            n.id,
            **({"suppressed": True} if hidden else {}),
        )
        out[f"{VALUES}.{v.id}.n"] = _entry(got["n"], "count", got["n"], n.id)
    return out


def resolve(
    n: specs.Narrative,
    rows: Rows,
    spec: specs.Spec,
    forms_by: Forms,
    language: str | None,
) -> dict[str, dict[str, Any]]:
    """The value of every placeholder in a narrative's body (any language), keyed by
    path. An unknown path, or one whose answer isn't in the data, has value None."""
    # In order of first use, so drift's reasons read in the text's order.
    wanted = list(dict.fromkeys(t for _, text in bodies(n.body) for t in tokens(text)))
    out: dict[str, dict[str, Any]] = {}
    if any(t.startswith(f"{VALUES}.") for t in wanted):
        out.update(own_values(n, rows, spec, forms_by))
    for wid in sorted({t.split(".", 1)[0] for t in wanted} - {VALUES}):
        w = spec.widget(wid)
        ds = spec.dataset_of(w) if w is not None else None
        if w is not None and w.type not in NO_NUMBERS and ds in rows and ds in forms_by:
            out.update(widget_values(w, rows[ds], spec, forms_by[ds], language))
    return {t: out.get(t) or {"value": None, "kind": "number", "missing": True} for t in wanted}


def responses(rows: Rows, spec: specs.Spec, forms_by: Forms) -> int | None:
    """The submissions a narrative describes: every one of the spec's dataset that
    `base` keeps."""
    ds = spec.dataset
    if ds not in rows or ds not in forms_by:
        return None
    return len(engine.select_rows(rows[ds], spec, forms_by[ds], None, []))


def payload(
    n: specs.Narrative,
    rows: Rows,
    spec: specs.Spec,
    forms_by: Forms,
    language: str | None,
) -> dict[str, Any]:
    """A narrative's payload: its body in `language`, the value of each placeholder, and
    the keys it cites in order of first use (views.page adds what they are)."""
    body = engine.text_for(n.body, language) or ""
    return {
        "responses": responses(rows, spec, forms_by),
        "id": n.id,
        "type": "narrative",
        "title": engine.text_for(n.title, language),
        "kind": n.kind,
        "verdict": n.verdict,
        "body": body,
        "values": resolve(n, rows, spec, forms_by, language),
        "cites": list(dict.fromkeys(citations(body))),
        "describes": "all",
    }


# -- checks against the spec and form -----------------------------------------------------


def _choices(form: forms.Form, xpath: str | None) -> dict[str, str] | None:
    # No form: the dataset isn't known yet (its project not read), so nothing to check.
    q = form.get(xpath) if form is not None and xpath else None
    return dict(q.choices) if q is not None and q.choices else None


def path_problem(path: str, n: specs.Narrative, spec: specs.Spec, forms_by: Forms) -> str | None:
    """Why a placeholder path can't work, or None."""
    tok = "{{" + path + "}}"
    if path.startswith(f"{VALUES}."):
        m = _VALUE_PATH.match(path)
        if m is None:
            return f"{tok} isn't a value placeholder; write " + "{{v.<id>}} or {{v.<id>.n}}."
        if m["id"] not in {v.id for v in n.values}:
            return f"{tok}: this narrative has no value {m['id']!r} in `values`."
        return None
    m = _PATH.match(path)
    if m is None:
        return (
            f"{tok} isn't a placeholder. Use <widget>.n, .value, .pct:<choice>, "
            ".count:<choice>, .top1.label|pct|count, .group:<g>.pct:<choice> or "
            ".area:<code>.count|pct|value or .cell:<field>:<group>.value|n "
            "(see get_narrative_context)."
        )
    w = spec.widget(m["w"])
    if w is None:
        return f"{tok}: there is no widget {m['w']!r}."
    form = forms_by.get(spec.dataset_of(w))  # None: not known yet, so choices aren't checked
    if w.type in NO_NUMBERS:
        return f"{tok}: a {w.type} widget has no numbers."
    if m["value"] and w.type != "kpi":
        return f"{tok}: only a kpi has a .value."
    if (m["cat_op"] or m["top"]) and w.type not in BAR_LIKE:
        return f"{tok}: only a bar, donut or tiles has answers to name."
    if m["top"] and not 1 <= int(m["top"]) <= TOP:
        return f"{tok}: top1 to top{TOP} only."
    if m["cat_op"]:
        known = _choices(form, w.field)
        if known is not None and m["cat"] not in known:
            return f"{tok}: {m['cat']!r} isn't a choice of {w.field!r}."
    if m["group"]:
        if w.type != "bar" or not w.by:
            return f"{tok}: only a bar with `by` has groups."
        groups = _choices(form, w.by)
        if groups is not None and m["group"] not in groups:
            return f"{tok}: {m['group']!r} isn't a choice of {w.by!r}."
        known = _choices(form, w.field)
        if m["group_cat"] and known is not None and m["group_cat"] not in known:
            return f"{tok}: {m['group_cat']!r} isn't a choice of {w.field!r}."
    if m["area"] and w.type != "choropleth":
        return f"{tok}: only a choropleth has areas."
    if m["area_op"] == "value" and not isinstance(w.measure, specs.Measure):
        return f"{tok}: only a choropleth shaded by a measure has an area's .value."
    if m["cell_f"]:
        if w.type != "heatmap":
            return f"{tok}: only a heatmap has cells."
        if m["cell_f"] not in w.fields:
            return f"{tok}: {m['cell_f']!r} isn't one of {w.id}'s questions."
        groups = _choices(form, w.by)
        if groups is not None and m["cell_g"] not in groups:
            return f"{tok}: {m['cell_g']!r} isn't a choice of {w.by!r}."
    return None


def check(spec: specs.Spec, forms_by: Forms) -> list[str]:
    """Placeholders against the spec and each dataset's form, and tokens across
    languages."""
    problems: list[str] = []
    for n in narratives(spec):
        where = f"widget {n.id}"
        seen: set[str] = set()
        for _, text in bodies(n.body):
            for path in tokens(text):
                if path in seen:
                    continue
                seen.add(path)
                if (why := path_problem(path, n, spec, forms_by)) is not None:
                    problems.append(f"{where}: {why}")
            for key in citations(text):
                if not CITE_KEY.match(key):
                    problems.append(
                        f"{where}: [[{key}]] isn't a finding key (lowercase snake case)."
                    )
        langs = bodies(n.body)
        if len(langs) > 1:
            first_lang, first = langs[0]
            want = Counter(tokens(first)) + Counter(f"[[{c}]]" for c in citations(first))
            for lang, text in langs[1:]:
                got = Counter(tokens(text)) + Counter(f"[[{c}]]" for c in citations(text))
                if got != want:
                    extra = sorted((got - want).elements())
                    lacking = sorted((want - got).elements())
                    detail = "; ".join(
                        x
                        for x in (
                            f"it lacks {', '.join(lacking)}" if lacking else "",
                            f"it adds {', '.join(extra)}" if extra else "",
                        )
                        if x
                    )
                    problems.append(
                        f"{where} ({lang}): every language needs the same placeholders and "
                        f"citations as {first_lang}; {detail}."
                    )
    for w in referencing(spec):
        where = f"widget {w.id} (reference)"
        for r in w.reference:
            if w.type in ("bar", "tiles"):
                if r.choice is None:
                    problems.append(
                        f"{where}: [[{r.finding}]] needs the `choice` it compares with."
                    )
                    continue
                known = _choices(forms_by.get(spec.dataset_of(w)), w.field)
                if known is not None and r.choice not in known:
                    problems.append(f"{where}: {r.choice!r} isn't a choice of {w.field!r}.")
            elif r.choice is not None:
                problems.append(f"{where}: a {w.type} takes no `choice`; drop it.")
    return problems


# -- checks against the evidence library ----------------------------------------------

_MD_LINK = re.compile(r"\[([^\]]*)\]\((?:https?://[^\s)]*)\)")
_LIST_MARK = re.compile(r"^\s*(?:\d+[.)]|[-*#]+)\s+", re.MULTILINE)
_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_LEADING_CITES = re.compile(r"^(?:\s*\[\[[^\[\]]*\]\])+")


def sentences(text: str) -> list[str]:
    """A body's sentences. A citation that opens a sentence (after the full stop:
    "... nationally. [[hno_pin]]") belongs to the sentence before it."""
    text = _LIST_MARK.sub("", _MD_LINK.sub(r"\1", text))
    out: list[str] = []
    for part in _SPLIT.split(text):
        lead = _LEADING_CITES.match(part)
        if lead and out:
            out[-1] = f"{out[-1]} {lead.group(0)}"
            part = part[lead.end() :]
        if part.strip():
            out.append(part.strip())
    return out


def check_evidence(spec: specs.Spec, library: dict[str, dict[str, Any]]) -> list[str]:
    """Citations against the owner's library (`library`: finding key -> its dict from
    evidence.finding_dict), and every written number against the findings cited in
    its sentence."""
    problems: list[str] = []
    for n in narratives(spec):
        for lang, text in bodies(n.body):
            where = f"widget {n.id}" + (f" ({lang})" if lang else "")
            for key in dict.fromkeys(citations(text)):
                f = library.get(key)
                if f is None and CITE_KEY.match(key):
                    problems.append(
                        f"{where}: [[{key}]] isn't in the evidence library; save it with "
                        "save_evidence first."
                    )
                elif f is not None and not f["citable"]:
                    problems.append(f"{where}: [[{key}]] is archived, so it can't be cited.")
            for sentence in sentences(text):
                cited = [library[k] for k in citations(sentence) if k in library]
                backed: list[evidence.Figure] = []
                for f in cited:
                    for _, claim in evidence.claims(f["claim"]):
                        backed += evidence.figures(claim)
                    backed += evidence.figures(f["quote"])
                    if f["value"] is not None:
                        backed.append(
                            evidence.Figure(text="", values=frozenset([f["value"]]), year=False)
                        )
                plain = CITE.sub(" ", TOKEN.sub(" ", sentence))
                for fig in evidence.figures(plain):
                    if fig.year or any(evidence._in(v, backed) for v in fig.values):
                        continue
                    problems.append(
                        f"{where}: {fig.text!r} isn't from a placeholder or a finding cited in "
                        "its sentence. Write the survey's numbers as {{…}} placeholders, and "
                        "cite a source's figures with [[finding]] in the same sentence."
                    )
    return problems


_PCT_OPS = ("pct_of_respondents", "pct_of_answers")


def reference_problems(
    spec: specs.Spec,
    library: dict[str, dict[str, Any]],
    layer_codes: dict[str, set[str] | None] | None = None,
) -> list[str]:
    """Reference markers against the library: each a citable finding whose figure fits
    the chart (a share beside a share), and on a choropleth an area the layer has."""
    problems: list[str] = []
    for w in referencing(spec):
        where = f"widget {w.id} (reference)"
        for r in w.reference:
            f = library.get(r.finding)
            if f is None:
                problems.append(f"{where}: [[{r.finding}]] isn't in the evidence library.")
                continue
            if not f["citable"]:
                problems.append(f"{where}: [[{r.finding}]] is archived, so it can't be shown.")
                continue
            if w.type == "choropleth":
                code = (f.get("area") or {}).get("code")
                if not code:
                    problems.append(f"{where}: [[{r.finding}]] has no area code to place it.")
                    continue
                known = (layer_codes or {}).get(w.boundary)
                if known is not None and code not in known:
                    problems.append(
                        f"{where}: [[{r.finding}]]'s area {code!r} isn't in the {w.boundary} layer."
                    )
                continue
            if f["value"] is None:
                problems.append(f"{where}: [[{r.finding}]] has no value to show beside ours.")
                continue
            ours_pct = w.type in ("bar", "tiles") or (
                w.type == "kpi"
                and (w.measure.op in _PCT_OPS or (w.measure.op == "ratio" and w.measure.percent))
            )
            if ours_pct != (f["unit"] == "pct"):
                ours = "a share (%)" if ours_pct else "not a share"
                problems.append(
                    f"{where}: [[{r.finding}]] is in {f['unit']}, and this widget shows {ours}; "
                    "compare like with like."
                )
    return problems


def cited_keys_of(n: specs.Narrative) -> set[str]:
    return {k for _, text in bodies(n.body) for k in citations(text)}


REFERENCED = ("kpi", "bar", "tiles", "choropleth")


def referencing(spec: specs.Spec) -> list[Any]:
    return [w for w in spec.widgets() if w.type in REFERENCED and w.reference]


def cited_keys(spec: specs.Spec) -> set[str]:
    """Every finding the spec cites: in narratives' text, and as reference markers."""
    return {k for n in narratives(spec) for k in cited_keys_of(n)} | {
        r.finding for w in referencing(spec) for r in w.reference
    }


def citation(
    key: str, f: dict[str, Any] | None, numbers: dict[str, int], language: str | None
) -> dict[str, Any]:
    """What a citation shows: its number on the page, the claim in `language`, the quote
    and locator, and the source. A key not in the library (or archived) is marked, so
    the owner sees it; check_evidence reports it too."""
    number = numbers.setdefault(key, len(numbers) + 1)
    if f is None:
        return {"key": key, "n": number, "missing": True}
    src = f["source_record"]
    return {
        "key": key,
        "n": number,
        "claim": engine.text_for(f["claim"], language),
        "quote": f["quote"],
        "locator": f["locator"],
        "citable": f["citable"],
        "source": {
            k: src[k] for k in ("key", "kind", "title", "org", "published", "url", "accessed")
        },
    }


def references(cited: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Citations grouped by source, in order of first citation; each finding once."""
    out: dict[str, dict[str, Any]] = {}
    seen: set[int] = set()
    for c in cited:
        if c.get("missing") or c["n"] in seen:
            continue
        seen.add(c["n"])
        src = c["source"]
        entry = out.setdefault(src["key"], {"source": src, "findings": []})
        entry["findings"].append(
            {k: c[k] for k in ("n", "key", "claim", "quote", "locator", "citable")}
        )
    return list(out.values())


def _shown(value: Any, kind: str | None) -> str:
    if value is None:
        return "no value"
    if kind == "pct" and isinstance(value, int | float):
        return f"{value:.1f}%"
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def drift(
    then: dict[str, dict[str, Any]],
    now: dict[str, dict[str, Any]],
    pct_points: float,
    relative: float,
) -> list[str]:
    """How a published text's placeholders moved since it was published, as reasons to
    read it again: a share by `pct_points` or more, another number by `relative` or
    more, a label (a most common answer) that changed, or a value gone or new."""
    reasons = []
    # In the text's order: today's values are; a JSONB snapshot's keys are not.
    for path in [*(p for p in now if p in then), *(p for p in then if p not in now)]:
        old = then[path]
        a, b = old.get("value"), (now.get(path) or {}).get("value")
        kind = old.get("kind")
        if a == b:
            continue
        moved = False
        if a is None or b is None:
            moved = True
        elif isinstance(a, int | float) and isinstance(b, int | float):
            if kind == "pct":
                moved = abs(b - a) >= pct_points
            else:
                moved = a == 0 or abs(b - a) / abs(a) >= relative
        else:
            moved = True  # labels and dates: any change
        if moved:
            reasons.append(
                f"{{{{{path}}}}} was {_shown(a, kind)} when published, now {_shown(b, kind)}."
            )
    return reasons


def marker(
    ref: dict[str, Any], c: dict[str, Any], f: dict[str, Any] | None, language: str | None
) -> dict[str, Any]:
    """A reference marker as a chart draws it: the finding's value and unit, its label
    (default: the source's organisation and year), and its citation number."""
    out = {"finding": ref["finding"], "n": c["n"], "choice": ref.get("choice")}
    if f is None:
        return {**out, "missing": True}
    src = f["source_record"]
    year = (src.get("published") or "")[:4]
    label = engine.text_for(ref.get("label"), language) or " ".join(
        x for x in (src["org"], year) if x
    )
    return {
        **out,
        "label": label,
        "value": f["value"],
        "unit": f["unit"],
        "claim": engine.text_for(f["claim"], language),
        "area": (f.get("area") or {}).get("code"),
        "citable": f["citable"],
    }
