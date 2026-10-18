import { Figure, nLine } from "../components/Figure";
import { num } from "../format";
import type { KpiPayload } from "../types";
import { useChanged } from "./useChanged";

const MEASURE: Record<string, string> = {
  count: "Count", pct_of_respondents: "Share of respondents who answered (%)",
  mean: "Mean", median: "Median", sum: "Sum", min: "Lowest", max: "Highest", distinct: "Distinct answers",
};

export function Kpi({ w, hero }: { w: KpiPayload; hero: boolean }) {
  const flash = useChanged(w.value);
  const shown = w.suppressed ? "—" : w.measure === "pct_of_respondents" && typeof w.value === "number"
    ? `${num(w.value, 1)}%` : num(w.value, 1);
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
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
