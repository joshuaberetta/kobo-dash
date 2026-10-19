"""The dashboard spec, schema 1 (plan, "Dashboard spec"): versioned JSON, validated on
every write. `check()` then compares it with the deployed form.

Fields are xpaths (`group/question`) or the metadata in form.META. Measures and
conditions are typed, never free text. Unknown keys are refused, so a typo can't
silently do nothing.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kobo_dash import form as forms

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
Xpath = Annotated[str, Field(min_length=1, max_length=300)]
Text = str | dict[str, str]  # plain, or by language name
MAX_WIDGETS = 200


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Theme(Strict):
    preset: Literal["kobo", "plain", "dark"] = "kobo"
    accent: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] | None = None
    logo: str | None = None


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
    ] = "count"
    field: Xpath | None = None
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
        return self


class Base(Strict):
    id: Id
    title: Text | None = None
    note: Text | None = None
    # Hide groups smaller than this (plan: optional, off by default).
    min_n: Annotated[int, Field(ge=1, le=1000)] | None = None
    where: list[Condition] = []


class Kpi(Base):
    type: Literal["kpi"]
    measure: Measure = Measure()
    decimals: Annotated[int, Field(ge=0, le=6)] = 1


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


class Bar(Base):
    type: Literal["bar"]
    field: Xpath
    by: Xpath | None = None
    options: BarOptions = BarOptions()


class Donut(Base):
    type: Literal["donut"]
    field: Xpath
    # At most 6 segments read as part-to-whole; the rest fold into "Other".
    options: BarOptions = BarOptions(top=6)


class HistogramOptions(Strict):
    bins: Annotated[int, Field(ge=1, le=100)] = 10


class Histogram(Base):
    type: Literal["histogram"]
    field: Xpath
    options: HistogramOptions = HistogramOptions()


class TimelineOptions(Strict):
    period: Literal["day", "week", "month"] = "day"
    cumulative: bool = False


class Timeline(Base):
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


class Matrix(Base):
    """Several select_one questions on one scale (a Likert block): a 100% bar each."""

    type: Literal["matrix"]
    fields: Annotated[list[Xpath], Field(min_length=1, max_length=30)]
    options: MatrixOptions = MatrixOptions()


class Ranking(Base):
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


class Map(Base):
    type: Literal["map"]
    field: Xpath = "_geolocation"
    options: MapOptions = MapOptions()


class Choropleth(Base):
    """Areas shaded by how many answers name them: the field's choice names are joined
    to a property of an uploaded boundary layer (codes, never names)."""

    type: Literal["choropleth"]
    field: Xpath
    boundary: Id
    measure: Literal["count", "pct"] = "count"
    # Off by default: shaded areas read best on a plain ground.
    basemap: bool = False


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


Widget = Annotated[
    Kpi
    | Bar
    | Donut
    | Histogram
    | Timeline
    | Table
    | Matrix
    | Ranking
    | Map
    | Choropleth
    | Custom
    | TextBlock,
    Field(discriminator="type"),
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
        for w in self.widgets():
            if w.type == "custom":
                missing = [u for u in w.uses if u not in seen or u == w.id]
                if missing:
                    raise ValueError(f"widget {w.id!r} uses unknown widgets: {missing}")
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
    problems: list[str] = []

    def field(where: str, xpath: str, kinds: set[str] | None = None) -> None:
        q = form.get(xpath)
        if q is None:
            problems.append(f"{where}: {xpath!r} isn't in the deployed form.")
        elif q.repeat:
            problems.append(f"{where}: {xpath!r} is inside a repeat, which isn't supported yet.")
        elif kinds is not None and q.kind not in kinds:
            problems.append(f"{where}: {xpath!r} is {q.type}, which doesn't fit here.")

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
        if w.type == "kpi" and w.measure.field:
            field(where, w.measure.field, _MEASURE_KINDS.get(w.measure.op))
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
    return problems
