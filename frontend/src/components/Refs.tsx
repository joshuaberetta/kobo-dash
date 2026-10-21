// Reference markers (secondary-evidence-plan.md, "Triangulation"): a source's figure
// beside the chart's own, with its citation number. Co-location only: no verdict.
import { useMarks } from "../cross";
import { num, pct } from "../format";
import type { RefMark } from "../types";

export function refValue(r: RefMark): string {
  if (r.value === null || r.value === undefined) return "—";
  if (r.unit === "pct") return pct(r.value);
  const unit = r.unit && !["count", "other", "ratio"].includes(r.unit) ? ` ${r.unit.replace(/^currency:/, "")}` : "";
  return `${num(r.value)}${unit}`;
}

export function Cite({ r }: { r: RefMark }) {
  return <sup className="cite"><a href={`#source-${r.n}`} title={r.claim ?? r.finding}>{r.n}</a></sup>;
}

/** The markers under a chart: "◆ OCHA 2026: 68.0% (Piped water)¹". */
export function RefNotes({ refs, choices }: { refs?: RefMark[]; choices?: Map<string, string> }) {
  const marks = useMarks();
  const shown = (refs ?? []).filter((r) => !r.missing);
  if (!shown.length) return null;
  return (
    <ul className="ref-notes" aria-label="Figures from other sources">
      {shown.map((r) => (
        <li key={`${r.finding}-${r.choice ?? ""}`}
          className={`${r.citable === false ? "archived" : ""}${marks.referenced(r.finding)}`.trim() || undefined}>
          <span className="ref-mark" aria-hidden="true">◆</span>
          {r.label}: <b>{refValue(r)}</b>
          {r.choice && choices?.get(r.choice) ? ` (${choices.get(r.choice)})` : ""}
          <Cite r={r} />
        </li>
      ))}
    </ul>
  );
}
