// The layout as the editor holds it: kobo-dash's spec (spec.py), loosely typed, and the
// edits it makes. Every edit returns a new spec; the server validates it on preview
// and save, so these only need to keep the shape right (ids unique, rows 1-6 widgets).

export type Text = string | Record<string, string>;
export type WidgetSpec = { id: string; type: string; title?: Text; [k: string]: any };
export type RowSpec = { widgets: WidgetSpec[] };
export type PageSpec = { id: string; title?: Text; rows: RowSpec[] };
export type FilterSpec = { id: string; field: string; kind: "select" | "date_range" | "number_range"; label?: Text };
export type Spec = {
  schema: 1;
  pages: PageSpec[];
  filters?: FilterSpec[];
  theme?: Record<string, unknown>; // set in the admin page, not here
  language?: string;
  [k: string]: any;
};

export type Field = {
  xpath: string;
  label: string;
  kind: string;
  type: string;
  list: string | null;
  repeat: boolean;
  meta: boolean;
  calculated?: boolean;
  choices: { name: string; label: string }[];
};
export type Layer = { key: string; code_property: string; areas: number };
/** A dataset as the editor gets it (editor.datasets_of): its fields, rows and data
 * report (datasets.py), or why it can't be built yet. */
export type DatasetInfo = {
  id: string;
  label: string;
  fields?: Field[];
  rows?: number;
  report?: Record<string, any>;
  /** The report as sentences (datasets.report_lines). */
  lines?: string[];
  error?: string;
};
export type Source = { alias: string; kind: "project" | "table"; name: string | null };
export const MAIN = "main";

/** The dataset a widget reads: its own, else the spec's default. */
export function datasetOf(spec: Spec, w: WidgetSpec): string {
  return w.dataset ?? spec.dataset ?? MAIN;
}

export const MAX_ROW = 6;
export const SO = "select_one", SM = "select_multiple", NUMBER = "number", DATE = "date", TEXT = "text", GEO = "geo";

export type TypeInfo = { type: string; label: string; blurb: string; kinds?: string[] };
export const TYPES: TypeInfo[] = [
  { type: "kpi", label: "Number", blurb: "A count, average or share, shown big." },
  { type: "bar", label: "Bar chart", blurb: "How often each answer was given.", kinds: [SO, SM, TEXT] },
  { type: "donut", label: "Donut", blurb: "Shares of a single-choice question.", kinds: [SO, TEXT] },
  { type: "tiles", label: "Tiles", blurb: "A number tile for each answer.", kinds: [SO, SM, TEXT] },
  { type: "histogram", label: "Histogram", blurb: "How numbers are spread.", kinds: [NUMBER] },
  { type: "timeline", label: "Timeline", blurb: "Submissions or dates over time.", kinds: [DATE] },
  { type: "table", label: "Table", blurb: "Answers row by row, searchable." },
  { type: "matrix", label: "Likert matrix", blurb: "Several questions on one scale.", kinds: [SO] },
  { type: "ranking", label: "Ranking", blurb: "1st, 2nd, 3rd choices, scored.", kinds: [SO] },
  { type: "map", label: "Point map", blurb: "Where submissions came from.", kinds: [GEO] },
  { type: "choropleth", label: "Area map", blurb: "Areas shaded by an answer.", kinds: [SO, TEXT] },
  { type: "text", label: "Text", blurb: "A heading or a note, in Markdown." },
  { type: "narrative", label: "Narrative", blurb: "Text with live numbers and cited sources." },
  { type: "references", label: "Sources", blurb: "The sources this page's narratives cite." },
  { type: "custom", label: "Custom HTML", blurb: "Your own HTML, in a sandbox." },
];
/** Each chart's built-in tooltip rows, in their default order, with their names in
 * the panel. spec.py's TIP_ROWS has the same names (tests/test_tooltips.py checks). */
export const TIP_ROWS: Record<string, [string, string][]> = {
  bar: [["value", "Its usual value"], ["count", "Count"], ["pct", "Share"], ["base", "Out of how many"]],
  donut: [["value", "Its usual value"], ["count", "Count"], ["pct", "Share"], ["base", "Out of how many"]],
  tiles: [["value", "Its usual value"], ["count", "Count"], ["pct", "Share"], ["base", "Out of how many"]],
  histogram: [["count", "Count"], ["pct", "Share"]],
  timeline: [["count", "Count"], ["cumulative", "Running total"]],
  matrix: [["value", "Its usual value"], ["count", "Count"], ["pct", "Share"], ["base", "Out of how many"]],
  ranking: [["score", "Score"], ["first", "Ranked first"]],
  map: [["count", "Count"], ["coords", "Coordinates"]],
  choropleth: [["value", "Its usual value"], ["count", "Count"], ["pct", "Share"]],
};
export const MAX_TIP_EXTRAS = 4;

/** A tooltip without its empty parts; undefined when nothing is left (the default). */
export function tidyTooltip(t: Record<string, any> | undefined): Record<string, any> | undefined {
  if (!t) return undefined;
  const out = { ...t };
  if (out.labels && !Object.keys(out.labels).length) delete out.labels;
  if (out.extra && !out.extra.length) delete out.extra;
  if (!out.caption) delete out.caption;
  if (!out.off) delete out.off;
  return Object.keys(out).length ? out : undefined;
}

/** What of a tooltip fits another widget type. */
function keepTooltip(t: Record<string, any> | undefined, type: string): Record<string, any> | undefined {
  const rows = TIP_ROWS[type]?.map(([n]) => n);
  if (!t || !rows) return undefined;
  const out = { ...t };
  if (out.show) out.show = out.show.filter((n: string) => rows.includes(n));
  if (out.labels) out.labels = Object.fromEntries(Object.entries(out.labels).filter(([n]) => rows.includes(n)));
  if (type === "ranking") delete out.extra;
  return tidyTooltip(out);
}

export const typeInfo = (type: string) => TYPES.find((t) => t.type === type) ?? { type, label: type, blurb: "" };

/** Fields a widget can use: never inside a repeat (not supported yet). */
export const usable = (fields: Field[], kinds?: string[]) =>
  fields.filter((f) => !f.repeat && (!kinds || kinds.includes(f.kind)));

/** A spec text in one line: plain, or the first language's. */
export function plain(t: Text | undefined | null): string {
  if (!t) return "";
  return typeof t === "string" ? t : t.default ?? Object.values(t)[0] ?? "";
}

export function widgets(spec: Spec): WidgetSpec[] {
  return spec.pages.flatMap((p) => p.rows.flatMap((r) => r.widgets));
}

export function freshId(taken: Iterable<string>, prefix: string): string {
  const seen = new Set(taken);
  for (let n = 1; ; n++) if (!seen.has(`${prefix}${n}`)) return `${prefix}${n}`;
}

/** Starting points for a calculated field (spec.py): the owner edits them as JSON. */
export function calcTemplates(fields: Field[], layers: Layer[] = []): { label: string; make: (id: string) => Record<string, unknown> }[] {
  const num = usable(fields, [NUMBER]).find((f) => !f.meta);
  const multi = usable(fields, [SM])[0];
  const start = fields.find((f) => f.xpath === "start" || f.type === "start");
  const end = fields.find((f) => f.xpath === "end" || f.type === "end");
  const out: { label: string; make: (id: string) => Record<string, unknown> }[] = [
    {
      label: "Validation status, with “Not validated”",
      make: (id) => ({
        id, kind: "cases", label: "Validation",
        cases: [
          { when: [{ field: "_validation_status", op: "eq", value: "validation_status_approved" }], value: "approved", label: "Approved" },
          { when: [{ field: "_validation_status", op: "eq", value: "validation_status_on_hold" }], value: "on_hold", label: "On hold" },
          { when: [{ field: "_validation_status", op: "eq", value: "validation_status_not_approved" }], value: "not_approved", label: "Not approved" },
        ],
        otherwise: { value: "none", label: "Not validated" },
      }),
    },
  ];
  if (num) out.push({
    label: `Bands of ${num.label}`,
    make: (id) => ({ id, kind: "bands", label: `${num.label} (bands)`, field: num.xpath,
      bands: [{ label: "Under 10", max: 10 }, { label: "10 to 19", min: 10, max: 20 }, { label: "20 or more", min: 20 }] }),
  });
  if (multi) out.push({
    label: `How many chosen in ${multi.label}`,
    make: (id) => ({ id, kind: "count_selected", label: `Number chosen: ${multi.label}`, field: multi.xpath }),
  });
  out.push({
    label: start && end ? "Interview length (start to end)" : "Days from a date to submission",
    make: (id) => start && end
      ? { id, kind: "duration", label: "Interview length (minutes)", start: start.xpath, end: end.xpath, unit: "minutes" }
      : { id, kind: "duration", label: "Days to submit", start: usable(fields, [DATE]).find((f) => !f.meta)?.xpath ?? "_submission_time", end: "_submission_time", unit: "days" },
  });
  const geo = usable(fields, [GEO]).find((f) => !f.meta)?.xpath ?? "_geolocation";
  for (const l of layers) out.push({
    label: `The ${l.key} area each location is in`,
    make: (id) => ({ id, kind: "area", label: l.key, field: geo, boundary: l.key }),
  });
  out.push({
    label: "A ratio of two numbers",
    make: (id) => ({ id, kind: "ratio", label: "Ratio", fields: usable(fields, [NUMBER]).slice(0, 2).map((f) => f.xpath), percent: true }),
  });
  return out;
}

/** The draft's calculated fields as fields (calc.py's questions): cases and bands are
 * choices, the rest numbers. The server sends the saved ones; these follow the draft. */
export function calcFields(spec: Spec): Field[] {
  return (spec.calculated ?? []).map((c: any) => {
    const choices = c.kind === "cases"
      ? [...(c.cases ?? []).map((x: any) => ({ name: x.value, label: plain(x.label) || x.value })),
         ...(c.otherwise ? [{ name: c.otherwise.value, label: plain(c.otherwise.label) || c.otherwise.value }] : [])]
      : c.kind === "bands" ? (c.bands ?? []).map((b: any, i: number) => ({ name: b.value ?? String(i + 1), label: plain(b.label) })) : [];
    const choice = c.kind === "cases" || c.kind === "bands";
    return { xpath: `calc:${c.id}`, label: plain(c.label) || c.id, kind: choice ? SO : NUMBER, type: "calculated",
      list: choice ? `calc:${c.id}` : null, repeat: false, meta: false, calculated: true, choices };
  });
}

export function blank(): Spec {
  return { schema: 1, pages: [{ id: "p1", title: "Overview", rows: [] }] };
}

/** Questions on one choice list, for a matrix or ranking: the first list with several. */
function sameList(fields: Field[]): string[] {
  const ones = usable(fields, [SO]).filter((f) => f.list);
  const lists = new Map<string, string[]>();
  for (const f of ones) lists.set(f.list!, [...(lists.get(f.list!) ?? []), f.xpath]);
  const many = [...lists.values()].find((x) => x.length > 1);
  return many ?? ones.slice(0, 1).map((f) => f.xpath);
}

/** Whether a type can be added at all, and why not. */
export function unavailable(type: string, fields: Field[], layers: Layer[]): string | null {
  const t = typeInfo(type);
  if (t.kinds && type !== "timeline" && type !== "map" && !usable(fields, t.kinds).length)
    return "No question of a fitting type in the form.";
  if (type === "choropleth" && !layers.length) return "Upload a map layer in the settings first.";
  return null;
}

/** A new widget of `type`, with sensible fields picked; `keep` carries what fits over
 * from the widget it replaces (changing a widget's type). */
export function newWidget(type: string, fields: Field[], layers: Layer[], taken: Iterable<string>,
  keep: WidgetSpec | null = null): WidgetSpec {
  const t = typeInfo(type);
  const w: WidgetSpec = { id: keep?.id ?? freshId(taken, "w"), type };
  if (keep?.title !== undefined) w.title = keep.title;
  const base = !["text", "custom", "narrative", "references"].includes(type);
  if (base && keep) for (const k of ["note", "min_n", "where"]) if (keep[k] !== undefined) w[k] = keep[k];
  const tooltip = keepTooltip(keep?.tooltip, type);
  if (tooltip) w.tooltip = tooltip;
  const fits = (x: string | undefined) => !!x && usable(fields, t.kinds).some((f) => f.xpath === x);
  const first = (kinds?: string[], fallback = "") => usable(fields, kinds).find((f) => !f.meta)?.xpath
    ?? usable(fields, kinds)[0]?.xpath ?? fallback;
  const field = fits(keep?.field) ? keep!.field : undefined;
  switch (type) {
    case "kpi":
      w.measure = keep?.measure ?? { op: "count" };
      if (w.title === undefined) w.title = "Responses";
      break;
    case "bar":
    case "donut":
    case "tiles":
    case "histogram":
    case "choropleth":
      w.field = field ?? first(t.kinds);
      if (type === "choropleth") w.boundary = layers[0]?.key ?? "";
      break;
    case "timeline":
      w.field = field ?? "_submission_time";
      break;
    case "map":
      w.field = field ?? first([GEO], "_geolocation");
      break;
    case "table":
      w.columns = keep?.columns ?? (keep?.field ? [keep.field] : usable(fields).filter((f) => !f.meta).slice(0, 3).map((f) => f.xpath));
      if (!w.columns.length) w.columns = ["_submission_time"];
      break;
    case "matrix":
    case "ranking":
      w.fields = keep?.fields ?? sameList(fields);
      break;
    case "text":
      w.markdown = keep?.markdown ?? "## A heading\n\nWrite something here.";
      break;
    case "references":
      if (w.title === undefined) w.title = "Sources";
      break;
    case "narrative":
      w.kind = keep?.kind ?? "synthesis";
      w.body = keep?.body ?? keep?.markdown ?? "Write the text here.";
      break;
    case "custom":
      w.html = keep?.html ?? "<p>Hello from custom HTML.</p>";
      w.uses = keep?.uses ?? [];
      w.height = keep?.height ?? 300;
      break;
  }
  return w;
}

// -- placing widgets -------------------------------------------------------------

/** Where a widget goes: into row `row` at `index`, or (newRow) as a row of its own
 * before row `row` (rows.length: at the end). */
export type Target = { page: number; row: number; index: number; newRow?: false } | { page: number; row: number; newRow: true };

export function locate(spec: Spec, id: string) {
  for (let p = 0; p < spec.pages.length; p++)
    for (let r = 0; r < spec.pages[p].rows.length; r++) {
      const i = spec.pages[p].rows[r].widgets.findIndex((w) => w.id === id);
      if (i >= 0) return { p, r, i };
    }
  return null;
}

const HOLE = "\u0000hole";

function tidy(spec: Spec): Spec {
  for (const p of spec.pages) {
    for (const r of p.rows) r.widgets = r.widgets.filter((w) => w.id !== HOLE);
    p.rows = p.rows.filter((r) => r.widgets.length);
  }
  return spec;
}

function place(spec: Spec, w: WidgetSpec, t: Target) {
  const rows = spec.pages[t.page].rows;
  if (t.newRow) rows.splice(t.row, 0, { widgets: [w] });
  else rows[t.row].widgets.splice(t.index, 0, w);
}

/** Whether `t` has room (moving `id` within its own row always does). */
export function fits(spec: Spec, t: Target, id: string | null): boolean {
  if (t.newRow) return true;
  const row = spec.pages[t.page]?.rows[t.row];
  return !!row && row.widgets.filter((w) => w.id !== id).length < MAX_ROW;
}

export function insert(spec: Spec, w: WidgetSpec, t: Target): Spec {
  const s = structuredClone(spec);
  place(s, w, fits(s, t, null) ? t : { page: t.page, row: t.row + 1, newRow: true });
  return s;
}

export function move(spec: Spec, id: string, t: Target): Spec {
  const at = locate(spec, id);
  if (!at || !fits(spec, t, id)) return spec;
  const s = structuredClone(spec);
  const row = s.pages[at.p].rows[at.r].widgets;
  const w = row[at.i];
  row[at.i] = { id: HOLE, type: HOLE };
  place(s, w, t);
  return tidy(s);
}

export function remove(spec: Spec, id: string): Spec {
  const at = locate(spec, id);
  if (!at) return spec;
  const s = structuredClone(spec);
  s.pages[at.p].rows[at.r].widgets.splice(at.i, 1);
  // A custom widget can't use what's gone.
  for (const w of widgets(s)) if (w.type === "custom" && Array.isArray(w.uses)) w.uses = w.uses.filter((u: string) => u !== id);
  return tidy(s);
}

export function replace(spec: Spec, id: string, w: WidgetSpec): Spec {
  const at = locate(spec, id);
  if (!at) return spec;
  const s = structuredClone(spec);
  s.pages[at.p].rows[at.r].widgets[at.i] = w;
  if (w.id !== id)
    for (const x of widgets(s)) if (x.type === "custom" && Array.isArray(x.uses)) x.uses = x.uses.map((u: string) => (u === id ? w.id : u));
  return s;
}

export function duplicate(spec: Spec, id: string): { spec: Spec; id: string } {
  const at = locate(spec, id);
  if (!at) return { spec, id };
  const copy = { ...structuredClone(spec.pages[at.p].rows[at.r].widgets[at.i]), id: freshId(widgets(spec).map((w) => w.id), "w") };
  return { spec: insert(spec, copy, { page: at.p, row: at.r, index: at.i + 1 }), id: copy.id };
}

/** Nudge a widget: left/right within its row, or up/down into the row above/below
 * (at its end), or onto a row of its own. */
export function nudge(spec: Spec, id: string, dir: "left" | "right" | "up" | "down" | "own"): Spec {
  const at = locate(spec, id);
  if (!at) return spec;
  const rows = spec.pages[at.p].rows;
  const len = rows[at.r].widgets.length;
  switch (dir) {
    case "left":
      return at.i > 0 ? move(spec, id, { page: at.p, row: at.r, index: at.i - 1 }) : spec;
    case "right":
      return at.i < len - 1 ? move(spec, id, { page: at.p, row: at.r, index: at.i + 2 }) : spec;
    case "up":
      if (at.r === 0) return len > 1 ? move(spec, id, { page: at.p, row: 0, newRow: true }) : spec;
      return fits(spec, { page: at.p, row: at.r - 1, index: 0 }, id)
        ? move(spec, id, { page: at.p, row: at.r - 1, index: rows[at.r - 1].widgets.length })
        : move(spec, id, { page: at.p, row: at.r - 1, newRow: true });
    case "down":
      if (at.r === rows.length - 1) return len > 1 ? move(spec, id, { page: at.p, row: rows.length, newRow: true }) : spec;
      return fits(spec, { page: at.p, row: at.r + 1, index: 0 }, id)
        ? move(spec, id, { page: at.p, row: at.r + 1, index: rows[at.r + 1].widgets.length })
        : move(spec, id, { page: at.p, row: at.r + 2, newRow: true });
    case "own":
      return len > 1 ? move(spec, id, { page: at.p, row: at.r + 1, newRow: true }) : spec;
  }
}

export function moveRow(spec: Spec, page: number, row: number, delta: number): Spec {
  const to = row + delta;
  const rows = spec.pages[page].rows;
  if (to < 0 || to >= rows.length) return spec;
  const s = structuredClone(spec);
  const [r] = s.pages[page].rows.splice(row, 1);
  s.pages[page].rows.splice(to, 0, r);
  return s;
}

export function movePage(spec: Spec, page: number, delta: number): Spec {
  const to = page + delta;
  if (to < 0 || to >= spec.pages.length) return spec;
  const s = structuredClone(spec);
  const [p] = s.pages.splice(page, 1);
  s.pages.splice(to, 0, p);
  return s;
}

/** Remove a page and its widgets (the spec keeps at least one page). */
export function removePage(spec: Spec, page: number): Spec {
  if (spec.pages.length < 2) return spec;
  let s = spec;
  for (const r of spec.pages[page].rows) for (const w of r.widgets) s = remove(s, w.id);
  s = structuredClone(s);
  s.pages.splice(page, 1);
  return s;
}

/** Who refers to a widget: custom widgets that use it. */
export const usedBy = (spec: Spec, id: string) =>
  widgets(spec).filter((w) => w.type === "custom" && Array.isArray(w.uses) && w.uses.includes(id));
