// Questions as rows, the groups of `by` as columns (plans/shading-plan.md): each cell
// a measure over that group's answers, coloured on the ordinal ramp (widgets/shade.ts)
// with its value printed in it, so colour never carries the number alone. The row
// labels stay in view while the columns scroll sideways; a click on a column picks
// its group for every other widget.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { useCross, useMarks } from "../cross";
import { num } from "../format";
import { tipCells, tipFor, tipHead } from "../tips";
import type { HeatCell, HeatmapPayload } from "../types";
import { onFill } from "./colors";
import { CLASSES, fill, opWords, rangeOf, shadeText } from "./shade";

const ALL = "__all__";

export function Heatmap({ w }: { w: HeatmapPayload }) {
  const tip = useTooltip();
  const cross = useCross(w.cross, w.title);
  const marks = useMarks();
  const shade = w.shade;
  const ordinal = shade.op === "ordinal_mean";
  const cols = [...(w.total ? [{ name: ALL, label: "All", n: w.total.n as number | null, suppressed: false }] : []), ...w.columns];
  const cellOf = (r: HeatmapPayload["rows"][number], name: string): HeatCell | undefined =>
    name === ALL ? r.total : r.cells.find((c) => c.name === name);
  const [glo, ghi] = rangeOf(w.rows.flatMap((r) => [...r.cells, ...(r.total ? [r.total] : [])].map((c) => c.value)));
  const range = (r: HeatmapPayload["rows"][number]) => (ordinal ? rangeOf([], r.scale?.length) : [glo, ghi]);
  const ends = (r: HeatmapPayload["rows"][number]) => r.scale?.map((s) => s.label) ?? [];
  const sameScale = ordinal && w.rows.every((r) => ends(r).join("\u0000") === ends(w.rows[0]).join("\u0000"));
  const first = ends(w.rows[0] ?? { field: "", label: "", n: 0, cells: [] });
  const legend = ordinal
    ? sameScale && first.length ? [first[0], first[first.length - 1]] : ["Each question's lowest level", "its highest"]
    : [shadeText(glo, shade), shadeText(ghi, shade)];
  // A cell is marked when its question or its group is (a story step's highlight).
  const markOf = (field: string, group: string) => {
    const a = marks.named(field), b = marks.named(group);
    return a === " marked" || b === " marked" ? " marked" : a || b;
  };
  const short = (v: number | null) =>
    v === null ? "–" : shade.percent ? `${Math.round(v)}%` : num(v, ordinal ? 1 : 2);
  const rotated = cols.length > 8;
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Question", "Group", shade.percent ? "Value (%)" : "Value", "n", ...tipHead(w.tooltip)],
        rows: w.rows.flatMap((r) => cols.map((c) => {
          const cell = cellOf(r, c.name);
          return [r.label, c.label, cell?.suppressed ? "hidden" : cell?.value ?? null, cell?.n ?? null, ...tipCells(w.tooltip, cell)];
        })) }}
      details={<dl>
        <dt>Cells</dt><dd>{opWords(shade.op)[0].toUpperCase() + opWords(shade.op).slice(1)} of each group's answers to each question.</dd>
        <dt>Colours</dt><dd>{ordinal
          ? "5 equal steps of each question's own scale, from its lowest level to its highest, so a colour is the same place on the scale in every row."
          : `5 equal steps from ${shadeText(glo, shade)} to ${shadeText(ghi, shade)}, across the whole grid.`}</dd>
        {w.more > 0 && <><dt>Not shown</dt><dd>{w.more} more {w.more === 1 ? "group" : "groups"}.</dd></>}
      </dl>}>
      <div className="scale-legend">
        <span>{legend[0]}</span>
        {CLASSES.map((c) => <span key={c} className="key" style={{ background: `var(--ord-${c})` }} />)}
        <span>{legend[1]}</span>
      </div>
      <div className="heatmap-scroll">
        <table className={`heatmap${rotated ? " rotated" : ""}`}>
          <thead>
            <tr>
              <td />
              {cols.map((c) => (
                <th key={c.name} scope="col"
                  className={`${c.name !== ALL && cross ? cross.state(c.name) : ""}${marks.named(c.name)}`}
                  {...(c.name !== ALL && cross ? cross.props(c.name, c.label) : {})}>
                  <span>{c.label}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {w.rows.map((r) => {
              const [lo, hi] = range(r);
              return (
                <tr key={r.field} className={marks.named(r.field)}>
                  <th scope="row">{r.label} <span className="count">({num(r.n)})</span></th>
                  {cols.map((c) => {
                    const cell = cellOf(r, c.name);
                    const v = cell?.suppressed ? null : cell?.value ?? null;
                    const bg = fill(v, lo, hi);
                    const heading = `${r.label} · ${c.label}`;
                    const said = cell?.suppressed ? "hidden" : v === null ? "no answers" : `${shadeText(v, shade)}${cell?.nearest ? ` · ${cell.nearest}` : ""}`;
                    const pick = c.name !== ALL && cross;
                    return (
                      <td key={c.name}
                        className={`cell mark${pick ? ` ${cross.state(c.name)}` : ""}${markOf(r.field, c.name)}`}
                        style={{ background: bg, color: v === null ? "var(--text-secondary)" : onFill(bg) }}
                        {...tipTarget(tip, tipFor(w.tooltip, {
                          usual: { value: said, label: heading }, heading, mark: cell,
                          rows: {
                            value: { value: said, label: "" },
                            n: { value: cell?.suppressed ? "hidden" : num(cell?.n ?? null), label: "answered" },
                          },
                        }))}
                        {...(pick ? cross.props(c.name, c.label) : {})}>
                        {short(v)}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {nLine(w.n, w.denominator, w.more ? `${w.more} more ${w.more === 1 ? "group" : "groups"} not shown` : undefined)}
    </Figure>
  );
}
