// A story (plans/story-plan.md): the dashboard's pages as chapters of one scrolling
// page, under a cover, with a sticky chapter nav, a reading-progress bar and #links.
// Narrative chapters are never filtered; explore chapters are (Explore.tsx).
//
// Live updates: new data updates the numbers where they are, without moving the
// reader. A new layout doesn't re-render under them: a pill offers the reload.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ApiError, fetchStory } from "../api";
import { LanguageSelect, LiveStamp, StatusNote } from "../components/Meta";
import { FigureHeading } from "../components/Figure";
import { TooltipProvider } from "../components/Tooltip";
import { CrossContext } from "../cross";
import { houseAttrs, useDark, useHouseVars } from "../house";
import { useLive } from "../live";
import type { StoryPayload } from "../types";
import { Explore } from "./Explore";
import { Rows } from "./Rows";
import { StoryViewContext } from "./view";
import "./story.css";

/** How far down the viewport a chapter's top must come to be the current one. */
const SPY_LINE = 0.35;
/** The reader's choice of the list view, for this tab. */
const LIST_KEY = "kd-story-list";

/** "2026-10" in the story's language: "October 2026". */
function storyDate(date: string, language: string | null): string {
  const [y, m, d] = date.split("-").map(Number);
  const locale = language?.match(/\(([A-Za-z-]+)\)$/)?.[1];
  if (!m) return String(y);
  const opts: Intl.DateTimeFormatOptions = { year: "numeric", month: "long", ...(d ? { day: "numeric" } : {}) };
  try {
    return new Date(Date.UTC(y, m - 1, d || 1)).toLocaleDateString(locale, { ...opts, timeZone: "UTC" });
  } catch {
    return date;
  }
}

/** The chapter being read, the bar's progress and the address's #, all on scroll. */
function useScrollSpy(ids: string[], nav: React.RefObject<HTMLElement | null>, bar: React.RefObject<HTMLElement | null>) {
  const [active, setActive] = useState<string | null>(null);
  const key = ids.join(" ");
  useEffect(() => {
    let frame = 0;
    let last: string | null = null;
    const update = () => {
      frame = 0;
      const line = (nav.current?.offsetHeight ?? 0) + innerHeight * SPY_LINE;
      const list = key ? key.split(" ") : [];
      let current: string | null = null;
      for (const id of list) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top <= line) current = id;
      }
      const max = document.documentElement.scrollHeight - innerHeight;
      // A short last chapter never reaches the line: at the bottom, it's the one read.
      if (max > 0 && scrollY >= max - 2 && list.length) current = list[list.length - 1];
      if (bar.current) bar.current.style.transform = `scaleX(${max > 0 ? Math.min(1, scrollY / max) : 0})`;
      if (current === last) return;
      last = current;
      setActive(current);
      // replaceState, never pushState: Back still leaves the page.
      const url = current ? `#${current}` : location.pathname + location.search;
      if (current ? location.hash !== url : location.hash) history.replaceState(null, "", url);
    };
    const onScroll = () => { if (!frame) frame = requestAnimationFrame(update); };
    update();
    addEventListener("scroll", onScroll, { passive: true });
    addEventListener("resize", onScroll);
    return () => {
      cancelAnimationFrame(frame);
      removeEventListener("scroll", onScroll);
      removeEventListener("resize", onScroll);
    };
  }, [key, nav, bar]);
  return active;
}

export function Story() {
  const [story, setStory] = useState<StoryPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [language, setLanguage] = useState<string | undefined>();
  const [status, setStatus] = useState<string | null>(null);
  const [updated, setUpdated] = useState(false);
  const [now, setNow] = useState(Date.now());
  const rootRef = useRef<HTMLDivElement>(null);
  const navRef = useRef<HTMLElement>(null);
  const barRef = useRef<HTMLDivElement>(null);
  // The chapter to come back to once a new language has rendered.
  const keep = useRef<string | null>(null);
  const landed = useRef(false);
  const [list, setList] = useState(() => sessionStorage.getItem(LIST_KEY) === "1");
  const [printing, setPrinting] = useState(false);
  const dark = useDark(story?.theme);
  useHouseVars(rootRef, story?.theme, dark);

  const load = useCallback(async () => {
    try {
      const s = await fetchStory(language);
      setStory(s);
      setStatus(s.status);
      setError(null);
      document.title = s.title;
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load the story. Retrying with the next update.");
    }
  }, [language]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, []);

  const known = story ? { data_version: story.data_version, spec_revision: story.spec_revision, status } : null;
  const live = useLive(known, (what) => (what === "layout" ? setUpdated(true) : void load()), setStatus);

  const ids = story?.chapters.map((c) => c.id) ?? [];
  const active = useScrollSpy(ids, navRef, barRef);

  // A #link lands once the chapters exist; a new language comes back to its chapter.
  useLayoutEffect(() => {
    if (!story) return;
    const target = !landed.current ? decodeURIComponent(location.hash.slice(1)) : keep.current;
    landed.current = true;
    keep.current = null;
    if (target) document.getElementById(target)?.scrollIntoView();
  }, [story, list]);

  // Print is the list view: every step with its graphic in that step's state. flushSync,
  // so it has rendered before the browser lays out the printed page.
  useEffect(() => {
    const before = () => flushSync(() => setPrinting(true));
    const after = () => setPrinting(false);
    addEventListener("beforeprint", before);
    addEventListener("afterprint", after);
    return () => {
      removeEventListener("beforeprint", before);
      removeEventListener("afterprint", after);
    };
  }, []);

  // The current chapter's link stays in sight in a nav wider than the screen.
  useEffect(() => {
    const inner = navRef.current?.querySelector<HTMLElement>(".story-nav-in");
    const link = inner?.querySelector<HTMLElement>("a.on");
    if (inner && link) inner.scrollLeft = link.offsetLeft - (inner.clientWidth - link.clientWidth) / 2;
  }, [active]);

  if (!story) {
    return <div className="viz-root"><main className="dash"><p className="empty">{error ?? "Loading…"}</p></main></div>;
  }
  const s = story.story;
  const explore = story.chapters.find((c) => c.explore);
  const showNav = s.toc && story.chapters.length > 1;
  const scrolly = story.chapters.some((c) => c.rows.some((r) => r[0]?.type === "scrolly"));
  const toggleList = () => {
    keep.current = active;
    sessionStorage.setItem(LIST_KEY, list ? "0" : "1");
    setList(!list);
  };
  const changeLanguage = (l: string) => {
    keep.current = active;
    setLanguage(l);
  };
  return (
    <CrossContext.Provider value={null}>
      <div ref={rootRef} className={`viz-root story${dark ? " viz-dark" : ""}`} data-format="story" {...houseAttrs(story.theme)}>
      <TooltipProvider>
        <header className={`story-cover${s.cover?.src ? " has-photo" : ""}`}>
          {s.cover?.src && (
            <img className="story-cover-photo" src={s.cover.src} alt={s.cover.alt} width={s.cover.width} height={s.cover.height} />
          )}
          <div className="story-cover-in">
            {story.logo && <img className="story-logo" src={story.logo} alt="" height={36} />}
            <h1>{story.title}</h1>
            {s.dek && <p className="story-dek">{s.dek}</p>}
            {(s.byline || s.date) && (
              <p className="story-byline">
                {s.byline}
                {s.byline && s.date && <span aria-hidden="true"> · </span>}
                {s.date && <time dateTime={s.date}>{storyDate(s.date, story.language)}</time>}
              </p>
            )}
            <div className="dash-meta">
              <LiveStamp live={live} asOf={story.as_of} now={now} />
              <StatusNote status={status} />
              <LanguageSelect languages={story.languages} value={story.language} onChange={changeLanguage} />
            </div>
            <div className="story-cover-links">
              {explore && <a className="story-skip" href={`#${explore.id}`}>Skip to explore the data</a>}
              {scrolly && (
                <button className="story-view" aria-pressed={list} onClick={toggleList}>
                  {list ? "Read as a story" : "Read as a list"}
                </button>
              )}
            </div>
          </div>
        </header>
        {(showNav || s.progress) && (
          <nav ref={navRef} className={`story-nav${showNav ? "" : " bare"}`} aria-label="Chapters">
            {showNav && (
              <div className="story-nav-in">
                {story.chapters.map((c) => (
                  <a key={c.id} href={`#${c.id}`} className={active === c.id ? "on" : undefined}
                    aria-current={active === c.id ? "location" : undefined}>{c.title ?? c.id}</a>
                ))}
              </div>
            )}
            {s.progress && <div className="story-progress" aria-hidden="true"><div ref={barRef} /></div>}
          </nav>
        )}
        {error && <div className="banner">{error}</div>}
        <StoryViewContext.Provider value={list || printing ? "list" : "scroll"}>
        <FigureHeading.Provider value="h3">
        <main className="story-main">
          {story.chapters.map((c) => (
            <section key={c.id} id={c.id} className={`chapter${c.explore ? " chapter-explore" : ""}`}
              aria-labelledby={c.title ? `${c.id}-title` : undefined}>
              {(c.kicker || c.title || c.intro) && (
                <div className="chapter-head">
                  {c.kicker && <p className="chapter-kicker">{c.kicker}</p>}
                  {c.title && <h2 id={`${c.id}-title`}>{c.title}</h2>}
                  {c.intro && <p className="chapter-intro">{c.intro}</p>}
                </div>
              )}
              {c.explore ? (
                <Explore chapter={c} filters={story.filters} crossFilter={story.cross_filter !== false} dark={dark}
                  basemap={story.basemap ?? null} language={language} dataVersion={story.data_version} />
              ) : (
                <Rows rows={c.rows} options={c.row_options} dark={dark} basemap={story.basemap ?? null}
                  filters={{}} language={language} dataVersion={story.data_version} />
              )}
            </section>
          ))}
        </main>
        </FigureHeading.Provider>
        </StoryViewContext.Provider>
        <div className="footer">Built from KoboToolbox data{story.owner ? ` by ${story.owner}` : ""}.</div>
        {updated && (
          <div className="story-updated" role="status">
            This story was updated. <button className="pill" onClick={() => location.reload()}>Reload</button>
          </div>
        )}
      </TooltipProvider>
      </div>
    </CrossContext.Provider>
  );
}
