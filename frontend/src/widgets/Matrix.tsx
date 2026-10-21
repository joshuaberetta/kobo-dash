// A Likert block: one 100% bar per question, segments in scale order with 2px gaps,
// shaded on the ordinal ramp (or two arms around a neutral middle), a legend above,
// and the percentage inside a segment only when it fits.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { useMarks } from "../cross";
import { num, pct } from "../format";
import { tipCells, tipFor, tipHead, who } from "../tips";
import type { MatrixPayload } from "../types";
import { diverging, onFill, ordinal } from "./colors";

export function Matrix({ w }: { w: MatrixPayload }) {
  const tip = useTooltip();
  const marks = useMarks();
  const k = w.scale.length;
  const color = (i: number) => (w.diverging ? diverging(i, k) : ordinal(i, k));
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Question", ...w.scale.map((c) => c.label), "n", ...w.scale.flatMap((c) => tipHead(w.tooltip, `${c.label}: `))],
        rows: w.rows.map((r) => [r.label, ...r.segments.map((s) => s.pct), r.n, ...r.segments.flatMap((s) => tipCells(w.tooltip, s))]) }}
      details={<dl><dt>Percentages</dt><dd>Of the respondents who answered each question.</dd></dl>}>
      <div className="legend">
        {w.scale.map((c, i) => <span key={c.name}><span className="key" style={{ background: color(i) }} />{c.label}</span>)}
      </div>
      <div className="matrix">
        {w.rows.map((r) => (
          <div className={`matrix-row${marks.named(r.field)}`} key={r.field}>
            <div className="bar-label">{r.label} <span className="count">({num(r.n)})</span></div>
            <div className="stack100">
              {r.segments.map((s, i) => (s.pct ?? 0) > 0 && (
                <div key={s.name} className="seg mark" style={{ width: `${s.pct}%`, background: color(i), color: onFill(color(i)) }}
                  {...tipTarget(tip, tipFor(w.tooltip, {
                    usual: { value: s.count === null ? "hidden" : `${pct(s.pct)} (${num(s.count)})`, label: `${r.label} · ${s.label}`, color: color(i) },
                    heading: `${r.label} · ${s.label}`, color: color(i), mark: s,
                    rows: {
                      value: { value: s.count === null ? "hidden" : `${pct(s.pct)} (${num(s.count)})`, label: "" },
                      count: { value: s.count === null ? "hidden" : num(s.count), label: who(w.denominator) },
                      pct: { value: s.count === null ? "hidden" : pct(s.pct), label: "of those who answered" },
                      base: { value: num(r.n), label: "answered" },
                    },
                  }))}>
                  {(s.pct ?? 0) >= 12 && <span className="seg-label">{Math.round(s.pct ?? 0)}%</span>}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
