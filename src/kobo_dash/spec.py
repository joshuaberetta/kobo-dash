"""The dashboard spec, schema 1 (plan, "Dashboard spec"): versioned JSON, validated on
every write. `check()` then compares it with the deployed form.

Fields are xpaths (`group/question`) or the metadata in form.META. Measures and
conditions are typed, never free text. Unknown keys are refused, so a typo can't
silently do nothing.
"""

import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from kobo_dash import form as forms
from kobo_dash import house

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
# A dashboard source's alias (dashboards.ALIAS), or a dataset's id.
Alias = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Xpath = Annotated[str, Field(min_length=1, max_length=300)]
Text = str | dict[str, str]  # plain, or by language name
MAX_WIDGETS = 200
DATE = r"^\d{4}(-\d{2}(-\d{2})?)?$"  # YYYY, YYYY-MM or YYYY-MM-DD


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
    """A filter viewers set. It applies to every widget on its dataset (default the
    spec's), and on the datasets in `also`, by the field named there."""

    id: Id
    field: Xpath
    kind: Literal["select", "date_range", "number_range"]
    label: Text | None = None
    dataset: Alias | None = None
    also: Annotated[dict[Alias, Xpath], Field(max_length=10)] = {}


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
    # The dataset it is computed from (plans/datasets-plan.md); default the spec's.
    dataset: Alias | None = None
    title: Text | None = None
    # The figure's point in a line, above it (a story's takeaway; works in dashboards).
    subtitle: Text | None = None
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
    "heatmap": ("value", "n"),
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
    # How many answers name each area, their share, or a measure over each area's own
    # submissions (plans/shading-plan.md), e.g. the mean level of an ordered question.
    measure: Literal["count", "pct"] | Measure = "count"
    # Off by default: shaded areas read best on a plain ground.
    basemap: bool = False
    reference: References_ = []

    @model_validator(mode="after")
    def _shades(self) -> "Choropleth":
        if isinstance(self.measure, Measure) and self.measure.op == "mode":
            raise ValueError("a choropleth shades by a number; `mode` is an answer")
        return self


class CellMeasure(Strict):
    """A heatmap's measure: one op for every row, each over its own question."""

    op: Literal[
        "ordinal_mean",
        "mean",
        "median",
        "sum",
        "min",
        "max",
        "pct_of_respondents",
        "pct_of_answers",
    ]
    # For pct_of_respondents / pct_of_answers: the choice (or value) to count.
    value: str | None = None
    # For ordinal_mean: the choices low to high, for every row; default each form order.
    order: list[str] | None = None

    @model_validator(mode="after")
    def _needs(self) -> "CellMeasure":
        if self.op in ("pct_of_respondents", "pct_of_answers") and self.value is None:
            raise ValueError(f"`{self.op}` needs the value to count")
        if self.order is not None and self.op != "ordinal_mean":
            raise ValueError("only `ordinal_mean` takes an order")
        return self

    def on(self, field: str) -> Measure:
        """The measure for one row's question."""
        return Measure(op=self.op, field=field, value=self.value, order=self.order)


class HeatmapOptions(Strict):
    # Columns in the form's choice order, most submissions first, or highest value first.
    sort: Literal["form", "count", "value"] = "form"
    top: Annotated[int, Field(ge=1, le=100)] | None = 30
    # An "All" column first: the measure over every group.
    total: bool = False


class Heatmap(Tipped):
    """Questions as rows, the groups of `by` as columns (e.g. sectors by state), each
    cell a measure over that group's answers to that question (plans/shading-plan.md)."""

    type: Literal["heatmap"]
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=30)]
    by: Xpath
    measure: CellMeasure
    options: HeatmapOptions = HeatmapOptions()

    @model_validator(mode="after")
    def _distinct(self) -> "Heatmap":
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("a heatmap lists a question once")
        return self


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
    """Markdown. `style`: body (the default), lede (a larger opening), callout (a boxed
    key finding), caveat (a side rule: what the numbers don't show) or quote."""

    id: Id
    type: Literal["text"]
    markdown: Text
    style: Literal["body", "lede", "callout", "caveat", "quote"] | None = None


NonEmpty = Annotated[str, Field(min_length=1, max_length=500)]
NonEmptyText = NonEmpty | dict[str, NonEmpty]


class ImageWidget(Strict):
    """An image the owner uploaded (images.py), by its key. Alt text is required: what
    the image shows, for those who can't see it."""

    id: Id
    type: Literal["image"]
    image: Id
    alt: NonEmptyText
    caption: Text | None = None
    credit: Text | None = None


class About(Strict):
    """Where the numbers come from, written out from the spec and the data: how many
    submissions, as of when, what's left out (base), the smallest group shown, and what
    the calculated fields mean."""

    id: Id
    type: Literal["about"]
    title: Text | None = None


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
    # The dataset it reads (datasets-plan.md); default the spec's.
    dataset: Id | None = None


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
    | Heatmap
    | Custom
    | TextBlock
    | ImageWidget
    | About
    | Narrative
    | References,
    Field(discriminator="type"),
]


# -- calculated fields --------------------------------------------------------------
# Values derived from each submission's answers (calc.py), used anywhere a question is
# as `calc:<id>`. Each may use the questions and the calculated fields before it.

CALC_PREFIX = "calc:"
MISSING = "__missing__"  # no answer, as a category (engine.MISSING)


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


class Top(Strict):
    """The n most common answers (bar, donut, tiles) or the n best ranked (ranking),
    whatever they are when the data changes, as a narrative's top1 follows it."""

    top: Annotated[int, Field(ge=1, le=20)]


class Span(Strict):
    """From and to, inclusive: numbers on a histogram, dates (YYYY-MM-DD) on a timeline."""

    from_: float | Annotated[str, Field(pattern=DATE)] = Field(alias="from")
    to: float | Annotated[str, Field(pattern=DATE)]

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _same_kind(self) -> "Span":
        if isinstance(self.from_, str) != isinstance(self.to, str):
            raise ValueError("a span's from and to are both numbers or both dates")
        if self.from_ > self.to:  # type: ignore[operator]
            raise ValueError("a span's from comes before its to")
        return self


class RefHighlight(Strict):
    """A source's figure the graphic shows beside its own (one of its `reference`
    markers, secondary-evidence-plan.md): the marker, and the answer it compares with."""

    reference: Id


Names = Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=50)]
Highlight = Names | Top | Span | RefHighlight
# What each kind of highlight can mark, by the graphic's type: answers (a choropleth's
# are area codes; a matrix's are its questions; a heatmap's its questions or groups),
# the top n, or a span.
NAMED = {"bar", "donut", "tiles", "ranking", "matrix", "choropleth", "heatmap"}
RANKED = {"bar", "donut", "tiles", "ranking", "choropleth"}
SPANNED = {"histogram", "timeline"}
GRAPHIC_TYPES = {*NAMED, *SPANNED, "kpi", "map", "choropleth", "custom", "image"}


class AreaFocus(Strict):
    area: Annotated[str, Field(max_length=300)]  # a code of the map's boundary layer


class AreasFocus(Strict):
    areas: Annotated[Names, Field(min_length=1)]


class BoundsFocus(Strict):
    """[west, south, east, north] in degrees."""

    bounds: Annotated[list[float], Field(min_length=4, max_length=4)]

    @model_validator(mode="after")
    def _box(self) -> "BoundsFocus":
        w, s, e, n = self.bounds
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
            raise ValueError("bounds are [west, south, east, north], west < east, south < north")
        return self


# Where a map step looks: an area or areas of its layer, a box, or "all" (the map's own
# fit, after a step that zoomed in).
Focus = AreaFocus | AreasFocus | BoundsFocus | Literal["all"]
MAPS = {"map", "choropleth"}


class ScrollyStep(Strict):
    """One passage of a scrolly row: its text, and what it does to the graphic."""

    id: Id
    # Plain text, or a narrative: live numbers and citations, published to be seen
    # (secondary-evidence-plan.md); viewers don't get a step whose narrative isn't.
    text: Annotated[TextBlock | Narrative, Field(discriminator="type")]
    # The graphic widget it shows: by default the step before's, and first the first.
    show: Id | None = None
    # What it marks on that widget, the rest dimmed; nothing is filtered.
    highlight: Highlight | None = None
    # Where a map graphic looks; it stays there until a step changes it.
    focus: Focus | None = None
    # What changed in the graphic, for screen readers; generated when left out.
    alt: Text | None = None


class Scrolly(Strict):
    """A sticky graphic beside text that scrolls past it (plans/story-plan.md): each
    step changes which graphic widget shows and what it marks."""

    side: Literal["left", "right"] = "right"
    graphic: Annotated[list[Widget], Field(min_length=1, max_length=6)]
    steps: Annotated[list[ScrollyStep], Field(min_length=1, max_length=20)]

    @model_validator(mode="after")
    def _fits(self) -> "Scrolly":
        for w in self.graphic:
            if w.type not in GRAPHIC_TYPES:
                raise ValueError(f"a {w.type} can't be a scrolly graphic")
        shown = {w.id: w for w in self.graphic}
        current = self.graphic[0]
        for st in self.steps:
            if st.show is not None:
                if st.show not in shown:
                    raise ValueError(f"step {st.id} shows {st.show!r}, which isn't in the graphic")
                current = shown[st.show]
            h, kind = st.highlight, current.type
            if st.focus is not None:
                if kind not in MAPS:
                    raise ValueError(f"step {st.id}: focus moves a map or choropleth")
                areas = isinstance(st.focus, AreaFocus | AreasFocus)
                if areas and kind == "map" and not current.options.boundary:
                    raise ValueError(
                        f"step {st.id}: a map focuses on areas of its boundary layer; "
                        f"{current.id} has none (options.boundary), so give bounds"
                    )
            if h is None:
                continue
            if isinstance(h, RefHighlight):
                refs = [r.finding for r in getattr(current, "reference", None) or []]
                if h.reference not in refs:
                    raise ValueError(
                        f"step {st.id}: {current.id} has no reference marker of "
                        f"{h.reference!r} to highlight; add it to the widget's reference"
                    )
                continue
            if isinstance(h, list) and kind not in NAMED:
                raise ValueError(f"step {st.id}: a {kind} has no answers to highlight")
            if isinstance(h, Top) and kind not in RANKED:
                raise ValueError(f"step {st.id}: `top` highlights a bar, donut, tiles or ranking")
            if isinstance(h, Span):
                if kind not in SPANNED:
                    raise ValueError(f"step {st.id}: from/to highlights a histogram or timeline")
                if (kind == "timeline") != isinstance(h.from_, str):
                    raise ValueError(
                        f"step {st.id}: a {kind} spans "
                        + ("dates" if kind == "timeline" else "numbers")
                    )
        return self


# -- datasets -----------------------------------------------------------------------
# Typed pipelines that build what widgets read from the dashboard's sources
# (plans/datasets-plan.md, datasets.py). Without any, there is one: `main`, the first
# source's rows as they are, with the top-level calculated fields.

MAIN = "main"
Value = Annotated[str, Field(min_length=1, max_length=300)]


class Rename(Strict):
    op: Literal["rename"]
    fields: Annotated[dict[Xpath, Xpath], Field(min_length=1, max_length=100)]


class KeepDrop(Strict):
    """keep: only these fields (and the metadata, names starting with _); drop: not these."""

    op: Literal["keep", "drop"]
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=300)]


class Recode(Strict):
    """Rewrites answers (each choice of a select_multiple). `other`: what unmapped
    answers become: kept as they are, no answer ("missing"), or this value."""

    op: Literal["recode"]
    field: Xpath
    map: Annotated[dict[Value, Value], Field(min_length=1, max_length=500)]
    labels: dict[Value, Text] = {}
    other: Value = "keep"


class SetChoices(Strict):
    """The choice list's order (these first, then the rest) and labels."""

    op: Literal["choices"]
    field: Xpath
    order: Annotated[list[Value], Field(max_length=500)] = []
    labels: dict[Value, Text] = {}


DATE_FORMATS = ("yyyy-mm-dd", "dd/mm/yyyy", "mm/dd/yyyy", "dd-mm-yyyy", "dd.mm.yyyy")


class Cast(Strict):
    """A new kind. Answers that don't fit become no answer, and are counted in the
    report. select_one takes its choices from the values that occur."""

    op: Literal["cast"]
    field: Xpath
    to: Literal["number", "date", "text", "select_one"]
    # For dates written another way than ISO (which is always accepted too).
    format: _one_of(DATE_FORMATS) | None = None  # type: ignore[valid-type]


class SetValue(Strict):
    """The same value on every row, e.g. a site name for a whole project."""

    op: Literal["set"]
    field: Xpath
    value: str | float | int
    label: Text | None = None


class Coalesce(Strict):
    """The first answered of `from`, e.g. an id question renamed between rounds."""

    op: Literal["coalesce"]
    field: Xpath
    from_: Annotated[list[Xpath], Field(alias="from", min_length=1, max_length=20)]

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Normalize(Strict):
    """Cleans text answers, ids above all, so `hh-0012 ` matches `HH0012`."""

    op: Literal["normalize"]
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=50)]
    trim: bool = True
    case: Literal["upper", "lower"] | None = None
    collapse_spaces: bool = False
    # Characters to take out, e.g. " -".
    remove: Annotated[str, Field(max_length=20)] = ""
    strip_leading_zeros: bool = False


class KeepWhere(Strict):
    """Keeps the rows where every condition holds, e.g. leaving out test submissions."""

    op: Literal["where"]
    conditions: Annotated[list[Condition], Field(min_length=1, max_length=20)]


class Dedupe(Strict):
    """One row per key. latest and earliest go by `order`; first and last by the
    rows' order (each input's, by _id)."""

    op: Literal["dedupe"]
    by: Annotated[list[Xpath], Field(min_length=1, max_length=5)]
    keep: Literal["first", "last", "latest", "earliest"] = "latest"
    order: Xpath = "_submission_time"


class On(Strict):
    """A key pair: this dataset's `field` equals the other dataset's `other`."""

    field: Xpath
    other: Xpath


Keys = Annotated[list[On], Field(min_length=1, max_length=5)]


# A lookup's or rollup's prefix for the fields it brings (`reg:district`).
def _not_calc(value: str) -> str:
    if value == "calc":
        raise ValueError("`calc` is the calculated fields' prefix; choose another")
    return value


Prefix = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,19}$"), AfterValidator(_not_calc)]


class Lookup(Strict):
    """Many-to-one: each row gets `fields` from the one row of `dataset` whose keys
    match, as `<as>:<field>`. Several matching rows: refused (no values, counted),
    or the first, or the latest by `order`. keep "matched" drops rows with no match."""

    op: Literal["lookup"]
    dataset: Alias
    as_: Prefix = Field(alias="as")
    on: Keys
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=100)]
    keep: Literal["all", "matched"] = "all"
    duplicates: Literal["refuse", "first", "latest"] = "refuse"
    order: Xpath = "_submission_time"

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RollupMeasure(Strict):
    """An aggregate of a row's matching rows in the other dataset, those meeting
    `where`: count, any and all are 0 or 1 when there are none; the rest no value.
    latest is a field's value on the latest row (by the rollup's `order`)."""

    id: Id
    op: Literal["count", "sum", "mean", "min", "max", "distinct", "any", "all", "latest"]
    field: Xpath | None = None
    where: Annotated[list[Condition], Field(max_length=10)] = []

    @model_validator(mode="after")
    def _needs(self) -> "RollupMeasure":
        if self.op not in ("count", "any", "all") and self.field is None:
            raise ValueError(f"`{self.op}` needs a field")
        if self.op in ("any", "all") and not self.where:
            raise ValueError(f"`{self.op}` needs `where`: what to look for")
        return self


class Rollup(Strict):
    """One-to-many: per row, measures over the rows of `dataset` whose keys match, as
    `<as>:<id>` (e.g. a household's members: their number, the under-5s)."""

    op: Literal["rollup"]
    dataset: Alias
    as_: Prefix = Field(alias="as")
    on: Keys
    measures: Annotated[list[RollupMeasure], Field(min_length=1, max_length=30)]
    order: Xpath = "_submission_time"

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


Step = Annotated[
    Rename
    | KeepDrop
    | Recode
    | SetChoices
    | Cast
    | SetValue
    | Coalesce
    | Normalize
    | KeepWhere
    | Dedupe
    | Lookup
    | Rollup,
    Field(discriminator="op"),
]
Steps = Annotated[list[Step], Field(max_length=50)]


class Input(Strict):
    """A source, with steps of its own before inputs are appended. `round` labels its
    rows in `_round` (whose value is the alias) when there are several inputs.
    `repeat`: one row per entry of that repeat group instead of one per submission,
    with `_parent` (the submission's `_row`) and `_index` (1, 2, ...)."""

    source: Alias
    repeat: Xpath | None = None
    round: Text | None = None
    steps: Steps = []


class DatasetDef(Strict):
    id: Alias
    label: Text | None = None
    from_: Annotated[list[Input], Field(alias="from", min_length=1, max_length=10)]
    steps: Steps = []
    calculated: Annotated[list[Calculated], Field(max_length=50)] = []

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)

    def uses(self) -> list[str]:
        """The datasets its lookups and rollups read."""
        steps = [*self.steps, *(st for i in self.from_ for st in i.steps)]
        return [st.dataset for st in steps if st.op in ("lookup", "rollup")]

    @model_validator(mode="after")
    def _unique(self) -> "DatasetDef":
        sources = [i.source for i in self.from_]
        if len(set(sources)) != len(sources):
            raise ValueError(f"dataset {self.id!r} reads a source twice")
        calculated = [c.id for c in self.calculated]
        if len(set(calculated)) != len(calculated):
            raise ValueError(f"dataset {self.id!r}: calculated field ids must be unique")
        return self


class Row(Strict):
    """A row of widgets, or a scrolly row. In a story: an anchor (#id) and how wide it
    runs: column (a reading measure), wide (the default) or full (edge to edge). A
    dashboard ignores both, and shows a scrolly row as its steps in a list."""

    id: Id | None = None
    width: Literal["column", "wide", "full"] | None = None
    widgets: Annotated[list[Widget], Field(min_length=1, max_length=6)] | None = None
    scrolly: Scrolly | None = None

    @model_validator(mode="after")
    def _one(self) -> "Row":
        if (self.widgets is None) == (self.scrolly is None):
            raise ValueError("a row has either widgets or a scrolly")
        if self.scrolly is not None and self.id is None:
            raise ValueError("a scrolly row needs an id")
        return self

    def all_widgets(self) -> list[Any]:
        """Its widgets, or its graphic and its steps' texts."""
        if self.scrolly is None:
            return list(self.widgets or [])
        return [*self.scrolly.graphic, *(st.text for st in self.scrolly.steps)]


class Page(Strict):
    """A tab of a dashboard, or a chapter of a story (plans/story-plan.md)."""

    id: Id
    title: Text | None = None
    # A story's chapter label ("Chapter 2"), above the title.
    kicker: Text | None = None
    # A lede under the title (and under the tabs in a dashboard).
    intro: Text | None = None
    # A story chapter that viewers filter and cross-filter, laid out as a dashboard.
    explore: bool = False
    rows: list[Row] = []


class Cover(Strict):
    """A story's cover photo: an uploaded image's key, and what it shows."""

    image: Id
    alt: NonEmptyText


class Story(Strict):
    """A story's cover and furniture; ignored when the format is dashboard."""

    cover: Cover | None = None
    dek: Text | None = None  # the standfirst under the title
    byline: Text | None = None
    date: Annotated[str, Field(pattern=DATE)] | None = None  # YYYY, YYYY-MM or YYYY-MM-DD
    toc: bool = True  # the sticky chapter nav
    progress: bool = True  # the reading-progress bar


class Spec(Strict):
    schema_: Literal[1] = Field(1, alias="schema")
    # dashboard: tabs of grids. story: one scrolling page of chapters.
    format: Literal["dashboard", "story"] = "dashboard"
    story: Story | None = None
    title: Text | None = None
    language: str | None = None
    theme: Theme = Theme()
    min_n: Annotated[int, Field(ge=1, le=1000)] | None = None
    # Viewers click a bar, slice, tile or area to filter every other widget by it.
    cross_filter: bool = True
    calculated: Annotated[list[Calculated], Field(max_length=50)] = []
    # Widgets without a `dataset` use this one.
    dataset: Alias = MAIN
    datasets: Annotated[list[DatasetDef], Field(max_length=10)] = []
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
        rows = [r for p in self.pages for r in p.rows]
        anchors = [*pages, *(r.id for r in rows if r.id)]
        if len(set(anchors)) != len(anchors):
            raise ValueError("row ids must be unique, and differ from the page ids")
        steps = [st.id for r in rows if r.scrolly for st in r.scrolly.steps]
        if len(set(steps)) != len(steps) or set(steps) & set(anchors):
            raise ValueError("step ids must be unique, and differ from page and row ids")
        filters = [f.id for f in self.filters]
        if len(set(filters)) != len(filters):
            raise ValueError("filter ids must be unique")
        calculated = [c.id for c in self.calculated]
        if len(set(calculated)) != len(calculated):
            raise ValueError("calculated field ids must be unique")
        ids = [x.id for x in self.datasets]
        if len(set(ids)) != len(ids):
            raise ValueError("dataset ids must be unique")
        if MAIN in ids and self.calculated:
            raise ValueError(
                "with a dataset named main, put its calculated fields in it, not at the top"
            )
        for i, x in enumerate(self.datasets):
            before = {MAIN, *ids[:i]} - {x.id}
            for other in x.uses():
                if other not in before:
                    raise ValueError(
                        f"dataset {x.id!r} reads {other!r}, which must be main or a dataset "
                        "defined before it"
                    )
        known = {MAIN, *ids}
        named = [("dataset", self.dataset)]
        named += [
            (f"widget {w.id}", w.dataset) for w in self.widgets() if getattr(w, "dataset", None)
        ]
        for f in self.filters:
            named += [(f"filter {f.id}", x) for x in (f.dataset, *f.also) if x]
        for where, x in named:
            if x not in known:
                raise ValueError(f"{where}: there is no dataset {x!r}")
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
        return [w for p in self.pages for r in p.rows for w in r.all_widgets()]

    def widget(self, widget_id: str) -> Any:
        return next((w for w in self.widgets() if w.id == widget_id), None)

    def dataset_of(self, w: Any) -> str:
        return getattr(w, "dataset", None) or self.dataset

    def definition(self, dataset: str) -> "DatasetDef | None":
        """An explicit dataset; None for the implicit main."""
        return next((x for x in self.datasets if x.id == dataset), None)

    def filter_field(self, f: FilterDef, dataset: str) -> str | None:
        """The field a filter tests on a dataset's rows; None if it doesn't reach it."""
        return f.field if dataset == (f.dataset or self.dataset) else f.also.get(dataset)

    def cross_datasets(self, field: str) -> set[str]:
        """The datasets a cross-filter pick on `field` applies to: those charting it."""
        return {
            self.dataset_of(w)
            for w in self.widgets()
            if (w.type in ("bar", "donut", "tiles", "choropleth") and w.field == field)
            or (w.type == "heatmap" and w.by == field)
        }

    def every_calculated(self) -> list[Any]:
        return [*self.calculated, *(c for x in self.datasets for c in x.calculated)]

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


def check(
    spec: Spec,
    form: forms.Form | None,
    boundaries: dict[str, set[str]] | None = None,
    datasets: dict[str, forms.Form] | None = None,
    images: set[str] | None = None,
) -> list[str]:
    """Problems with fields: missing from the form, inside a repeat (not supported yet),
    or the wrong type for where they are used; boundary layers that don't exist
    (`boundaries`: key -> its property names, when known); and images that haven't been
    uploaded (`images`: their keys, when known). Empty means it fits.

    `datasets`: each dataset's form, calculated fields included (datasets.check, which
    also reports the datasets' own problems); a dataset missing from it isn't known
    yet, and what reads it isn't checked. Without it, `form` is the deployed form and
    the only dataset is main, with the spec's top-level calculated fields."""
    problems: list[str] = []
    if datasets is None:
        # Calculated fields first: they become questions of the form for the rest. (A
        # late import: calc.py computes with the engine, which uses this module.)
        from kobo_dash import calc

        assert form is not None
        problems, main = calc.check(spec, form, boundaries)
        datasets = {MAIN: main}
    current: dict[str, Any] = {}

    def on(dataset: str) -> forms.Form | None:
        current["name"], current["form"] = dataset, datasets.get(dataset)
        return current["form"]

    def field(where: str, xpath: str, kinds: set[str] | None = None) -> None:
        f = current["form"]
        q = f.get(xpath)
        if q is None and xpath.startswith(CALC_PREFIX):
            problems.append(f"{where}: there is no calculated field {xpath!r}.")
        elif q is None and current["name"] == MAIN and spec.definition(MAIN) is None:
            problems.append(f"{where}: {xpath!r} isn't in the deployed form.")
        elif q is None:
            problems.append(f"{where}: {xpath!r} isn't in dataset {current['name']!r}.")
        elif q.repeat:
            problems.append(f"{where}: {xpath!r} is inside a repeat, which isn't supported yet.")
        elif kinds is not None and q.kind not in kinds:
            problems.append(f"{where}: {xpath!r} is {q.type}, which doesn't fit here.")

    def measure(where: str, m: Measure) -> None:
        if m.field:
            field(where, m.field, _MEASURE_KINDS.get(m.op))
        if m.denominator:
            field(f"{where} (denominator)", m.denominator, {forms.NUMBER})

    def shaded(where: str, m: Measure) -> None:
        """A measure that colours a map or a cell: a number, never a date."""
        measure(where, m)
        q = current["form"].get(m.field) if m.field else None
        if q is not None and q.kind == forms.DATE:
            problems.append(f"{where}: {m.field!r} is a date, which doesn't shade.")

    problems += story_problems(spec)
    if images is not None:
        problems += image_problems(spec, images)
    if on(spec.dataset):
        for c in spec.base:
            field("base", c.field)
    for f in spec.filters:
        for dataset, xpath in ((f.dataset or spec.dataset, f.field), *f.also.items()):
            if on(dataset):
                field(f"filter {f.id}", xpath, _FILTER_KINDS[f.kind])
    for w in spec.widgets():
        where = f"widget {w.id}"
        form = on(spec.dataset_of(w))
        if form is None:
            continue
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
                if not on(v.dataset or spec.dataset):
                    continue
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
            if isinstance(w.measure, Measure):
                shaded(f"{where} (measure)", w.measure)
        if w.type == "heatmap":
            for x in w.fields:
                shaded(where, w.measure.on(x))
            field(f"{where} (by)", w.by, _BY_KINDS)
            if w.measure.value is not None:
                lists = [dict(q.choices) for x in w.fields if (q := form.get(x)) and q.choices]
                if lists and not any(w.measure.value in c for c in lists):
                    problems.append(
                        f"{where}: {w.measure.value!r} isn't a choice of any of its questions."
                    )
        layer = (
            w.boundary
            if w.type == "choropleth"
            else (w.options.boundary if w.type == "map" else None)
        )
        if layer and boundaries is not None and layer not in boundaries:
            problems.append(f"{where}: there is no boundary layer {layer!r}; upload it first.")
    for r in (r for p in spec.pages for r in p.rows if r.scrolly):
        problems += _highlight_problems(r.scrolly, lambda w: on(spec.dataset_of(w)))
    # Placeholders and their languages (late import, like calc: it uses the engine).
    from kobo_dash import narrative

    return problems + narrative.check(spec, datasets)


def _highlight_problems(sc: Scrolly, form_of: Any) -> list[str]:
    """Answers a step highlights that its graphic can't show. `form_of`: a widget's
    dataset's form, or None when it isn't known yet."""
    out = []
    shown = {w.id: w for w in sc.graphic}
    current = sc.graphic[0]
    for st in sc.steps:
        current = shown[st.show] if st.show else current
        named = list(st.highlight) if isinstance(st.highlight, list) else []
        if current.type == "choropleth" and isinstance(st.focus, AreaFocus):
            named.append(st.focus.area)
        elif current.type == "choropleth" and isinstance(st.focus, AreasFocus):
            named += st.focus.areas
        if not named or current.type == "map":
            continue
        if current.type == "matrix":
            known: set[str] | None = set(current.fields)
        elif current.type == "heatmap":
            form = form_of(current)
            q = form.get(current.by) if form is not None else None
            groups = {*dict(q.choices)} if q is not None and q.choices else None
            known = None if groups is None else {*current.fields, *groups}
        else:
            form = form_of(current)
            if form is None:
                continue
            field = current.fields[0] if current.type == "ranking" else current.field
            q = form.get(field)
            known = {*dict(q.choices), MISSING} if q is not None and q.choices else None
        unknown = [n for n in dict.fromkeys(named) if known is not None and n not in known]
        if unknown:
            out.append(
                f"step {st.id}: {current.id} has no {', '.join(map(repr, unknown))} to highlight."
            )
    return out


# In-page links in markdown: [text](#id), to a page (chapter) or a row with an id.
_ANCHOR = re.compile(r"\]\(#([^)\s]*)\)")


def _texts(value: Text | None) -> list[str]:
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value.values())


def story_problems(spec: Spec) -> list[str]:
    """What doesn't fit the format, and in-page links to nothing. They don't need the
    form, so they're found even before the project is read."""
    problems = []
    if spec.format != "story":
        problems += [
            f"page {p.id}: `explore` works in a story only; a dashboard ignores it."
            for p in spec.pages
            if p.explore
        ]
    rows = [r for p in spec.pages for r in p.rows]
    anchors = {p.id for p in spec.pages} | {r.id for r in rows if r.id}
    anchors |= {st.id for r in rows if r.scrolly for st in r.scrolly.steps}
    for w in spec.widgets():
        if w.type != "text":
            continue
        for text in _texts(w.markdown):
            for target in _ANCHOR.findall(text):
                if target not in anchors:
                    problems.append(
                        f"widget {w.id}: the link #{target} goes to no page, row or step."
                    )
    if spec.format == "story":
        problems += _typed_numbers(spec)
    return problems


# A number as written ("12", "4.1", "12,400", "40%"), not part of a word ("ADM1"), a
# path or an address; years from 1900 to 2100 are left alone.
_NUMBER = re.compile(r"(?<![\w.,/#-])\d[\d,.]*(?![\w/])")
_LINK = re.compile(r"\]\([^)]*\)")
_LIST = re.compile(r"^\s*\d+[.)]\s", re.M)


def _numbers(text: str) -> list[str]:
    text = _LIST.sub(" ", _LINK.sub("]", text))
    found = [m.group().rstrip(".,") for m in _NUMBER.finditer(text)]
    return [n for n in found if not (len(n) == 4 and n.isdigit() and 1900 <= int(n) <= 2100)]


def _typed_numbers(spec: Spec) -> list[str]:
    """In a story, a number typed into text or a subtitle stays as written while the
    charts beside it follow the data (plans/story-plan.md, "the stale-number lint")."""
    out = []
    for w in spec.widgets():
        texts = _texts(w.markdown) if w.type == "text" else _texts(getattr(w, "subtitle", None))
        found = sorted({n for t in texts for n in _numbers(t)})
        if found:
            out.append(
                f"widget {w.id}: {', '.join(found)} typed into the text won't follow the data; "
                "say it in words, or let the chart beside it show the number."
            )
    return out


def image_problems(spec: Spec, images: set[str]) -> list[str]:
    """Images the spec names that haven't been uploaded (in the admin page)."""
    named = [(f"widget {w.id}", w.image) for w in spec.widgets() if w.type == "image"]
    if spec.story and spec.story.cover:
        named.append(("the cover", spec.story.cover.image))
    return [
        f"{where}: there is no image {key!r}; upload it in the dashboard's settings."
        for where, key in named
        if key not in images
    ]
