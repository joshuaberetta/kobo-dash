// The cross-filter picks in force, as chips that clear them (cross.tsx).
import type { Pick } from "../cross";

export function Picks({ picks, onChange }: { picks: Pick[]; onChange: (picks: Pick[]) => void }) {
  if (!picks.length) return null;
  return (
    <div className="picks" role="status">
      <span className="picks-lead">Showing only</span>
      {picks.map((p) => (
        <button key={p.field} className="chip picked-chip" onClick={() => onChange(picks.filter((x) => x.field !== p.field))}
          aria-label={`Stop filtering by ${p.label}`}>
          {p.title ? <span className="picks-field">{p.title}: </span> : null}{p.label} <span aria-hidden="true">✕</span>
        </button>
      ))}
      {picks.length > 1 && <button className="reset" onClick={() => onChange([])}>Clear all</button>}
    </div>
  );
}
