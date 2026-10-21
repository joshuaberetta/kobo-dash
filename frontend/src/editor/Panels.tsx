// The side panel when no widget is selected: the page (its title, order, removal) and
// the dashboard's filters; and the picker for a new widget.
import { useEffect, useState } from "react";
import { FieldPick, TextBox } from "./Inspector";
import { StorySection } from "./StoryPanels";
import {
  DATE, MAIN, NUMBER, SM, SO, TEXT, TYPES, calcTemplates, freshId, unavailable, usable, widgets,
  type DatasetInfo, type Field, type FilterSpec, type Layer, type Source, type Spec,
} from "./spec";

const FILTER_KIND: Record<string, FilterSpec["kind"]> = {
  [SO]: "select", [SM]: "select", [TEXT]: "select", [DATE]: "date_range", [NUMBER]: "number_range",
};
const KIND_LABEL = { select: "Choices", date_range: "Date range", number_range: "Number range" };

export function AddPanel(props: { fields: Field[]; layers: Layer[]; where: string; onPick: (type: string) => void; onClose: () => void; only?: string[] }) {
  return (
    <aside className="ed-panel" aria-label="Add a widget">
      <div className="ed-panel-head">
        <h2>Add a widget</h2>
        <button type="button" className="ed-icon" aria-label="Close" onClick={props.onClose}>✕</button>
      </div>
      <p className="ed-hint">{props.where}</p>
      <div className="ed-types">
        {TYPES.filter((t) => !props.only || props.only.includes(t.type)).map((t) => {
          const why = unavailable(t.type, props.fields, props.layers);
          return (
            <button key={t.type} type="button" className={`ed-type ed-type-${t.type}`} disabled={!!why} onClick={() => props.onPick(t.type)}
              title={why ?? undefined}>
              <span className="ed-type-icon" aria-hidden="true" />
              <strong>{t.label}</strong>
              <small>{why ?? t.blurb}</small>
            </button>
          );
        })}
      </div>
    </aside>
  );
}

type PageProps = {
  spec: Spec;
  images: { key: string }[];
  page: number;
  fields: Field[];
  layers: Layer[];
  problems: string[];
  datasets: DatasetInfo[];
  sources: Source[];
  onChange: (spec: Spec, coalesce?: string) => void;
  onMovePage: (delta: number) => void;
  onRemovePage: () => void;
};

export function PagePanel({ spec, page, images, fields, layers, problems, datasets, sources, onChange, onMovePage, onRemovePage }: PageProps) {
  const p = spec.pages[page];
  const filters = spec.filters ?? [];
  const setFilters = (next: FilterSpec[]) => {
    const s = structuredClone(spec);
    if (next.length) s.filters = next;
    else delete s.filters;
    onChange(s);
  };
  const filterable = usable(fields).filter((f) => FILTER_KIND[f.kind]);
  const count = p.rows.reduce((n, r) => n + (r.scrolly ? r.scrolly.graphic.length + r.scrolly.steps.length : r.widgets.length), 0);
  return (
    <aside className="ed-panel" aria-label="Page and filters">
      {problems.length > 0 && (
        <section className="ed-section">
          <h2>To fix</h2>
          <p className="ed-hint">The layout still saves; these widgets show nothing until fixed.</p>
          <ul className="ed-problems">{problems.map((x) => <li key={x}>{x}</li>)}</ul>
        </section>
      )}
      <StorySection spec={spec} page={page} images={images} onChange={onChange} />
      <section className="ed-section">
        <h2>{spec.format === "story" ? "Chapter" : "This page"}</h2>
        <TextBox label={spec.format === "story" ? "Chapter title" : "Tab title"} value={p.title} placeholder={p.id}
          onChange={(v) => {
            const s = structuredClone(spec);
            if (v === undefined) delete s.pages[page].title;
            else s.pages[page].title = v;
            onChange(s, `page.${p.id}.title`);
          }} />
        <p className="ed-hint">{count} {count === 1 ? "widget" : "widgets"}. Tabs show when there is more than one page.</p>
        {spec.pages.length > 1 && (
          <div className="ed-buttons">
            <button type="button" className="btn" disabled={page === 0} onClick={() => onMovePage(-1)}>← Move tab</button>
            <button type="button" className="btn" disabled={page === spec.pages.length - 1} onClick={() => onMovePage(1)}>Move tab →</button>
            <button type="button" className="btn danger" onClick={onRemovePage}>Delete page</button>
          </div>
        )}
      </section>
      <section className="ed-section">
        <h2>Filters</h2>
        <p className="ed-hint">Viewers set these above the figures; they apply on every page.</p>
        {filters.length > 0 && (
          <ul className="ed-filters">
            {filters.map((f, i) => (
              <li key={f.id}>
                <div>
                  <strong>{fields.find((x) => x.xpath === f.field)?.label ?? f.field}</strong>
                  <small> · {KIND_LABEL[f.kind]}</small>
                </div>
                <button type="button" className="ed-icon" aria-label="Move filter up" disabled={i === 0}
                  onClick={() => { const v = [...filters]; [v[i - 1], v[i]] = [v[i], v[i - 1]]; setFilters(v); }}>↑</button>
                <button type="button" className="ed-icon" aria-label="Remove filter" onClick={() => setFilters(filters.filter((x) => x.id !== f.id))}>✕</button>
              </li>
            ))}
          </ul>
        )}
        <FieldPick label="Add a filter on" fields={filterable} value={undefined} optional="Choose a question…"
          onChange={(v) => {
            const f = fields.find((x) => x.xpath === v);
            if (!f) return;
            setFilters([...filters, { id: freshId(filters.map((x) => x.id), "f"), field: f.xpath, kind: FILTER_KIND[f.kind] }]);
          }} />
      </section>
      <section className="ed-section">
        <h2>Cross-filtering</h2>
        <label className="ed-check">
          <input type="checkbox" checked={spec.cross_filter !== false} onChange={(e) => {
            const s = structuredClone(spec);
            if (e.target.checked) delete s.cross_filter;
            else s.cross_filter = false;
            onChange(s);
          }} />
          <span>Viewers click a bar, slice, tile or area to filter everything else by it</span>
        </label>
      </section>
      <Calculated spec={spec} fields={fields} layers={layers} onChange={onChange} />
      <Data spec={spec} datasets={datasets} sources={sources} onChange={onChange} />
      <section className="ed-section ed-tips">
        <h2>How to</h2>
        <ul>
          <li>Click a widget to edit it.</li>
          <li>Drag a widget by its handle <b>⠿</b> to move it: beside another, or between rows for a row of its own.</li>
          <li>Up to 6 widgets share a row.</li>
          <li>Nothing changes for viewers until you <b>Save</b>; each save can be undone from the settings' History.</li>
        </ul>
      </section>
    </aside>
  );
}

const KIND_NAMES: Record<string, string> = {
  cases: "Categories from conditions", bands: "Number bands", sum: "Sum", difference: "Difference",
  ratio: "Ratio", count_selected: "Number of choices", duration: "Time between", area: "Area from location",
};

/** The spec's calculated fields: added from a template, then edited as JSON; widgets
 * and filters use them as calc:<id>. */
function Calculated({ spec, fields, layers, onChange }: { spec: Spec; fields: Field[]; layers: Layer[]; onChange: (s: Spec, coalesce?: string) => void }) {
  const list: Record<string, any>[] = spec.calculated ?? [];
  const [open, setOpen] = useState<string | null>(null);
  const setList = (next: Record<string, any>[]) => {
    const s = structuredClone(spec);
    if (next.length) s.calculated = next;
    else delete s.calculated;
    onChange(s);
  };
  const templates = calcTemplates(fields.filter((f) => !f.calculated), layers);
  const used = (id: string) => JSON.stringify([widgets(spec), spec.filters ?? []]).includes(`"calc:${id}"`);
  return (
    <section className="ed-section">
      <h2>Calculated fields</h2>
      <p className="ed-hint">Values worked out from each submission, such as groups, bands, totals or durations.
        Use them like questions in widgets and filters.</p>
      {list.length > 0 && (
        <ul className="ed-filters">
          {list.map((c, i) => (
            <li key={c.id} className="ed-calc">
              <div>
                <strong>{typeof c.label === "string" ? c.label : c.id}</strong>
                <small> · {KIND_NAMES[c.kind] ?? c.kind}</small>
              </div>
              <button type="button" className="ed-icon" aria-label={`Edit ${c.id}`} onClick={() => setOpen(open === c.id ? null : c.id)}>✎</button>
              <button type="button" className="ed-icon" aria-label={`Remove ${c.id}`}
                title={used(c.id) ? "Widgets or filters use it; they will show a problem" : undefined}
                onClick={() => setList(list.filter((_, j) => j !== i))}>✕</button>
              {open === c.id && <CalcJson value={c} onApply={(v) => { setList(list.map((x, j) => (j === i ? v : x))); setOpen(v.id); }} />}
            </li>
          ))}
        </ul>
      )}
      <div className="ed-field">
        <label className="ed-label" htmlFor="calc-add">Add a calculated field</label>
        <select id="calc-add" value="" onChange={(e) => {
          const t = templates[Number(e.target.value)];
          if (!t) return;
          const id = freshId(list.map((c) => c.id), "c");
          setList([...list, t.make(id)]);
          setOpen(id);
        }}>
          <option value="">Start from…</option>
          {templates.map((t, i) => <option key={t.label} value={i}>{t.label}</option>)}
        </select>
      </div>
    </section>
  );
}

function CalcJson({ value, onApply }: { value: Record<string, any>; onApply: (v: Record<string, any>) => void }) {
  const text = JSON.stringify(value, null, 2);
  const [draft, setDraft] = useState(text);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setDraft(text), [text]);
  return (
    <div className="ed-calc-json">
      <textarea className="ed-code" rows={10} spellCheck={false} value={draft} aria-label={`${value.id} as JSON`}
        onChange={(e) => setDraft(e.target.value)} />
      <small className="ed-hint">Use it as <code>calc:{value.id}</code>. The preview checks it.</small>
      {error && <p className="ed-error">{error}</p>}
      <button type="button" className="btn" disabled={draft === text} onClick={() => {
        try {
          const v = JSON.parse(draft);
          if (!v || typeof v !== "object" || typeof v.id !== "string" || typeof v.kind !== "string") throw new Error("It needs an id and a kind.");
          setError(null);
          onApply(v);
        } catch (e) {
          setError(e instanceof Error ? e.message : String(e));
        }
      }}>Apply</button>
    </div>
  );
}

/** The layout's datasets: which one widgets read by default, what each found in the
 * data, and each definition as JSON (the assistant usually writes them). */
function Data({ spec, datasets, sources, onChange }: {
  spec: Spec; datasets: DatasetInfo[]; sources: Source[]; onChange: (s: Spec, coalesce?: string) => void;
}) {
  const defs: Record<string, any>[] = spec.datasets ?? [];
  const [open, setOpen] = useState<string | null>(null);
  const setDefs = (next: Record<string, any>[]) => {
    const s = structuredClone(spec);
    if (next.length) s.datasets = next;
    else delete s.datasets;
    if (s.dataset && !next.some((x) => x.id === s.dataset)) delete s.dataset;
    onChange(s);
  };
  if (!defs.length && sources.length < 2) return null;
  return (
    <section className="ed-section" aria-label="Data">
      <h2>Data</h2>
      <p className="ed-hint">Datasets combine the dashboard's projects and tables: rounds appended, questions
        matched up, records linked by an id. Your assistant usually writes them; check what each found.</p>
      {defs.length > 0 && (
        <div className="ed-field">
          <label className="ed-label" htmlFor="data-default">Widgets read, unless they say otherwise</label>
          <select id="data-default" value={spec.dataset ?? MAIN} onChange={(e) => {
            const s = structuredClone(spec);
            if (e.target.value === MAIN) delete s.dataset;
            else s.dataset = e.target.value;
            onChange(s);
          }}>
            {datasets.map((d) => <option key={d.id} value={d.id}>{d.id === MAIN && d.label === MAIN ? "The first project" : d.label}</option>)}
          </select>
        </div>
      )}
      <ul className="ed-filters ed-datasets">
        {datasets.filter((d) => d.id !== MAIN || defs.some((x) => x.id === MAIN)).map((d) => {
          const i = defs.findIndex((x) => x.id === d.id);
          const lines = d.lines ?? [];
          return (
            <li key={d.id} className="ed-calc" aria-label={`Dataset ${d.id}`}>
              <div>
                <strong>{d.label}</strong>
                <small> · {d.error ? "not built" : `${d.rows ?? 0} rows`}</small>
              </div>
              {i >= 0 && <button type="button" className="ed-icon" aria-label={`Edit ${d.id}`} onClick={() => setOpen(open === d.id ? null : d.id)}>✎</button>}
              {i >= 0 && <button type="button" className="ed-icon" aria-label={`Remove ${d.id}`}
                onClick={() => setDefs(defs.filter((_, j) => j !== i))}>✕</button>}
              {d.error && <p className="ed-error">{d.error}</p>}
              {lines.length > 0 && <ul className="ed-report">{lines.map((x) => <li key={x}>{x}</li>)}</ul>}
              {open === d.id && i >= 0 && (
                <DatasetJson value={defs[i]} onApply={(v) => { setDefs(defs.map((x, j) => (j === i ? v : x))); setOpen(v.id); }} />
              )}
            </li>
          );
        })}
      </ul>
      <button type="button" className="btn" onClick={() => {
        const id = freshId(defs.map((x) => x.id).concat(MAIN), "data");
        setDefs([...defs, { id, from: sources.map((x) => ({ source: x.alias, round: x.name ?? x.alias })) }]);
        setOpen(id);
      }}>Add a dataset (every project, appended)</button>
    </section>
  );
}

function DatasetJson({ value, onApply }: { value: Record<string, any>; onApply: (v: Record<string, any>) => void }) {
  const text = JSON.stringify(value, null, 2);
  const [draft, setDraft] = useState(text);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setDraft(text), [text]);
  return (
    <details className="ed-calc-json" open>
      <summary>Advanced: the definition as JSON</summary>
      <textarea className="ed-code" rows={14} spellCheck={false} value={draft} aria-label={`${value.id} as JSON`}
        onChange={(e) => setDraft(e.target.value)} />
      <small className="ed-hint">Steps: rename, recode, cast, coalesce, normalize, where, dedupe, lookup, rollup. The preview checks it.</small>
      {error && <p className="ed-error">{error}</p>}
      <button type="button" className="btn" disabled={draft === text} onClick={() => {
        try {
          const v = JSON.parse(draft);
          if (!v || typeof v !== "object" || typeof v.id !== "string" || !Array.isArray(v.from)) throw new Error("It needs an id and a from list.");
          setError(null);
          onApply(v);
        } catch (e) {
          setError(e instanceof Error ? e.message : String(e));
        }
      }}>Apply</button>
    </details>
  );
}
