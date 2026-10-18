import { Figure, nLine } from "../components/Figure";
import { num } from "../format";
import type { KpiPayload } from "../types";
import { useChanged } from "./useChanged";

const MEASURE: Record<string, string> = {
  count: "Count", pct_of_respondents: "Share of respondents who answered (%)",
  mean: "Mean", median: "Median", sum: "Sum", min: "Lowest", max: "Highest", distinct: "Distinct answers",
  pct_of_answers: "Share of all answers (%)", mode: "Most common answer", ordinal_mean: "Average level",
};

export function Kpi({ w, hero }: { w: KpiPayload; hero: boolean }) {
  const flash = useChanged(w.value);
  const percent = w.measure === "pct_of_respondents" || w.measure === "pct_of_answers";
  const shown = w.suppressed ? "—" : percent && typeof w.value === "number" ? `${num(w.value, 1)}%` : num(w.value, 1);
  const sub = w.measure === "ordinal_mean" && w.nearest ? `≈ ${w.nearest}, on a scale of 1–${w.levels}`
    : w.measure === "mode" && w.mode_count ? `${num(w.mode_count)} gave it` : undefined;
  return (
    <Figure
      title={w.title ?? MEASURE[w.measure]}
      note={w.note}
      table={{ head: ["Measure", "Value", "n"], rows: [[MEASURE[w.measure] ?? w.measure, w.value ?? null, w.n ?? null]] }}
      details={<dl><dt>Measure</dt><dd>{MEASURE[w.measure] ?? w.measure}</dd>
        <dt>Based on</dt><dd>{w.n} {w.denominator?.kind}</dd>
        {w.suppressed && <><dt>Hidden</dt><dd>Fewer answers than this dashboard's minimum group size.</dd></>}</dl>}
    >
      <div className={`kpi-value${hero ? " hero" : ""}${flash ? " changed" : ""}`}>{shown}</div>
      {nLine(w.n, w.denominator, sub)}
    </Figure>
  );
}
