// Areas shaded by count or share on the ordinal ramp in 5 classes (equal steps from 0
// to the maximum), no-data areas in a neutral fill, a scale legend, and every value in
// the table view.
import { useEffect, useState } from "react";
import { fetchBoundary, type Feature } from "../api";
import { useCross, useMarks } from "../cross";
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { refValue, RefNotes } from "../components/Refs";
import { num, pct } from "../format";
import { tipCells, tipFor, tipHead, who } from "../tips";
import type { Basemap, ChoroplethPayload } from "../types";
import { boxOf, fit, focusBox } from "./geo";
import { MapFrame, useZoomBy } from "./MapFrame";
import { useWidth } from "./useWidth";

export function Choropleth({ w, basemap }: { w: ChoroplethPayload; basemap: Basemap | null }) {
  const tip = useTooltip();
  const cross = useCross(w.cross, w.title);
  const marks = useMarks();
  const [ref, width] = useWidth<HTMLDivElement>();
  const [layer, setLayer] = useState<Feature[] | null>(null);
  const [extra, zoomBy] = useZoomBy(JSON.stringify(marks.focus));
  const tiles = w.basemap ? basemap : null;
  const maxZoom = tiles?.max_zoom ?? 17;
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
  const areaRefs = (code: string) => (w.reference ?? []).filter((r) => r.area === code && !r.missing);
  const areaTip = (code: string, label: string, v: number | null | undefined) => {
    const t = baseTip(code, label, v);
    // Other sources' figures for this area, after the area's own rows.
    return { ...t, rows: [...t.rows, ...areaRefs(code).map((r) => ({ value: refValue(r), label: `${r.label} [${r.n}]` }))] };
  };
  const baseTip = (code: string, label: string, v: number | null | undefined) => {
    const a = byCode.get(code);
    const usual = v === null || v === undefined ? (a?.suppressed ? "hidden" : "no answers") : fmt(v);
    const shown = (s: string) => (!a ? "no answers" : a.count === null ? "hidden" : s);
    return tipFor(w.tooltip, {
      usual: { value: v === null || v === undefined ? "no answers" : fmt(v), label }, heading: label, mark: a,
      rows: {
        value: { value: usual, label: "" },
        count: { value: shown(num(a?.count ?? null)), label: who(w.denominator) },
        pct: { value: shown(pct(a?.pct ?? null)), label: "of those who answered" },
      },
    });
  };
  const unmatched = layer ? w.areas.filter((a) => !layer.some((f) => f.code === a.code)).length : 0;
  const box = layer ? focusBox(marks.focus, layer) ?? boxOf(layer) : null;
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Area", "Code", "Count", "%", ...tipHead(w.tooltip)],
        rows: w.areas.map((a) => [a.label, a.code, a.count, a.pct, ...tipCells(w.tooltip, a)]) }}
      details={<dl><dt>Shading</dt><dd>5 equal steps from 0 to {fmt(max)}.</dd>
        {!!unmatched && <><dt>Not on the map</dt><dd>{unmatched} answers whose code isn't in the {w.boundary} layer</dd></>}</dl>}>
      <div ref={ref}>
        {!layer ? <div className="empty">Loading the map…</div> : !box ? <div className="empty">The {w.boundary} layer is empty or missing.</div> : (() => {
          const view = fit(box, width, { maxZoom, extra });
          return (
            <MapFrame view={view} width={width} basemap={tiles} maxZoom={maxZoom}
              zoomBy={zoomBy} label={w.title ?? "Map"}>
              {layer.map((f) => {
                const v = value(f.code);
                const fill = v === null || v === undefined || v === 0 ? "var(--nodata)" : `var(--ord-${cls(v)})`;
                const label = f.name ?? byCode.get(f.code)?.label ?? f.code;
                return <path key={f.code} className={`area-shape mark${tiles ? " over-tiles" : ""}${cross ? ` ${cross.state(f.code)}` : ""}${marks.named(f.code)}`}
                  d={view.path(f.geometry)} style={{ fill }}
                  {...tipTarget(tip, areaTip(f.code, label, v))}
                  {...(cross ? cross.props(f.code, label) : {})} />;
              })}
            </MapFrame>
          );
        })()}
      </div>
      <div className="scale-legend">
        <span>0</span>{[1, 2, 3, 4, 5].map((c) => <span key={c} className="key" style={{ background: `var(--ord-${c})` }} />)}<span>{fmt(max)}</span>
      </div>
      <RefNotes refs={(w.reference ?? []).map((r) => ({ ...r, label: r.area ? `${r.label}, ${layer?.find((f) => f.code === r.area)?.name ?? r.area}` : r.label }))} />
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
