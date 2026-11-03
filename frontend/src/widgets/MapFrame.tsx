// The ground under a map: basemap tiles (plain <img>s, so each can send only our origin
// as its Referer, as OpenStreetMap's tile policy asks), the SVG layers on top, zoom
// buttons, drag-to-pan, and the tile source's credit line, which is always visible.
//
// A new view (a zoom button, or a story step's focus) eases from the old one: the new
// view is drawn at once, then a CSS transform starts it where the old one was and
// lets it go. Both are Web Mercator, so the old is the new scaled and moved. Reduced
// motion jumps. A drag is different: the view is redrawn straight under the pointer
// as it moves, with no easing, so the picture follows the hand exactly.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Basemap } from "../types";
import { TILE, tileUrl, type View } from "./geo";

const EASE_MS = 600;
/** How far the pointer can stray before it counts as a drag, not a click. */
const DRAG_SLOP = 4;

/** A map's zoom buttons' and drags' offsets from its fit, which a new `key` (a step's
 * focus) resets. Pan is pixels at zoom 0 (see fit); a drag adds to it as it goes. */
export function useZoomBy(
  key: string
): [number, [number, number], (d: number) => void, (dx: number, dy: number) => void] {
  const [by, setBy] = useState({ key, d: 0, pan: [0, 0] as [number, number] });
  const cur = by.key === key ? by : { key, d: 0, pan: [0, 0] as [number, number] };
  const step = (
    f: (c: { d: number; pan: [number, number] }) => { d: number; pan: [number, number] }
  ) =>
    setBy((b) => {
      const c = b.key === key ? b : { d: 0, pan: [0, 0] as [number, number] };
      return { key, ...f(c) };
    });
  return [
    cur.d,
    cur.pan,
    (d) => step((c) => ({ d: c.d + d, pan: c.pan })),
    (dx, dy) => step((c) => ({ d: c.d, pan: [c.pan[0] + dx, c.pan[1] + dy] })),
  ];
}

export function MapFrame(props: {
  view: View;
  width: number;
  basemap: Basemap | null;
  zoomBy: (d: number) => void;
  panBy: (dx: number, dy: number) => void;
  maxZoom: number;
  label: string;
  children: ReactNode;
}) {
  const { view, width, basemap } = props;
  const moving = useRef<HTMLDivElement>(null);
  const last = useRef<{ zoom: number; origin: [number, number]; width: number } | null>(null);
  const drag = useRef<{ id: number; x: number; y: number } | null>(null);
  const panning = useRef(false);
  const swallowed = useRef(false); // a drag ends; the click it started doesn't count
  const [ox, oy] = view.origin;
  useLayoutEffect(() => {
    const prev = last.current;
    last.current = { zoom: view.zoom, origin: [ox, oy], width };
    const el = moving.current;
    if (panning.current && el) {
      // The pointer owns the view while it drags: follow it, and stop any ease mid-flight.
      el.style.transition = "none";
      el.style.transform = "";
      return;
    }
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

  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (drag.current || e.button !== 0) return;
    if ((e.target as Element).closest?.(".map-zoom, .map-credit, button, a")) return;
    swallowed.current = false; // a cancelled drag has no click to swallow
    drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY };
  };
  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!panning.current) {
      if (dx * dx + dy * dy < DRAG_SLOP * DRAG_SLOP) return;
      panning.current = true;
      e.currentTarget.setPointerCapture(e.pointerId);
      e.currentTarget.style.cursor = "grabbing";
    }
    d.x = e.clientX;
    d.y = e.clientY;
    // The origin follows the pointer, but stays on the world (not off its edge, where
    // there are no tiles). Clamping here — not only in fit() — keeps the stored pan
    // from running ahead of what the view shows, so the edge is a wall, not a rubber band.
    const size = TILE * 2 ** view.zoom;
    const nx = Math.min(Math.max(ox - dx, 0), Math.max(0, size - width));
    const ny = Math.min(Math.max(oy - dy, 0), Math.max(0, size - view.height));
    // The picture follows the pointer; the origin moves opposite.
    props.panBy((nx - ox) / 2 ** view.zoom, (ny - oy) / 2 ** view.zoom);
  };
  const endDrag = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!drag.current || drag.current.id !== e.pointerId) return;
    drag.current = null;
    if (panning.current) {
      panning.current = false;
      e.currentTarget.style.cursor = "";
      if (e.type === "pointerup") swallowed.current = true;
    }
  };

  return (
    <div className={`map-frame${basemap ? " with-tiles" : ""}`} style={{ height: view.height }} data-zoom={view.zoom}
      onPointerDown={onDown} onPointerMove={onMove} onPointerUp={endDrag} onPointerCancel={endDrag}
      onClickCapture={(e) => { if (swallowed.current) { swallowed.current = false; e.stopPropagation(); } }}>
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
