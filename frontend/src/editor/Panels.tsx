// The side panel when no widget is selected: the page (its title, order, removal) and
// the dashboard's filters; and the picker for a new widget.
import { FieldPick, TextBox } from "./Inspector";
import {
  DATE, NUMBER, SM, SO, TEXT, TYPES, freshId, unavailable, usable,
  type Field, type FilterSpec, type Layer, type Spec,
} from "./spec";

const FILTER_KIND: Record<string, FilterSpec["kind"]> = {
  [SO]: "select", [SM]: "select", [TEXT]: "select", [DATE]: "date_range", [NUMBER]: "number_range",
};
const KIND_LABEL = { select: "Choices", date_range: "Date range", number_range: "Number range" };

export function AddPanel(props: { fields: Field[]; layers: Layer[]; where: string; onPick: (type: string) => void; onClose: () => void }) {
  return (
    <aside className="ed-panel" aria-label="Add a widget">
      <div className="ed-panel-head">
        <h2>Add a widget</h2>
        <button type="button" className="ed-icon" aria-label="Close" onClick={props.onClose}>✕</button>
      </div>
      <p className="ed-hint">{props.where}</p>
      <div className="ed-types">
        {TYPES.map((t) => {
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
  page: number;
  fields: Field[];
  problems: string[];
  onChange: (spec: Spec, coalesce?: string) => void;
  onMovePage: (delta: number) => void;
  onRemovePage: () => void;
};

export function PagePanel({ spec, page, fields, problems, onChange, onMovePage, onRemovePage }: PageProps) {
  const p = spec.pages[page];
  const filters = spec.filters ?? [];
  const setFilters = (next: FilterSpec[]) => {
    const s = structuredClone(spec);
    if (next.length) s.filters = next;
    else delete s.filters;
    onChange(s);
  };
  const filterable = usable(fields).filter((f) => FILTER_KIND[f.kind]);
  const count = p.rows.reduce((n, r) => n + r.widgets.length, 0);
  return (
    <aside className="ed-panel" aria-label="Page and filters">
      {problems.length > 0 && (
        <section className="ed-section">
          <h2>To fix</h2>
          <p className="ed-hint">The layout still saves; these widgets show nothing until fixed.</p>
          <ul className="ed-problems">{problems.map((x) => <li key={x}>{x}</li>)}</ul>
        </section>
      )}
      <section className="ed-section">
        <h2>This page</h2>
        <TextBox label="Tab title" value={p.title} placeholder={p.id}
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
