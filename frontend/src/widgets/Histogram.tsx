// Columns over value bins: <= 24px wide with a 2px surface gap, 4px rounded tops,
// hairline grid, value on hover and in the table.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { useMarks } from "../cross";
import { num, pct } from "../format";
import { tipCells, tipFor, tipHead, who } from "../tips";
import type { HistogramPayload } from "../types";
import { niceTicks } from "./scale";
import { useWidth } from "./useWidth";

const H = 170, L = 30, B = 22, T = 8;

export function Histogram({ w }: { w: HistogramPayload }) {
  const tip = useTooltip();
  const [ref, W] = useWidth<HTMLDivElement>();
  const { span } = useMarks();
  // A step's span marks the bins it overlaps.
  const spanned = (b: { from: number; to: number }) =>
    !span ? "" : b.to >= Number(span.from) && b.from <= Number(span.to) ? " marked" : " dimmed";
  const bins = w.bins;
  const label = (b: { from: number; to: number }) => (b.from === b.to ? num(b.from) : `${num(b.from, 1)}–${num(b.to, 1)}`);
  const max = Math.max(1, ...bins.map((b) => b.count ?? 0));
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1];
  const slot = (W - L) / Math.max(1, bins.length);
  const bw = Math.min(24, slot - 2);
  const y = (v: number) => T + (H - T - B) * (1 - v / top);
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["From", "To", "Count", "%", ...tipHead(w.tooltip)],
        rows: bins.map((b) => [b.from, b.to, b.count, b.pct, ...tipCells(w.tooltip, b)]) }}
      details={w.stats && <dl>
        <dt>Mean</dt><dd>{num(w.stats.mean, 2)}</dd><dt>Median</dt><dd>{num(w.stats.median, 2)}</dd>
        <dt>Range</dt><dd>{num(w.stats.min)} – {num(w.stats.max)}</dd>
        {!!w.not_numeric && <><dt>Not numbers</dt><dd>{w.not_numeric} answers</dd></>}
      </dl>}>
      {bins.length === 0 ? <div className="empty">No numbers yet.</div> : (
        <div ref={ref}><svg className="chart" width={W} height={H} role="img" aria-label={w.title ?? "Histogram"}>
          {ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={L} x2={W} y1={y(t)} y2={y(t)} />
              <text x={L - 4} y={y(t) + 3} textAnchor="end">{num(t)}</text>
            </g>
          ))}
          <line className="axis" x1={L} x2={W} y1={H - B} y2={H - B} />
          {bins.map((b, i) => {
            const x = L + i * slot + (slot - bw) / 2;
            const h = (H - T - B) * ((b.count ?? 0) / top);
            const yy = H - B - h;
            const r = Math.min(4, h, bw / 2);
            const d = h <= 0 ? "" : `M ${x} ${H - B} V ${yy + r} Q ${x} ${yy} ${x + r} ${yy} H ${x + bw - r} Q ${x + bw} ${yy} ${x + bw} ${yy + r} V ${H - B} Z`;
            return (
              <g key={i}>
                <rect x={L + i * slot} y={T} width={slot} height={H - T - B} fill="transparent" className="mark"
                  {...tipTarget(tip, tipFor(w.tooltip, {
                    usual: { value: b.count === null ? "hidden" : num(b.count), label: label(b) }, heading: label(b), mark: b,
                    rows: {
                      count: { value: b.count === null ? "hidden" : num(b.count), label: who(w.denominator) },
                      pct: { value: b.count === null ? "hidden" : pct(b.pct), label: "of those who answered" },
                    },
                  }))} />
                {d && <path d={d} className={`col${spanned(b)}`} pointerEvents="none" />}
                {(i === 0 || i === bins.length - 1 || bins.length <= 8) && (
                  <text x={x + bw / 2} y={H - 6} textAnchor="middle">{label(b)}</text>
                )}
              </g>
            );
          })}
        </svg></div>
      )}
      {nLine(w.n, w.denominator, w.not_numeric ? `${w.not_numeric} not numbers` : undefined)}
    </Figure>
  );
}
