// The sources a page's narratives cite (secondary-evidence-plan.md): each source once,
// with the findings cited from it under their numbers, so the numbers in the text
// lead here.
import { Figure } from "../components/Figure";
import type { ReferencesPayload } from "../types";

function safeUrl(url: string): string | undefined {
  if (/^https:\/\//.test(url)) return url;
  // An offline box serves dashboards and its document library over http; the server
  // accepts http sources only from LOCAL_EVIDENCE_ORIGINS.
  return location.protocol === "http:" && /^http:\/\//.test(url) ? url : undefined;
}

export function References({ w }: { w: ReferencesPayload }) {
  if (!w.sources.length)
    return <Figure title={w.title ?? "Sources"}><p className="empty">Nothing on this page cites a source yet.</p></Figure>;
  return (
    <Figure title={w.title ?? "Sources"}>
      <ol className="references">
        {w.sources.map(({ source: s, findings }) => {
          const href = safeUrl(s.url);
          return (
            <li key={s.key} className="reference">
              <div className="reference-source">
                <b>{s.org}</b>, {href ? <a href={href} target="_blank" rel="noopener noreferrer">{s.title}</a> : s.title}
                {s.published ? ` (${s.published})` : ""}. Read {s.accessed}.
              </div>
              <ul className="narrative-sources">
                {findings.map((f) => (
                  <li key={f.n} id={`source-${f.n}`} className={`narrative-source${f.citable === false ? " archived" : ""}`}>
                    <span className="cite-n">{f.n}</span>
                    <span>
                      {f.claim}
                      {f.quote && <q className="narrative-quote">{f.quote}</q>}
                      {f.locator && <span className="narrative-ref">{f.locator}</span>}
                    </span>
                  </li>
                ))}
              </ul>
            </li>
          );
        })}
      </ol>
    </Figure>
  );
}
