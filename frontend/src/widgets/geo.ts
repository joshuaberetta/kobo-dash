// A plain equirectangular projection fitted to a box, with latitude scaled by its
// cosine so shapes keep their proportions at the box's middle. No basemap tiles: the
// page loads nothing from other hosts.
import type { Feature } from "../api";

export type Box = { south: number; west: number; north: number; east: number };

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

export function projection(box: Box, width: number, pad = 12) {
  const k = Math.cos((((box.north + box.south) / 2) * Math.PI) / 180) || 1;
  const spanX = Math.max(1e-6, (box.east - box.west) * k);
  const spanY = Math.max(1e-6, box.north - box.south);
  const scale = (width - 2 * pad) / spanX;
  const height = Math.min(520, Math.max(160, spanY * scale + 2 * pad));
  const s2 = Math.min(scale, (height - 2 * pad) / spanY);
  const ox = (width - spanX * s2) / 2;
  const oy = (height - spanY * s2) / 2;
  const project = (lon: number, lat: number): [number, number] => [ox + (lon - box.west) * k * s2, oy + (box.north - lat) * s2];
  const path = (geometry: Feature["geometry"]) => {
    const rings: number[][][] = geometry.type === "Polygon" ? geometry.coordinates : geometry.coordinates.flat();
    return rings.map((ring) => ring.map(([lon, lat], i) => `${i ? "L" : "M"}${project(lon, lat).map((v) => v.toFixed(1)).join(" ")}`).join(" ") + "Z").join(" ");
  };
  return { project, path, height };
}
