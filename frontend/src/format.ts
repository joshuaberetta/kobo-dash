// Numbers: compact from 10,000 (12.9K), grouped below it; percentages to one place.
const grouped = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });

export function num(value: number | string | null | undefined, decimals?: number): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (Math.abs(value) >= 10_000) return compact.format(value);
  if (decimals !== undefined)
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: decimals }).format(value);
  return grouped.format(value);
}

export function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${value.toFixed(1)}%`;
}

export function ago(iso: string | null, now: number): string {
  if (!iso) return "not yet";
  const seconds = Math.max(0, (now - Date.parse(iso)) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return new Date(iso).toLocaleDateString();
}

export function seriesColor(slot: number | undefined): string {
  return slot !== undefined && slot >= 0 && slot < 8 ? `var(--series-${slot + 1})` : "var(--other)";
}

export function tsv(rows: (string | number | null)[][]): string {
  const clean = (v: string | number | null) => (v === null ? "" : String(v).replace(/[\t\r\n]+/g, " "));
  return rows.map((r) => r.map(clean).join("\t")).join("\n");
}
