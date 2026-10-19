// House styles (plans/themes-plan.md). The server resolves the style and sends its CSS
// variables for each mode; these hooks pick the mode and set them on .viz-root, over
// theme.css's standard values. The style's shape axes go on as data- attributes.
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

export type Theme = {
  style?: string;
  mode?: "auto" | "light" | "dark";
  /** Before house styles, the mode was `preset`: kobo (auto), plain (light) or dark. */
  preset?: string;
  accent?: string;
  header?: string;
  type?: string;
  pills?: string;
  vars?: { light: Record<string, string>; dark: Record<string, string> };
};

const LEGACY: Record<string, Theme["mode"]> = { kobo: "auto", plain: "light", dark: "dark" };

/** Whether the page is dark: the theme's mode, or the viewer's device when it's auto. */
export function useDark(theme: Theme | undefined) {
  const mode = theme?.mode ?? LEGACY[theme?.preset ?? ""] ?? "auto";
  const [os, setOs] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    const m = matchMedia("(prefers-color-scheme: dark)");
    const on = (e: MediaQueryListEvent) => setOs(e.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return mode === "dark" || (mode === "auto" && os);
}

/** The data- attributes for .viz-root. */
export const houseAttrs = (theme: Theme | undefined) => ({
  "data-style": theme?.style ?? "standard",
  "data-header": theme?.header ?? "rule",
  "data-type": theme?.type ?? "system",
  "data-pills": theme?.pills ?? "outline",
});

/** Sets the style's variables for the mode, then the owner's accent, on `root`,
 *  removing whatever the last style set. (CSSOM, so the CSP's style-src allows it.) */
export function useHouseVars(root: RefObject<HTMLElement>, theme: Theme | undefined, dark: boolean) {
  const set = useRef<string[]>([]);
  const key = JSON.stringify([theme?.vars, theme?.accent, dark]);
  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    for (const k of set.current) el.style.removeProperty(k);
    const vars: Record<string, string> = { ...(theme?.vars?.[dark ? "dark" : "light"] ?? {}) };
    if (theme?.accent) vars["--accent"] = theme.accent;
    for (const [k, v] of Object.entries(vars)) el.style.setProperty(k, v);
    set.current = Object.keys(vars);
  }, [root.current, key]);
}

/** The variables a custom HTML frame gets, as the page has them now. */
export const FRAME_VARS = [
  "--page", "--surface-1", "--text-primary", "--text-secondary", "--text-muted", "--grid", "--border",
  "--accent", ...Array.from({ length: 8 }, (_, i) => `--series-${i + 1}`), "--font",
];
export function frameVars(el: Element | null): { style: string; vars: Record<string, string> } {
  const root = el?.closest<HTMLElement>(".viz-root");
  if (!root) return { style: "standard", vars: {} };
  const css = getComputedStyle(root);
  return {
    style: root.dataset.style ?? "standard",
    vars: Object.fromEntries(FRAME_VARS.map((k) => [k, css.getPropertyValue(k).trim()]).filter(([, v]) => v)),
  };
}
