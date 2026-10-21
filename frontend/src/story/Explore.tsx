// An explore chapter (plans/story-plan.md, "Filters in a story"): the one place in a
// story where viewers filter and cross-filter. It starts from the story's unfiltered
// payload and refetches its own page when its filters or picks change.
import { useEffect, useState } from "react";
import { ApiError, activeFilters, fetchPage } from "../api";
import { Picks } from "../components/Picks";
import { Filters } from "../components/Filters";
import { CrossContext, type Pick } from "../cross";
import type { Basemap, Chapter, Filter, FilterValues, PagePayload } from "../types";
import { Rows } from "./Rows";

type Props = {
  chapter: Chapter;
  filters: Filter[];
  crossFilter: boolean;
  dark: boolean;
  basemap: Basemap | null;
  language?: string;
  dataVersion: number;
};

export function Explore({ chapter, filters, crossFilter, dark, basemap, language, dataVersion }: Props) {
  const [values, setValues] = useState<FilterValues>({});
  const [picks, setPicks] = useState<Pick[]>([]);
  const [own, setOwn] = useState<PagePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const narrowed = Object.keys(activeFilters(values)).length > 0 || picks.length > 0;

  useEffect(() => {
    if (!narrowed) {
      setOwn(null);
      return;
    }
    let stale = false;
    setLoading(true);
    fetchPage(chapter.id, values, language, picks)
      .then((p) => { if (!stale) { setOwn(p); setError(null); } })
      .catch((e) => {
        if (stale) return;
        // A layout change can take away a field the viewer had picked: start afresh.
        if (e instanceof ApiError && e.status === 400 && picks.length) setPicks([]);
        else setError(e instanceof ApiError ? e.message : "Couldn't apply the filters.");
      })
      .finally(() => { if (!stale) setLoading(false); });
    return () => { stale = true; };
  }, [chapter.id, values, picks, language, dataVersion, narrowed]);

  const cross = crossFilter ? {
    picks,
    toggle: (p: Pick) => setPicks((now) => {
      const same = now.find((x) => x.field === p.field);
      const rest = now.filter((x) => x.field !== p.field);
      return same?.value === p.value ? rest : [...rest, p];
    }),
  } : null;
  return (
    <CrossContext.Provider value={cross}>
      <div className="explore">
        <Filters filters={filters} values={values} onChange={setValues} />
        <Picks picks={picks} onChange={setPicks} />
        {error && <div className="banner">{error}</div>}
        <div className={`explore-rows${loading ? " loading" : ""}`} aria-busy={loading}>
          <Rows rows={own?.rows ?? chapter.rows} options={own?.row_options ?? chapter.row_options} dark={dark}
            basemap={basemap} filters={values} language={language} dataVersion={dataVersion} />
        </div>
      </div>
    </CrossContext.Provider>
  );
}
