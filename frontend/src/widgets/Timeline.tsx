// Submissions over time: a 2px line with a 10% wash, a crosshair that snaps to the
// nearest period and one tooltip, and the latest value labelled at the end.
import { useState } from "react";
import { Figure, nLine } from "../components/Figure";
import { tipText, useTooltip } from "../components/Tooltip";
import { useMarks } from "../cross";
import { num } from "../format";
import { tipCells, tipFor, tipHead } from "../tips";
import type { TimelinePayload } from "../types";
import { niceTicks } from "./scale";
import { useWidth } from "./useWidth";

const H = 180, L = 34, R = 40, B = 22, T = 10;

export function Timeline({ w }: { w: TimelinePayload }) {
  const tip = useTooltip();
  const [ref, W] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const { span } = useMarks();
  const pts = w.points;
  // A step's span: a band over the periods that start inside it.
  const inSpan = span ? pts.map((p, i) => [p.start, i] as const).filter(([s]) => s >= String(span.from) && s <= String(span.to)) : [];
  const cumulative = pts.some((p) => p.cumulative !== undefined);
  const val = (p: (typeof pts)[number]) => (cumulative ? p.cumulative ?? 0 : p.count ?? 0);
  const max = Math.max(1, ...pts.map(val));
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1];
  const x = (i: number) => L + (pts.length <= 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (pts.length - 1));
  const y = (v: number) => T + (H - T - B) * (1 - v / top);
  const line = pts.map((p, i) => `${i ? "L" : "M"} ${x(i)} ${y(val(p))}`).join(" ");
  const area = pts.length ? `${line} L ${x(pts.length - 1)} ${H - B} L ${x(0)} ${H - B} Z` : "";
  const what = cumulative ? "Total so far" : "Submissions";
  const tipAt = (i: number) => {
    const p = pts[i];
    const shown = (v: number | null | undefined) => (p.count === null && !cumulative ? "hidden" : num(v ?? null));
    return tipFor(w.tooltip, {
      usual: { value: num(val(p)), label: `${what} · ${p.start}`, color: "var(--series-1)" },
      heading: p.start, color: "var(--series-1)", mark: p,
      rows: {
        count: { value: p.count === null ? "hidden" : num(p.count), label: "submissions" },
        ...(cumulative ? { cumulative: { value: shown(p.cumulative), label: "so far" } } : {}),
      },
    });
  };
  const move = (e: React.PointerEvent<SVGRectElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const fx = L + ((e.clientX - box.left) / box.width) * (W - L - R);
    const i = Math.max(0, Math.min(pts.length - 1, Math.round(((fx - L) / Math.max(1, W - L - R)) * (pts.length - 1))));
    setHover(i);
    tip.show({ ...tipAt(i), x: e.clientX, y: e.clientY });
  };
  const last = pts[pts.length - 1];
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Period starting", "Count", ...(cumulative ? ["Total so far"] : []), ...tipHead(w.tooltip)],
        rows: pts.map((p) => [p.start, p.count, ...(cumulative ? [p.cumulative ?? null] : []), ...tipCells(w.tooltip, p)]) }}
      details={<dl><dt>Period</dt><dd>{w.period}</dd>{!!w.undated && <><dt>Without a date</dt><dd>{w.undated}</dd></>}</dl>}>
      {pts.length === 0 ? <div className="empty">No dates yet.</div> : (
        <div ref={ref}><svg className="chart" width={W} height={H} role="img" aria-label={w.title ?? "Timeline"}>
          {ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={L} x2={W - R} y1={y(t)} y2={y(t)} />
              <text x={L - 4} y={y(t) + 3} textAnchor="end">{num(t)}</text>
            </g>
          ))}
          {inSpan.length > 0 && (
            <rect className="span-band" x={x(inSpan[0][1]) - 3} y={T} height={H - T - B}
              width={Math.max(6, x(inSpan[inSpan.length - 1][1]) - x(inSpan[0][1]) + 6)} />
          )}
          <path className="area" d={area} />
          <path className="line" d={line} />
          <text x={L} y={H - 6}>{pts[0].start}</text>
          {pts.length > 1 && <text x={W - R} y={H - 6} textAnchor="end">{last.start}</text>}
          <circle className="dot" cx={x(pts.length - 1)} cy={y(val(last))} r={4} />
          <text x={x(pts.length - 1) + 7} y={y(val(last)) + 4} style={{ fill: "var(--text-primary)" }}>{num(val(last))}</text>
          {hover !== null && (
            <g pointerEvents="none">
              <line className="crosshair" x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} />
              <circle className="dot" cx={x(hover)} cy={y(val(pts[hover]))} r={4} />
            </g>
          )}
          <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="transparent" tabIndex={0}
            aria-label={hover !== null && w.tooltip ? tipText(tipAt(hover)) : `${what}: ${num(val(last))} by ${last.start}`}
            onPointerMove={move} onPointerLeave={() => { setHover(null); tip.hide(); }} />
        </svg></div>
      )}
      {nLine(w.n, w.denominator, w.undated ? `${w.undated} without a date` : undefined)}
    </Figure>
  );
}
