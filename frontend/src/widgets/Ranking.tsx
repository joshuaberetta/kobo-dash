// Weighted ranking (Borda): one bar per item by score, value at the tip; how many put
// it first is in the tooltip and the table.
import { Figure, nLine } from "../components/Figure";
import { tipTarget, useTooltip } from "../components/Tooltip";
import { useMarks } from "../cross";
import { num } from "../format";
import { tipFor } from "../tips";
import type { RankingPayload } from "../types";

export function Ranking({ w }: { w: RankingPayload }) {
  const tip = useTooltip();
  const marks = useMarks();
  const max = Math.max(1e-9, ...w.items.map((i) => i.score));
  return (
    <Figure title={w.title} subtitle={w.subtitle} note={w.note}
      table={{ head: ["Item", "Score", "Ranked first"], rows: w.items.map((i) => [i.label, i.score, i.first]) }}
      details={<dl><dt>Score</dt><dd>Weights {w.weights.join(", ")} for 1st, 2nd … choice, summed over {w.n} respondents.</dd>
        {!!w.more && <><dt>Not shown</dt><dd>{w.more} more items</dd></>}</dl>}>
      {w.items.length === 0 ? <div className="empty">{w.suppressed ? "Too few answers to show." : "No rankings yet."}</div> : (
        <div className="bars">
          {w.items.map((i) => (
            <div className={`bar-row${marks.named(i.name)}`} key={i.name}>
              <div className="bar-label">{i.label}</div>
              <div className="bar-track">
                <div className="bar-fill mark" style={{ width: `${(i.score / max) * 80}%` }}
                  {...tipTarget(tip, tipFor(w.tooltip, {
                    usual: { value: `${num(i.score)} points · first for ${num(i.first)}`, label: i.label }, heading: i.label,
                    rows: { score: { value: num(i.score), label: "points" }, first: { value: num(i.first), label: "ranked it first" } },
                  }))} />
                <span className="bar-value">{num(i.score)}</span>
              </div>
            </div>
          ))}
        </div>
      )}
      {nLine(w.n, w.denominator)}
    </Figure>
  );
}
