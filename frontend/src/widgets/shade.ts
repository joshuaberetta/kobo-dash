// Colours for a measure (plans/shading-plan.md), shared by a shaded choropleth and a
// heatmap: 5 equal classes of the ordinal ramp. An ordinal mean is placed on its own
// scale (level 1 to its last), so a colour is the same level on every view and filter;
// other measures run from 0 (or the lowest value, when one is negative) to the highest.
import { num, pct } from "../format";
import type { Shade } from "../types";

export const CLASSES = [1, 2, 3, 4, 5];

/** The class 1-5 of a value between lo and hi. */
export function classOf(v: number, lo: number, hi: number): number {
  if (hi <= lo) return 5;
  return Math.min(5, Math.max(1, 1 + Math.floor(((v - lo) / (hi - lo)) * 5 - 1e-9)));
}

/** The range a measure's colours span: its scale, or 0 (or below) to the highest. */
export function rangeOf(values: (number | null | undefined)[], levels?: number): [number, number] {
  if (levels) return [1, Math.max(levels, 1)];
  const got = values.filter((v): v is number => typeof v === "number");
  return [Math.min(0, ...got), Math.max(1e-9, ...got)];
}

export function fill(v: number | null | undefined, lo: number, hi: number): string {
  return v === null || v === undefined ? "var(--nodata)" : `var(--ord-${classOf(v, lo, hi)})`;
}

/** A measure's value as text: a share with %, an ordinal mean to 2 places. */
export function shadeText(v: number | null | undefined, shade: Shade): string {
  if (v === null || v === undefined) return "—";
  return shade.percent ? pct(v) : num(v, 2);
}

const OPS: Record<string, string> = {
  ordinal_mean: "the mean level",
  mean: "the mean",
  median: "the median",
  sum: "the sum",
  min: "the lowest value",
  max: "the highest value",
  distinct: "the number of different answers",
  count: "the number of answers",
  pct_of_respondents: "the share of respondents",
  pct_of_answers: "the share of answers",
  ratio: "the ratio",
};

/** What a measure is, in words, for a Details tab. */
export function opWords(op: string): string {
  return OPS[op] ?? op;
}
