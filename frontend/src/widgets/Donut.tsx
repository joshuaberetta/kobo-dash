// Part-to-whole for single answers only, at most 6 segments plus "Other" in a neutral
// gray; 2px surface gaps between segments; direct labels in the legend beside it.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { useCross, useMarks } from "../cross";
import { num, pct, seriesColor } from "../format";
import { categoryTip, tipCells, tipHead } from "../tips";
import type { BarPayload } from "../types";

function arc(cx: number, cy: number, r: number, a0: number, a1: number) {
  const p = (a: number) => [cx + r * Math.sin(a), cy - r * Math.cos(a)];
  const [x0, y0] = p(a0);
  const [x1, y1] = p(a1);
  return `M ${x0} ${y0} A ${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1} ${y1}`;
}

export function Donut({ w, slots }: { w: BarPayload; slots: Map<string, number> }) {
  const tip = useTooltip();
  const cross = useCross(w.cross, w.title);
  const marks = useMarks();
  const pickable = (name: string) => cross && name !== "__other";
  const parts = w.categories.filter((c) => (c.count ?? 0) > 0).map((c) => ({ ...c, color: seriesColor(slots.get(c.name)) }));
  if (w.other) parts.push({ name: "__other", label: "Other", count: w.other, pct: w.n ? Math.round((1000 * w.other) / w.n) / 10 : null, color: "var(--other)" });
  const total = parts.reduce((a, c) => a + (c.count ?? 0), 0);
  let angle = 0;
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Answer", "Count", "%", ...tipHead(w.tooltip)],
        rows: parts.map((c) => [c.label, c.count, c.pct, ...tipCells(w.tooltip, c)]) }}
      details={<dl><dt>Percentages</dt><dd>Count over the {w.n} respondents who answered.</dd></dl>}>
      {total === 0 ? <div className="empty">No answers yet.</div> : (
        <div className="donut-wrap">
          <svg className="chart" viewBox="0 0 120 120" width={160} height={160} role="img" aria-label={w.title ?? "Donut chart"}>
            {parts.map((c) => {
              const a0 = angle;
              const a1 = angle + ((c.count ?? 0) / total) * 2 * Math.PI;
              angle = a1;
              const full = a1 - a0 >= 2 * Math.PI - 1e-6;
              return full ? (
                <circle key={c.name} cx={60} cy={60} r={46} fill="none" stroke={c.color} strokeWidth={18} />
              ) : (
                <path key={c.name} d={arc(60, 60, 46, a0, a1)} fill="none" stroke={c.color} strokeWidth={18}
                  className={`mark${pickable(c.name) ? ` ${cross!.state(c.name)}` : ""}${marks.named(c.name)}`}
                  {...tipTarget(tip, categoryTip(w, c, `${pct(c.pct)} (${num(c.count)})`, c.color))}
                  {...(pickable(c.name) ? cross!.props(c.name, c.label) : {})} />
              );
            })}
            {parts.length > 1 && parts.map((_, i) => {
              const a = parts.slice(0, i).reduce((s, c) => s + ((c.count ?? 0) / total) * 2 * Math.PI, 0);
              return <line key={i} x1={60 + 36 * Math.sin(a)} y1={60 - 36 * Math.cos(a)} x2={60 + 56 * Math.sin(a)} y2={60 - 56 * Math.cos(a)} stroke="var(--surface-1)" strokeWidth={2} />;
            })}
            <text x={60} y={66} textAnchor="middle" className="donut-center">{num(w.n)}</text>
          </svg>
          <div className="legend" style={{ display: "grid" }}>
            {parts.map((c) => (
              <span key={c.name} className={`${pickable(c.name) ? cross!.state(c.name) : ""}${marks.named(c.name)}`.trim() || undefined}
                {...(pickable(c.name) ? cross!.props(c.name, c.label) : {})}>
                <span className="key" style={{ background: c.color }} />{c.label} · {pct(c.pct)}</span>
            ))}
          </div>
        </div>
      )}
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
