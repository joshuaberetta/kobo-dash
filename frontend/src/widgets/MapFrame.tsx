// The ground under a map: basemap tiles (plain <img>s, so each can send only our origin
// as its Referer, as OpenStreetMap's tile policy asks), the SVG layers on top, zoom
// buttons and the tile source's credit line, which is always visible.
//
// A new view (a zoom button, or a story step's focus) eases from the old one: the new
// view is drawn at once, then a CSS transform starts it where the old one was and
// lets it go. Both are Web Mercator, so the old is the new scaled and moved. Reduced
// motion jumps.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Basemap } from "../types";
import { tileUrl, type View } from "./geo";

const EASE_MS = 600;

/** A map's zoom buttons' offset from its fit, which a new `key` (a step's focus) resets. */
export function useZoomBy(key: string): [number, (d: number) => void] {
  const [by, setBy] = useState({ key, d: 0 });
  const extra = by.key === key ? by.d : 0;
  return [extra, (d) => setBy((b) => ({ key, d: (b.key === key ? b.d : 0) + d }))];
}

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
  const moving = useRef<HTMLDivElement>(null);
  const last = useRef<{ zoom: number; origin: [number, number]; width: number } | null>(null);
  const [ox, oy] = view.origin;
  useLayoutEffect(() => {
    const prev = last.current;
    last.current = { zoom: view.zoom, origin: [ox, oy], width };
    const el = moving.current;
    if (!prev || !el || prev.width !== width) return;
    if (prev.zoom === view.zoom && prev.origin[0] === ox && prev.origin[1] === oy) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const k = 2 ** (prev.zoom - view.zoom);
    el.style.transition = "none";
    el.style.transform = `translate(${ox * k - prev.origin[0]}px, ${oy * k - prev.origin[1]}px) scale(${k})`;
    void el.offsetWidth; // start from there
    el.style.transition = `transform ${EASE_MS}ms ease`;
    el.style.transform = "";
  }, [view.zoom, ox, oy, width]);
  return (
    <div className={`map-frame${basemap ? " with-tiles" : ""}`} style={{ height: view.height }} data-zoom={view.zoom}>
      <div className="map-move" ref={moving}>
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
      </div>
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
