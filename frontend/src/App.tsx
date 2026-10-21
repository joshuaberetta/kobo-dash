import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchPage } from "./api";
import { Picks } from "./components/Picks";
import { Filters } from "./components/Filters";
import { LanguageSelect, LiveStamp, StatusNote } from "./components/Meta";
import { CrossContext, type Pick } from "./cross";
import { TooltipProvider } from "./components/Tooltip";
import { FilterLabels } from "./components/Figure";
import { houseAttrs, useDark, useHouseVars } from "./house";
import { useLive } from "./live";
import type { FilterValues, PagePayload } from "./types";
import { Widget } from "./widgets/Widget";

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
  const dark = useDark(page?.theme);
  useHouseVars(rootRef, page?.theme, dark);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const p = await fetchPage(pageId, filters, language, picks);
      // The owner made it a story: the shell for that is the server's.
      if (p.format === "story") {
        location.reload();
        return;
      }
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

  const known = page ? { data_version: page.data_version, spec_revision: page.spec_revision, status,
    narrative_version: page.narrative_version ?? 0 } : null;
  const live = useLive(known, () => void load(), setStatus);

  if (!page) {
    return <div className="viz-root"><main className="dash"><p className="empty">{error ?? "Loading…"}</p></main></div>;
  }
  const intro = page.pages.find((p) => p.id === page.page)?.intro;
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
      {/* The tooltip inside .viz-root, so it takes the theme's surface and type. */}
      <div ref={rootRef} className={`viz-root${dark ? " viz-dark" : ""}`} {...houseAttrs(page.theme)}>
      <TooltipProvider>
        <header className="dash-header">
          <div className="brand">
            {page.logo && <img src={page.logo} alt="" height={36} />}
            <h1>{page.title}</h1>
          </div>
          <div className="dash-meta">
            <LiveStamp live={live} asOf={page.as_of} now={now} />
            <StatusNote status={status} />
            <LanguageSelect languages={page.languages} value={page.language} onChange={setLanguage} />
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
        <Picks picks={picks} onChange={setPicks} />
        {error && <div className="banner">{error}</div>}
        <FilterLabels.Provider value={Object.fromEntries(page.filters.map((f) => [f.id, f.label]))}>
        <main className={`dash${loading ? " loading" : ""}`} aria-busy={loading}>
          {intro && <p className="page-intro">{intro}</p>}
          {page.rows.map((row, i) => (
            <div className="dash-row" key={i}>
              {row.map((w) => (
                <Widget key={w.id} w={w} dark={dark} basemap={page.basemap ?? null} hero={i === 0 && row.length === 1 && w.type === "kpi"}
                  filters={filters} language={language} dataVersion={page.data_version} />
              ))}
            </div>
          ))}
        </main>
        </FilterLabels.Provider>
        <div className="footer">Built from KoboToolbox data{page.owner ? ` by ${page.owner}` : ""}.</div>
      </TooltipProvider>
      </div>
    </CrossContext.Provider>
  );
}
