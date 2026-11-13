// The layout as the editor holds it: kobo-dash's spec (spec.py), loosely typed, and the
// edits it makes. Every edit returns a new spec; the server validates it on preview
// and save, so these only need to keep the shape right (ids unique, rows 1-6 widgets).

export type Text = string | Record<string, string>;
export type WidgetSpec = { id: string; type: string; title?: Text; [k: string]: any };
/** A step of a scrolly row: its text, and what it does to the graphic (spec.py Step). */
export type StepSpec = { id: string; text: WidgetSpec; show?: string; highlight?: unknown; focus?: unknown; alt?: Text };
/** A row. A scrolly row (a story's) has its graphic and steps instead of widgets; it
 * has `widgets: []` here only (fromServer, toServer). */
export type ScrollySpec = { side?: string; graphic: WidgetSpec[]; steps: StepSpec[] };
export type RowSpec = { id?: string; width?: string; widgets: WidgetSpec[]; scrolly?: ScrollySpec };
export type PageSpec = { id: string; title?: Text; kicker?: Text; intro?: Text; explore?: boolean; rows: RowSpec[] };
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
  { type: "heatmap", label: "Heatmap", blurb: "Several questions across groups, e.g. by area.", kinds: [SO] },
  { type: "ranking", label: "Ranking", blurb: "1st, 2nd, 3rd choices, scored.", kinds: [SO] },
  { type: "map", label: "Point map", blurb: "Where submissions came from.", kinds: [GEO] },
  { type: "choropleth", label: "Area map", blurb: "Areas shaded by an answer, or by a measure.", kinds: [SO, TEXT] },
  { type: "text", label: "Text", blurb: "A heading or a note, in Markdown." },
  { type: "narrative", label: "Narrative", blurb: "Text with live numbers and cited sources." },
  { type: "references", label: "Sources", blurb: "The sources this page's narratives cite." },
  { type: "custom", label: "Custom HTML", blurb: "Your own HTML, in a sandbox." },
  { type: "image", label: "Image", blurb: "A photo you uploaded in the settings." },
  { type: "about", label: "About this data", blurb: "How many responses, as of when, what's left out." },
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
  heatmap: [["value", "Its value"], ["n", "How many answered"]],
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
  return spec.pages.flatMap((p) => p.rows.flatMap((r) =>
    r.scrolly ? [...r.scrolly.graphic, ...r.scrolly.steps.map((s) => s.text)] : r.widgets));
}

/** The spec as the server has it, and back: a scrolly row has no `widgets` there. */
export function fromServer(spec: Spec): Spec {
  return { ...spec, pages: spec.pages.map((p) => ({ ...p, rows: p.rows.map((r) => (r.scrolly ? { ...r, widgets: [] } : r)) })) };
}

export function toServer(spec: Spec): Spec {
  return {
    ...spec,
    pages: spec.pages.map((p) => ({
      ...p,
      rows: p.rows.map((r) => {
        if (!r.scrolly) return r;
        const { widgets: _, ...rest } = r;
        return rest as RowSpec;
      }),
    })),
  };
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

/** Why `w` can't become `type` without losing its question, or null. Bar, donut and
 * tiles chart the same answers, so switching between them must keep the question: a
 * donut can't show a question with several answers, and would pick another. */
export function loses(type: string, w: WidgetSpec, fields: Field[]): string | null {
  const same = ["bar", "donut", "tiles"];
  if (!same.includes(type) || !same.includes(w.type) || !w.field) return null;
  const f = fields.find((x) => x.xpath === w.field);
  const kinds = typeInfo(type).kinds;
  if (!f || !kinds || kinds.includes(f.kind)) return null;
  return f.kind === SM ? "Not for a question with several answers." : "Not for this question.";
}

/** A new widget of `type`, with sensible fields picked; `keep` carries what fits over
 * from the widget it replaces (changing a widget's type). */
export function newWidget(type: string, fields: Field[], layers: Layer[], taken: Iterable<string>,
  keep: WidgetSpec | null = null): WidgetSpec {
  const t = typeInfo(type);
  const w: WidgetSpec = { id: keep?.id ?? freshId(taken, "w"), type };
  if (keep?.title !== undefined) w.title = keep.title;
  const base = !["text", "custom", "narrative", "references", "image", "about"].includes(type);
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
    case "heatmap": {
      w.fields = keep?.fields ?? sameList(fields);
      // Columns: a single-choice question on another list (an area, a group), or the
      // first single-choice question that isn't a row.
      const rows = new Set<string>(w.fields);
      const lists = new Set(usable(fields, [SO]).filter((f) => rows.has(f.xpath)).map((f) => f.list));
      const others = usable(fields, [SO, TEXT]).filter((f) => !rows.has(f.xpath) && !f.meta);
      w.by = keep?.by ?? (others.find((f) => f.kind === SO && !lists.has(f.list)) ?? others[0])?.xpath ?? "";
      w.measure = keep?.measure && !keep.measure.field ? keep.measure : { op: "ordinal_mean" };
      break;
    }
    case "text":
      w.markdown = keep?.markdown ?? "## A heading\n\nWrite something here.";
      break;
    case "image":
      // Its key is set from the uploaded images where it's added (Editor.tsx).
      w.image = keep?.image ?? "photo";
      w.alt = keep?.alt ?? "Describe what the image shows";
      delete w.title;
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

/** Where a widget is: in a row's widgets, or a scrolly row's graphic (`graphic`) or a
 * step's text (`step`, i the step's index). */
export function locate(spec: Spec, id: string): { p: number; r: number; i: number; in: "row" | "graphic" | "step" } | null {
  for (let p = 0; p < spec.pages.length; p++)
    for (let r = 0; r < spec.pages[p].rows.length; r++) {
      const row = spec.pages[p].rows[r];
      const i = row.widgets.findIndex((w) => w.id === id);
      if (i >= 0) return { p, r, i, in: "row" };
      const g = row.scrolly?.graphic.findIndex((w) => w.id === id) ?? -1;
      if (g >= 0) return { p, r, i: g, in: "graphic" };
      const st = row.scrolly?.steps.findIndex((x) => x.text.id === id) ?? -1;
      if (st >= 0) return { p, r, i: st, in: "step" };
    }
  return null;
}

const HOLE = "\u0000hole";

function tidy(spec: Spec): Spec {
  for (const p of spec.pages) {
    for (const r of p.rows) r.widgets = r.widgets.filter((w) => w.id !== HOLE);
    p.rows = p.rows.filter((r) => r.scrolly || r.widgets.length);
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
  return !!row && !row.scrolly && row.widgets.filter((w) => w.id !== id).length < MAX_ROW;
}

export function insert(spec: Spec, w: WidgetSpec, t: Target): Spec {
  const s = structuredClone(spec);
  place(s, w, fits(s, t, null) ? t : { page: t.page, row: t.row + 1, newRow: true });
  return s;
}

export function move(spec: Spec, id: string, t: Target): Spec {
  const at = locate(spec, id);
  if (!at || at.in !== "row" || !fits(spec, t, id)) return spec;
  const s = structuredClone(spec);
  const row = s.pages[at.p].rows[at.r].widgets;
  const w = row[at.i];
  row[at.i] = { id: HOLE, type: HOLE };
  place(s, w, t);
  return tidy(s);
}

export function remove(spec: Spec, id: string): Spec {
  const at = locate(spec, id);
  if (!at || at.in === "step") return spec;
  const s = structuredClone(spec);
  if (at.in === "graphic") {
    // A graphic keeps one widget at least, and steps that showed this one show the first.
    const sc = s.pages[at.p].rows[at.r].scrolly!;
    if (sc.graphic.length < 2) return spec;
    sc.graphic.splice(at.i, 1);
    for (const st of sc.steps) if (st.show === id) { delete st.show; delete st.highlight; delete st.focus; }
  } else s.pages[at.p].rows[at.r].widgets.splice(at.i, 1);
  // A custom widget can't use what's gone.
  for (const w of widgets(s)) if (w.type === "custom" && Array.isArray(w.uses)) w.uses = w.uses.filter((u: string) => u !== id);
  return tidy(s);
}

export function replace(spec: Spec, id: string, w: WidgetSpec): Spec {
  const at = locate(spec, id);
  if (!at) return spec;
  const s = structuredClone(spec);
  const row = s.pages[at.p].rows[at.r];
  if (at.in === "graphic") {
    row.scrolly!.graphic[at.i] = w;
    for (const st of row.scrolly!.steps) if (st.show === id) st.show = w.id;
  } else if (at.in === "step") row.scrolly!.steps[at.i].text = w;
  else row.widgets[at.i] = w;
  if (w.id !== id)
    for (const x of widgets(s)) if (x.type === "custom" && Array.isArray(x.uses)) x.uses = x.uses.map((u: string) => (u === id ? w.id : u));
  return s;
}

export function duplicate(spec: Spec, id: string): { spec: Spec; id: string } {
  const at = locate(spec, id);
  if (!at || at.in === "step") return { spec, id };
  if (at.in === "graphic") {
    const sc = spec.pages[at.p].rows[at.r].scrolly!;
    if (sc.graphic.length >= MAX_GRAPHIC) return { spec, id };
    const copy = { ...structuredClone(sc.graphic[at.i]), id: freshId(widgets(spec).map((w) => w.id), "w") };
    const s = structuredClone(spec);
    s.pages[at.p].rows[at.r].scrolly!.graphic.splice(at.i + 1, 0, copy);
    return { spec: s, id: copy.id };
  }
  const copy = { ...structuredClone(spec.pages[at.p].rows[at.r].widgets[at.i]), id: freshId(widgets(spec).map((w) => w.id), "w") };
  return { spec: insert(spec, copy, { page: at.p, row: at.r, index: at.i + 1 }), id: copy.id };
}

/** Nudge a widget: left/right within its row, or up/down into the row above/below
 * (at its end), or onto a row of its own. */
export function nudge(spec: Spec, id: string, dir: "left" | "right" | "up" | "down" | "own"): Spec {
  const at = locate(spec, id);
  if (!at || at.in !== "row") return spec;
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

// -- stories (plans/story-plan.md): rows, chapters, scrolly rows and their steps ----------

export const MAX_GRAPHIC = 6, MAX_STEPS = 20;
/** Graphic widget types (spec.py GRAPHIC_TYPES), and what a step can do on each. */
export const GRAPHIC = ["kpi", "bar", "donut", "tiles", "histogram", "timeline", "matrix", "heatmap", "ranking", "map", "choropleth", "custom", "image"];
export const NAMED = ["bar", "donut", "tiles", "ranking", "matrix", "heatmap", "choropleth"];
export const RANKED = ["bar", "donut", "tiles", "ranking", "choropleth"];
export const SPANNED = ["histogram", "timeline"];
export const MAPS = ["map", "choropleth"];

/** Every id a row, page or step could clash with. */
export function anchors(spec: Spec): string[] {
  return [
    ...spec.pages.map((p) => p.id),
    ...spec.pages.flatMap((p) => p.rows.flatMap((r) => [r.id, ...(r.scrolly?.steps.map((st) => st.id) ?? [])])),
  ].filter((x): x is string => !!x);
}

/** A row's width, or its scrolly's side; null removes one. */
export function setRow(spec: Spec, page: number, row: number, patch: { width?: string | null; side?: string | null }): Spec {
  const s = structuredClone(spec);
  const r = s.pages[page].rows[row];
  if ("width" in patch) { if (patch.width && patch.width !== "wide") r.width = patch.width; else delete r.width; }
  if ("side" in patch && r.scrolly) { if (patch.side && patch.side !== "right") r.scrolly.side = patch.side; else delete r.scrolly.side; }
  return s;
}

/** A page's (a chapter's) texts and its explore switch; undefined removes one. */
export function setPage(spec: Spec, page: number, patch: Partial<Pick<PageSpec, "title" | "kicker" | "intro" | "explore">>): Spec {
  const s = structuredClone(spec);
  const p = s.pages[page] as Record<string, unknown>;
  for (const [k, v] of Object.entries(patch)) if (v === undefined || v === false || v === "") delete p[k]; else p[k] = v;
  return s;
}

/** A story's cover settings (`story`); undefined removes one, and the defaults aren't stored. */
export function setStory(spec: Spec, patch: Record<string, unknown>): Spec {
  const s = structuredClone(spec);
  const story: Record<string, unknown> = { ...(s.story ?? {}) };
  for (const [k, v] of Object.entries(patch)) if (v === undefined || v === "") delete story[k]; else story[k] = v;
  if (story.toc === true) delete story.toc;
  if (story.progress === true) delete story.progress;
  if (Object.keys(story).length) s.story = story; else delete s.story;
  return s;
}

export function setFormat(spec: Spec, format: "dashboard" | "story"): Spec {
  const s = structuredClone(spec);
  if (format === "story") s.format = "story"; else delete s.format;
  return s;
}

/** A new scrolly row before row `row`: the graphic `first` and one step. */
export function addScrolly(spec: Spec, page: number, row: number, first: WidgetSpec): { spec: Spec; id: string } {
  const s = structuredClone(spec);
  const taken = [...anchors(spec), ...widgets(spec).map((w) => w.id), first.id];
  const id = freshId(taken, "scrolly");
  const step = freshId([...taken, id], "step");
  const text = freshId([...taken, id, step], "t");
  s.pages[page].rows.splice(row, 0, {
    id, widgets: [],
    scrolly: { graphic: [first], steps: [{ id: step, text: { id: text, type: "text", markdown: "What this shows." } }] },
  });
  return { spec: s, id };
}

export function findScrolly(spec: Spec, rowId: string): { p: number; r: number; sc: ScrollySpec } | null {
  for (let p = 0; p < spec.pages.length; p++)
    for (let r = 0; r < spec.pages[p].rows.length; r++) {
      const row = spec.pages[p].rows[r];
      if (row.scrolly && row.id === rowId) return { p, r, sc: row.scrolly };
    }
  return null;
}

export function findStep(spec: Spec, stepId: string): { p: number; r: number; i: number; step: StepSpec; sc: ScrollySpec } | null {
  for (let p = 0; p < spec.pages.length; p++)
    for (let r = 0; r < spec.pages[p].rows.length; r++) {
      const sc = spec.pages[p].rows[r].scrolly;
      const i = sc?.steps.findIndex((x) => x.id === stepId) ?? -1;
      if (sc && i >= 0) return { p, r, i, step: sc.steps[i], sc };
    }
  return null;
}

/** The graphic widget a step shows: its own `show`, else the step before's, else the first. */
export function shownBy(sc: ScrollySpec, i: number): WidgetSpec {
  for (let k = i; k >= 0; k--) {
    const g = sc.steps[k].show && sc.graphic.find((w) => w.id === sc.steps[k].show);
    if (g) return g;
  }
  return sc.graphic[0];
}

export function addGraphic(spec: Spec, rowId: string, w: WidgetSpec): Spec {
  const at = findScrolly(spec, rowId);
  if (!at || at.sc.graphic.length >= MAX_GRAPHIC) return spec;
  const s = structuredClone(spec);
  s.pages[at.p].rows[at.r].scrolly!.graphic.push(w);
  return s;
}

/** Move a graphic widget up or down its list (the first is what the first step shows). */
export function moveGraphic(spec: Spec, id: string, delta: number): Spec {
  const at = locate(spec, id);
  if (!at || at.in !== "graphic") return spec;
  const to = at.i + delta;
  if (to < 0 || to >= spec.pages[at.p].rows[at.r].scrolly!.graphic.length) return spec;
  const s = structuredClone(spec);
  const list = s.pages[at.p].rows[at.r].scrolly!.graphic;
  list.splice(to, 0, ...list.splice(at.i, 1));
  return s;
}

/** A new step after step `after` (or at the end); it shows what the one before shows. */
export function addStep(spec: Spec, rowId: string, after?: string): { spec: Spec; id: string } {
  const at = findScrolly(spec, rowId);
  if (!at || at.sc.steps.length >= MAX_STEPS) return { spec, id: "" };
  const taken = [...anchors(spec), ...widgets(spec).map((w) => w.id)];
  const id = freshId(taken, "step");
  const text = freshId([...taken, id], "t");
  const s = structuredClone(spec);
  const steps = s.pages[at.p].rows[at.r].scrolly!.steps;
  const k = after ? steps.findIndex((x) => x.id === after) : -1;
  steps.splice(k >= 0 ? k + 1 : steps.length, 0, { id, text: { id: text, type: "text", markdown: "The next point." } });
  return { spec: s, id };
}

export function duplicateStep(spec: Spec, stepId: string): { spec: Spec; id: string } {
  const at = findStep(spec, stepId);
  if (!at || at.sc.steps.length >= MAX_STEPS) return { spec, id: stepId };
  const taken = [...anchors(spec), ...widgets(spec).map((w) => w.id)];
  const id = freshId(taken, "step");
  const copy: StepSpec = { ...structuredClone(at.step), id, text: { ...structuredClone(at.step.text), id: freshId([...taken, id], "t") } };
  const s = structuredClone(spec);
  s.pages[at.p].rows[at.r].scrolly!.steps.splice(at.i + 1, 0, copy);
  return { spec: s, id };
}

export function moveStep(spec: Spec, stepId: string, delta: number): Spec {
  const at = findStep(spec, stepId);
  if (!at) return spec;
  const to = at.i + delta;
  if (to < 0 || to >= at.sc.steps.length) return spec;
  const s = structuredClone(spec);
  const steps = s.pages[at.p].rows[at.r].scrolly!.steps;
  steps.splice(to, 0, ...steps.splice(at.i, 1));
  return s;
}

/** Remove a step; the last one goes with its whole scrolly row. */
export function removeStep(spec: Spec, stepId: string): Spec {
  const at = findStep(spec, stepId);
  if (!at) return spec;
  const s = structuredClone(spec);
  const rows = s.pages[at.p].rows;
  if (at.sc.steps.length < 2) rows.splice(at.r, 1);
  else rows[at.r].scrolly!.steps.splice(at.i, 1);
  return s;
}

/** Change a step's show, highlight, focus or alt; undefined removes one. */
export function updateStep(spec: Spec, stepId: string, patch: Partial<Omit<StepSpec, "id" | "text">>): Spec {
  const at = findStep(spec, stepId);
  if (!at) return spec;
  const s = structuredClone(spec);
  const step = s.pages[at.p].rows[at.r].scrolly!.steps[at.i] as Record<string, unknown>;
  for (const [k, v] of Object.entries(patch)) if (v === undefined) delete step[k]; else step[k] = v;
  return s;
}
