// One tooltip for the page. Marks call show() on hover and focus; text is set through
// React (never innerHTML), since labels come from form data.
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

type Tip = { x: number; y: number; value: string; label: string; color?: string; rows?: Tip[] };
type Api = { show: (t: Tip) => void; hide: () => void };

const Ctx = createContext<Api>({ show: () => {}, hide: () => {} });

export function TooltipProvider({ children }: { children: ReactNode }) {
  const [tip, setTip] = useState<Tip | null>(null);
  const show = useCallback((t: Tip) => setTip(t), []);
  const hide = useCallback(() => setTip(null), []);
  const left = tip ? Math.min(tip.x + 14, window.innerWidth - 300) : 0;
  return (
    <Ctx.Provider value={{ show, hide }}>
      {children}
      {tip && (
        <div className="tooltip" role="status" style={{ left, top: tip.y + 14 }}>
          {(tip.rows ?? [tip]).map((r, i) => (
            <div key={i}>
              <strong>{r.value}</strong>
              {r.color && <span className="linekey" style={{ background: r.color }} />}
              {r.label}
            </div>
          ))}
        </div>
      )}
    </Ctx.Provider>
  );
}

export const useTooltip = () => useContext(Ctx);

/** Props that make an element a hover/focus target for the tooltip. */
export function tipTarget(api: Api, value: string, label: string, color?: string) {
  const at = (el: Element) => {
    const r = el.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top };
  };
  return {
    tabIndex: 0,
    "aria-label": `${label}: ${value}`,
    onPointerMove: (e: React.PointerEvent) => api.show({ x: e.clientX, y: e.clientY, value, label, color }),
    onPointerLeave: api.hide,
    onFocus: (e: React.FocusEvent) => api.show({ ...at(e.currentTarget), value, label, color }),
    onBlur: api.hide,
  };
}
