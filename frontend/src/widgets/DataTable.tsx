// A table of rows, paged on the server. It keeps its page, search and sort across live
// updates: when new data arrives it refetches the same page and, if rows were added,
// shows a "N new rows" pill instead of jumping.
import { useEffect, useRef, useState } from "react";
import { fetchRows } from "../api";
import { usePicks } from "../cross";
import { Figure } from "../components/Figure";
import { tsv } from "../format";
import type { FilterValues, TablePayload } from "../types";

type Args = { page: number; q: string; sort?: string; desc?: boolean };

export function DataTable(props: { w: TablePayload; filters: FilterValues; language?: string; dataVersion: number }) {
  const [data, setData] = useState(props.w);
  const [args, setArgs] = useState<Args>({ page: 1, q: "" });
  const [fresh, setFresh] = useState(0);
  const total = useRef(props.w.total);
  const first = useRef(true);
  const picks = usePicks();

  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    let live = true;
    const timer = setTimeout(async () => {
      try {
        const next = await fetchRows(props.w.id, args, props.filters, props.language, picks);
        if (!live) return;
        // The delta now: the updater may run after total.current has moved on.
        const added = next.total - total.current;
        if (added > 0) setFresh((n) => n + added);
        total.current = next.total;
        setData(next);
      } catch {
        /* keep the last good page */
      }
    }, args.q ? 250 : 0);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [args, props.dataVersion, props.filters, props.language, props.w.id, picks]);

  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  const sortBy = (field: string) =>
    setArgs((a) => ({ ...a, page: 1, sort: field, desc: a.sort === field ? !a.desc : false }));
  const head = data.columns.map((c) => c.label);
  const copy = () => navigator.clipboard.writeText(tsv([head, ...data.rows]));
  return (
    <Figure title={props.w.title} subtitle={props.w.subtitle} note={props.w.note}>
      <div className="table-tools">
        <input type="search" placeholder="Search" aria-label="Search the table" value={args.q}
          onChange={(e) => setArgs((a) => ({ ...a, q: e.target.value, page: 1 }))} />
        {fresh > 0 && (
          <button className="pill" onClick={() => { setFresh(0); setArgs((a) => ({ ...a, page: 1 })); }}>
            {fresh} new {fresh === 1 ? "row" : "rows"}
          </button>
        )}
        <button className="copy" onClick={copy} title="Copy this page as tab-separated values">Copy</button>
      </div>
      {data.suppressed ? <div className="empty">Too few rows to show.</div> : (
        <div className="table-scroll">
          <table className="data">
            <thead><tr>{data.columns.map((c) => (
              <th key={c.field} aria-sort={args.sort === c.field ? (args.desc ? "descending" : "ascending") : undefined}>
                <button onClick={() => sortBy(c.field)}>{c.label}{args.sort === c.field ? (args.desc ? " ↓" : " ↑") : ""}</button>
              </th>
            ))}</tr></thead>
            <tbody>
              {data.rows.map((r, i) => (
                <tr key={i}>{r.map((v, j) => <td key={j} className={typeof v === "number" ? "num" : ""}>{v ?? "—"}</td>)}</tr>
              ))}
              {data.rows.length === 0 && <tr><td colSpan={data.columns.length} className="empty">No rows.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      <div className="pager">
        <button disabled={args.page <= 1} onClick={() => setArgs((a) => ({ ...a, page: a.page - 1 }))}>Previous</button>
        <span>Page {data.page} of {pages} · {data.total.toLocaleString()} rows</span>
        <button disabled={args.page >= pages} onClick={() => setArgs((a) => ({ ...a, page: a.page + 1 }))}>Next</button>
      </div>
    </Figure>
  );
}
