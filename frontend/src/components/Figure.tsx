// A widget's card, after ven-eq-rna's Figure: Chart / Table / Details tabs, with
// Copy-as-TSV of the table. Every number on the chart is in the table, so tooltips
// never gate a value and the light-palette contrast relief holds.
import { createContext, useContext, useState, type ReactNode } from "react";
import { tsv } from "../format";
import type { Denominator } from "../types";

/** A figure's title is an h2 on a dashboard; a story's chapter titles are, so its
 * figures' are h3 (Story.tsx). */
export const FigureHeading = createContext<"h2" | "h3">("h2");

export type TableView = { head: string[]; rows: (string | number | null)[][] };

const KIND = { respondents: "respondents who answered", submissions: "submissions", answers: "answers" };

export function nLine(n: number | undefined, d: Denominator | undefined, extra?: string) {
  if (n === undefined) return null;
  return (
    <div className="n-line">
      n = {n.toLocaleString()} {d ? KIND[d.kind] : ""}
      {extra ? ` · ${extra}` : ""}
    </div>
  );
}

export function Figure(props: {
  title?: string | null;
  subtitle?: string;
  note?: string;
  className?: string;
  table?: TableView;
  details?: ReactNode;
  children: ReactNode;
}) {
  const [tab, setTab] = useState<"chart" | "table" | "details">("chart");
  const Heading = useContext(FigureHeading);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    if (!props.table) return;
    await navigator.clipboard.writeText(tsv([props.table.head, ...props.table.rows]));
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  const tabs = [["chart", "Chart"], ...(props.table ? [["table", "Table"]] : []),
    ...(props.details ? [["details", "Details"]] : [])] as [typeof tab, string][];
  return (
    <section className={props.className ? `figure ${props.className}` : "figure"}>
      <div className="figure-head">
        <Heading>{props.title}</Heading>
        {tabs.length > 1 && (
          <div className="figure-tabs" role="tablist">
            {tabs.map(([key, label]) => (
              <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>
                {label}
              </button>
            ))}
            {props.table && (
              <button className="copy" onClick={copy} title="Copy the table as tab-separated values">
                {copied ? "Copied" : "Copy"}
              </button>
            )}
          </div>
        )}
      </div>
      {props.subtitle && <p className="figure-subtitle">{props.subtitle}</p>}
      {props.note && <p className="figure-note">{props.note}</p>}
      <div className="figure-body">
        {tab === "chart" && props.children}
        {tab === "table" && props.table && <SimpleTable {...props.table} />}
        {tab === "details" && <div className="details">{props.details}</div>}
      </div>
    </section>
  );
}

export function SimpleTable({ head, rows }: TableView) {
  return (
    <div className="table-scroll">
      <table className="data">
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>{r.map((v, j) => <td key={j} className={typeof v === "number" ? "num" : ""}>{v ?? "—"}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
