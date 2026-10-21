// Where the numbers come from (engine.about): how many submissions are counted and
// which are left out, the data's age and how often it's read, the smallest group
// shown, and what the calculated fields mean.
import { Figure } from "../components/Figure";
import { num } from "../format";
import type { AboutPayload } from "../types";

const EVERY: Record<number, string> = {
  0: "when the owner refreshes it",
  300: "every 5 minutes",
  900: "every 15 minutes",
  3600: "every hour",
  21600: "every 6 hours",
  86400: "once a day",
};

function when(iso: string | null): string {
  if (!iso) return "not yet";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { dateStyle: "long", timeStyle: "short" });
}

export function About({ w }: { w: AboutPayload }) {
  const left = w.total - w.n;
  return (
    <Figure title={w.title ?? "About this data"} className="about">
      <dl className="about-list">
        <dt>Responses</dt>
        <dd>
          {num(w.n)} submissions{left > 0 ? ` of ${num(w.total)}` : ""}
          {w.base.length > 0 && <>, those where {w.base.join("; ")}</>}.
        </dd>
        <dt>Updated</dt>
        <dd>As of {when(w.as_of)}; read from KoboToolbox {EVERY[w.refresh_seconds] ?? "regularly"}.</dd>
        {w.min_n && (
          <>
            <dt>Small groups</dt>
            <dd>Groups of fewer than {num(w.min_n)} are hidden.</dd>
          </>
        )}
        {w.calculated.length > 0 && (
          <>
            <dt>Worked out from the answers</dt>
            <dd>
              <ul>{w.calculated.map((c) => <li key={c.label}><strong>{c.label}</strong>: {c.what}.</li>)}</ul>
            </dd>
          </>
        )}
      </dl>
    </Figure>
  );
}
