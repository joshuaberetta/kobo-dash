// Payloads from kobo-dash's views.page / engine.py.
import type { Theme } from "./house";

/** A chart's tooltip, as the spec sets it (engine._tooltip; tips.ts lays it out). */
export type TooltipSpec = {
  show?: string[];
  labels?: Record<string, string>;
  extra?: { id: string; label: string; decimals: number; percent: boolean }[];
  caption?: string;
  off?: boolean;
};

/** A mark's extra tooltip values, by extra id; tip_hidden: hidden by min_n. */
export type Tipped = { tip?: Record<string, number | string | null>; tip_hidden?: string[] };

export type Denominator = { kind: "respondents" | "submissions" | "answers"; value: number };

/** A reference marker (narrative.marker): a cited finding's figure beside ours. */
export type RefMark = {
  finding: string;
  n: number;
  choice?: string | null;
  label?: string;
  value?: number | null;
  unit?: string | null;
  claim?: string | null;
  area?: string | null;
  citable?: boolean;
  missing?: boolean;
};

type Common = {
  id: string;
  reference?: RefMark[];
  /** The field a click on this widget cross-filters by (cross.tsx). */
  cross?: string;
  title?: string | null;
  subtitle?: string;
  note?: string;
  n?: number;
  denominator?: Denominator;
  suppressed?: boolean;
  tooltip?: TooltipSpec;
  /** Filters that don't reach this widget's dataset (engine.compute). */
  not_filtered?: string[];
};

export type Category = Tipped & {
  name: string;
  label: string;
  slot?: number;
  count: number | null;
  pct: number | null;
  suppressed?: boolean;
  not_in_form?: boolean;
  missing?: boolean;
  segments?: (Tipped & { name: string; count: number | null; pct: number | null; suppressed?: boolean })[];
};

export type Series = { name: string; label: string; n: number; slot?: number };

export type BarPayload = Common & {
  type: "bar" | "donut" | "tiles";
  categories: Category[];
  more?: number;
  other?: number | null;
  missing?: number;
  series?: Series[];
  more_series?: number;
  options?: { label?: "count" | "pct" | "pct_count"; stack?: boolean };
  levels?: number;
};

export type MatrixPayload = Common & {
  type: "matrix";
  scale: { name: string; label: string }[];
  diverging: boolean;
  rows: { field: string; label: string; n: number; not_on_scale: number;
    segments: (Tipped & { name: string; label: string; count: number | null; pct: number | null; suppressed?: boolean })[] }[];
};

export type RankingPayload = Common & {
  type: "ranking";
  items: { name: string; label: string; score: number; first: number }[];
  weights: number[];
  more: number;
};

export type MapPayload = Common & {
  type: "map";
  points: (Tipped & { lat: number; lon: number; count: number })[];
  bounds: { south: number; west: number; north: number; east: number } | null;
  precision: number;
  invalid: number;
  hidden: number;
  boundary?: string | null;
  basemap?: boolean;
};

/** How a measure colours a map or a heatmap (engine._shade, widgets/shade.ts). */
export type Shade = { op: string; percent: boolean; scale?: { name: string; label: string }[] };

export type ChoroplethPayload = Common & {
  type: "choropleth";
  areas: (Tipped & { code: string; label: string; count: number | null; pct: number | null; suppressed?: boolean;
    /** Shaded by a measure: its value over the area's submissions, and how many answered. */
    value?: number | null; answered?: number | null; nearest?: string })[];
  boundary: string;
  basemap?: boolean;
  measure: "count" | "pct" | "value";
  shade?: Shade;
  missing?: number;
};

export type HeatCell = Tipped & { name: string; value: number | null; n: number | null; nearest?: string;
  suppressed?: boolean };

export type HeatmapPayload = Common & {
  type: "heatmap";
  columns: { name: string; label: string; n: number | null; suppressed?: boolean }[];
  rows: { field: string; label: string; n: number; cells: HeatCell[]; total?: HeatCell;
    scale?: { name: string; label: string }[] }[];
  shade: Shade;
  total?: { n: number };
  more: number;
  missing?: number;
};

export type CustomPayload = { id: string; type: "custom"; title?: string | null; height: number;
  uses: string[]; frame: string; data: Record<string, unknown> };

export type KpiPayload = Common & {
  type: "kpi";
  measure: string;
  value: number | string | null;
  nearest?: string;
  levels?: number;
  mode_count?: number;
  percent?: boolean;
  target?: number;
};

export type Bin = Tipped & { from: number; to: number; count: number | null; pct: number | null;
  suppressed?: boolean };

export type HistogramPayload = Common & {
  type: "histogram";
  bins: Bin[];
  stats?: { min: number; max: number; mean: number; median: number };
  not_numeric?: number;
};

export type Point = Tipped & { start: string; count: number | null; cumulative?: number;
  suppressed?: boolean };

export type TimelinePayload = Common & {
  type: "timeline";
  period: "day" | "week" | "month";
  points: Point[];
  undated?: number;
};

export type TablePayload = Common & {
  type: "table";
  columns: { field: string; label: string }[];
  rows: (string | number | null)[][];
  total: number;
  page: number;
  page_size: number;
};

/** An uploaded image (views._image adds where it is, or that it's missing). */
export type ImagePayload = { id: string; type: "image"; image: string; alt: string; caption?: string; credit?: string;
  src?: string; width?: number; height?: number; missing?: boolean };

/** Where the numbers come from (engine.about). */
export type AboutPayload = { id: string; type: "about"; title?: string | null; n: number; total: number; base: string[];
  min_n: number | null; calculated: { label: string; what: string }[]; as_of: string | null; refresh_seconds: number };

export type TextPayload = { id: string; type: "text"; markdown: string;
  style?: "lede" | "callout" | "caveat" | "quote" };

/** A scrolly row (views._scrolly): its graphic widgets, and each step's text, the
 * graphic widget it shows, and what that marks (worked out on the server). */
export type Span = { from: number | string; to: number | string };
/** Where a map step looks: areas of its layer, a box ([west, south, east, north]), or the map's own fit. */
export type Focus = "all" | { areas: string[] } | { bounds: [number, number, number, number] };
/** A step's text is plain or a narrative; `reference`, a source's figure it points at. */
export type StepPayload = { id: string; show: string; text: TextPayload | NarrativePayload; marks?: string[]; span?: Span;
  focus?: Focus; reference?: string; alt: string };
export type ScrollyPayload = { id: string; type: "scrolly"; side: "left" | "right"; graphic: Widget[]; steps: StepPayload[] };

/** A placeholder's value (narrative.py `available`). */
export type NarrativeValue = {
  value: number | string | null;
  kind: "pct" | "count" | "number" | "label" | "date";
  n?: number | null;
  widget?: string;
  /** The widget's title, when it has one. */
  title?: string;
  label?: string;
  missing?: boolean;
  suppressed?: boolean;
};

/** A cited finding (narrative.citation): numbered in order of first use on the page. */
export type Citation = {
  key: string;
  n: number;
  missing?: boolean;
  claim?: string | null;
  quote?: string;
  locator?: string | null;
  citable?: boolean;
  source?: { key: string; kind: string; title: string; org: string; published?: string | null;
    url: string; accessed: string };
};

export type NarrativePayload = {
  id: string;
  type: "narrative";
  title?: string | null;
  kind: "primary" | "secondary" | "synthesis" | "assessment";
  verdict?: "consistent" | "partly" | "differs" | "gap" | null;
  body: string;
  values: Record<string, NarrativeValue>;
  cites: string[];
  citations: Citation[];
  describes: "all";
  /** Owner views: a draft, with its publication state. Viewers: false. */
  draft?: boolean;
  publication?: { state: "draft" | "published" | "changed"; published_at?: string;
    review?: { needs_review: boolean; reasons: string[] } };
  published_at?: string;
  /** Viewers: the published text needs review, so it carries when it was written. */
  review?: { published_at: string; responses_then: number | null; responses_now: number | null };
  responses?: number;
  /** False when a references block on the page lists the sources instead. */
  sources_below?: boolean;
};

/** A references block (views._cite): the page's cited sources, with their findings. */
export type ReferencesPayload = {
  id: string;
  type: "references";
  title?: string | null;
  sources: { source: NonNullable<Citation["source"]>;
    findings: { n: number; key: string; claim?: string | null; quote?: string; locator?: string | null; citable?: boolean }[] }[];
};

export type Widget =
  | ScrollyPayload
  | ImagePayload
  | AboutPayload
  | MatrixPayload
  | RankingPayload
  | MapPayload
  | ChoroplethPayload
  | HeatmapPayload
  | CustomPayload
  | BarPayload
  | KpiPayload
  | HistogramPayload
  | TimelinePayload
  | TablePayload
  | TextPayload
  | NarrativePayload
  | ReferencesPayload;

export type Filter = {
  id: string;
  kind: "select" | "date_range" | "number_range";
  field: string;
  label: string;
  choices?: { name: string; label: string }[];
};

/** A page of a dashboard, or a chapter of a story (views._page_meta). */
export type PageMeta = { id: string; title?: string | null; kicker?: string; intro?: string; explore?: boolean };

/** A row's anchor and width (a story's; a dashboard ignores them). */
export type RowOptions = { id?: string; width?: "column" | "wide" | "full" };

type Around = {
  format?: "dashboard" | "story";
  title: string;
  language: string | null;
  languages: (string | null)[];
  pages: PageMeta[];
  filters: Filter[];
  data_version: number;
  spec_revision: number;
  narrative_version?: number;
  as_of: string | null;
  status: string;
  theme?: Theme;
  cross_filter?: boolean;
  owner?: string | null;
  logo?: string | null;
  basemap?: Basemap | null;
};

export type PagePayload = Around & {
  page: string;
  rows: Widget[][];
  row_options?: RowOptions[];
};

export type Chapter = PageMeta & { rows: Widget[][]; row_options: RowOptions[] };

export type StoryPayload = Around & {
  story: {
    cover: { src?: string; width?: number; height?: number; missing?: boolean; alt: string } | null;
    dek: string | null; byline: string | null; date: string | null; toc: boolean; progress: boolean;
  };
  chapters: Chapter[];
};

export type Basemap = { url: string; attribution: string; attribution_url: string; max_zoom: number };

export type FilterValues = Record<string, unknown>;
