// The viewer API (kobo-dash viewer.py). A 401 means the password is needed (again):
// reloading shows the server's password page.
import type { FilterValues, PagePayload, TablePayload } from "./types";

export const slug = decodeURIComponent(location.pathname.split("/")[2] || "");
const base = `/api/d/${encodeURIComponent(slug)}`;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function query(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

function filtersParam(filters: FilterValues): string | undefined {
  const active = Object.fromEntries(
    Object.entries(filters).filter(([, v]) => v !== undefined && v !== null && !(Array.isArray(v) && v.length === 0)),
  );
  return Object.keys(active).length ? JSON.stringify(active) : undefined;
}

async function get<T>(path: string): Promise<T> {
  const resp = await fetch(base + path, { credentials: "same-origin", cache: "no-store" });
  if (resp.status === 401) {
    location.reload();
    throw new ApiError(401, "Password needed");
  }
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new ApiError(resp.status, body.error || `Error ${resp.status}`);
  return body as T;
}

export function fetchPage(page: string | undefined, filters: FilterValues, language: string | undefined) {
  return get<PagePayload>(`/page${query({ page, language, filters: filtersParam(filters) })}`);
}

export function fetchRows(
  widget: string,
  args: { page: number; q: string; sort?: string; desc?: boolean },
  filters: FilterValues,
  language: string | undefined,
) {
  return get<TablePayload>(
    `/widgets/${encodeURIComponent(widget)}/rows${query({
      page: args.page,
      q: args.q,
      sort: args.sort,
      desc: args.desc === undefined ? undefined : args.desc ? "1" : "0",
      language,
      filters: filtersParam(filters),
    })}`,
  );
}

export function fetchVersion() {
  return get<{ data_version: number; status: string | null; spec_revision: number | null }>("/version");
}

export const eventsUrl = `${base}/events`;

export type Feature = { code: string; name: string | null; geometry: { type: "Polygon" | "MultiPolygon"; coordinates: any } };
const layers = new Map<string, Promise<{ features: Feature[] }>>();

/** A boundary layer's geometry, fetched once per page load. */
export function fetchBoundary(key: string) {
  if (!layers.has(key)) layers.set(key, get<{ features: Feature[] }>(`/boundaries/${encodeURIComponent(key)}`));
  return layers.get(key)!;
}
