// The layout editor's API (kobo-dash editor.py), at /admin/api/d/{slug}. Writes carry the
// session's CSRF token in a header. Tables and map layers in the preview fetch through
// here too (api.ts `sources`), so they show the draft, even on an offline dashboard.
import type { Theme } from "../house";
import { activeFilters, sources } from "../api";
import type { Basemap, FilterValues, PagePayload, TablePayload } from "../types";
import { fromServer, toServer, type DatasetInfo, type Field, type Layer, type Source, type Spec } from "./spec";

export const slug = decodeURIComponent(location.pathname.split("/")[3] || "");
const base = `/admin/api/d/${encodeURIComponent(slug)}`;
let csrf = "";
let draft: Spec | null = null;

export class EditorError extends Error {
  constructor(public status: number, message: string, public problems: string[] = [], public revision?: number | null) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const resp = await fetch(base + path, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    headers: body === undefined ? {} : { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  const out = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new EditorError(resp.status, out.error || `Error ${resp.status}`, out.problems ?? [], out.revision);
  return out as T;
}

export type Loaded = {
  dashboard: { slug: string; title: string; access: string; view_url: string; settings_url: string; status: string | null; rows: number };
  spec: Spec | null;
  revision: number | null;
  fields: Field[];
  datasets: DatasetInfo[];
  sources: Source[];
  languages: string[];
  boundaries: Layer[];
  logo: string | null;
  /** The images uploaded in the settings, for image widgets and a story's cover. */
  images: { key: string; width: number; height: number; src: string }[];
  /** The saved style, as the viewer gets it (house.payload). */
  theme?: Theme;
  basemap: Basemap | null;
  csrf: string;
};

export async function load(): Promise<Loaded> {
  const out = await call<Loaded>("GET", "/layout");
  csrf = out.csrf;
  return out.spec ? { ...out, spec: fromServer(out.spec) } : out;
}

export type Preview = PagePayload & { problems: string[]; datasets?: DatasetInfo[] };

export function preview(spec: Spec, page: string, filters: FilterValues, language: string | undefined, signal: AbortSignal) {
  return call<Preview>("POST", "/preview", { spec: toServer(spec), page, filters: activeFilters(filters), language }, signal);
}

export function save(spec: Spec, revision: number | null, note: string) {
  return call<{ revision: number; problems: string[] }>("PUT", "/layout", { spec: toServer(spec), revision, note });
}

/** The draft the preview's tables page through. */
export function setDraft(spec: Spec) {
  draft = toServer(spec);
}

sources.rows = (widget, args, filters, language) =>
  call<TablePayload>("POST", "/rows", { spec: draft, widget, ...args, filters: activeFilters(filters), language });
sources.boundary = (key) => call("GET", `/boundaries/${encodeURIComponent(key)}`);
