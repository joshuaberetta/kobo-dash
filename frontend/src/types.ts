// Payloads from kobo-dash's views.page / engine.py.

export type Denominator = { kind: "respondents" | "submissions" | "answers"; value: number };

type Common = {
  id: string;
  title?: string | null;
  note?: string;
  n?: number;
  denominator?: Denominator;
  suppressed?: boolean;
};

export type Category = {
  name: string;
  label: string;
  slot?: number;
  count: number | null;
  pct: number | null;
  suppressed?: boolean;
  not_in_form?: boolean;
  segments?: { name: string; count: number | null; pct: number | null; suppressed?: boolean }[];
};

export type Series = { name: string; label: string; n: number; slot?: number };

export type BarPayload = Common & {
  type: "bar" | "donut";
  categories: Category[];
  more?: number;
  other?: number | null;
  missing?: number;
  series?: Series[];
  more_series?: number;
  options?: { label?: "count" | "pct" | "pct_count"; stack?: boolean };
};

export type KpiPayload = Common & {
  type: "kpi";
  measure: string;
  value: number | string | null;
};

export type Bin = { from: number; to: number; count: number | null; pct: number | null;
  suppressed?: boolean };

export type HistogramPayload = Common & {
  type: "histogram";
  bins: Bin[];
  stats?: { min: number; max: number; mean: number; median: number };
  not_numeric?: number;
};

export type Point = { start: string; count: number | null; cumulative?: number;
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

export type TextPayload = { id: string; type: "text"; markdown: string };

export type Widget =
  | BarPayload
  | KpiPayload
  | HistogramPayload
  | TimelinePayload
  | TablePayload
  | TextPayload;

export type Filter = {
  id: string;
  kind: "select" | "date_range" | "number_range";
  field: string;
  label: string;
  choices?: { name: string; label: string }[];
};

export type PagePayload = {
  title: string;
  language: string | null;
  languages: (string | null)[];
  pages: { id: string; title?: string | null }[];
  page: string;
  filters: Filter[];
  rows: Widget[][];
  data_version: number;
  spec_revision: number;
  as_of: string | null;
  status: string;
  theme?: { preset?: string; accent?: string };
  owner?: string | null;
  logo?: string | null;
};

export type FilterValues = Record<string, unknown>;
