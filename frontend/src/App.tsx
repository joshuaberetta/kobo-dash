import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchPage } from "./api";
import { Filters } from "./components/Filters";
import { CrossContext, type Pick } from "./cross";
import { TooltipProvider } from "./components/Tooltip";
import { ago } from "./format";
import { useLive } from "./live";
import type { FilterValues, PagePayload } from "./types";
import { Widget } from "./widgets/Widget";

const STATUS: Record<string, string> = {
  token_refused: "This dashboard can't reach KoboToolbox at the moment; the figures are from the last update.",
  no_access: "This dashboard has lost access to its project; the figures are from the last update.",
  failing: "KoboToolbox isn't answering; the figures are from the last update.",
  too_large: "The project has grown too large to update; the figures are from the last update.",
};

function useTheme(p: PagePayload | null) {
  const preset = p?.theme?.preset ?? "kobo";
  const [osDark, setOsDark] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    const m = matchMedia("(prefers-color-scheme: dark)");
    const on = (e: MediaQueryListEvent) => setOsDark(e.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return preset === "dark" || (preset === "kobo" && osDark);
}

export function App() {
  const [page, setPage] = useState<PagePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [pageId, setPageId] = useState<string | undefined>();
  const [filters, setFilters] = useState<FilterValues>({});
  const [language, setLanguage] = useState<string | undefined>();
  const [picks, setPicks] = useState<Pick[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());
  const rootRef = useRef<HTMLDivElement>(null);
  const dark = useTheme(page);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const p = await fetchPage(pageId, filters, language, picks);
      setPage(p);
      setStatus(p.status);
      setError(null);
      document.title = p.title;
      // Filters that a layout change removed no longer apply.
      const ids = new Set(p.filters.map((f) => f.id));
      if (Object.keys(filters).some((k) => !ids.has(k)))
        setFilters(Object.fromEntries(Object.entries(filters).filter(([k]) => ids.has(k))));
    } catch (e) {
      // A layout change can take away a field the viewer had picked: start afresh.
      if (e instanceof ApiError && e.status === 400 && picks.length) {
        setPicks([]);
        return;
      }
      setError(e instanceof ApiError ? e.message : "Couldn't load the dashboard. Retrying with the next update.");
    } finally {
      setLoading(false);
    }
  }, [pageId, filters, language, picks]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    const accent = page?.theme?.accent;
    if (accent && rootRef.current) rootRef.current.style.setProperty("--accent", accent);
  }, [page?.theme?.accent]);

  const known = page ? { data_version: page.data_version, spec_revision: page.spec_revision, status } : null;
  const live = useLive(known, () => void load(), setStatus);

  if (!page) {
    return <div className="viz-root"><main className="dash"><p className="empty">{error ?? "Loading…"}</p></main></div>;
  }
  const languages = page.languages.filter((l): l is string => !!l);
  const cross = page.cross_filter === false ? null : {
    picks,
    toggle: (p: Pick) => setPicks((now) => {
      const same = now.find((x) => x.field === p.field);
      const rest = now.filter((x) => x.field !== p.field);
      return same?.value === p.value ? rest : [...rest, p];
    }),
  };
  return (
    <CrossContext.Provider value={cross}>
    <TooltipProvider>
      <div ref={rootRef} className={`viz-root${dark ? " viz-dark" : ""}`}>
        <header className="dash-header">
          <div className="brand">
            {page.logo && <img src={page.logo} alt="" height={36} />}
            <h1>{page.title}</h1>
          </div>
          <div className="dash-meta">
            <span title={live === "live" ? "Updates appear by themselves" : live === "polling" ? "Checking for updates every minute" : "Reconnecting"}>
              <span className={`live-dot${live === "live" || live === "polling" ? "" : " off"}`} />
              Updated {ago(page.as_of, now)}
            </span>
            {status && STATUS[status] && <span className="status-note">{STATUS[status]}</span>}
            {languages.length > 1 && (
              <label className="lang">
                <select aria-label="Language" value={page.language ?? ""} onChange={(e) => setLanguage(e.target.value)}>
                  {languages.map((l) => <option key={l} value={l}>{l}</option>)}
                </select>
              </label>
            )}
          </div>
          {page.pages.length > 1 ? (
            <nav className="tabs" role="tablist">
              {page.pages.map((p) => (
                <button key={p.id} role="tab" aria-selected={p.id === page.page} onClick={() => setPageId(p.id)}>{p.title ?? p.id}</button>
              ))}
            </nav>
          ) : <div style={{ height: "0.75rem" }} />}
        </header>
        <Filters filters={page.filters} values={filters} onChange={setFilters} />
        {picks.length > 0 && (
          <div className="picks" role="status">
            <span className="picks-lead">Showing only</span>
            {picks.map((p) => (
              <button key={p.field} className="chip picked-chip" onClick={() => setPicks((now) => now.filter((x) => x.field !== p.field))}
                aria-label={`Stop filtering by ${p.label}`}>
                {p.title ? <span className="picks-field">{p.title}: </span> : null}{p.label} <span aria-hidden="true">✕</span>
              </button>
            ))}
            {picks.length > 1 && <button className="reset" onClick={() => setPicks([])}>Clear all</button>}
          </div>
        )}
        {error && <div className="banner">{error}</div>}
        <main className={`dash${loading ? " loading" : ""}`} aria-busy={loading}>
          {page.rows.map((row, i) => (
            <div className="dash-row" key={i}>
              {row.map((w) => (
                <Widget key={w.id} w={w} dark={dark} basemap={page.basemap ?? null} hero={i === 0 && row.length === 1 && w.type === "kpi"}
                  filters={filters} language={language} dataVersion={page.data_version} />
              ))}
            </div>
          ))}
        </main>
        <div className="footer">Built from KoboToolbox data{page.owner ? ` by ${page.owner}` : ""}.</div>
      </div>
    </TooltipProvider>
    </CrossContext.Provider>
  );
}
