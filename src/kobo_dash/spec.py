"""The dashboard spec, schema 1 (plan, "Dashboard spec"): versioned JSON, validated on
every write. `check()` then compares it with the deployed form.

Fields are xpaths (`group/question`) or the metadata in form.META. Measures and
conditions are typed, never free text. Unknown keys are refused, so a typo can't
silently do nothing.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kobo_dash import form as forms
from kobo_dash import house

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
Xpath = Annotated[str, Field(min_length=1, max_length=300)]
Text = str | dict[str, str]  # plain, or by language name
MAX_WIDGETS = 200


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _one_of(names: tuple[str, ...]) -> Any:
    return Literal[names]  # house.json's names, checked like any Literal


class Theme(Strict):
    """A house style (house.py), any of its axes overridden, the mode and the owner's
    accent. The old `preset` was the mode, and is read as one."""

    style: _one_of(house.STYLE_NAMES) = "standard"  # type: ignore[valid-type]
    mode: Literal["auto", "light", "dark"] = "auto"
    palette: _one_of(tuple(house.AXES["palette"])) | None = None  # type: ignore[valid-type]
    header: _one_of(tuple(house.AXES["header"])) | None = None  # type: ignore[valid-type]
    type: _one_of(tuple(house.AXES["type"])) | None = None  # type: ignore[valid-type]
    pills: _one_of(tuple(house.AXES["pills"])) | None = None  # type: ignore[valid-type]
    series: _one_of(tuple(house.AXES["series"])) | None = None  # type: ignore[valid-type]
    accent: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] | None = None
    logo: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _legacy_preset(cls, data: Any) -> Any:
        if isinstance(data, dict) and "preset" in data:
            data = dict(data)
            preset = data.pop("preset")
            if preset not in house.LEGACY_PRESETS:
                raise ValueError(f"unknown theme preset {preset!r}; use `mode`")
            data.setdefault("mode", house.LEGACY_PRESETS[preset])
        return data


class Condition(Strict):
    """One test on a field; a list of them is ANDed. `has` is "this choice is among the
    answers" for select_multiple; `eq` on select_multiple compares the whole answer."""

    field: Xpath
    op: Literal["eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "exists", "missing", "has"]
    value: str | float | int | bool | list[str | float | int] | None = None

    @model_validator(mode="after")
    def _value_fits(self) -> "Condition":
        listy = self.op in ("in", "nin")
        if listy != isinstance(self.value, list):
            raise ValueError(f"`{self.op}` takes {'a list' if listy else 'a single value'}")
        if self.op not in ("exists", "missing") and self.value is None:
            raise ValueError(f"`{self.op}` needs a value")
        return self


class FilterDef(Strict):
    """A filter viewers set; it applies to every widget."""

    id: Id
    field: Xpath
    kind: Literal["select", "date_range", "number_range"]
    label: Text | None = None


class Measure(Strict):
    op: Literal[
        "count",
        "pct_of_respondents",
        "pct_of_answers",
        "mean",
        "median",
        "sum",
        "min",
        "max",
        "distinct",
        "mode",
        "ordinal_mean",
        "ratio",
    ] = "count"
    field: Xpath | None = None
    # For ratio: the sum of `field` over the sum of this, on submissions with both.
    denominator: Xpath | None = None
    # For ratio: times 100, shown as a percentage.
    percent: bool = False
    # For pct_of_respondents / pct_of_answers: the choice (or value) to count.
    value: str | None = None
    # For ordinal_mean: the choices low to high; default the form's order.
    order: list[str] | None = None

    @model_validator(mode="after")
    def _needs(self) -> "Measure":
        if self.op != "count" and self.field is None:
            raise ValueError(f"`{self.op}` needs a field")
        if self.op in ("pct_of_respondents", "pct_of_answers") and self.value is None:
            raise ValueError(f"`{self.op}` needs the value to count")
        if (self.op == "ratio") != (self.denominator is not None):
            raise ValueError("`ratio` takes a denominator, and only `ratio` does")
        return self


class Base(Strict):
    id: Id
    title: Text | None = None
    note: Text | None = None
    # Hide groups smaller than this (plan: optional, off by default).
    min_n: Annotated[int, Field(ge=1, le=1000)] | None = None
    where: list[Condition] = []


# -- tooltips (plans/tooltips-plan.md) ------------------------------------------------
# The built-in rows each chart's tooltip can show, in their default order.
TIP_ROWS: dict[str, tuple[str, ...]] = {
    "bar": ("value", "count", "pct", "base"),
    "donut": ("value", "count", "pct", "base"),
    "tiles": ("value", "count", "pct", "base"),
    "histogram": ("count", "pct"),
    "timeline": ("count", "cumulative"),
    "matrix": ("value", "count", "pct", "base"),
    "ranking": ("score", "first"),
    "map": ("count", "coords"),
    "choropleth": ("value", "count", "pct"),
}
MAX_TIP_EXTRAS = 4
CAPTION_CHARS = 120


class TipExtra(Strict):
    """A value worked out for each mark from that mark's own submissions, e.g. the
    average age of those who chose this answer."""

    id: Id
    label: Text
    measure: Measure
    decimals: Annotated[int, Field(ge=0, le=6)] = 1


class Tooltip(Strict):
    """What hovering a mark shows. Without `show`, the widget's usual line."""

    show: list[str] | None = None
    labels: dict[str, Text] = {}
    extra: Annotated[list[TipExtra], Field(max_length=MAX_TIP_EXTRAS)] = []
    caption: Text | None = None
    off: bool = False

    @model_validator(mode="after")
    def _fits(self) -> "Tooltip":
        ids = [x.id for x in self.extra]
        if len(set(ids)) != len(ids):
            raise ValueError("tooltip extra ids must be unique")
        texts = [self.caption] if isinstance(self.caption, str) else (self.caption or {}).values()
        if any(len(t) > CAPTION_CHARS for t in texts):
            raise ValueError(f"a tooltip caption is at most {CAPTION_CHARS} characters")
        return self


class Tipped(Base):
    """A chart: its marks have tooltips."""

    tooltip: Tooltip | None = None

    @model_validator(mode="after")
    def _tip_rows(self) -> "Tipped":
        t = self.tooltip
        if t is None:
            return self
        kind: str = self.type  # type: ignore[attr-defined]
        rows = TIP_ROWS[kind]
        unknown = sorted({n for n in [*(t.show or []), *t.labels] if n not in rows})
        if unknown:
            raise ValueError(
                f"a {kind} tooltip has no {', '.join(unknown)}; its rows are {', '.join(rows)}"
            )
        if t.show is not None and len(set(t.show)) != len(t.show):
            raise ValueError("a tooltip row is listed twice in `show`")
        if t.extra and kind == "ranking":
            raise ValueError("a ranking's items aren't groups of submissions, so take no extra")
        return self


class Reference(Strict):
    """A source's figure beside ours (secondary-evidence-plan.md, "Triangulation"): a
    finding from the owner's evidence library, shown with its citation. On a bar or
    tiles it names the answer it compares with; on a choropleth, the finding's area."""

    finding: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]{0,59}$")]
    choice: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    # Default: the source's organisation and year, e.g. "OCHA 2026".
    label: Text | None = None


References_ = Annotated[list[Reference], Field(max_length=5)]


class Kpi(Base):
    type: Literal["kpi"]
    reference: References_ = []
    measure: Measure = Measure()
    decimals: Annotated[int, Field(ge=0, le=6)] = 1
    # A goal to show progress towards, e.g. 500 interviews.
    target: Annotated[float, Field(gt=0)] | None = None


class BarOptions(Strict):
    top: Annotated[int, Field(ge=1, le=100)] | None = 10
    sort: Literal["count", "form", "label"] = "count"
    label: Literal["count", "pct", "pct_count"] = "pct_count"
    stack: bool = False
    horizontal: bool = True
    # An ordered scale (e.g. never ... always): bars in scale order, shaded light to dark.
    ordinal: bool = False
    # The scale low to high, when it isn't the form's choice order.
    order: list[str] | None = None
    # Count submissions without an answer as a category of this name (e.g. "Not
    # validated" for _validation_status), instead of leaving them out.
    missing_label: Text | None = None


class Bar(Tipped):
    type: Literal["bar"]
    field: Xpath
    by: Xpath | None = None
    options: BarOptions = BarOptions()
    reference: References_ = []


class Donut(Tipped):
    type: Literal["donut"]
    field: Xpath
    # At most 6 segments read as part-to-whole; the rest fold into "Other".
    options: BarOptions = BarOptions(top=6)


class Tiles(Tipped):
    """One KPI-style tile per answer: its count and share (a bar chart's numbers, big)."""

    type: Literal["tiles"]
    field: Xpath
    options: BarOptions = BarOptions(top=12, sort="form")
    reference: References_ = []


class HistogramOptions(Strict):
    bins: Annotated[int, Field(ge=1, le=100)] = 10


class Histogram(Tipped):
    type: Literal["histogram"]
    field: Xpath
    options: HistogramOptions = HistogramOptions()


class TimelineOptions(Strict):
    period: Literal["day", "week", "month"] = "day"
    cumulative: bool = False


class Timeline(Tipped):
    type: Literal["timeline"]
    field: Xpath = "_submission_time"
    options: TimelineOptions = TimelineOptions()


class TableOptions(Strict):
    page_size: Annotated[int, Field(ge=1, le=200)] = 25
    search: bool = True
    sort: Xpath | None = None
    descending: bool = True


class Table(Base):
    type: Literal["table"]
    columns: Annotated[list[Xpath], Field(min_length=1, max_length=50)]
    options: TableOptions = TableOptions()


class MatrixOptions(Strict):
    order: list[str] | None = None
    # Two arms around a neutral middle (disagree ... agree), not one light-to-dark scale.
    diverging: bool = False


class Matrix(Tipped):
    """Several select_one questions on one scale (a Likert block): a 100% bar each."""

    type: Literal["matrix"]
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=30)]
    options: MatrixOptions = MatrixOptions()


class Ranking(Tipped):
    """Weighted (Borda) scores: fields are 1st, 2nd, 3rd ... choice questions on one
    list, or the levels of a Kobo rank block. Default weights: n, n-1, ... 1."""

    type: Literal["ranking"]
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=10)]
    weights: list[float] | None = None
    top: Annotated[int, Field(ge=1, le=50)] | None = 10

    @model_validator(mode="after")
    def _weights_fit(self) -> "Ranking":
        if self.weights is not None and len(self.weights) != len(self.fields):
            raise ValueError("give one weight per field")
        return self


class MapOptions(Strict):
    # Decimal places points are grouped to: 2 is about 1 km, 3 about 100 m. 5 or more
    # is close to exact, so the owner's exposure list flags it.
    precision: Annotated[int, Field(ge=0, le=6)] = 2
    # An uploaded boundary layer drawn as outlines under the points.
    boundary: Id | None = None
    # Street-map tiles underneath (when the server has a tile source).
    basemap: bool = True


class Map(Tipped):
    type: Literal["map"]
    field: Xpath = "_geolocation"
    options: MapOptions = MapOptions()


class Choropleth(Tipped):
    """Areas shaded by how many answers name them: the field's choice names are joined
    to a property of an uploaded boundary layer (codes, never names)."""

    type: Literal["choropleth"]
    field: Xpath
    boundary: Id
    measure: Literal["count", "pct"] = "count"
    # Off by default: shaded areas read best on a plain ground.
    basemap: bool = False
    reference: References_ = []


class Custom(Strict):
    """Owner- or agent-written HTML in a sandboxed frame (plan, "Custom HTML"). It gets
    the payloads of the widgets in `uses` by postMessage, and nothing else."""

    id: Id
    type: Literal["custom"]
    title: Text | None = None
    html: Annotated[str, Field(max_length=100_000)]
    uses: Annotated[list[Id], Field(max_length=20)] = []
    height: Annotated[int, Field(ge=100, le=3000)] = 400


class TextBlock(Strict):
    id: Id
    type: Literal["text"]
    markdown: Text


# -- narratives (secondary-evidence-plan.md, "Narrative widgets") ---------------------
NARRATIVE_CHARS = 4000
MAX_NARRATIVE_VALUES = 20


class NarrativeValue(Strict):
    """A number the text uses that no widget shows: a measure, on the submissions its
    conditions pick (after `base`, never the viewer's filters). Used as {{v.<id>}}."""

    id: Id
    measure: Measure
    where: list[Condition] = []
    label: Text | None = None


class Narrative(Strict):
    """Prose written by the owner's agent. Our numbers are placeholders ({{w4.pct:none}},
    {{v.<id>}}), filled from the live data; secondary claims cite findings in the
    owner's evidence library ([[hno_wash_pin]]). narrative.py checks both. Until it is
    published (step 3) it is a draft, shown only to the owner."""

    id: Id
    type: Literal["narrative"]
    title: Text | None = None
    # primary: about this survey's data; secondary: about the sources; synthesis: both;
    # assessment: the author's judgment of how the two compare, with an optional verdict.
    kind: Literal["primary", "secondary", "synthesis", "assessment"] = "synthesis"
    # The author's, never computed: shown as "Author's assessment" (open question 3).
    verdict: Literal["consistent", "partly", "differs", "gap"] | None = None
    values: Annotated[list[NarrativeValue], Field(max_length=MAX_NARRATIVE_VALUES)] = []
    body: Text
    min_n: Annotated[int, Field(ge=1, le=1000)] | None = None

    @model_validator(mode="after")
    def _fits(self) -> "Narrative":
        ids = [v.id for v in self.values]
        if len(set(ids)) != len(ids):
            raise ValueError("narrative value ids must be unique")
        if self.verdict is not None and self.kind != "assessment":
            raise ValueError("only an assessment (kind: assessment) takes a verdict")
        texts = [self.body] if isinstance(self.body, str) else list(self.body.values())
        if not texts or not all(t.strip() for t in texts):
            raise ValueError("a narrative needs a body")
        if any(len(t) > NARRATIVE_CHARS for t in texts):
            raise ValueError(f"a narrative's body is at most {NARRATIVE_CHARS} characters")
        return self


class References(Strict):
    """The sources the page's narratives cite, each with the findings cited from it and
    their numbers. With one on the page, narratives don't list sources under the text."""

    id: Id
    type: Literal["references"]
    title: Text | None = None


Widget = Annotated[
    Kpi
    | Bar
    | Donut
    | Tiles
    | Histogram
    | Timeline
    | Table
    | Matrix
    | Ranking
    | Map
    | Choropleth
    | Custom
    | TextBlock
    | Narrative
    | References,
    Field(discriminator="type"),
]


# -- calculated fields --------------------------------------------------------------
# Values derived from each submission's answers (calc.py), used anywhere a question is
# as `calc:<id>`. Each may use the questions and the calculated fields before it.

CALC_PREFIX = "calc:"


class Case(Strict):
    when: Annotated[list[Condition], Field(min_length=1)]
    value: Id
    label: Text | None = None


class Otherwise(Strict):
    value: Id
    label: Text | None = None


class Cases(Strict):
    """A category: the first case whose conditions all hold, else `otherwise` (else no
    answer). E.g. approved / on hold / not validated, or regions from districts."""

    id: Id
    kind: Literal["cases"]
    label: Text | None = None
    cases: Annotated[list[Case], Field(min_length=1, max_length=50)]
    otherwise: Otherwise | None = None


class Band(Strict):
    """min inclusive, max exclusive; either may be open."""

    label: Text
    value: Id | None = None
    min: float | None = None
    max: float | None = None


class Bands(Strict):
    """A number grouped into ranges, in order (e.g. age groups): a category per band."""

    id: Id
    kind: Literal["bands"]
    label: Text | None = None
    field: Xpath
    bands: Annotated[list[Band], Field(min_length=1, max_length=30)]


class Arithmetic(Strict):
    """A number from numbers. sum: of the answered `fields`; difference: fields[0] -
    fields[1]; ratio: fields[0] / fields[1] (x100 with `percent`). Missing operands
    make no value, except in a sum."""

    id: Id
    kind: Literal["sum", "difference", "ratio"]
    label: Text | None = None
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=20)]
    percent: bool = False

    @model_validator(mode="after")
    def _arity(self) -> "Arithmetic":
        if self.kind != "sum" and len(self.fields) != 2:
            raise ValueError(f"`{self.kind}` takes two fields")
        return self


class CountSelected(Strict):
    """How many choices a select_multiple answer has."""

    id: Id
    kind: Literal["count_selected"]
    label: Text | None = None
    field: Xpath


class Duration(Strict):
    """The time between two date-times (e.g. start and end: interview length)."""

    id: Id
    kind: Literal["duration"]
    label: Text | None = None
    start: Xpath
    end: Xpath
    unit: Literal["minutes", "hours", "days"] = "minutes"


class Area(Strict):
    """The area of an uploaded or fetched boundary layer that a location lies in, found
    offline (geo.py): a category per area, named by the area's code, labelled by its
    name. So it joins a choropleth on the same layer."""

    id: Id
    kind: Literal["area"]
    label: Text | None = None
    field: Xpath = "_geolocation"
    boundary: Id


Calculated = Annotated[
    Cases | Bands | Arithmetic | CountSelected | Duration | Area, Field(discriminator="kind")
]


class Row(Strict):
    widgets: Annotated[list[Widget], Field(min_length=1, max_length=6)]


class Page(Strict):
    id: Id
    title: Text | None = None
    rows: list[Row] = []


class Spec(Strict):
    schema_: Literal[1] = Field(1, alias="schema")
    title: Text | None = None
    language: str | None = None
    theme: Theme = Theme()
    min_n: Annotated[int, Field(ge=1, le=1000)] | None = None
    # Viewers click a bar, slice, tile or area to filter every other widget by it.
    cross_filter: bool = True
    calculated: Annotated[list[Calculated], Field(max_length=50)] = []
    filters: list[FilterDef] = []
    base: list[Condition] = []
    pages: Annotated[list[Page], Field(min_length=1, max_length=20)]

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _unique_ids(self) -> "Spec":
        seen: set[str] = set()
        for w in self.widgets():
            if w.id in seen:
                raise ValueError(f"widget id {w.id!r} is used twice")
            seen.add(w.id)
        if len(seen) > MAX_WIDGETS:
            raise ValueError(f"at most {MAX_WIDGETS} widgets")
        pages = [p.id for p in self.pages]
        if len(set(pages)) != len(pages):
            raise ValueError("page ids must be unique")
        filters = [f.id for f in self.filters]
        if len(set(filters)) != len(filters):
            raise ValueError("filter ids must be unique")
        calculated = [c.id for c in self.calculated]
        if len(set(calculated)) != len(calculated):
            raise ValueError("calculated field ids must be unique")
        for w in self.widgets():
            if w.type == "custom":
                missing = [u for u in w.uses if u not in seen or u == w.id]
                if missing:
                    raise ValueError(f"widget {w.id!r} uses unknown widgets: {missing}")
                prose = [
                    u
                    for u in w.uses
                    if (u2 := self.widget(u)) and u2.type in ("narrative", "references")
                ]
                if prose:
                    raise ValueError(f"widget {w.id!r} can't use narratives or references: {prose}")
        return self

    def widgets(self) -> list[Any]:
        return [w for p in self.pages for r in p.rows for w in r.widgets]

    def widget(self, widget_id: str) -> Any:
        return next((w for w in self.widgets() if w.id == widget_id), None)

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


def parse(value: Any) -> Spec:
    return Spec.model_validate(value)


# -- checking against the form --------------------------------------------------

_FIELD_KINDS = {
    "bar": {forms.SELECT_ONE, forms.SELECT_MULTIPLE, forms.TEXT},
    # Part-to-whole only: select_multiple shares add up to more than 100.
    "donut": {forms.SELECT_ONE, forms.TEXT},
    "tiles": {forms.SELECT_ONE, forms.SELECT_MULTIPLE, forms.TEXT},
    "histogram": {forms.NUMBER},
    "timeline": {forms.DATE},
}
_BY_KINDS = {forms.SELECT_ONE, forms.TEXT}
_MEASURE_KINDS = {
    "mean": {forms.NUMBER},
    "median": {forms.NUMBER},
    "sum": {forms.NUMBER},
    "min": {forms.NUMBER, forms.DATE},
    "max": {forms.NUMBER, forms.DATE},
    "ordinal_mean": {forms.SELECT_ONE},
    "ratio": {forms.NUMBER},
    "pct_of_answers": {forms.SELECT_ONE, forms.SELECT_MULTIPLE, forms.TEXT},
}
_FILTER_KINDS = {
    "select": {forms.SELECT_ONE, forms.SELECT_MULTIPLE, forms.TEXT},
    "date_range": {forms.DATE},
    "number_range": {forms.NUMBER},
}


def check(spec: Spec, form: forms.Form, boundaries: dict[str, set[str]] | None = None) -> list[str]:
    """Problems with fields: missing from the form, inside a repeat (not supported yet),
    or the wrong type for where they are used; and boundary layers that don't exist
    (`boundaries`: key -> its property names, when known). Empty means it fits."""
    # Calculated fields first: they become questions of the form for the rest. (A
    # late import: calc.py computes with the engine, which uses this module.)
    from kobo_dash import calc

    problems, form = calc.check(spec, form, boundaries)

    def field(where: str, xpath: str, kinds: set[str] | None = None) -> None:
        q = form.get(xpath)
        if q is None and xpath.startswith(CALC_PREFIX):
            problems.append(f"{where}: there is no calculated field {xpath!r}.")
        elif q is None:
            problems.append(f"{where}: {xpath!r} isn't in the deployed form.")
        elif q.repeat:
            problems.append(f"{where}: {xpath!r} is inside a repeat, which isn't supported yet.")
        elif kinds is not None and q.kind not in kinds:
            problems.append(f"{where}: {xpath!r} is {q.type}, which doesn't fit here.")

    def measure(where: str, m: Measure) -> None:
        if m.field:
            field(where, m.field, _MEASURE_KINDS.get(m.op))
        if m.denominator:
            field(f"{where} (denominator)", m.denominator, {forms.NUMBER})

    for c in spec.base:
        field("base", c.field)
    for f in spec.filters:
        field(f"filter {f.id}", f.field, _FILTER_KINDS[f.kind])
    for w in spec.widgets():
        where = f"widget {w.id}"
        for c in getattr(w, "where", []):
            field(where, c.field)
        if w.type in _FIELD_KINDS:
            field(where, w.field, _FIELD_KINDS[w.type])
        if w.type == "bar" and w.by:
            field(f"{where} (by)", w.by, _BY_KINDS)
        if w.type == "kpi":
            measure(where, w.measure)
        if w.type == "narrative":
            for v in w.values:
                measure(f"{where} (value {v.id})", v.measure)
                for c in v.where:
                    field(f"{where} (value {v.id})", c.field)
        for x in w.tooltip.extra if getattr(w, "tooltip", None) else []:
            measure(f"{where} (tooltip {x.id})", x.measure)
        if w.type == "table":
            for col in w.columns:
                field(where, col)
        if w.type in ("matrix", "ranking"):
            for x in w.fields:
                field(where, x, {forms.SELECT_ONE})
            lists = {(form.get(x).list_name if form.get(x) else None) for x in w.fields}
            if len(lists - {None}) > 1:
                problems.append(f"{where}: the questions use different choice lists.")
        if w.type == "map":
            field(where, w.field, {forms.GEO})
        if w.type == "choropleth":
            field(where, w.field, {forms.SELECT_ONE, forms.TEXT})
        layer = (
            w.boundary
            if w.type == "choropleth"
            else (w.options.boundary if w.type == "map" else None)
        )
        if layer and boundaries is not None and layer not in boundaries:
            problems.append(f"{where}: there is no boundary layer {layer!r}; upload it first.")
    # Placeholders and their languages (late import, like calc: it uses the engine).
    from kobo_dash import narrative

    return problems + narrative.check(spec, form)
