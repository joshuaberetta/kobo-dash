// Where answers came from: grouped cells as dots sized by count (area, not radius),
// with a ring in the surface colour so they read on the basemap, and the owner's
// boundary layer as outlines when there is one.
import { useEffect, useState } from "react";
import { fetchBoundary, type Feature } from "../api";
import { Figure, nLine } from "../components/Figure";
import { useMarks } from "../cross";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { num } from "../format";
import { tipCells, tipFor, tipHead } from "../tips";
import type { Basemap, MapPayload } from "../types";
import { boxOf, fit, focusBox, union } from "./geo";
import { MapFrame, useZoomBy } from "./MapFrame";
import { useWidth } from "./useWidth";

const NEAR = ["100 km", "10 km", "1 km", "100 m", "10 m", "1 m", "10 cm"];

export function MapPoints({ w, basemap }: { w: MapPayload; basemap: Basemap | null }) {
  const tip = useTooltip();
  const [ref, width] = useWidth<HTMLDivElement>();
  const [layer, setLayer] = useState<Feature[]>([]);
  const { focus } = useMarks();
  const [extra, pan, zoomBy, panBy] = useZoomBy(JSON.stringify(focus));
  useEffect(() => {
    if (w.boundary) fetchBoundary(w.boundary).then((g) => setLayer(g.features)).catch(() => setLayer([]));
  }, [w.boundary]);
  const tiles = w.basemap !== false ? basemap : null;
  const maxZoom = tiles?.max_zoom ?? 17;
  const box = focusBox(focus, layer) ?? union(w.bounds, boxOf(layer));
  const max = Math.max(1, ...w.points.map((p) => p.count));
  // Coordinates are the heading when shown; without them, the count leads.
  const pointTip = (p: MapPayload["points"][number]) => {
    const t = tipFor(w.tooltip, {
      usual: { value: num(p.count), label: `${p.lat}, ${p.lon}` }, heading: `${p.lat}, ${p.lon}`, mark: p,
      rows: { count: { value: num(p.count), label: "submissions" } },
    });
    return w.tooltip?.show && !w.tooltip.show.includes("coords") ? { ...t, heading: "" } : t;
  };
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Latitude", "Longitude", "Count", ...tipHead(w.tooltip)],
        rows: w.points.map((p) => [p.lat, p.lon, p.count, ...tipCells(w.tooltip, p)]) }}
      details={<dl><dt>Grouping</dt><dd>Points rounded to {w.precision} decimal places (about {NEAR[w.precision]}).</dd>
        {!!w.invalid && <><dt>Unreadable</dt><dd>{w.invalid} locations</dd></>}
        {!!w.hidden && <><dt>Hidden</dt><dd>{w.hidden} in cells smaller than the minimum group size</dd></>}
        {tiles && <><dt>Map</dt><dd>{tiles.attribution}</dd></>}</dl>}>
      <div ref={ref}>
        {!box ? <div className="empty">No locations yet.</div> : (() => {
          const view = fit(box, width, { maxZoom, extra, pan });
          return (
            <MapFrame view={view} width={width} basemap={tiles} maxZoom={maxZoom}
              zoomBy={zoomBy} panBy={panBy} label={w.title ?? "Map"}>
              {layer.map((f) => <path key={f.code} className="outline" d={view.path(f.geometry)} />)}
              {w.points.map((p) => {
                const [x, y] = view.project(p.lon, p.lat);
                const r = 5 + 10 * Math.sqrt(p.count / max);
                return <circle key={`${p.lat},${p.lon}`} className="bubble mark" cx={x} cy={y} r={r}
                  {...tipTarget(tip, pointTip(p))} />;
              })}
            </MapFrame>
          );
        })()}
      </div>
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
