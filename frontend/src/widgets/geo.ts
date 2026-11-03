// Web Mercator, as raster map tiles use, so points, boundary layers and tiles line up.
// fit() picks the deepest whole zoom that shows the whole box (capped), centres it,
// and lists the 256 px tiles that cover the view.
import type { Feature } from "../api";
import type { Focus } from "../types";

export type Box = { south: number; west: number; north: number; east: number };
export const TILE = 256;
const MAX_LAT = 85.0511;

export function boxOf(features: Feature[]): Box | null {
  let s = 90, w = 180, n = -90, e = -180;
  const walk = (c: any) => {
    if (typeof c[0] === "number") {
      w = Math.min(w, c[0]); e = Math.max(e, c[0]); s = Math.min(s, c[1]); n = Math.max(n, c[1]);
    } else c.forEach(walk);
  };
  features.forEach((f) => walk(f.geometry.coordinates));
  return n >= s ? { south: s, west: w, north: n, east: e } : null;
}

export function union(a: Box | null, b: Box | null): Box | null {
  if (!a) return b;
  if (!b) return a;
  return { south: Math.min(a.south, b.south), west: Math.min(a.west, b.west),
    north: Math.max(a.north, b.north), east: Math.max(a.east, b.east) };
}

/** World pixel coordinates at zoom z. */
function world(lon: number, lat: number, z: number): [number, number] {
  const size = TILE * 2 ** z;
  const phi = (Math.max(-MAX_LAT, Math.min(MAX_LAT, lat)) * Math.PI) / 180;
  return [((lon + 180) / 360) * size, ((1 - Math.log(Math.tan(phi) + 1 / Math.cos(phi)) / Math.PI) / 2) * size];
}

export type View = {
  zoom: number;
  /** Where the frame's top left is in world pixels at `zoom` (MapFrame's transition). */
  origin: [number, number];
  height: number;
  project: (lon: number, lat: number) => [number, number];
  path: (geometry: Feature["geometry"]) => string;
  tiles: { key: string; x: number; y: number; left: number; top: number }[];
  minZoom: number;
};

/** The view of `box` in a `width` px wide frame; `extra` zooms in or out from the fit,
 * and `pan` (from dragging, in pixels at zoom 0, so a zoom keeps the dragged-to centre)
 * moves it, kept on the world. */
export function fit(
  box: Box,
  width: number,
  opts: { maxZoom: number; extra?: number; pad?: number; pan?: [number, number] }
): View {
  const pad = opts.pad ?? 24;
  const height = Math.round(Math.min(520, Math.max(240, width * 0.62)));
  let fitted = 2;
  for (let z = opts.maxZoom; z >= 0; z--) {
    const [x0, y0] = world(box.west, box.north, z);
    const [x1, y1] = world(box.east, box.south, z);
    if (x1 - x0 <= width - 2 * pad && y1 - y0 <= height - 2 * pad) {
      fitted = z;
      break;
    }
  }
  // A single place (zero-size box) would fit at any zoom: stay at a town's scale.
  if (box.east - box.west < 1e-9 && box.north - box.south < 1e-9) fitted = Math.min(fitted, 12);
  const zoom = Math.max(0, Math.min(opts.maxZoom, fitted + (opts.extra ?? 0)));
  const [cx0, cy0] = world(box.west, box.north, zoom);
  const [cx1, cy1] = world(box.east, box.south, zoom);
  const [px, py] = (opts.pan ?? [0, 0]).map((v) => v * 2 ** zoom);
  let ox = (cx0 + cx1) / 2 - width / 2 + px;
  let oy = (cy0 + cy1) / 2 - height / 2 + py;
  if (px || py) { // a drag can wander, but not off the world's edge
    const size = TILE * 2 ** zoom;
    ox = Math.max(0, Math.min(ox, size - width));
    oy = Math.max(0, Math.min(oy, size - height));
  }
  const project = (lon: number, lat: number): [number, number] => {
    const [x, y] = world(lon, lat, zoom);
    return [x - ox, y - oy];
  };
  const path = (geometry: Feature["geometry"]) => {
    const rings: number[][][] = geometry.type === "Polygon" ? geometry.coordinates : geometry.coordinates.flat();
    return rings.map((ring) => ring.map(([lon, lat], i) => `${i ? "L" : "M"}${project(lon, lat).map((v) => v.toFixed(1)).join(" ")}`).join(" ") + "Z").join(" ");
  };
  const n = 2 ** zoom;
  const tiles = [];
  for (let ty = Math.floor(oy / TILE); ty * TILE < oy + height; ty++) {
    if (ty < 0 || ty >= n) continue;
    for (let tx = Math.floor(ox / TILE); tx * TILE < ox + width; tx++) {
      const x = ((tx % n) + n) % n; // wrap around the antimeridian
      tiles.push({ key: `${zoom}/${tx}/${ty}`, x, y: ty, left: tx * TILE - ox, top: ty * TILE - oy });
    }
  }
  return { zoom, origin: [ox, oy], height, project, path, tiles, minZoom: Math.max(0, fitted - 3) };
}

/** The box a story step's focus asks for (Scrolly.tsx): its areas of `features`, its
 * bounds, or null for the map's own fit ("all", none, or codes the layer doesn't have). */
export function focusBox(focus: Focus | null, features: Feature[]): Box | null {
  if (!focus || focus === "all") return null;
  if ("bounds" in focus) {
    const [west, south, east, north] = focus.bounds;
    return { west, south, east, north };
  }
  const codes = new Set(focus.areas);
  return boxOf(features.filter((f) => codes.has(f.code)));
}

export function tileUrl(template: string, z: number, x: number, y: number): string {
  return template.replace("{z}", String(z)).replace("{x}", String(x)).replace("{y}", String(y));
}
