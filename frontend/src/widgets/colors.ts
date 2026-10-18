// Colour for ordered scales. Up to 5 levels: the validated ordinal ramp, light to dark,
// spread across its steps. More levels: one hue (adjacent steps would blur), so the
// order alone carries the scale. Diverging: red and blue arms of up to 3 steps around
// a neutral gray middle, darker further from the middle; over 7 levels, one hue.
/** The ink for a label inside a fill from ordinal() or diverging(). */
export function onFill(color: string): string {
  const m = /var\(--([a-z]+-\d|neutral|series-1)\)/.exec(color);
  return m ? `var(--on-${m[1]})` : "var(--text-primary)";
}

export function ordinal(i: number, levels: number): string {
  if (levels > 5 || levels < 1) return "var(--series-1)";
  if (levels === 1) return "var(--ord-3)";
  return `var(--ord-${1 + Math.round((i * 4) / (levels - 1))})`;
}

/** Step 1-3 for distance d (1 = next to the middle) on an arm of `half` levels. */
function armStep(d: number, half: number): number {
  if (half === 1) return 2;
  if (half === 2) return d === 1 ? 1 : 3;
  return d;
}

export function diverging(i: number, levels: number): string {
  if (levels > 7 || levels < 2) return "var(--series-1)";
  const half = Math.floor(levels / 2);
  const odd = levels % 2 === 1;
  if (odd && i === half) return "var(--neutral)";
  if (i < half) return `var(--neg-${armStep(half - i, half)})`;
  return `var(--pos-${armStep(i - (odd ? half : half - 1), half)})`;
}
