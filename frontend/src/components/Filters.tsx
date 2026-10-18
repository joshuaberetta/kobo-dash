// The filter row: one line above everything it scopes. Date ranges come first, with
// presets before the custom range.
import { useEffect, useRef, useState } from "react";
import type { Filter, FilterValues } from "../types";

type Props = { filters: Filter[]; values: FilterValues; onChange: (v: FilterValues) => void };

function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node))
        setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  return { open, setOpen, ref };
}

const iso = (d: Date) => d.toISOString().slice(0, 10);
const PRESETS: [string, number | null][] = [["Last 7 days", 7], ["Last 30 days", 30], ["Last 90 days", 90], ["All time", null]];

function DateRange({ f, value, set }: { f: Filter; value: any; set: (v: unknown) => void }) {
  const p = usePopover();
  const label = value?.from || value?.to ? `${value.from ?? "…"} – ${value.to ?? "…"}` : "All time";
  return (
    <div className="filter" ref={p.ref}>
      <button aria-pressed={!!value} aria-expanded={p.open} onClick={() => p.setOpen(!p.open)}>
        {f.label}: {label}
      </button>
      {p.open && (
        <div className="popover">
          {PRESETS.map(([name, days]) => {
            const v = days === null ? null : { from: iso(new Date(Date.now() - (days - 1) * 864e5)), to: iso(new Date()) };
            const on = days === null ? !value : value?.from === v?.from && value?.to === v?.to;
            return (
              <button key={name} className="row" onClick={() => { set(v); p.setOpen(false); }}>
                <span className="check">{on ? "✓" : ""}</span>{name}
              </button>
            );
          })}
          <div className="footer">
            <label>From<input type="date" value={value?.from ?? ""} onChange={(e) => set({ ...value, from: e.target.value || undefined })} /></label>
            <label>To<input type="date" value={value?.to ?? ""} onChange={(e) => set({ ...value, to: e.target.value || undefined })} /></label>
          </div>
        </div>
      )}
    </div>
  );
}

function Select({ f, value, set }: { f: Filter; value: any; set: (v: unknown) => void }) {
  const p = usePopover();
  const chosen: string[] = Array.isArray(value) ? value : [];
  const names = new Map((f.choices ?? []).map((c) => [c.name, c.label]));
  const label = chosen.length === 0 ? "All" : chosen.length === 1 ? names.get(chosen[0]) ?? chosen[0] : `${chosen.length} chosen`;
  const toggle = (name: string) =>
    set(chosen.includes(name) ? chosen.filter((c) => c !== name) : [...chosen, name]);
  return (
    <div className="filter" ref={p.ref}>
      <button aria-pressed={chosen.length > 0} aria-expanded={p.open} onClick={() => p.setOpen(!p.open)}>
        {f.label}: {label}
      </button>
      {p.open && (
        <div className="popover" role="listbox" aria-multiselectable="true">
          {(f.choices ?? []).map((c) => (
            <button key={c.name} className="row" role="option" aria-selected={chosen.includes(c.name)} onClick={() => toggle(c.name)}>
              <span className="check">{chosen.includes(c.name) ? "✓" : ""}</span>{c.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function NumberRange({ f, value, set }: { f: Filter; value: any; set: (v: unknown) => void }) {
  const p = usePopover();
  const label = value?.min !== undefined || value?.max !== undefined ? `${value.min ?? "…"} – ${value.max ?? "…"}` : "Any";
  const num = (s: string) => (s === "" ? undefined : Number(s));
  return (
    <div className="filter" ref={p.ref}>
      <button aria-pressed={!!value} aria-expanded={p.open} onClick={() => p.setOpen(!p.open)}>{f.label}: {label}</button>
      {p.open && (
        <div className="popover"><div className="footer">
          <label>At least<input type="number" value={value?.min ?? ""} onChange={(e) => set({ ...value, min: num(e.target.value) })} /></label>
          <label>At most<input type="number" value={value?.max ?? ""} onChange={(e) => set({ ...value, max: num(e.target.value) })} /></label>
        </div></div>
      )}
    </div>
  );
}

export function Filters({ filters, values, onChange }: Props) {
  if (!filters.length) return null;
  const ordered = [...filters].sort((a, b) => Number(b.kind === "date_range") - Number(a.kind === "date_range"));
  const set = (id: string) => (v: unknown) => {
    const next = { ...values };
    const empty = v === null || v === undefined || (Array.isArray(v) && v.length === 0) ||
      (typeof v === "object" && !Array.isArray(v) && Object.values(v as object).every((x) => x === undefined));
    if (empty) delete next[id];
    else next[id] = v;
    onChange(next);
  };
  const active = Object.keys(values).length > 0;
  return (
    <div className="filters" aria-label="Filters">
      {ordered.map((f) => {
        const Comp = f.kind === "select" ? Select : f.kind === "date_range" ? DateRange : NumberRange;
        return <Comp key={f.id} f={f} value={values[f.id]} set={set(f.id)} />;
      })}
      {active && <button className="reset" onClick={() => onChange({})}>Clear filters</button>}
    </div>
  );
}
