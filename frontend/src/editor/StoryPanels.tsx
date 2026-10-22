// The editor's story parts (plans/story-plan.md, step 4): the format and cover in the
// page panel, a scrolly row on the canvas (its steps as cards, each with its graphic in
// that step's state, or the real scroll view), and the panels for a scrolly row and
// for one step: what it shows, highlights and focuses on, and its text.
import { useEffect, useRef, useState } from "react";
import { fetchBoundary, type Feature } from "../api";
import { MarkContext } from "../cross";
import { StoryViewContext } from "../story/view";
import type { FilterValues, ScrollyPayload, StepPayload, Widget as Payload } from "../types";
import { Widget } from "../widgets/Widget";
import type { Loaded } from "./api";
import { Labeled, TextBox } from "./Inspector";
import {
  MAPS, MAX_GRAPHIC, MAX_STEPS, NAMED, RANKED, SPANNED, findScrolly, findStep, plain, setFormat, setPage, setStory,
  shownBy, typeInfo, updateStep, type Field, type Spec, type StepSpec, type Text, type WidgetSpec,
} from "./spec";

/** The format switch, a story's cover, and the chapter's own settings. */
export function StorySection({ spec, page, images, onChange }: {
  spec: Spec; page: number; images: { key: string }[]; onChange: (s: Spec, coalesce?: string) => void;
}) {
  const story = spec.format === "story";
  const st = spec.story ?? {};
  const p = spec.pages[page];
  return (
    <>
      <section className="ed-section">
        <h2>Format</h2>
        <div className="ed-segment" role="radiogroup" aria-label="Format">
          {(["dashboard", "story"] as const).map((f) => (
            <button key={f} type="button" role="radio" aria-checked={(story ? "story" : "dashboard") === f}
              onClick={() => onChange(setFormat(spec, f))}>{f === "story" ? "Story" : "Dashboard"}</button>
          ))}
        </div>
        <p className="ed-hint">{story
          ? "One scrolling page: the pages are its chapters, under a cover. Filters show only in explore chapters."
          : "Tabs of figures. A story reads the same pages as chapters of one scrolling page."}</p>
      </section>
      {story && (
        <section className="ed-section">
          <h2>Cover</h2>
          <Labeled label="Photo" hint={images.length ? "Behind the title, under a dark scrim." : "Upload images in the dashboard's settings."}>
            <select value={st.cover?.image ?? ""} onChange={(e) => onChange(setStory(spec, {
              cover: e.target.value ? { image: e.target.value, alt: st.cover?.alt ?? "Describe what the photo shows" } : undefined,
            }))}>
              <option value="">None: the style's header</option>
              {images.map((i) => <option key={i.key} value={i.key}>{i.key}</option>)}
            </select>
          </Labeled>
          {st.cover && (
            <TextBox label="Photo's alt text" value={st.cover.alt}
              onChange={(v) => onChange(setStory(spec, { cover: { ...st.cover, alt: v ?? "" } }), "story.cover.alt")} />
          )}
          <TextBox label="Standfirst" value={st.dek} placeholder="A sentence under the title"
            onChange={(v) => onChange(setStory(spec, { dek: v }), "story.dek")} />
          <TextBox label="Byline" value={st.byline} placeholder="Who made it"
            onChange={(v) => onChange(setStory(spec, { byline: v }), "story.byline")} />
          <Labeled label="Date" hint="YYYY, YYYY-MM or YYYY-MM-DD; the data's own age shows beside it.">
            <input type="text" value={st.date ?? ""} placeholder="2026-10" onChange={(e) => onChange(setStory(spec, { date: e.target.value }), "story.date")} />
          </Labeled>
          <label className="ed-check"><input type="checkbox" checked={st.toc !== false}
            onChange={(e) => onChange(setStory(spec, { toc: e.target.checked }))} /> Chapter list at the top</label>
          <label className="ed-check"><input type="checkbox" checked={st.progress !== false}
            onChange={(e) => onChange(setStory(spec, { progress: e.target.checked }))} /> Reading-progress bar</label>
        </section>
      )}
      {story && (
        <section className="ed-section">
          <h2>This chapter</h2>
          <TextBox label="Label" value={p.kicker} placeholder="e.g. Chapter 2"
            onChange={(v) => onChange(setPage(spec, page, { kicker: v }), `page.${p.id}.kicker`)} />
          <TextBox label="Introduction" value={p.intro} placeholder="A lede under the chapter's title"
            onChange={(v) => onChange(setPage(spec, page, { intro: v }), `page.${p.id}.intro`)} />
          <label className="ed-check"><input type="checkbox" checked={!!p.explore}
            onChange={(e) => onChange(setPage(spec, page, { explore: e.target.checked }))} /> Explore chapter</label>
          <small className="ed-hint">Readers filter and cross-filter here; every other chapter shows all the data.</small>
        </section>
      )}
    </>
  );
}

function marksOf(st: StepPayload) {
  return { step: st.id, names: st.marks, span: st.span, focus: st.focus };
}

type CanvasProps = {
  rowId: string;
  payload: ScrollyPayload | undefined;
  selectedStep: string | null;
  dark: boolean;
  meta: Loaded;
  filters: FilterValues;
  language: string | undefined;
  dataVersion: number;
  onSelectStep: (id: string) => void;
};

/** A scrolly row on the canvas: its steps as cards, or (Preview scrolling) the real thing. */
export function ScrollyCanvas(p: CanvasProps) {
  const [scroll, setScroll] = useState(false);
  const cards = useRef(new Map<string, HTMLLIElement>());
  // A step picked in the panel may be off screen.
  useEffect(() => {
    if (p.selectedStep) cards.current.get(p.selectedStep)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [p.selectedStep]);
  if (!p.payload) return <div className="figure ed-pending">Working out the figures…</div>;
  const graphic = new Map<string, Payload>(p.payload.graphic.map((g) => [g.id, g]));
  const common = { hero: false, dark: p.dark, basemap: p.meta.basemap, filters: p.filters, language: p.language, dataVersion: p.dataVersion };
  return (
    <div className="ed-scrolly">
      <div className="ed-buttons">
        <button type="button" className="btn" aria-pressed={scroll} onClick={() => setScroll(!scroll)}>
          {scroll ? "Show the steps" : "Preview scrolling"}</button>
      </div>
      {scroll ? (
        <StoryViewContext.Provider value="scroll">
          <div className="ed-scroll-preview"><Widget w={p.payload} {...common} /></div>
        </StoryViewContext.Provider>
      ) : (
        <ol className="ed-steps">
          {p.payload.steps.map((st, i) => (
            <li key={st.id} className={`ed-step${st.id === p.selectedStep ? " selected" : ""}`}
              ref={(el) => { if (el) cards.current.set(st.id, el); else cards.current.delete(st.id); }}
              onClick={(e) => { e.stopPropagation(); p.onSelectStep(st.id); }}>
              <div className="ed-step-text">
                <span className="ed-kind">Step {i + 1}</span>
                <Widget w={st.text} {...common} />
              </div>
              <div className="ed-step-graphic">
                {graphic.get(st.show)?.type === "custom" ? (
                  <div className="figure ed-pending"><strong>Custom HTML</strong><span>Open the dashboard after saving to see it.</span></div>
                ) : (
                  <MarkContext.Provider value={marksOf(st)}><Widget w={graphic.get(st.show)!} {...common} /></MarkContext.Provider>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/** A graphic widget as the lists name it: its type, then its title or its question. */
const label = (w: WidgetSpec, fields: Field[]) =>
  `${typeInfo(w.type).label}: ${plain(w.title) || fields.find((f) => f.xpath === w.field)?.label || w.id}`;

type RowPanelProps = {
  spec: Spec;
  fields: Field[];
  rowId: string;
  onChange: (s: Spec, coalesce?: string) => void;
  onSide: (side: string) => void;
  onSelect: (widgetId: string) => void;
  onSelectStep: (stepId: string) => void;
  onMoveGraphic: (id: string, delta: number) => void;
  onRemoveGraphic: (id: string) => void;
  onAddGraphic: () => void;
  onAddStep: () => void;
  onMoveStep: (id: string, delta: number) => void;
  onRemove: () => void;
  onClose: () => void;
};

/** A scrolly row: its side, its graphic widgets and its steps. */
export function ScrollyPanel(p: RowPanelProps) {
  const at = findScrolly(p.spec, p.rowId);
  if (!at) return null;
  const { sc } = at;
  const shown = (id: string) => sc.steps.some((st, i) => (st.show ?? (i === 0 ? sc.graphic[0].id : null)) === id);
  return (
    <aside className="ed-panel" aria-label="Edit scrolly section">
      <div className="ed-panel-head">
        <h2>Scrolly section</h2>
        <button type="button" className="ed-icon" aria-label="Close" onClick={p.onClose}>✕</button>
      </div>
      <p className="ed-hint">The graphic stays pinned while the steps' texts scroll past it; each step changes what it shows.</p>
      <Labeled label="Graphic on the">
        <select value={sc.side ?? "right"} onChange={(e) => p.onSide(e.target.value)}>
          <option value="right">Right</option>
          <option value="left">Left</option>
        </select>
      </Labeled>
      <section className="ed-section">
        <h2>Graphic</h2>
        <p className="ed-hint">One shows at a time; the first step shows the first.</p>
        <ul className="ed-filters">
          {sc.graphic.map((w, i) => (
            <li key={w.id}>
              <button type="button" className="ed-link" onClick={() => p.onSelect(w.id)}>{label(w, p.fields)}</button>
              <button type="button" className="ed-icon" aria-label={`Move ${label(w, p.fields)} up`} disabled={i === 0}
                onClick={() => p.onMoveGraphic(w.id, -1)}>↑</button>
              <button type="button" className="ed-icon" aria-label={`Remove ${label(w, p.fields)}`} disabled={sc.graphic.length < 2}
                title={shown(w.id) ? "Steps that show it go back to the first" : undefined} onClick={() => p.onRemoveGraphic(w.id)}>✕</button>
            </li>
          ))}
        </ul>
        <button type="button" className="btn" disabled={sc.graphic.length >= MAX_GRAPHIC} onClick={p.onAddGraphic}>+ Add to the graphic</button>
      </section>
      <section className="ed-section">
        <h2>Steps</h2>
        <ol className="ed-filters">
          {sc.steps.map((st, i) => (
            <li key={st.id}>
              <button type="button" className="ed-link" onClick={() => p.onSelectStep(st.id)}>
                {i + 1}. {(plain(st.text.markdown as Text) || st.id).slice(0, 48)}
              </button>
              <button type="button" className="ed-icon" aria-label={`Move step ${i + 1} up`} disabled={i === 0}
                onClick={() => p.onMoveStep(st.id, -1)}>↑</button>
              <button type="button" className="ed-icon" aria-label={`Move step ${i + 1} down`} disabled={i === sc.steps.length - 1}
                onClick={() => p.onMoveStep(st.id, 1)}>↓</button>
            </li>
          ))}
        </ol>
        <button type="button" className="btn" disabled={sc.steps.length >= MAX_STEPS} onClick={p.onAddStep}>+ Add a step</button>
      </section>
      <div className="ed-buttons ed-foot">
        <button type="button" className="btn danger" onClick={p.onRemove}>Delete the section</button>
      </div>
    </aside>
  );
}

type Option = { name: string; label: string };

/** What a graphic payload offers a step to highlight, by name. */
function namedOptions(g: Payload | undefined): Option[] {
  if (!g) return [];
  if (g.type === "ranking") return g.items.map((i) => ({ name: i.name, label: i.label }));
  if (g.type === "matrix") return g.rows.map((r) => ({ name: r.field, label: r.label }));
  if (g.type === "heatmap")
    return [...g.rows.map((r) => ({ name: r.field, label: r.label })), ...g.columns.map((c) => ({ name: c.name, label: c.label }))];
  if (g.type === "choropleth") return g.areas.map((a) => ({ name: a.code, label: a.label }));
  if (g.type === "bar" || g.type === "donut" || g.type === "tiles")
    return g.categories.filter((c) => !c.missing || c.name).map((c) => ({ name: c.name, label: c.label }));
  return [];
}

function Picks({ legend, options, value, onChange }: { legend: string; options: Option[]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <fieldset className="ed-field">
      <legend className="ed-label">{legend}</legend>
      {options.length === 0 && <small className="ed-hint">Nothing to pick yet: the preview shows what there is.</small>}
      {options.map((o) => (
        <label key={o.name} className="ed-check">
          <input type="checkbox" checked={value.includes(o.name)}
            onChange={(e) => onChange(e.target.checked ? [...value, o.name] : value.filter((v) => v !== o.name))} /> {o.label}
        </label>
      ))}
    </fieldset>
  );
}

type StepPanelProps = {
  spec: Spec;
  fields: Field[];
  stepId: string;
  payload: ScrollyPayload | undefined;
  problems: string[];
  onChange: (s: Spec, coalesce?: string) => void;
  onText: (w: WidgetSpec) => void;
  onMove: (delta: number) => void;
  onDuplicate: () => void;
  onDelete: () => void;
  onBack: () => void;
};

/** One step: the graphic widget it shows, what it highlights and where a map looks,
 * its text and its alt text. */
export function StepPanel(p: StepPanelProps) {
  const at = findStep(p.spec, p.stepId);
  const [areas, setAreas] = useState<Feature[]>([]);
  const step: StepSpec | undefined = at?.step;
  const shown = at ? shownBy(at.sc, at.i) : undefined;
  const layer = shown?.type === "map" ? shown.options?.boundary : shown?.type === "choropleth" ? shown.boundary : undefined;
  useEffect(() => {
    if (layer) fetchBoundary(layer).then((g) => setAreas(g.features)).catch(() => setAreas([]));
    else setAreas([]);
  }, [layer]);
  if (!at || !step || !shown) return null;
  const set = (patch: Partial<Omit<StepSpec, "id" | "text">>, coalesce?: string) => p.onChange(updateStep(p.spec, step.id, patch), coalesce);
  const g = p.payload?.graphic.find((x) => x.id === shown.id);
  const h = step.highlight as any;
  const mode = h === undefined ? "none" : Array.isArray(h) ? "names" : "top" in h ? "top" : "span";
  const f = step.focus as any;
  const fmode = f === undefined ? "keep" : f === "all" ? "all" : "bounds" in f ? "bounds" : "areas";
  const fAreas: string[] = f && typeof f === "object" ? ("area" in f ? [f.area] : f.areas ?? []) : [];
  const areaOptions = areas.map((a) => ({ name: a.code, label: a.name ?? a.code }));
  const dates = shown.type === "timeline";
  const span = mode === "span" ? h : { from: "", to: "" };
  const spanValue = (v: string) => (dates ? v : v === "" ? "" : Number(v));
  const text = step.text;
  const narrative = text.type === "narrative";
  return (
    <aside className="ed-panel" aria-label="Edit step">
      <div className="ed-panel-head">
        <h2>Step {at.i + 1} of {at.sc.steps.length}</h2>
        <button type="button" className="ed-icon" aria-label="Back to the section" onClick={p.onBack}>✕</button>
      </div>
      {p.problems.length > 0 && <ul className="ed-problems">{p.problems.map((x) => <li key={x}>{x}</li>)}</ul>}
      <Labeled label="Its text" hint={narrative
        ? "A narrative: its numbers are placeholders like {{w1.pct:yes}} and its sources cite findings like [[key]]. Viewers see it once it's published."
        : "Plain text, in Markdown."}>
        <select value={narrative ? "narrative" : "text"} onChange={(e) => p.onText(e.target.value === "narrative"
          ? { id: text.id, type: "narrative", kind: "primary", body: (text.markdown as Text) ?? "" }
          : { id: text.id, type: "text", markdown: (text.body as Text) ?? "" })}>
          <option value="text">Plain text</option>
          <option value="narrative">Narrative (live numbers, citations)</option>
        </select>
      </Labeled>
      {narrative && (
        <Labeled label="Kind">
          <select value={text.kind ?? "synthesis"} onChange={(e) => p.onText({ ...text, kind: e.target.value })}>
            <option value="primary">Survey findings</option>
            <option value="secondary">Secondary sources</option>
            <option value="synthesis">Synthesis</option>
            <option value="assessment">Author's assessment</option>
          </select>
        </Labeled>
      )}
      <TextBox label="Text" multiline value={narrative ? text.body : text.markdown}
        onChange={(v) => p.onText(narrative ? { ...text, body: v ?? "" } : { ...text, markdown: v ?? "" })} />
      <Labeled label="Shows">
        <select value={step.show ?? ""} onChange={(e) => set({ show: e.target.value || undefined, highlight: undefined, focus: undefined })}>
          <option value="">{at.i === 0 ? "The first graphic" : "What the step before shows"}</option>
          {at.sc.graphic.map((w) => <option key={w.id} value={w.id}>{label(w, p.fields)}</option>)}
        </select>
      </Labeled>
      {(NAMED.includes(shown.type) || SPANNED.includes(shown.type)) && (
        <Labeled label="Highlight" hint="The rest is dimmed; nothing is filtered.">
          <select value={mode} onChange={(e) => {
            const m = e.target.value;
            set({ highlight: m === "none" ? undefined : m === "top" ? { top: 1 } : m === "names" ? [] : { from: dates ? "" : 0, to: dates ? "" : 1 } });
          }}>
            <option value="none">Nothing</option>
            {RANKED.includes(shown.type) && <option value="top">The most common (follows the data)</option>}
            {NAMED.includes(shown.type) && <option value="names">These answers</option>}
            {SPANNED.includes(shown.type) && <option value="span">A range</option>}
          </select>
        </Labeled>
      )}
      {mode === "top" && (
        <Labeled label="How many">
          <input type="number" min={1} max={20} value={h.top} onChange={(e) => set({ highlight: { top: Math.max(1, Math.min(20, Number(e.target.value) || 1)) } })} />
        </Labeled>
      )}
      {mode === "names" && <Picks legend="Answers" options={namedOptions(g)} value={h} onChange={(v) => set({ highlight: v })} />}
      {mode === "span" && (
        <div className="ed-pair">
          <Labeled label="From"><input type={dates ? "date" : "number"} value={span.from} onChange={(e) => set({ highlight: { ...span, from: spanValue(e.target.value) } })} /></Labeled>
          <Labeled label="To"><input type={dates ? "date" : "number"} value={span.to} onChange={(e) => set({ highlight: { ...span, to: spanValue(e.target.value) } })} /></Labeled>
        </div>
      )}
      {MAPS.includes(shown.type) && (
        <>
          <Labeled label="The map looks at" hint="It stays there until a step moves it, and eases between views.">
            <select value={fmode} onChange={(e) => {
              const m = e.target.value;
              set({ focus: m === "keep" ? undefined : m === "all" ? "all" : m === "areas" ? { areas: areaOptions.slice(0, 1).map((a) => a.name) } : { bounds: [-180, -60, 180, 75] } });
            }}>
              <option value="keep">Where the step before left it</option>
              <option value="all">The whole map</option>
              {layer && <option value="areas">Some areas</option>}
              <option value="bounds">A box</option>
            </select>
          </Labeled>
          {fmode === "areas" && (
            <Picks legend="Areas" options={areaOptions} value={fAreas}
              onChange={(v) => set({ focus: v.length ? { areas: v } : undefined })} />
          )}
          {fmode === "bounds" && (
            <div className="ed-pair">
              {["West", "South", "East", "North"].map((name, k) => (
                <Labeled key={name} label={name}>
                  <input type="number" step="any" value={f.bounds[k]} onChange={(e) => {
                    const b = [...f.bounds];
                    b[k] = Number(e.target.value);
                    set({ focus: { bounds: b } }, `${step.id}.bounds`);
                  }} />
                </Labeled>
              ))}
            </div>
          )}
        </>
      )}
      <TextBox label="Alt text" value={step.alt} placeholder="Said for screen readers; written for you when left empty"
        onChange={(v) => set({ alt: v }, `${step.id}.alt`)} />
      <div className="ed-buttons">
        <button type="button" className="btn" disabled={at.i === 0} onClick={() => p.onMove(-1)}>↑ Earlier</button>
        <button type="button" className="btn" disabled={at.i === at.sc.steps.length - 1} onClick={() => p.onMove(1)}>↓ Later</button>
      </div>
      <div className="ed-buttons ed-foot">
        <button type="button" className="btn" onClick={p.onDuplicate}>Duplicate</button>
        <button type="button" className="btn danger" onClick={p.onDelete}>{at.sc.steps.length < 2 ? "Delete the section" : "Delete step"}</button>
      </div>
    </aside>
  );
}
