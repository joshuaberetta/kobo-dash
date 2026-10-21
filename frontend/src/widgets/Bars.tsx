// Horizontal bars: one hue for one series (never a ramp on nominal categories), value
// at the tip, 20px thick with a 4px rounded data end. With `by`: a legend, then either
// stacked segments (2px surface gaps) or grouped thin bars, coloured by the group's
// stable slot so a filter never repaints a group.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { useCross, useMarks } from "../cross";
import { RefNotes } from "../components/Refs";
import { num, pct, seriesColor } from "../format";
import { categoryTip, tipCells, tipFor, tipHead, who } from "../tips";
import type { BarPayload, Category } from "../types";
import { ordinal } from "./colors";
import { useChanged } from "./useChanged";

type Opts = { label?: "count" | "pct" | "pct_count"; stack?: boolean };

function value(count: number | null, p: number | null, mode: Opts["label"]) {
  if (count === null) return "hidden";
  if (mode === "count") return num(count);
  if (mode === "pct") return pct(p);
  return `${pct(p)} (${num(count)})`;
}

export function Bars({ w, opts }: { w: BarPayload; opts: Opts }) {
  const tip = useTooltip();
  const cross = useCross(w.cross, w.title);
  const marks = useMarks();
  const flash = useChanged(w.categories.map((c) => c.count));
  const series = w.series ?? [];
  const usePct = opts.label !== "count";
  const metric = (c: { count: number | null; pct: number | null }) => (usePct ? c.pct ?? 0 : c.count ?? 0);
  // A share from another source, ticked on its answer's bar when the bars show shares.
  const refs = (w.reference ?? []).filter((r) => !r.missing && r.unit === "pct" && typeof r.value === "number");
  const ticks = usePct && series.length <= 1 ? refs : [];
  const max = Math.max(1e-9, ...w.categories.map(metric), ...ticks.map((r) => r.value as number));
  const stackMax = Math.max(1, ...w.categories.map((c) => c.count ?? 0));
  const segMetric = (g: { count: number | null; pct: number | null }) => (usePct ? g.pct ?? 0 : g.count ?? 0);
  const groupMax = Math.max(1e-9, ...w.categories.flatMap((c) => (c.segments ?? []).map(segMetric)));
  const t = w.tooltip;
  const head = ["Answer", "Count", "%", ...series.flatMap((s) => [`${s.label} count`, `${s.label} %`]),
    ...tipHead(t), ...series.flatMap((s) => tipHead(t, `${s.label}: `))];
  const rows = w.categories.map((c) => [c.label, c.count, c.pct,
    ...(c.segments ?? []).flatMap((g) => [g.count, g.pct]),
    ...tipCells(t, c), ...(c.segments ?? []).flatMap((g) => tipCells(t, g))]);
  const segTip = (c: Category, i: number) => {
    const g = c.segments![i];
    const s = series[i];
    const color = seriesColor(s?.slot);
    const v = value(g.count, g.pct, opts.label);
    const shown = (text: string) => (g.count === null ? "hidden" : text);
    return tipFor(t, {
      usual: { value: v, label: `${c.label} · ${s?.label}`, color }, heading: `${c.label} · ${s?.label}`, color, mark: g,
      rows: {
        value: { value: v, label: "" },
        count: { value: shown(num(g.count)), label: who(w.denominator) },
        pct: { value: shown(pct(g.pct)), label: `of ${s?.label}` },
        base: { value: num(s?.n), label: `answered in ${s?.label}` },
      },
    });
  };
  const multi = w.denominator?.kind === "respondents" && w.categories.reduce((a, c) => a + (c.pct ?? 0), 0) > 100.5;

  return (
    <Figure
      title={w.title} subtitle={w.subtitle} note={w.note} table={{ head, rows }}
      details={<dl>
        <dt>Percentages</dt>
        <dd>Count over the {w.n} respondents who answered{multi ? "; a respondent could choose several, so they add up to more than 100%" : ""}.</dd>
        {!!w.missing && <><dt>Not answered</dt><dd>{w.missing}</dd></>}
        {!!w.more && <><dt>Not shown</dt><dd>{w.more} more answers (see the table view of the data)</dd></>}
        {w.categories.some((c) => c.suppressed) && <><dt>Hidden</dt><dd>Groups smaller than the minimum group size.</dd></>}
      </dl>}
    >
      {series.length > 1 && (
        <div className="legend">
          {series.map((s) => (
            <span key={s.name}><span className="key" style={{ background: seriesColor(s.slot) }} />{s.label} <span className="count">({s.n})</span></span>
          ))}
        </div>
      )}
      {w.categories.length === 0 ? <div className="empty">No answers{w.suppressed ? " to show" : " yet"}.</div> : (
        <div className="bars">
          {w.categories.map((c) => (
            <div className={`bar-row${cross && c.count !== null ? ` ${cross.state(c.name)}` : ""}${marks.named(c.name)}`} key={c.name}
              {...(cross && c.count !== null ? cross.props(c.name, c.label) : {})}>
              <div className="bar-label">{c.label}</div>
              {series.length > 1 && opts.stack ? (
                <div className="bar-track">
                  <div className="bar-fill stack" style={{ width: `${((c.count ?? 0) / stackMax) * 85}%` }}>
                    {(c.segments ?? []).map((g, i) => (
                      <div key={g.name} className="seg mark" style={{ width: `${((g.count ?? 0) / Math.max(1, c.count ?? 0)) * 100}%`, background: seriesColor(series[i]?.slot) }}
                        {...tipTarget(tip, segTip(c, i))} />
                    ))}
                  </div>
                  <span className={`bar-value${flash ? " changed" : ""}`}>{num(c.count)}</span>
                </div>
              ) : series.length > 1 ? (
                <div className="grouped">
                  {(c.segments ?? []).map((g, i) => (
                    <div className="bar-track" key={g.name}>
                      <div className="bar-fill mark" style={{ width: `${(segMetric(g) / groupMax) * 80}%`, background: seriesColor(series[i]?.slot) }}
                        {...tipTarget(tip, segTip(c, i))} />
                      <span className="bar-value">{value(g.count, g.pct, opts.label)}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="bar-track">
                  <div className="bar-fill mark" style={{ width: `${(metric(c) / max) * 80}%`, ...(w.levels ? { background: ordinal(w.categories.indexOf(c), w.levels) } : {}) }}
                    {...tipTarget(tip, categoryTip(w, c, value(c.count, c.pct, opts.label)))} />
                  {(() => {
                    // A tick past the bar's end pushes the value past the tick.
                    const past = Math.max(0, ...ticks.filter((r) => r.choice === c.name)
                      .map((r) => (((r.value as number) - metric(c)) / max) * 80));
                    return past > 0 ? <span className="ref-gap" style={{ width: `${past}%` }} aria-hidden="true" /> : null;
                  })()}
                  <span className={`bar-value${flash ? " changed" : ""}`}>{value(c.count, c.pct, opts.label)}</span>
                  {ticks.filter((r) => r.choice === c.name).map((r) => (
                    <span key={r.finding} className={`ref-tick${marks.referenced(r.finding)}`} style={{ left: `${((r.value as number) / max) * 80}%` }}
                      title={`${r.label}: ${pct(r.value as number)}`} aria-hidden="true" />
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {!!w.more && <div className="more-note">{w.more} more not shown</div>}
      <RefNotes refs={w.reference} choices={new Map(w.categories.map((c) => [c.name, c.label]))} />
      {nLine(w.n, w.denominator, w.missing ? `${w.missing} didn't answer` : undefined)}
    </Figure>
  );
}
