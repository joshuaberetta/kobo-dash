// A narrative (secondary-evidence-plan.md): the agent's prose, with each {{placeholder}}
// filled from the live data and each [[citation]] numbered, and the sources under it.
// The Details tab is the data behind the text (ven-eq-rna's GroundingTable).
import { Figure } from "../components/Figure";
import { usePicks } from "../cross";
import { Markdown, type TokenRender } from "../components/Markdown";
import { num, pct } from "../format";
import type { Citation, FilterValues, NarrativePayload, NarrativeValue } from "../types";

const KIND = { primary: "Survey findings", secondary: "Secondary sources", synthesis: "Synthesis",
  assessment: "Author's assessment" };
const VERDICT = { consistent: "Consistent", partly: "Partly consistent", differs: "Differs", gap: "Evidence gap" };
const STATE = { draft: "Draft", published: "Published", changed: "Changed since publishing" };
const STATE_TIP = {
  draft: "Only you see this until it is published",
  published: "Viewers see this text",
  changed: "Viewers see the text as last published, not this draft",
};

function active(v: unknown): boolean {
  if (v === null || v === undefined || v === "") return false;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "object") return Object.values(v as Record<string, unknown>).some(active);
  return true;
}

export function shown(v: NarrativeValue | undefined): string {
  if (!v || v.value === null || v.value === undefined) return "—";
  if (typeof v.value === "string") return v.value;
  if (v.kind === "pct") return pct(v.value);
  if (v.kind === "count") return num(v.value);
  return num(v.value, 2);
}

function why(path: string, v: NarrativeValue | undefined): string {
  if (!v || v.missing) return `No value for {{${path}}}`;
  if (v.suppressed) return "Too few responses to show";
  const of = v.n !== undefined && v.n !== null ? `, n = ${v.n.toLocaleString()}` : "";
  const from = v.title ? `“${v.title}”` : v.widget && v.widget !== "" ? v.widget : "this text";
  return `${v.label ? `${v.label}: ` : ""}from ${from}${of}`;
}

function safeUrl(url: string | undefined): string | undefined {
  if (!url) return undefined;
  if (/^https:\/\//.test(url)) return url;
  // An offline box serves dashboards and its document library over http; the server
  // accepts http sources only from LOCAL_EVIDENCE_ORIGINS.
  return location.protocol === "http:" && /^http:\/\//.test(url) ? url : undefined;
}

export function Source({ c, id }: { c: Citation; id: string }) {
  if (c.missing || !c.source)
    return <li id={id} className="narrative-source missing"><span className="cite-n">{c.n}</span>
      {c.key}: not in the evidence library.</li>;
  const s = c.source;
  const href = safeUrl(s.url);
  return (
    <li id={id} className={`narrative-source${c.citable === false ? " archived" : ""}`}>
      <span className="cite-n">{c.n}</span>
      <span>
        {c.claim}
        {c.quote && <q className="narrative-quote">{c.quote}</q>}
        <span className="narrative-ref">
          {s.org}, {href ? <a href={href} target="_blank" rel="noopener noreferrer">{s.title}</a> : s.title}
          {s.published ? ` (${s.published})` : ""}
          {c.locator ? `, ${c.locator}` : ""}. Read {s.accessed}.
        </span>
      </span>
    </li>
  );
}

function written(r: NonNullable<NarrativePayload["review"]>): string {
  const day = new Date(r.published_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  if (r.responses_then === null || r.responses_now === null) return `Written on ${day}; the numbers have changed since.`;
  const then = r.responses_then.toLocaleString(), now = r.responses_now.toLocaleString();
  return `Written on ${day} with ${then} responses; there are now ${now}.`;
}

export function Narrative({ w, filters }: { w: NarrativePayload; filters?: FilterValues }) {
  const picks = usePicks();
  const filtered = picks.length > 0 || Object.values(filters ?? {}).some(active);
  const byKey = new Map(w.citations.map((c) => [c.key, c]));
  const anchor = (c: Citation) => `cite-${w.id}-${c.n}`;
  const token: TokenRender = (kind, key, at) => {
    if (kind === "value") {
      const v = w.values[key];
      const bad = !v || v.value === null || v.value === undefined;
      return <span key={`v${at}`} className={`narrative-value${bad ? " missing" : ""}`} title={why(key, v)}>{shown(v)}</span>;
    }
    const c = byKey.get(key);
    if (!c) return <sup key={`c${at}`} className="cite missing" title={`${key}: not in the evidence library`}>?</sup>;
    return (
      <sup key={`c${at}`} className={`cite${c.missing ? " missing" : ""}`}>
        <a href={`#${anchor(c)}`} title={c.claim ?? c.key}>{c.n}</a>
      </sup>
    );
  };
  const sources = [...new Map(w.citations.map((c) => [c.n, c])).values()].sort((a, b) => a.n - b.n);
  const details = (
    <div className="narrative-details">
      <p>The numbers in this text come from the dashboard's own data, over all responses (filters don't change them):</p>
      <table className="data">
        <thead><tr><th>Placeholder</th><th>Value</th><th>From</th></tr></thead>
        <tbody>
          {Object.entries(w.values).map(([path, v]) => (
            <tr key={path}><td><code>{path}</code></td><td>{shown(v)}</td><td>{why(path, v)}</td></tr>
          ))}
        </tbody>
      </table>
      {sources.length > 0 && <p>Its other figures are the cited findings' own, as quoted under the text.</p>}
    </div>
  );
  return (
    <Figure title={w.title} details={details}>
      <div className={`narrative narrative-${w.kind}`}>
        <div className="narrative-head">
          <span className="narrative-kind">{KIND[w.kind]}</span>
          {w.kind === "assessment" && w.verdict && (
            <span className="verdict" title="The author's judgment of how the survey and the sources compare">{VERDICT[w.verdict]}</span>
          )}
          {w.draft && (
            <span className={`narrative-draft state-${w.publication?.state ?? "draft"}`}
              title={STATE_TIP[w.publication?.state ?? "draft"]}>{STATE[w.publication?.state ?? "draft"]}</span>
          )}
        </div>
        {w.publication?.review?.needs_review && (
          <p className="narrative-review" title={w.publication.review.reasons.join("\n")}>
            Needs review: {w.publication.review.reasons.join(" ")}
          </p>
        )}
        {w.review && <p className="narrative-written">{written(w.review)}</p>}
        {filtered && <p className="narrative-filtered">This text describes all responses, not the filtered view.</p>}
        <Markdown text={w.body} token={token} />
        {w.sources_below !== false && sources.length > 0 && (
          <ol className="narrative-sources" aria-label="Sources">
            {sources.map((c) => <Source key={c.n} c={c} id={anchor(c)} />)}
          </ol>
        )}
      </div>
    </Figure>
  );
}
