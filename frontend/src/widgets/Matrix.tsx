// A Likert block: one 100% bar per question, segments in scale order with 2px gaps,
// shaded on the ordinal ramp (or two arms around a neutral middle), a legend above,
// and the percentage inside a segment only when it fits.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { num, pct } from "../format";
import type { MatrixPayload } from "../types";
import { diverging, onFill, ordinal } from "./colors";

export function Matrix({ w }: { w: MatrixPayload }) {
  const tip = useTooltip();
  const k = w.scale.length;
  const color = (i: number) => (w.diverging ? diverging(i, k) : ordinal(i, k));
  return (
    <Figure title={w.title} note={w.note}
      table={{ head: ["Question", ...w.scale.map((c) => c.label), "n"],
        rows: w.rows.map((r) => [r.label, ...r.segments.map((s) => s.pct), r.n]) }}
      details={<dl><dt>Percentages</dt><dd>Of the respondents who answered each question.</dd></dl>}>
      <div className="legend">
        {w.scale.map((c, i) => <span key={c.name}><span className="key" style={{ background: color(i) }} />{c.label}</span>)}
      </div>
      <div className="matrix">
        {w.rows.map((r) => (
          <div className="matrix-row" key={r.field}>
            <div className="bar-label">{r.label} <span className="count">({num(r.n)})</span></div>
            <div className="stack100">
              {r.segments.map((s, i) => (s.pct ?? 0) > 0 && (
                <div key={s.name} className="seg mark" style={{ width: `${s.pct}%`, background: color(i), color: onFill(color(i)) }}
                  {...tipTarget(tip, s.count === null ? "hidden" : `${pct(s.pct)} (${num(s.count)})`, `${r.label} · ${s.label}`, color(i))}>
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
