// The owner's layout editor: the dashboard as viewers see it, from an unsaved draft,
// with widgets to select, drag, add and remove, pages (tabs) and filters. The draft is
// previewed on the server as it changes; Save stores it as one revision.
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { Filters } from "../components/Filters";
import { TooltipProvider } from "../components/Tooltip";
import type { FilterValues, Widget as Payload } from "../types";
import { houseAttrs, useDark, useHouseVars } from "../house";
import { Widget } from "../widgets/Widget";
import { EditorError, load, preview, save, setDraft, type Loaded, type Preview } from "./api";
import { Inspector } from "./Inspector";
import { AddPanel, PagePanel } from "./Panels";
import {
  GRAPHIC, MAIN, MAX_ROW, addGraphic, addScrolly, addStep, blank, calcFields, datasetOf, duplicate, duplicateStep,
  findScrolly, findStep, fits, freshId, insert, locate, move, moveGraphic, movePage, moveRow, moveStep, newWidget, nudge,
  plain, remove, removePage, removeStep, replace, setRow, typeInfo, unavailable, widgets, type Field, type Spec,
  type Target, type WidgetSpec,
} from "./spec";
import { ScrollyCanvas, ScrollyPanel, StepPanel } from "./StoryPanels";
import type { ScrollyPayload } from "../types";

type History = { past: Spec[]; now: Spec; future: Spec[] };
type Notice = { kind: "ok" | "error"; text: string; problems?: string[]; conflict?: boolean };
const ACCESS = { public: "Public", password: "Password", offline: "Offline" } as Record<string, string>;

/** A short, stable key for a widget's settings, so a changed widget remounts. */
function hash(text: string) {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (Math.imul(31, h) + text.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

const problemsOf = (problems: string[], id: string) =>
  problems.filter((p) => p.startsWith(`widget ${id}:`) || p.startsWith(`widget ${id} (`));

export function Editor() {
  const [meta, setMeta] = useState<Loaded | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [hist, setHist] = useState<History>({ past: [], now: blank(), future: [] });
  const [saved, setSaved] = useState<{ spec: Spec; revision: number | null }>({ spec: blank(), revision: null });
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  // A story's scrolly row or step, selected instead of a widget (StoryPanels.tsx).
  const [selRow, setSelRow] = useState<string | null>(null);
  const [selStep, setSelStep] = useState<string | null>(null);
  const [adding, setAdding] = useState<Target | null>(null);
  const [addingTo, setAddingTo] = useState<string | null>(null); // a scrolly row's graphic
  const [view, setView] = useState<Preview | null>(null);
  const [payloads, setPayloads] = useState<Map<string, Payload>>(new Map());
  const [invalid, setInvalid] = useState<{ text: string; problems: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [filters, setFilters] = useState<FilterValues>({});
  const [language, setLanguage] = useState<string | undefined>();
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [over, setOver] = useState<{ target: Target; key: string } | null>(null);
  const last = useRef<{ key?: string; at: number }>({ at: 0 });
  const leaving = useRef(false);

  const spec = hist.now;
  setDraft(spec);
  const pi = Math.min(page, spec.pages.length - 1);
  const rows = spec.pages[pi].rows;
  const ids = widgets(spec).map((w) => w.id);
  const dirty = useMemo(() => JSON.stringify(spec) !== JSON.stringify(saved.spec), [spec, saved.spec]);
  const dark = useDark(meta?.theme);
  const previewRef = useRef<HTMLDivElement>(null);
  useHouseVars(previewRef, meta?.theme, dark);
  // Each dataset's fields, from the latest preview (the draft's datasets), else the
  // saved layout's. Main gets the draft's top-level calculated fields at once.
  const sets = view?.datasets ?? meta?.datasets ?? [];
  const fieldsFor = useCallback((ds: string): Field[] => {
    const info = sets.find((x) => x.id === ds);
    const base = info?.fields ?? (ds === (spec.dataset ?? MAIN) ? meta?.fields ?? [] : []);
    if (ds !== MAIN || spec.datasets?.some((x: { id: string }) => x.id === MAIN)) return base;
    return [...base.filter((f) => !f.calculated), ...calcFields(spec)];
  }, [sets, meta, spec]);
  const fields = useMemo(() => fieldsFor(spec.dataset ?? MAIN), [fieldsFor, spec.dataset]);
  const layers = meta?.boundaries ?? [];
  const problems = view?.problems ?? [];

  useEffect(() => {
    load()
      .then((l) => {
        const s = l.spec ?? blank();
        setMeta(l);
        setHist({ past: [], now: s, future: [] });
        setSaved({ spec: s, revision: l.revision });
        document.title = `Edit layout · ${l.dashboard.title}`;
      })
      .catch((e) => setFailed(e instanceof EditorError && e.status === 401 ? "signin" : e.message));
  }, []);

  /** Apply an edit. Edits with the same `coalesce` key within a moment (typing in one
   * box) are one step for undo. */
  const change = useCallback((fn: (s: Spec) => Spec, coalesce?: string) => {
    setHist((h) => {
      const next = fn(h.now);
      if (next === h.now) return h;
      const now = Date.now();
      const same = !!coalesce && last.current.key === coalesce && now - last.current.at < 1500;
      last.current = { key: coalesce, at: now };
      return { past: same ? h.past : [...h.past.slice(-99), h.now], now: next, future: [] };
    });
  }, []);
  const undo = useCallback(() => setHist((h) => h.past.length ? { past: h.past.slice(0, -1), now: h.past[h.past.length - 1], future: [h.now, ...h.future] } : h), []);
  const redo = useCallback(() => setHist((h) => h.future.length ? { past: [...h.past, h.now], now: h.future[0], future: h.future.slice(1) } : h), []);

  // Preview the draft a moment after it stops changing.
  useEffect(() => {
    if (!meta) return;
    const ctl = new AbortController();
    const timer = setTimeout(async () => {
      setBusy(true);
      try {
        const p = await preview(spec, spec.pages[pi].id, filters, language, ctl.signal);
        setView(p);
        setPayloads((old) => {
          const m = new Map(old);
          for (const row of p.rows) for (const w of row) m.set(w.id, w);
          return m;
        });
        setInvalid(null);
      } catch (e) {
        if (ctl.signal.aborted) return;
        setInvalid({ text: e instanceof Error ? e.message : String(e), problems: e instanceof EditorError ? e.problems : [] });
      } finally {
        if (!ctl.signal.aborted) setBusy(false);
      }
    }, 300);
    return () => { clearTimeout(timer); ctl.abort(); };
  }, [meta, spec, pi, filters, language]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty && !leaving.current) e.preventDefault(); };
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [dirty]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.closest("input, textarea, select, [contenteditable]")) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo(); else undo();
      } else if (e.key === "Escape") {
        setSelected(null);
        setSelRow(null);
        setSelStep(null);
        setAdding(null);
        setAddingTo(null);
      }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [undo, redo]);

  // A selection whose widget, row or step is gone (undo, removal) no longer applies.
  useEffect(() => {
    if (selected && !locate(spec, selected)) setSelected(null);
    if (selRow && !findScrolly(spec, selRow)) setSelRow(null);
    if (selStep && !findStep(spec, selStep)) setSelStep(null);
  }, [spec, selected, selRow, selStep]);

  const doSave = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const r = await save(spec, saved.revision, "");
      setSaved({ spec, revision: r.revision });
      setNotice(r.problems.length
        ? { kind: "error", text: `Saved as revision #${r.revision}, with problems to fix:`, problems: r.problems }
        : { kind: "ok", text: `Saved as revision #${r.revision}. Viewers see it now.` });
    } catch (e) {
      if (e instanceof EditorError && e.status === 409) setNotice({ kind: "error", text: e.message, conflict: true });
      else setNotice({ kind: "error", text: e instanceof Error ? e.message : String(e), problems: e instanceof EditorError ? e.problems : [] });
    } finally {
      setSaving(false);
    }
  };

  const clear = () => { setSelected(null); setSelRow(null); setSelStep(null); setAdding(null); setAddingTo(null); };
  const select = (id: string | null) => { clear(); setSelected(id); };
  const selectRow = (id: string) => { clear(); setSelRow(id); };
  const selectStep = (id: string) => { clear(); setSelStep(id); };
  const startAdd = (t: Target) => { clear(); setAdding(t); };
  const pick = (type: string) => {
    const w = newWidget(type, fields, layers, ids);
    if (type === "image" && meta?.images.length) w.image = meta.images[0].key;
    if (addingTo) change((s) => addGraphic(s, addingTo, w));
    else if (adding) change((s) => insert(s, w, adding));
    else return;
    select(w.id);
  };
  const story = spec.format === "story";
  /** A new scrolly row at the end of this page, starting from a chart that fits the form. */
  const newScrolly = () => {
    const type = ["bar", "choropleth", "histogram", "kpi"].find((t) => !unavailable(t, fields, layers)) ?? "kpi";
    const made = addScrolly(spec, pi, rows.length, newWidget(type, fields, layers, ids));
    change(() => made.spec);
    selectRow(made.id);
  };
  const addPage = () => {
    const id = freshId(spec.pages.map((p) => p.id), "p");
    change((s) => ({ ...s, pages: [...s.pages, { id, title: `Page ${s.pages.length + 1}`, rows: [] }] }));
    setPage(spec.pages.length);
    select(null);
  };

  // -- dragging ---------------------------------------------------------------
  const endDrag = () => { setDrag(null); setOver(null); };
  const overCell = (e: DragEvent, r: number, i: number, id: string) => {
    if (!drag) return;
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const before = e.clientX < rect.left + rect.width / 2;
    const target: Target = { page: pi, row: r, index: before ? i : i + 1 };
    if (!fits(spec, target, drag)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const key = `${id}:${before ? "before" : "after"}`;
    if (over?.key !== key) setOver({ target, key });
  };
  const overGap = (e: DragEvent, row: number) => {
    if (!drag) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const key = `gap:${row}`;
    if (over?.key !== key) setOver({ target: { page: pi, row, newRow: true }, key });
  };
  const drop = (e: DragEvent) => {
    e.preventDefault();
    if (drag && over) change((s) => move(s, drag, over.target));
    endDrag();
  };

  if (failed === "signin") {
    return <div className="ed-message"><p>Your session ended.</p><a className="btn primary" href="/auth/login">Sign in again</a></div>;
  }
  if (failed) return <div className="ed-message"><p className="ed-error">{failed}</p><a className="btn" href="/admin">Back to your dashboards</a></div>;
  if (!meta) return <div className="ed-message"><p>Loading the layout…</p></div>;

  const sel = selected ? widgets(spec).find((w) => w.id === selected) ?? null : null;
  const selAt = selected ? locate(spec, selected) : null;
  const inGraphic = selAt?.in === "graphic" ? spec.pages[selAt.p].rows[selAt.r].id ?? null : null;
  const stepAt = selStep ? findStep(spec, selStep) : null;
  const stepRow = stepAt ? spec.pages[stepAt.p].rows[stepAt.r].id ?? null : null;
  const scrollyPayload = (id: string | null | undefined) => (id ? payloads.get(id) as ScrollyPayload | undefined : undefined);
  const gap = (row: number) => (
    <div className={`ed-gap${drag ? " active" : ""}${over?.key === `gap:${row}` ? " over" : ""}`}
      onDragOver={(e) => overGap(e, row)} onDragLeave={() => over?.key === `gap:${row}` && setOver(null)} onDrop={drop}>
      {drag && <span>Drop here for a row of its own</span>}
    </div>
  );
  const languages = (view?.languages ?? meta.languages).filter((l): l is string => !!l);

  return (
    <div className="ed">
      <header className="ed-top">
        <a className="ed-back" href={meta.dashboard.settings_url}>← Settings</a>
        <div className="ed-title">
          <strong>{meta.dashboard.title}</strong>
          <span className={`badge badge-${meta.dashboard.access}`}>{ACCESS[meta.dashboard.access] ?? meta.dashboard.access}</span>
          <span className="ed-state">
            {saving ? "Saving…" : dirty ? "Unsaved changes" : saved.revision ? `Saved · revision #${saved.revision}` : "No layout saved yet"}
          </span>
        </div>
        <div className="ed-actions">
          {languages.length > 1 && (
            <select aria-label="Preview language" value={language ?? view?.language ?? ""} onChange={(e) => setLanguage(e.target.value)}>
              {languages.map((l) => <option key={l} value={l}>{l}</option>)}
            </select>
          )}
          <button type="button" className="btn" onClick={undo} disabled={!hist.past.length} title="Undo (⌘Z)">↶ Undo</button>
          <button type="button" className="btn" onClick={redo} disabled={!hist.future.length} title="Redo (⇧⌘Z)">↷ Redo</button>
          <button type="button" className="btn" disabled={!dirty || saving}
            onClick={() => change(() => saved.spec)}>Discard</button>
          {meta.dashboard.access !== "offline" && (
            <a className="btn" href={meta.dashboard.view_url} target="_blank" rel="noopener">Open ↗</a>
          )}
          <button type="button" className="btn primary" disabled={!dirty || saving} onClick={doSave}>Save</button>
        </div>
      </header>

      {notice && (
        <div className={`ed-notice ${notice.kind}`} role="status">
          <span>{notice.text}</span>
          {notice.problems && notice.problems.length > 0 && <ul>{notice.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
          {notice.conflict && (
            <button type="button" className="btn" onClick={() => { leaving.current = true; location.reload(); }}>Load the latest (drops these changes)</button>
          )}
          <button type="button" className="ed-icon" aria-label="Dismiss" onClick={() => setNotice(null)}>✕</button>
        </div>
      )}
      {invalid && (
        <div className="ed-notice error" role="alert">
          <span>The preview stopped updating: {invalid.text}</span>
          {invalid.problems.length > 0 && <ul>{invalid.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
          <span className="ed-hint">Undo the last change, or fix it in the widget's Advanced JSON.</span>
        </div>
      )}

      <div className="ed-body">
        <div ref={previewRef} className={`viz-root ed-preview${dark ? " viz-dark" : ""}`} {...houseAttrs(meta.theme)}
          onClick={(e) => e.target === e.currentTarget && select(null)}>
          <TooltipProvider>
            <header className="dash-header">
              <div className="brand">
                {meta.logo && <img src={meta.logo} alt="" height={36} />}
                <h1>{view?.title ?? meta.dashboard.title}</h1>
              </div>
              <nav className="tabs ed-tabs" role="tablist">
                {spec.pages.map((p, i) => (
                  <button key={p.id} role="tab" aria-selected={i === pi} onClick={() => { setPage(i); select(null); }}>
                    {plain(p.title) || p.id}
                  </button>
                ))}
                <button type="button" className="ed-add-tab" onClick={addPage}>+ Page</button>
              </nav>
            </header>
            <Filters filters={view?.filters ?? []} values={filters} onChange={setFilters} />
            <main className={`dash ed-canvas${busy ? " ed-busy" : ""}`} onClick={(e) => e.target === e.currentTarget && select(null)}>
              {rows.length === 0 && (
                <div className="ed-empty">
                  <p>This page is empty.</p>
                  <button type="button" className="btn primary" onClick={() => startAdd({ page: pi, row: 0, newRow: true })}>+ Add a widget</button>
                </div>
              )}
              {rows.length > 0 && gap(0)}
              {rows.map((row, r) => (
                <Fragment key={r}>
                  <div className="ed-row">
                    <div className="ed-row-bar">
                      {row.scrolly ? (
                        <button type="button" className="ed-link ed-row-name" onClick={() => row.id && selectRow(row.id)}>Scrolly section</button>
                      ) : <span>Row {r + 1}</span>}
                      <button type="button" className="ed-icon" aria-label={`Move row ${r + 1} up`} disabled={r === 0}
                        onClick={() => change((s) => moveRow(s, pi, r, -1))}>↑</button>
                      <button type="button" className="ed-icon" aria-label={`Move row ${r + 1} down`} disabled={r === rows.length - 1}
                        onClick={() => change((s) => moveRow(s, pi, r, 1))}>↓</button>
                      {story && (
                        <select className="ed-width" aria-label={`Width of row ${r + 1}`} value={row.width ?? "wide"}
                          onChange={(e) => change((s) => setRow(s, pi, r, { width: e.target.value }))}>
                          <option value="column">Reading width</option>
                          <option value="wide">Wide</option>
                          <option value="full">Full width</option>
                        </select>
                      )}
                      {row.scrolly ? <span className="ed-note">{row.scrolly.steps.length} steps · click a step to edit it</span> : (
                        <button type="button" className="ed-link" disabled={row.widgets.length >= MAX_ROW}
                          title={row.widgets.length >= MAX_ROW ? "A row holds 6 widgets at most" : undefined}
                          onClick={() => startAdd({ page: pi, row: r, index: row.widgets.length })}>+ Add to this row</button>
                      )}
                    </div>
                    {row.scrolly && row.id && (
                      <ScrollyCanvas rowId={row.id} payload={scrollyPayload(row.id)} selectedStep={selStep} dark={dark} meta={meta}
                        filters={filters} language={language} dataVersion={view?.data_version ?? 0} onSelectStep={selectStep} />
                    )}
                    <div className="dash-row">
                      {row.widgets.map((w, i) => (
                        <Cell key={w.id} w={w} payload={payloads.get(w.id)} selected={w.id === selected}
                          hero={r === 0 && row.widgets.length === 1 && w.type === "kpi"}
                          problems={problemsOf(problems, w.id)} dragging={drag === w.id}
                          drop={over?.key === `${w.id}:before` ? "before" : over?.key === `${w.id}:after` ? "after" : null}
                          dark={dark} meta={meta} filters={filters} language={language} dataVersion={view?.data_version ?? 0}
                          onSelect={() => select(w.id)}
                          onDuplicate={() => { const d = duplicate(spec, w.id); change(() => d.spec); select(d.id); }}
                          onDelete={() => change((s) => remove(s, w.id))}
                          onDragStart={() => setDrag(w.id)} onDragEnd={endDrag}
                          onDragOver={(e) => overCell(e, r, i, w.id)} onDrop={drop} />
                      ))}
                    </div>
                  </div>
                  {gap(r + 1)}
                </Fragment>
              ))}
              {rows.length > 0 && (
                <button type="button" className="ed-add-row" onClick={() => startAdd({ page: pi, row: rows.length, newRow: true })}>
                  + Add a widget in a new row
                </button>
              )}
              {story && (
                <button type="button" className="ed-add-row" onClick={newScrolly}>+ Add a scrolly section</button>
              )}
            </main>
          </TooltipProvider>
        </div>

        {sel ? (
          <Inspector key={sel.id} w={sel} spec={spec} fields={fieldsFor(datasetOf(spec, sel))} layers={layers}
            problems={problemsOf(problems, sel.id)} datasets={sets}
            inGraphic={!!inGraphic} images={meta.images}
            onBack={inGraphic ? () => selectRow(inGraphic) : undefined}
            onChange={(w, coalesce) => change((s) => replace(s, sel.id, w), coalesce)}
            onType={(type) => change((s) => replace(s, sel.id, newWidget(type, fieldsFor(datasetOf(spec, sel)), layers, ids, sel)))}
            onNudge={(dir) => change((s) => nudge(s, sel.id, dir))}
            onDuplicate={() => { const d = duplicate(spec, sel.id); change(() => d.spec); select(d.id); }}
            onDelete={() => change((s) => remove(s, sel.id))}
            onClose={() => (inGraphic ? selectRow(inGraphic) : select(null))} />
        ) : selStep && stepAt ? (
          <StepPanel key={selStep} spec={spec} fields={fields} stepId={selStep} payload={scrollyPayload(stepRow)}
            problems={problems.filter((x) => x.startsWith(`step ${selStep}:`) || x.startsWith(`widget ${stepAt.step.text.id}:`))}
            onChange={(s, coalesce) => change(() => s, coalesce)}
            onText={(w) => change((s) => replace(s, w.id, w), `${w.id}.markdown`)}
            onMove={(d) => change((s) => moveStep(s, selStep, d))}
            onDuplicate={() => { const d = duplicateStep(spec, selStep); change(() => d.spec); selectStep(d.id); }}
            onDelete={() => { const back = stepRow; change((s) => removeStep(s, selStep)); if (back) selectRow(back); }}
            onBack={() => (stepRow ? selectRow(stepRow) : clear())} />
        ) : selRow ? (
          <ScrollyPanel spec={spec} fields={fields} rowId={selRow} onChange={(s, coalesce) => change(() => s, coalesce)}
            onSide={(side) => { const at = findScrolly(spec, selRow); if (at) change((s) => setRow(s, at.p, at.r, { side })); }}
            onSelect={(id) => select(id)} onSelectStep={selectStep}
            onMoveGraphic={(id, d) => change((s) => moveGraphic(s, id, d))}
            onRemoveGraphic={(id) => change((s) => remove(s, id))}
            onAddGraphic={() => { setAddingTo(selRow); setSelRow(null); }}
            onAddStep={() => { const d = addStep(spec, selRow); if (d.id) { change(() => d.spec); selectStep(d.id); } }}
            onMoveStep={(id, d) => change((s) => moveStep(s, id, d))}
            onRemove={() => {
              const at = findScrolly(spec, selRow);
              if (!at || !confirm("Delete this scrolly section and its steps? You can undo until you save.")) return;
              change((s) => { const c = structuredClone(s); c.pages[at.p].rows.splice(at.r, 1); return c; });
              clear();
            }}
            onClose={clear} />
        ) : addingTo ? (
          <AddPanel fields={fields} layers={layers} onPick={pick} only={GRAPHIC} onClose={() => selectRow(addingTo)}
            where="It goes in the section's graphic; choose which steps show it." />
        ) : adding ? (
          <AddPanel fields={fields} layers={layers} onPick={pick} onClose={() => setAdding(null)}
            where={adding.newRow ? "It goes in a row of its own; drag it beside another widget later." : `It goes at the end of row ${adding.row + 1}.`} />
        ) : (
          <PagePanel spec={spec} page={pi} images={meta.images} fields={fields} layers={layers} problems={problems} datasets={sets}
            sources={meta?.sources ?? []} onChange={(s, coalesce) => change(() => s, coalesce)}
            onMovePage={(delta) => { change((s) => movePage(s, pi, delta)); setPage(pi + delta); }}
            onRemovePage={() => {
              const n = rows.reduce((k, r) => k + r.widgets.length, 0);
              if (n && !confirm(`Delete this page and its ${n} ${n === 1 ? "widget" : "widgets"}? You can undo until you save.`)) return;
              change((s) => removePage(s, pi));
              setPage(Math.max(0, pi - 1));
            }} />
        )}
      </div>
    </div>
  );
}

type CellProps = {
  w: WidgetSpec;
  payload: Payload | undefined;
  selected: boolean;
  hero: boolean;
  problems: string[];
  dragging: boolean;
  drop: "before" | "after" | null;
  dark: boolean;
  meta: Loaded;
  filters: FilterValues;
  language: string | undefined;
  dataVersion: number;
  onSelect: () => void;
  onDuplicate: () => void;
  onDelete: () => void;
  onDragStart: () => void;
  onDragEnd: () => void;
  onDragOver: (e: DragEvent) => void;
  onDrop: (e: DragEvent) => void;
};

function Cell(p: CellProps) {
  const ref = useRef<HTMLDivElement>(null);
  // A widget just added or picked from the panel may be off screen.
  useEffect(() => {
    if (p.selected) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [p.selected]);
  const info = typeInfo(p.w.type);
  const label = plain(p.w.title) || p.meta.fields.find((f) => f.xpath === p.w.field)?.label || p.w.id;
  const stop = (fn: () => void) => (e: { stopPropagation: () => void }) => { e.stopPropagation(); fn(); };
  const key = `${p.w.id}:${hash(JSON.stringify(p.w))}`;
  const classes = ["ed-cell", p.selected && "selected", p.dragging && "dragging", p.drop && `drop-${p.drop}`, p.problems.length && "has-problem"];
  return (
    <div ref={ref} className={classes.filter(Boolean).join(" ")} onClick={p.onSelect} onDragOver={p.onDragOver} onDrop={p.onDrop}>
      <div className="ed-strip" draggable
        onDragStart={(e) => {
          e.dataTransfer.setData("text/plain", p.w.id);
          e.dataTransfer.effectAllowed = "move";
          if (ref.current) e.dataTransfer.setDragImage(ref.current, 24, 16);
          p.onDragStart();
        }}
        onDragEnd={p.onDragEnd}>
        <span className="ed-handle" title="Drag to move" aria-hidden="true">⠿</span>
        <span className={`ed-kind ed-kind-${p.w.type}`}>{info.label}</span>
        <span className="ed-strip-title" title={label}>{label}</span>
        {p.problems.length > 0 && <span className="ed-warn" title={p.problems.join("\n")}>Needs fixing</span>}
        <button type="button" className="ed-icon" title="Duplicate" aria-label={`Duplicate ${label}`} onClick={stop(p.onDuplicate)}>⧉</button>
        <button type="button" className="ed-icon" title="Delete" aria-label={`Delete ${label}`} onClick={stop(p.onDelete)}>✕</button>
      </div>
      <div className="ed-figure">
        {!p.payload ? (
          <div className="figure ed-pending">Working out the figures…</div>
        ) : p.payload.type === "custom" ? (
          <div className="figure ed-pending" style={{ minHeight: Math.min(p.w.height ?? 400, 240) }}>
            <strong>Custom HTML</strong>
            <span>It runs in its sandbox on the dashboard itself; open the dashboard after saving to see it.</span>
          </div>
        ) : (
          <Widget key={key} w={p.payload} hero={p.hero} dark={p.dark} basemap={p.meta.basemap} filters={p.filters}
            language={p.language} dataVersion={p.dataVersion} />
        )}
      </div>
    </div>
  );
}
