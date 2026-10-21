// One KPI-style tile per answer: its count big, its share under it, with a thin meter.
// The same numbers as a bar chart (engine.bar), for a few categories that matter on
// their own, e.g. validation status. No answer ("missing") reads as muted.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { useCross, useMarks } from "../cross";
import { refValue, RefNotes } from "../components/Refs";
import { num, pct } from "../format";
import { categoryTip, tipCells, tipHead } from "../tips";
import type { BarPayload } from "../types";
import { useChanged } from "./useChanged";

export function Tiles({ w }: { w: BarPayload }) {
  const flash = useChanged(w.categories.map((c) => c.count));
  const cross = useCross(w.cross, w.title);
  const marks = useMarks();
  const tip = useTooltip();
  if (w.suppressed) return <Figure title={w.title} subtitle={w.subtitle} note={w.note}><div className="empty">Too few answers to show.</div></Figure>;
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Answer", "Count", "%", ...tipHead(w.tooltip)],
        rows: w.categories.map((c) => [c.label, c.count, c.pct, ...tipCells(w.tooltip, c)]) }}>
      <div className="tiles">
        {w.categories.map((c) => (
          <div key={c.name} className={`tile${c.missing ? " missing" : ""}${cross ? ` ${cross.state(c.name)}` : ""}${marks.named(c.name)}`}
            {...(w.tooltip ? tipTarget(tip, categoryTip(w, c, c.suppressed ? "hidden" : `${pct(c.pct)} (${num(c.count)})`)) : {})}
            {...(cross ? cross.props(c.name, c.label) : {})}>
            <div className="tile-label">{c.label}</div>
            <div className={`tile-value${flash ? " changed" : ""}`}>{c.count === null ? "—" : num(c.count)}</div>
            <div className="tile-meter" aria-hidden="true"><span style={{ width: `${c.pct ?? 0}%` }} /></div>
            <div className="tile-pct">{c.suppressed ? "hidden" : pct(c.pct)}</div>
            {(w.reference ?? []).filter((r) => r.choice === c.name && !r.missing).map((r) => (
              <div key={r.finding} className="tile-ref">◆ {r.label}: {refValue(r)}<sup className="cite">{r.n}</sup></div>
            ))}
          </div>
        ))}
      </div>
      {w.more ? <div className="more-note">{w.more} more not shown</div> : null}
      <RefNotes refs={w.reference} choices={new Map(w.categories.map((c) => [c.name, c.label]))} />
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
