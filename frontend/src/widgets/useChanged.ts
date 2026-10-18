// True for a moment after `value` changes (not on first render): figures that a live
// update changed get a brief highlight.
import { useEffect, useRef, useState } from "react";

export function useChanged(value: unknown): boolean {
  const key = JSON.stringify(value);
  const prev = useRef(key);
  const [flash, setFlash] = useState(false);
  useEffect(() => {
    if (prev.current === key) return;
    prev.current = key;
    setFlash(true);
    const t = setTimeout(() => setFlash(false), 1600);
    return () => clearTimeout(t);
  }, [key]);
  return flash;
}
