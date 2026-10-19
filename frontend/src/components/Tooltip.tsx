// One tooltip for the page. Marks call show() on hover and focus; text is set through
// React (never innerHTML), since labels come from form data. Without a heading it is
// the widget's usual line(s): value above label. With one (a spec's `show`, tips.ts):
// the mark, then a row per value, value first, then a muted caption.
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

export type TipRow = { value: string; label: string; color?: string };
export type TipContent = { heading?: string; color?: string; rows: TipRow[]; caption?: string; off?: boolean };
type Tip = TipContent & { x: number; y: number };
type Api = { show: (t: Tip) => void; hide: () => void };

const Ctx = createContext<Api>({ show: () => {}, hide: () => {} });

export function TooltipProvider({ children }: { children: ReactNode }) {
  const [tip, setTip] = useState<Tip | null>(null);
  const show = useCallback((t: Tip) => setTip(t.off ? null : t), []);
  const hide = useCallback(() => setTip(null), []);
  const left = tip ? Math.min(tip.x + 14, window.innerWidth - 300) : 0;
  return (
    <Ctx.Provider value={{ show, hide }}>
      {children}
      {tip && (
        <div className={`tooltip${tip.heading !== undefined ? " tip-rows" : ""}`} role="status" style={{ left, top: tip.y + 14 }}>
          {tip.heading && (
            <div className="tip-head">
              {tip.color && <span className="linekey" style={{ background: tip.color }} />}
              {tip.heading}
            </div>
          )}
          {tip.rows.map((r, i) => (
            <div key={i} className="tip-row">
              <strong>{r.value}</strong>
              {tip.heading !== undefined && " "}
              {r.color && <span className="linekey" style={{ background: r.color }} />}
              {r.label}
            </div>
          ))}
          {tip.caption && <div className="tip-caption">{tip.caption}</div>}
        </div>
      )}
    </Ctx.Provider>
  );
}

export const useTooltip = () => useContext(Ctx);

/** What a screen reader hears for a mark: the same as the tooltip shows. */
export function tipText(t: TipContent): string {
  if (t.heading === undefined && t.rows.length === 1 && !t.caption) return `${t.rows[0].label}: ${t.rows[0].value}`;
  const rows = t.rows.map((r) => (r.label ? `${r.label}: ${r.value}` : r.value));
  return [t.heading, ...rows, t.caption].filter(Boolean).join("; ");
}

/** Props that make an element a hover/focus target for the tooltip. With `off`, it
 * stays focusable and labelled, without a tooltip. */
export function tipTarget(api: Api, t: TipContent) {
  const at = (el: Element) => {
    const r = el.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top };
  };
  const label = { tabIndex: 0, "aria-label": tipText(t) };
  if (t.off) return label;
  return {
    ...label,
    onPointerMove: (e: React.PointerEvent) => api.show({ ...t, x: e.clientX, y: e.clientY }),
    onPointerLeave: api.hide,
    onFocus: (e: React.FocusEvent) => api.show({ ...t, ...at(e.currentTarget) }),
    onBlur: api.hide,
  };
}
