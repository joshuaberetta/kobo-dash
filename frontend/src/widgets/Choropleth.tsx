// Areas shaded by count or share on the ordinal ramp in 5 classes (equal steps from 0
// to the maximum), no-data areas in a neutral fill, a scale legend, and every value in
// the table view.
import { useEffect, useState } from "react";
import { fetchBoundary, type Feature } from "../api";
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { num, pct } from "../format";
import type { ChoroplethPayload } from "../types";
import { boxOf, projection } from "./geo";
import { useWidth } from "./useWidth";

export function Choropleth({ w }: { w: ChoroplethPayload }) {
  const tip = useTooltip();
  const [ref, width] = useWidth<HTMLDivElement>();
  const [layer, setLayer] = useState<Feature[] | null>(null);
  useEffect(() => {
    fetchBoundary(w.boundary).then((g) => setLayer(g.features)).catch(() => setLayer([]));
  }, [w.boundary]);
  const byCode = new Map(w.areas.map((a) => [a.code, a]));
  const value = (code: string) => {
    const a = byCode.get(code);
    return a ? (w.measure === "pct" ? a.pct : a.count) : null;
  };
  const max = Math.max(1e-9, ...w.areas.map((a) => (w.measure === "pct" ? a.pct : a.count) ?? 0));
  const cls = (v: number) => Math.min(5, 1 + Math.floor((v / max) * 5 - 1e-9));
  const fmt = (v: number | null) => (w.measure === "pct" ? pct(v) : num(v));
  const unmatched = layer ? w.areas.filter((a) => !layer.some((f) => f.code === a.code)).length : 0;
  const box = layer ? boxOf(layer) : null;
  return (
    <Figure title={w.title} note={w.note}
      table={{ head: ["Area", "Code", "Count", "%"], rows: w.areas.map((a) => [a.label, a.code, a.count, a.pct]) }}
      details={<dl><dt>Shading</dt><dd>5 equal steps from 0 to {fmt(max)}.</dd>
        {!!unmatched && <><dt>Not on the map</dt><dd>{unmatched} answers whose code isn't in the {w.boundary} layer</dd></>}</dl>}>
      <div ref={ref}>
        {!layer ? <div className="empty">Loading the map…</div> : !box ? <div className="empty">The {w.boundary} layer is empty or missing.</div> : (() => {
          const proj = projection(box, width);
          return (
            <svg className="chart" width={width} height={proj.height} role="img" aria-label={w.title ?? "Map"}>
              {layer.map((f) => {
                const v = value(f.code);
                const fill = v === null || v === undefined || v === 0 ? "var(--nodata)" : `var(--ord-${cls(v)})`;
                const label = f.name ?? byCode.get(f.code)?.label ?? f.code;
                return <path key={f.code} className="area-shape mark" d={proj.path(f.geometry)} style={{ fill }}
                  {...tipTarget(tip, v === null || v === undefined ? "no answers" : fmt(v), label)} />;
              })}
            </svg>
          );
        })()}
      </div>
      <div className="scale-legend">
        <span>0</span>{[1, 2, 3, 4, 5].map((c) => <span key={c} className="key" style={{ background: `var(--ord-${c})` }} />)}<span>{fmt(max)}</span>
      </div>
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
