// Cross-filtering: a click on a bar, slice, tile or area selects that answer, and every
// other widget is computed again filtered by it (engine.cross_conditions). The widgets
// charting the same field stay whole and mark the pick. One pick per field; clicking
// it again clears it. Without a provider (the layout editor) nothing is clickable.
import { createContext, useContext, type KeyboardEvent } from "react";

export type Pick = { field: string; value: string; label: string; title?: string | null };
type Ctx = { picks: Pick[]; toggle: (p: Pick) => void };
export const CrossContext = createContext<Ctx | null>(null);

export function usePicks(): Pick[] {
  return useContext(CrossContext)?.picks ?? [];
}

/** For a widget charting `field` (its payload's `cross`): what is picked there, and
 * the props that make one of its marks pick an answer. */
export function useCross(field: string | undefined, title?: string | null) {
  const ctx = useContext(CrossContext);
  if (!ctx || !field) return null;
  const active = ctx.picks.find((p) => p.field === field)?.value ?? null;
  const pick = (value: string, label: string) => ctx.toggle({ field, value, label, title });
  const props = (value: string, label: string) => ({
    role: "button",
    tabIndex: 0,
    "aria-pressed": active === value,
    "aria-label": `${active === value ? "Clear the filter" : "Filter everything by"} ${label}`,
    onClick: (e: { stopPropagation: () => void }) => { e.stopPropagation(); pick(value, label); },
    onKeyDown: (e: KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(value, label); }
    },
  });
  /** A mark's class: picked, dimmed (another answer is picked), or neither. */
  const state = (value: string) => (active === null ? "pickable" : active === value ? "pickable picked" : "pickable dimmed");
  return { active, props, state };
}

/** What a story's step marks on its graphic (Scrolly.tsx): answers by name, or a span
 * of a histogram or timeline. The rest is dimmed; nothing is filtered. */
export type Marks = { names?: string[]; span?: { from: number | string; to: number | string } };
export const MarkContext = createContext<Marks | null>(null);

export function useMarks() {
  const m = useContext(MarkContext);
  const names = m?.names ? new Set(m.names) : null;
  return {
    /** A named mark's extra class: marked, dimmed (another is marked), or none. */
    named: (name: string) => (names ? (names.has(name) ? " marked" : " dimmed") : ""),
    span: m?.span ?? null,
  };
}
