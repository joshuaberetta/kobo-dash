// The viewer API (kobo-dash viewer.py). A 401 means the password is needed (again):
// reloading shows the server's password page.
import type { Pick } from "./cross";
import type { FilterValues, PagePayload, StoryPayload, TablePayload } from "./types";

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

/** The filters that are set, without the cleared ones. */
export function activeFilters(filters: FilterValues): FilterValues {
  return Object.fromEntries(
    Object.entries(filters).filter(([, v]) => v !== undefined && v !== null && !(Array.isArray(v) && v.length === 0)),
  );
}

function filtersParam(filters: FilterValues): string | undefined {
  const active = activeFilters(filters);
  return Object.keys(active).length ? JSON.stringify(active) : undefined;
}

export function crossParam(cross: Pick[]): string | undefined {
  return cross.length ? JSON.stringify(cross.map(({ field, value }) => ({ field, value }))) : undefined;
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

export function fetchPage(page: string | undefined, filters: FilterValues, language: string | undefined, cross: Pick[] = []) {
  return get<PagePayload>(`/page${query({ page, language, filters: filtersParam(filters), cross: crossParam(cross) })}`);
}

/** Every chapter of a story, unfiltered (views.story). */
export function fetchStory(language: string | undefined) {
  return get<StoryPayload>(`/story${query({ language })}`);
}

type RowArgs = { page: number; q: string; sort?: string; desc?: boolean };

/** Where widgets fetch from: the viewer API here; the layout editor points these at
 * the owner's endpoints, which compute its unsaved draft. */
export const sources = {
  rows(widget: string, args: RowArgs, filters: FilterValues, language: string | undefined, cross: Pick[] = []) {
    return get<TablePayload>(
      `/widgets/${encodeURIComponent(widget)}/rows${query({
        page: args.page,
        q: args.q,
        sort: args.sort,
        desc: args.desc === undefined ? undefined : args.desc ? "1" : "0",
        language,
        filters: filtersParam(filters),
        cross: crossParam(cross),
      })}`,
    );
  },
  boundary(key: string) {
    return get<{ features: Feature[] }>(`/boundaries/${encodeURIComponent(key)}`);
  },
};

export function fetchRows(widget: string, args: RowArgs, filters: FilterValues, language: string | undefined, cross: Pick[] = []) {
  return sources.rows(widget, args, filters, language, cross);
}

export function fetchVersion() {
  return get<{ data_version: number; status: string | null; spec_revision: number | null }>("/version");
}

export const eventsUrl = `${base}/events`;

export type Feature = { code: string; name: string | null; geometry: { type: "Polygon" | "MultiPolygon"; coordinates: any } };
const layers = new Map<string, Promise<{ features: Feature[] }>>();

/** A boundary layer's geometry, fetched once per page load. */
export function fetchBoundary(key: string) {
  if (!layers.has(key)) layers.set(key, sources.boundary(key));
  return layers.get(key)!;
}
