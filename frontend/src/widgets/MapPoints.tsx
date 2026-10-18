// Where answers came from: grouped cells as dots sized by count (area, not radius),
// with the owner's boundary layer as outlines when there is one.
import { useEffect, useState } from "react";
import { fetchBoundary, type Feature } from "../api";
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { num } from "../format";
import type { MapPayload } from "../types";
import { boxOf, projection, union } from "./geo";
import { useWidth } from "./useWidth";

export function MapPoints({ w }: { w: MapPayload }) {
  const tip = useTooltip();
  const [ref, width] = useWidth<HTMLDivElement>();
  const [layer, setLayer] = useState<Feature[]>([]);
  useEffect(() => {
    if (w.boundary) fetchBoundary(w.boundary).then((g) => setLayer(g.features)).catch(() => setLayer([]));
  }, [w.boundary]);
  const box = union(w.bounds, boxOf(layer));
  const max = Math.max(1, ...w.points.map((p) => p.count));
  return (
    <Figure title={w.title} note={w.note}
      table={{ head: ["Latitude", "Longitude", "Count"], rows: w.points.map((p) => [p.lat, p.lon, p.count]) }}
      details={<dl><dt>Grouping</dt><dd>Points rounded to {w.precision} decimal places (about {["100 km", "10 km", "1 km", "100 m", "10 m", "1 m", "10 cm"][w.precision]}).</dd>
        {!!w.invalid && <><dt>Unreadable</dt><dd>{w.invalid} locations</dd></>}
        {!!w.hidden && <><dt>Hidden</dt><dd>{w.hidden} in cells smaller than the minimum group size</dd></>}</dl>}>
      <div ref={ref}>
        {!box ? <div className="empty">No locations yet.</div> : (() => {
          const proj = projection(box, width);
          return (
            <svg className="chart" width={width} height={proj.height} role="img" aria-label={w.title ?? "Map"}>
              {layer.map((f) => <path key={f.code} className="outline" d={proj.path(f.geometry)} />)}
              {w.points.map((p) => {
                const [x, y] = proj.project(p.lon, p.lat);
                const r = 4 + 10 * Math.sqrt(p.count / max);
                return <circle key={`${p.lat},${p.lon}`} className="bubble mark" cx={x} cy={y} r={r}
                  {...tipTarget(tip, num(p.count), `${p.lat}, ${p.lon}`)} />;
              })}
            </svg>
          );
        })()}
      </div>
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
