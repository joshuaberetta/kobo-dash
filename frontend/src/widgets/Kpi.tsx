import { Figure, nLine } from "../components/Figure";
import { RefNotes } from "../components/Refs";
import { num } from "../format";
import type { KpiPayload } from "../types";
import { useChanged } from "./useChanged";

const MEASURE: Record<string, string> = {
  count: "Count", pct_of_respondents: "Share of respondents who answered (%)",
  mean: "Mean", median: "Median", sum: "Sum", min: "Lowest", max: "Highest", distinct: "Distinct answers",
  pct_of_answers: "Share of all answers (%)", mode: "Most common answer", ordinal_mean: "Average level",
  ratio: "Ratio of totals",
};

export function Kpi({ w, hero }: { w: KpiPayload; hero: boolean }) {
  const flash = useChanged(w.value);
  const percent = w.measure === "pct_of_respondents" || w.measure === "pct_of_answers" || !!w.percent;
  const fmt = (v: number | string | null) => (percent && typeof v === "number" ? `${num(v, 1)}%` : num(v, w.measure === "ratio" ? 2 : 1));
  const shown = w.suppressed ? "—" : fmt(w.value);
  const progress = w.target && typeof w.value === "number" && !w.suppressed ? w.value / w.target : null;
  const sub = w.measure === "ordinal_mean" && w.nearest ? `≈ ${w.nearest}, on a scale of 1–${w.levels}`
    : w.measure === "mode" && w.mode_count ? `${num(w.mode_count)} gave it` : undefined;
  return (
    <Figure
      title={w.title ?? MEASURE[w.measure]}
      subtitle={w.subtitle} note={w.note}
      table={{ head: ["Measure", "Value", "n"], rows: [[MEASURE[w.measure] ?? w.measure, w.value ?? null, w.n ?? null],
        ...(w.target ? [["Target", w.target, null] as (string | number | null)[]] : [])] }}
      details={<dl><dt>Measure</dt><dd>{MEASURE[w.measure] ?? w.measure}</dd>
        <dt>Based on</dt><dd>{w.n} {w.denominator?.kind}</dd>
        {w.suppressed && <><dt>Hidden</dt><dd>Fewer answers than this dashboard's minimum group size.</dd></>}</dl>}
    >
      <div className={`kpi-value${hero ? " hero" : ""}${flash ? " changed" : ""}`}>{shown}</div>
      {progress !== null && (
        <div className="kpi-target">
          <div className="tile-meter" role="meter" aria-valuemin={0} aria-valuemax={w.target} aria-valuenow={w.value as number}
            aria-label="Progress towards the target"><span style={{ width: `${Math.min(100, progress * 100)}%` }} /></div>
          <span>{Math.round(progress * 100)}% of the target, {fmt(w.target!)}</span>
        </div>
      )}
      <RefNotes refs={w.reference} />
      {nLine(w.n, w.denominator, sub)}
    </Figure>
  );
}
