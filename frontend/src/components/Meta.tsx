// What a dashboard's header and a story's cover share: how fresh the data is, why it
// may not be, and the language select.
import { ago } from "../format";
import type { LiveState } from "../live";

export const STATUS: Record<string, string> = {
  token_refused: "This dashboard can't reach KoboToolbox at the moment; the figures are from the last update.",
  no_access: "This dashboard has lost access to its project; the figures are from the last update.",
  failing: "KoboToolbox isn't answering; the figures are from the last update.",
  too_large: "The project has grown too large to update; the figures are from the last update.",
  not_manager: "Part of this dashboard's data is no longer available to its owner, so it isn't shown.",
};

export function LiveStamp({ live, asOf, now }: { live: LiveState; asOf: string | null; now: number }) {
  return (
    <span title={live === "live" ? "Updates appear by themselves" : live === "polling" ? "Checking for updates every minute" : "Reconnecting"}>
      <span className={`live-dot${live === "live" || live === "polling" ? "" : " off"}`} />
      Updated {ago(asOf, now)}
    </span>
  );
}

export function StatusNote({ status }: { status: string | null }) {
  return status && STATUS[status] ? <span className="status-note">{STATUS[status]}</span> : null;
}

export function LanguageSelect(props: { languages: (string | null)[]; value: string | null; onChange: (l: string) => void }) {
  const languages = props.languages.filter((l): l is string => !!l);
  if (languages.length < 2) return null;
  return (
    <label className="lang">
      <select aria-label="Language" value={props.value ?? ""} onChange={(e) => props.onChange(e.target.value)}>
        {languages.map((l) => <option key={l} value={l}>{l}</option>)}
      </select>
    </label>
  );
}
