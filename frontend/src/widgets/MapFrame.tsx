// The ground under a map: basemap tiles (plain <img>s, so each can send only our origin
// as its Referer, as OpenStreetMap's tile policy asks), the SVG layers on top, zoom
// buttons and the tile source's credit line, which is always visible.
import type { ReactNode } from "react";
import type { Basemap } from "../types";
import { tileUrl, type View } from "./geo";

export function MapFrame(props: {
  view: View;
  width: number;
  basemap: Basemap | null;
  zoomBy: (d: number) => void;
  maxZoom: number;
  label: string;
  children: ReactNode;
}) {
  const { view, width, basemap } = props;
  return (
    <div className={`map-frame${basemap ? " with-tiles" : ""}`} style={{ height: view.height }}>
      {basemap && (
        <div className="tiles" aria-hidden="true">
          {view.tiles.map((t) => (
            <img key={t.key} src={tileUrl(basemap.url, view.zoom, t.x, t.y)} alt=""
              width={256} height={256} referrerPolicy="strict-origin" loading="lazy"
              decoding="async" draggable={false} style={{ left: t.left, top: t.top }} />
          ))}
        </div>
      )}
      <svg className="chart map-layer" width={width} height={view.height} role="img" aria-label={props.label}>
        {props.children}
      </svg>
      <div className="map-zoom">
        <button aria-label="Zoom in" disabled={view.zoom >= props.maxZoom} onClick={() => props.zoomBy(1)}>+</button>
        <button aria-label="Zoom out" disabled={view.zoom <= view.minZoom} onClick={() => props.zoomBy(-1)}>−</button>
      </div>
      {basemap && (
        <div className="map-credit">
          <a href={basemap.attribution_url} target="_blank" rel="noopener noreferrer">{basemap.attribution}</a>
        </div>
      )}
    </div>
  );
}
