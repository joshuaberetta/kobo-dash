// A mark's tooltip from the spec's `tooltip` (plans/tooltips-plan.md). Each widget
// passes its usual line and its built-in rows by name; the spec picks and orders them,
// renames them, and adds the extra values the engine worked out for the mark. Without
// a spec, the usual line alone, as before.
import type { TipContent, TipRow } from "./components/Tooltip";
import { num, pct } from "./format";
import type { BarPayload, Category, Denominator, Tipped, TooltipSpec } from "./types";

type Extra = NonNullable<TooltipSpec["extra"]>[number];

export function extraValue(x: Extra, mark: Tipped | undefined): string {
  if (mark?.tip_hidden?.includes(x.id)) return "hidden";
  const v = mark?.tip?.[x.id];
  if (v === null || v === undefined) return "—";
  if (typeof v === "string") return v;
  return `${num(v, x.decimals)}${x.percent ? "%" : ""}`;
}

export function tipFor(
  spec: TooltipSpec | undefined,
  o: { usual: TipRow; heading: string; color?: string; rows?: Record<string, TipRow>; mark?: Tipped },
): TipContent {
  if (!spec) return { rows: [o.usual] };
  const extras = (spec.extra ?? []).map((x) => ({ value: extraValue(x, o.mark), label: x.label }));
  const base = { caption: spec.caption, off: spec.off };
  if (!spec.show) return { ...base, rows: [o.usual, ...extras] };
  const named = spec.show.flatMap((n) => {
    const r = o.rows?.[n];
    return r ? [{ ...r, label: spec.labels?.[n] ?? r.label }] : [];
  });
  return { ...base, heading: o.heading, color: o.color, rows: [...named, ...extras] };
}

/** The extras as table-view columns: tooltips never gate a value. */
export function tipHead(spec: TooltipSpec | undefined, prefix = ""): string[] {
  return (spec?.extra ?? []).map((x) => `${prefix}${x.label}${x.percent ? " (%)" : ""}`);
}

export function tipCells(spec: TooltipSpec | undefined, mark: Tipped | undefined): (string | number | null)[] {
  return (spec?.extra ?? []).map((x) => (mark?.tip_hidden?.includes(x.id) ? "hidden" : mark?.tip?.[x.id] ?? null));
}

const WHO = { respondents: "respondents", submissions: "submissions", answers: "answers" };

/** The count row's label: who was counted. */
export function who(d: Denominator | undefined): string {
  return d ? WHO[d.kind] : "responses";
}

/** A bar's, donut slice's or tile's tooltip; `value` is its usual value text. */
export function categoryTip(w: BarPayload, c: Category, value: string, color?: string): TipContent {
  const shown = (s: string) => (c.count === null ? "hidden" : s);
  return tipFor(w.tooltip, {
    usual: { value, label: c.label, color }, heading: c.label, color, mark: c,
    rows: {
      value: { value, label: "" },
      count: { value: shown(num(c.count)), label: who(w.denominator) },
      pct: { value: shown(pct(c.pct)), label: "of those who answered" },
      base: { value: num(w.n), label: "answered" },
    },
  });
}
