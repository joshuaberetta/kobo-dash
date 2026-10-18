// Clean axis ticks from 0: 1, 2 or 5 times a power of ten, about four of them.
export function niceTicks(max: number, count = 4, whole = true): number[] {
  if (max <= 0) return [0, 1];
  const raw = max / count;
  const pow = 10 ** Math.floor(Math.log10(raw));
  let step = [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw) ?? raw;
  if (whole) step = Math.max(1, Math.round(step)); // counts: no 0.5 ticks
  const ticks = [];
  for (let v = 0; v <= max + step * 0.999; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
  if (ticks.length < 2) ticks.push(step);
  return ticks;
}
