// The side panel for one widget: its type, what it shows, how, and where it sits. What
// the form can't express (conditions, translated texts) is in "Advanced", as JSON.
import { cloneElement, useEffect, useId, useState, type ReactElement, type ReactNode } from "react";
import {
  DATE, GEO, GRAPHIC, MAX_TIP_EXTRAS, NUMBER, SM, SO, TEXT, TIP_ROWS, TYPES, freshId, tidyTooltip, typeInfo, unavailable, loses,
  usable, usedBy, widgets, MAIN, datasetOf, type DatasetInfo, type Field, type Layer, type Spec, type Text,
  type WidgetSpec,
} from "./spec";

type Dir = "left" | "right" | "up" | "down" | "own";
type Props = {
  w: WidgetSpec;
  spec: Spec;
  fields: Field[];
  layers: Layer[];
  problems: string[];
  /** The datasets it may read (several once the layout combines projects). */
  datasets?: DatasetInfo[];
  onChange: (w: WidgetSpec, coalesce?: string) => void;
  onType: (type: string) => void;
  onNudge: (dir: Dir) => void;
  onDuplicate: () => void;
  onDelete: () => void;
  onClose: () => void;
  /** In a story's scrolly graphic: no row position, only graphic types, and a way back. */
  inGraphic?: boolean;
  onBack?: () => void;
  images?: { key: string }[];
};

export const MEASURES: { op: string; label: string; kinds?: string[] }[] = [
  { op: "count", label: "Number of responses" },
  { op: "pct_of_respondents", label: "% of respondents choosing…", kinds: [SO, SM, TEXT] },
  { op: "pct_of_answers", label: "% of answers that are…", kinds: [SO, SM, TEXT] },
  { op: "mean", label: "Average", kinds: [NUMBER] },
  { op: "median", label: "Median", kinds: [NUMBER] },
  { op: "sum", label: "Total", kinds: [NUMBER] },
  { op: "min", label: "Lowest", kinds: [NUMBER, DATE] },
  { op: "max", label: "Highest", kinds: [NUMBER, DATE] },
  { op: "distinct", label: "Number of different answers" },
  { op: "mode", label: "Most common answer" },
  { op: "ordinal_mean", label: "Average on an ordered scale", kinds: [SO] },
  { op: "ratio", label: "Ratio of two totals", kinds: [NUMBER] },
];

/** A control under its label; the label names it by id, so its accessible name is
 * the label alone (not a select's option texts). */
export function Labeled(props: { label: string; hint?: ReactNode; children: ReactElement }) {
  const id = useId();
  return (
    <div className="ed-field">
      <label className="ed-label" htmlFor={id}>{props.label}</label>
      {cloneElement(props.children, { id })}
      {props.hint && <small className="ed-hint">{props.hint}</small>}
    </div>
  );
}

/** A spec text: one box, or one per language when it's translated. */
export function TextBox(props: { label: string; value: Text | undefined; onChange: (v: Text | undefined) => void; placeholder?: string; multiline?: boolean }) {
  const { value } = props;
  const Box = (p: { v: string; set: (s: string) => void; label?: string }) =>
    props.multiline ? (
      <textarea rows={8} value={p.v} placeholder={props.placeholder} aria-label={p.label} onChange={(e) => p.set(e.target.value)} />
    ) : (
      <input type="text" value={p.v} placeholder={props.placeholder} aria-label={p.label} onChange={(e) => p.set(e.target.value)} />
    );
  if (value && typeof value === "object")
    return (
      <fieldset className="ed-field ed-langs">
        <legend className="ed-label">{props.label}</legend>
        {Object.entries(value).map(([lang, v]) => (
          <div key={lang} className="ed-lang">
            <small>{lang}</small>
            {Box({ v, label: `${props.label} (${lang})`, set: (s) => props.onChange({ ...value, [lang]: s }) })}
          </div>
        ))}
      </fieldset>
    );
  return (
    <Labeled label={props.label}>
      {Box({ v: value ?? "", set: (s) => props.onChange(s === "" ? undefined : s) })}
    </Labeled>
  );
}

function fieldLabel(f: Field) {
  return f.meta ? f.label : `${f.label}  ·  ${f.xpath}`;
}

export function FieldPick(props: { label: string; fields: Field[]; kinds?: string[]; value: string | undefined;
  onChange: (v: string | undefined) => void; optional?: string; hint?: ReactNode }) {
  const options = usable(props.fields, props.kinds);
  const known = options.some((f) => f.xpath === props.value);
  return (
    <Labeled label={props.label} hint={props.hint}>
      <select value={props.value ?? ""} onChange={(e) => props.onChange(e.target.value || undefined)}>
        {props.optional !== undefined && <option value="">{props.optional}</option>}
        {!known && props.value && <option value={props.value}>{props.value} (not in the form)</option>}
        {options.filter((f) => !f.meta && !f.calculated).length > 0 && (
          <optgroup label="Questions">
            {options.filter((f) => !f.meta && !f.calculated).map((f) => <option key={f.xpath} value={f.xpath}>{fieldLabel(f)}</option>)}
          </optgroup>
        )}
        {options.some((f) => f.calculated) && (
          <optgroup label="Calculated">
            {options.filter((f) => f.calculated).map((f) => <option key={f.xpath} value={f.xpath}>{f.label}</option>)}
          </optgroup>
        )}
        {options.some((f) => f.meta) && (
          <optgroup label="About the submission">
            {options.filter((f) => f.meta).map((f) => <option key={f.xpath} value={f.xpath}>{f.label}</option>)}
          </optgroup>
        )}
      </select>
    </Labeled>
  );
}

/** An ordered list of fields (table columns, matrix rows, ranking levels). */
function FieldList(props: { label: string; fields: Field[]; kinds?: string[]; value: string[]; onChange: (v: string[]) => void; hint?: string; max: number }) {
  const label = (x: string) => props.fields.find((f) => f.xpath === x)?.label ?? x;
  const rest = usable(props.fields, props.kinds).filter((f) => !props.value.includes(f.xpath));
  const swap = (i: number, j: number) => {
    const v = [...props.value];
    [v[i], v[j]] = [v[j], v[i]];
    props.onChange(v);
  };
  return (
    <fieldset className="ed-field">
      <legend className="ed-label">{props.label}</legend>
      <ol className="ed-list">
        {props.value.map((x, i) => (
          <li key={x}>
            <span title={x}>{label(x)}</span>
            <button type="button" className="ed-icon" aria-label={`Move ${label(x)} up`} disabled={i === 0} onClick={() => swap(i, i - 1)}>↑</button>
            <button type="button" className="ed-icon" aria-label={`Move ${label(x)} down`} disabled={i === props.value.length - 1} onClick={() => swap(i, i + 1)}>↓</button>
            <button type="button" className="ed-icon" aria-label={`Remove ${label(x)}`} disabled={props.value.length === 1}
              onClick={() => props.onChange(props.value.filter((y) => y !== x))}>✕</button>
          </li>
        ))}
      </ol>
      {props.value.length < props.max && rest.length > 0 && (
        <select value="" aria-label={`Add to ${props.label}`} onChange={(e) => e.target.value && props.onChange([...props.value, e.target.value])}>
          <option value="">+ Add…</option>
          {rest.map((f) => <option key={f.xpath} value={f.xpath}>{fieldLabel(f)}</option>)}
        </select>
      )}
      {props.hint && <small className="ed-hint">{props.hint}</small>}
    </fieldset>
  );
}

function Num(props: { label: string; value: number | undefined; onChange: (v: number | undefined) => void; min?: number; max?: number; placeholder?: string; hint?: string }) {
  return (
    <Labeled label={props.label} hint={props.hint}>
      <input type="number" value={props.value ?? ""} min={props.min} max={props.max} placeholder={props.placeholder}
        onChange={(e) => props.onChange(e.target.value === "" ? undefined : Number(e.target.value))} />
    </Labeled>
  );
}

function Check(props: { label: string; value: boolean; onChange: (v: boolean) => void; hint?: string }) {
  return (
    <label className="ed-check">
      <input type="checkbox" checked={props.value} onChange={(e) => props.onChange(e.target.checked)} />
      <span>{props.label}{props.hint && <small className="ed-hint"> {props.hint}</small>}</span>
    </label>
  );
}

function Choice<T extends string>(props: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <Labeled label={props.label}>
      <select value={props.value} onChange={(e) => props.onChange(e.target.value as T)}>
        {props.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </Labeled>
  );
}

/** The widget as JSON, for what the form above doesn't cover. */
function Advanced({ w, onApply }: { w: WidgetSpec; onApply: (w: WidgetSpec) => void }) {
  const text = JSON.stringify(w, null, 2);
  const [draft, setDraft] = useState(text);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setDraft(text); setError(null); }, [text]);
  const apply = () => {
    try {
      const v = JSON.parse(draft);
      if (!v || typeof v !== "object" || Array.isArray(v) || typeof v.id !== "string" || typeof v.type !== "string")
        throw new Error("A widget is an object with an id and a type.");
      onApply(v);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <details className="ed-advanced">
      <summary>Advanced (JSON)</summary>
      <p className="ed-hint">Everything about this widget, including conditions (<code>where</code>) and
        translated texts. The server checks it when the preview updates.</p>
      <textarea className="ed-code" rows={12} spellCheck={false} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Widget JSON" />
      {error && <p className="ed-error">{error}</p>}
      <button type="button" className="btn" onClick={apply} disabled={draft === text}>Apply JSON</button>
    </details>
  );
}

export function Inspector(props: Props) {
  const { w, fields, layers } = props;
  const set = (k: string, v: unknown, coalesce = true) => {
    const next = { ...w };
    if (v === undefined) delete next[k];
    else next[k] = v;
    props.onChange(next, coalesce ? `${w.id}.${k}` : undefined);
  };
  const opt = (k: string, v: unknown) => {
    const options = { ...(w.options ?? {}) };
    if (v === undefined) delete options[k];
    else options[k] = v;
    set("options", Object.keys(options).length ? options : undefined);
  };
  const o = w.options ?? {};
  const info = typeInfo(w.type);
  const base = !["text", "custom", "narrative", "references", "image", "about"].includes(w.type);
  const field = fields.find((f) => f.xpath === w.field);
  const users = usedBy(props.spec, w.id);

  return (
    <aside className="ed-panel" aria-label="Edit widget">
      <div className="ed-panel-head">
        <h2>{info.label}</h2>
        <button type="button" className="ed-icon" aria-label="Close" onClick={props.onClose}>✕</button>
      </div>
      {props.problems.length > 0 && (
        <ul className="ed-problems">{props.problems.map((p) => <li key={p}>{p}</li>)}</ul>
      )}
      <Labeled label="Type">
        <select value={w.type} onChange={(e) => props.onType(e.target.value)}>
          {TYPES.filter((t) => !props.inGraphic || GRAPHIC.includes(t.type)).map((t) => {
            const why = t.type === w.type ? null : unavailable(t.type, fields, layers) ?? loses(t.type, w, fields);
            return <option key={t.type} value={t.type} disabled={!!why}>{t.label}{why ? ` (${why})` : ""}</option>;
          })}
        </select>
      </Labeled>
      {base && (props.datasets?.length ?? 0) > 1 && (
        <Labeled label="Dataset" hint="Which data it counts: a project, or projects combined. Its questions are below.">
          <select value={datasetOf(props.spec, w)} onChange={(e) => {
            const v = e.target.value;
            set("dataset", v === (props.spec.dataset ?? MAIN) ? undefined : v, false);
          }}>
            {props.datasets!.map((d) => (
              <option key={d.id} value={d.id}>{d.id === MAIN && d.label === MAIN ? "The first project" : d.label}</option>
            ))}
          </select>
        </Labeled>
      )}
      {w.type !== "text" && w.type !== "image" && <TextBox label="Title" value={w.title} onChange={(v) => set("title", v)} placeholder="Shown above the figure" />}
      {base && <TextBox label="Subtitle" value={w.subtitle} onChange={(v) => set("subtitle", v)} placeholder="The figure's point, in a line" />}
      {base && <TextBox label="Note" value={w.note} onChange={(v) => set("note", v)} placeholder="Optional, under the title" />}

      {w.type === "kpi" && <KpiFields {...props} />}

      {(w.type === "bar" || w.type === "donut" || w.type === "tiles") && (
        <>
          <FieldPick label="Question" fields={fields} kinds={info.kinds} value={w.field} onChange={(v) => set("field", v, false)} />
          {w.type === "bar" && (
            <FieldPick label="Split by" fields={fields} kinds={[SO, TEXT]} value={w.by} optional="Nothing" onChange={(v) => set("by", v, false)}
              hint="A second question: one bar per answer of each." />
          )}
          <Num label={w.type === "donut" ? "Segments (the rest is Other)" : w.type === "tiles" ? "Tiles at most" : "Show the top"}
            value={o.top} min={1} max={100} placeholder={w.type === "donut" ? "6" : w.type === "tiles" ? "12" : "10"}
            onChange={(v) => opt("top", v)} />
          <Choice label="Order" value={o.sort ?? (w.type === "tiles" ? "form" : "count")}
            onChange={(v) => opt("sort", v === (w.type === "tiles" ? "form" : "count") ? undefined : v)}
            options={[["count", "Most common first"], ["form", "As in the form"], ["label", "Alphabetical"]]} />
          <TextBox label="Count no answer as" value={o.missing_label} placeholder="Leave out (e.g. “Not validated”)"
            onChange={(v) => opt("missing_label", v)} />
          {w.type === "bar" && (
            <>
              <Choice label="Labels" value={o.label ?? "pct_count"} onChange={(v) => opt("label", v === "pct_count" ? undefined : v)}
                options={[["pct_count", "Percent and count"], ["pct", "Percent"], ["count", "Count"]]} />
              {w.by && <Check label="Stack the split" value={!!o.stack} onChange={(v) => opt("stack", v || undefined)} />}
              {field?.kind === SO && (
                <Check label="Ordered scale" hint="(never … always: shaded light to dark)" value={!!o.ordinal}
                  onChange={(v) => opt("ordinal", v || undefined)} />
              )}
            </>
          )}
        </>
      )}

      {w.type === "histogram" && (
        <>
          <FieldPick label="Question" fields={fields} kinds={info.kinds} value={w.field} onChange={(v) => set("field", v, false)} />
          <Num label="Bins" value={o.bins} min={1} max={100} placeholder="10" onChange={(v) => opt("bins", v)} />
        </>
      )}

      {w.type === "timeline" && (
        <>
          <FieldPick label="Date" fields={fields} kinds={info.kinds} value={w.field} onChange={(v) => set("field", v ?? "_submission_time", false)} />
          <Choice label="Count per" value={o.period ?? "day"} onChange={(v) => opt("period", v === "day" ? undefined : v)}
            options={[["day", "Day"], ["week", "Week"], ["month", "Month"]]} />
          <Check label="Running total" value={!!o.cumulative} onChange={(v) => opt("cumulative", v || undefined)} />
        </>
      )}

      {w.type === "table" && (
        <>
          <FieldList label="Columns" fields={fields} value={w.columns ?? []} max={50} onChange={(v) => set("columns", v, false)} />
          <Num label="Rows per page" value={o.page_size} min={1} max={200} placeholder="25" onChange={(v) => opt("page_size", v)} />
          <Check label="Search box" value={o.search !== false} onChange={(v) => opt("search", v ? undefined : false)} />
        </>
      )}

      {(w.type === "matrix" || w.type === "ranking") && (
        <>
          <FieldList label={w.type === "matrix" ? "Questions (one bar each)" : "Choices, 1st first"} fields={fields} kinds={[SO]}
            value={w.fields ?? []} max={w.type === "matrix" ? 30 : 10} onChange={(v) => set("fields", v, false)}
            hint="They must share one choice list." />
          {w.type === "matrix" && (
            <Check label="Diverging scale" hint="(disagree … agree, around a neutral middle)" value={!!o.diverging}
              onChange={(v) => opt("diverging", v || undefined)} />
          )}
          {w.type === "ranking" && <Num label="Show the top" value={w.top} min={1} max={50} placeholder="10" onChange={(v) => set("top", v)} />}
        </>
      )}

      {w.type === "heatmap" && <HeatmapFields {...props} />}

      {w.type === "map" && (
        <>
          <FieldPick label="Location" fields={fields} kinds={[GEO]} value={w.field} onChange={(v) => set("field", v ?? "_geolocation", false)} />
          <Choice label="Precision" value={String(o.precision ?? 2)} onChange={(v) => opt("precision", v === "2" ? undefined : Number(v))}
            options={[["0", "About 100 km"], ["1", "About 10 km"], ["2", "About 1 km"], ["3", "About 100 m"], ["4", "About 10 m (identifying)"],
              ["5", "About 1 m (identifying)"], ["6", "Exact (identifying)"]]} />
          <Choice label="Area outlines" value={o.boundary ?? ""} onChange={(v) => opt("boundary", v || undefined)}
            options={[["", "None"], ...layers.map((l): [string, string] => [l.key, l.key])]} />
          <Check label="Street map underneath" value={o.basemap !== false} onChange={(v) => opt("basemap", v ? undefined : false)} />
        </>
      )}

      {w.type === "choropleth" && (
        <>
          <FieldPick label="Question naming the area" fields={fields} kinds={info.kinds} value={w.field} onChange={(v) => set("field", v, false)}
            hint="Its choice names must be the layer's codes." />
          <Choice label="Map layer" value={w.boundary ?? ""} onChange={(v) => set("boundary", v, false)}
            options={layers.map((l): [string, string] => [l.key, `${l.key} (${l.areas} areas)`])} />
          <Choice label="Shade by" value={typeof w.measure === "object" ? "measure" : w.measure ?? "count"}
            onChange={(v) => set("measure", v === "count" ? undefined : v === "measure" ? SHADE_DEFAULT(fields) : v, false)}
            options={[["count", "Count"], ["pct", "Percent"], ["measure", "A measure of each area's answers"]]} />
          {typeof w.measure === "object" && (
            <MeasurePick label="Measure" m={w.measure} fields={fields} ops={SHADE_OPS}
              onChange={(next) => set("measure", next, false)} />
          )}
          <Check label="Street map underneath" value={!!w.basemap} onChange={(v) => set("basemap", v || undefined, false)} />
        </>
      )}

      {w.type === "text" && (
        <>
          <TextBox label="Markdown" multiline value={w.markdown} onChange={(v) => set("markdown", v ?? "")} />
          <Choice label="Style" value={w.style ?? "body"} onChange={(v) => set("style", v === "body" ? undefined : v, false)}
            options={[["body", "Body text"], ["lede", "Lede (larger, for openings)"], ["callout", "Callout (a key finding)"],
              ["caveat", "Caveat (what the numbers don't show)"], ["quote", "Pull quote"]]} />
        </>
      )}

      {w.type === "image" && (
        <>
          <Labeled label="Image" hint="Upload images in the dashboard's settings, under Images.">
            <select value={w.image} onChange={(e) => set("image", e.target.value, false)}>
              {!(props.images ?? []).some((i) => i.key === w.image) && <option value={w.image}>{w.image} (not uploaded)</option>}
              {(props.images ?? []).map((i) => <option key={i.key} value={i.key}>{i.key}</option>)}
            </select>
          </Labeled>
          <TextBox label="Alt text" value={w.alt} onChange={(v) => set("alt", v ?? "")}
            placeholder="What the image shows, for those who can't see it" />
          <TextBox label="Caption" value={w.caption} onChange={(v) => set("caption", v)} placeholder="Optional" />
          <TextBox label="Credit" value={w.credit} onChange={(v) => set("credit", v)} placeholder="e.g. Photo: the field team" />
        </>
      )}

      {w.type === "narrative" && (
        <>
          <Choice label="Kind" value={w.kind ?? "synthesis"} onChange={(v) => set("kind", v, false)}
            options={[["primary", "Survey findings"], ["secondary", "Secondary sources"], ["synthesis", "Synthesis"],
              ["assessment", "Author's assessment"]]} />
          {w.kind === "assessment" && (
            <Choice label="Verdict" value={w.verdict ?? ""} onChange={(v) => set("verdict", v || undefined, false)}
              options={[["", "None (prose only)"], ["consistent", "Consistent"], ["partly", "Partly consistent"],
                ["differs", "Differs"], ["gap", "Evidence gap"]]} />
          )}
          <TextBox label="Text" multiline value={w.body} onChange={(v) => set("body", v ?? "")} />
          <small className="ed-hint">
            Survey numbers are placeholders such as {"{{w1.n}}"} or {"{{w2.pct:yes}}"}, filled from the data;
            cite a finding from your evidence library as {"[[its_key]]"} in the sentence that uses its figures.
            Typed values for numbers no widget shows go under Advanced, as <code>values</code>.
            It stays a draft, seen only by you.
          </small>
        </>
      )}

      {w.type === "custom" && (
        <>
          <Labeled label="HTML" hint="Runs in a sandbox with no network; the page posts it the data of the widgets below.">
            <textarea className="ed-code" rows={10} spellCheck={false} value={w.html ?? ""} onChange={(e) => set("html", e.target.value)} />
          </Labeled>
          <Num label="Height (px)" value={w.height} min={100} max={3000} placeholder="400" onChange={(v) => set("height", v)} />
          <fieldset className="ed-field">
            <legend className="ed-label">Data it gets</legend>
            {widgets(props.spec).filter((x) => x.id !== w.id && !["custom", "text", "narrative", "references"].includes(x.type)).map((x) => (
              <Check key={x.id} label={`${typeInfo(x.type).label}: ${typeof x.title === "string" ? x.title : x.id}`}
                value={(w.uses ?? []).includes(x.id)}
                onChange={(v) => set("uses", v ? [...(w.uses ?? []), x.id] : (w.uses ?? []).filter((u: string) => u !== x.id), false)} />
            ))}
          </fieldset>
        </>
      )}

      {TIP_ROWS[w.type] && <TooltipFields {...props} />}

      {base && (
        <Num label="Hide groups smaller than" value={w.min_n} min={1} max={1000} placeholder="the dashboard's setting"
          onChange={(v) => set("min_n", v)} />
      )}

      {props.onBack && <button type="button" className="btn" onClick={props.onBack}>← The scrolly section</button>}
      {!props.inGraphic && <div className="ed-group">
        <span className="ed-label">Position</span>
        <div className="ed-buttons">
          <button type="button" className="btn" onClick={() => props.onNudge("left")}>← Left</button>
          <button type="button" className="btn" onClick={() => props.onNudge("right")}>Right →</button>
          <button type="button" className="btn" onClick={() => props.onNudge("up")}>↑ Up a row</button>
          <button type="button" className="btn" onClick={() => props.onNudge("down")}>↓ Down a row</button>
          <button type="button" className="btn" onClick={() => props.onNudge("own")}>Own row</button>
        </div>
        <small className="ed-hint">Or drag it by the handle ⠿.</small>
      </div>}

      <Advanced w={w} onApply={(v) => props.onChange(v)} />

      <div className="ed-buttons ed-foot">
        <button type="button" className="btn" onClick={props.onDuplicate}>Duplicate</button>
        <button type="button" className="btn danger" onClick={props.onDelete}
          title={users.length ? "Custom widgets use its data; they stop getting it." : undefined}>Delete widget</button>
      </div>
    </aside>
  );
}

/** What a measure can shade by: a number, so never `mode`. */
const SHADE_OPS = MEASURES.map((x) => x.op).filter((op) => op !== "mode");
const SHADE_DEFAULT = (fields: Field[]) => {
  const so = usable(fields, [SO]).find((f) => !f.meta);
  return so ? { op: "ordinal_mean", field: so.xpath } : { op: "count" };
};

const CELL_OPS: [string, string, string[]][] = [
  ["ordinal_mean", "Average on an ordered scale", [SO]],
  ["mean", "Average", [NUMBER]],
  ["median", "Median", [NUMBER]],
  ["sum", "Total", [NUMBER]],
  ["min", "Lowest", [NUMBER]],
  ["max", "Highest", [NUMBER]],
  ["pct_of_respondents", "% of respondents choosing…", [SO, SM, TEXT]],
  ["pct_of_answers", "% of answers that are…", [SO, SM, TEXT]],
];

/** A heatmap: its questions (rows), the question whose answers are its columns, and
 * what each cell shows. */
function HeatmapFields({ w, fields, onChange }: Props) {
  const m = w.measure ?? { op: "ordinal_mean" };
  const o = w.options ?? {};
  const kinds = CELL_OPS.find(([op]) => op === m.op)?.[2] ?? [SO];
  const pctOp = m.op.startsWith("pct_");
  const answers = new Map<string, string>();
  for (const x of w.fields ?? []) for (const c of fields.find((f) => f.xpath === x)?.choices ?? []) if (!answers.has(c.name)) answers.set(c.name, c.label);
  const put = (k: string, v: unknown, coalesce?: string) => {
    const next = { ...w };
    if (v === undefined) delete next[k];
    else next[k] = v;
    onChange(next, coalesce);
  };
  const opt = (k: string, v: unknown) => {
    const options = { ...o };
    if (v === undefined) delete options[k];
    else options[k] = v;
    put("options", Object.keys(options).length ? options : undefined, `${w.id}.options`);
  };
  const setOp = (op: string) => {
    const next: Record<string, unknown> = { op };
    if (op.startsWith("pct_")) next.value = m.value ?? [...answers.keys()][0] ?? "";
    put("measure", next);
  };
  return (
    <>
      <Choice label="Each cell shows" value={m.op} onChange={setOp}
        options={CELL_OPS.map(([op, label]): [string, string] => [op, label])} />
      {pctOp && (
        answers.size ? (
          <Labeled label="The answer">
            <select value={m.value ?? ""} onChange={(e) => put("measure", { ...m, value: e.target.value })}>
              {[...answers].map(([name, label]) => <option key={name} value={name}>{label}</option>)}
            </select>
          </Labeled>
        ) : (
          <Labeled label="The answer">
            <input type="text" value={m.value ?? ""} onChange={(e) => put("measure", { ...m, value: e.target.value }, `${w.id}.measure`)} />
          </Labeled>
        )
      )}
      <FieldList label="Questions (one row each)" fields={fields} kinds={kinds} value={w.fields ?? []} max={30}
        onChange={(v) => put("fields", v)}
        hint={m.op === "ordinal_mean" ? "Each row is shaded on its own scale, low to high as in the form." : undefined} />
      <FieldPick label="Columns: one per answer of" fields={fields} kinds={[SO, TEXT]} value={w.by}
        onChange={(v) => put("by", v ?? "")} hint="e.g. the area each response is from." />
      <Choice label="Column order" value={o.sort ?? "form"} onChange={(v) => opt("sort", v === "form" ? undefined : v)}
        options={[["form", "As in the form"], ["count", "Most responses first"], ["value", "Highest values first"]]} />
      <Num label="Columns at most" value={o.top} min={1} max={100} placeholder="30" onChange={(v) => opt("top", v)} />
      <Check label="An “All” column first" value={!!o.total} onChange={(v) => opt("total", v || undefined)} />
    </>
  );
}

function KpiFields({ w, fields, onChange }: Props) {
  const m = w.measure ?? { op: "count" };
  return (
    <>
      <MeasurePick m={m} fields={fields} onChange={(next) => onChange({ ...w, measure: next })} />
      <Labeled label="Target" hint="Shows progress towards it, e.g. 500 interviews.">
        <input type="number" min={0} value={w.target ?? ""} placeholder="None"
          onChange={(e) => { const next = { ...w }; if (e.target.value === "") delete next.target; else next.target = Number(e.target.value); onChange(next, `${w.id}.target`); }} />
      </Labeled>
      {!["count", "distinct", "mode"].includes(m.op) && (
        <Num label="Decimals" value={w.decimals} min={0} max={6} placeholder="1"
          onChange={(v) => { const next = { ...w }; if (v === undefined) delete next.decimals; else next.decimals = v; onChange(next); }} />
      )}
    </>
  );
}

/** A measure: what it shows, of which field, and the answer or divisor it needs. A
 * KPI's value, and a tooltip's extra values. */
function MeasurePick({ m, fields, onChange, label = "Shows", ops }: {
  m: Record<string, any>; fields: Field[]; onChange: (m: Record<string, unknown>) => void; label?: string;
  /** The ops it offers; default all of them. */
  ops?: string[];
}) {
  const def = MEASURES.find((x) => x.op === m.op) ?? MEASURES[0];
  const setMeasure = onChange;
  const setOp = (op: string) => {
    const d = MEASURES.find((x) => x.op === op)!;
    if (op === "count") return setMeasure({ op });
    const keep = usable(fields, d.kinds).some((f) => f.xpath === m.field);
    const field = keep ? m.field : usable(fields, d.kinds).find((f) => !f.meta)?.xpath ?? usable(fields, d.kinds)[0]?.xpath;
    const next: Record<string, unknown> = { op, field };
    if (op.startsWith("pct_")) next.value = fields.find((f) => f.xpath === field)?.choices[0]?.name ?? "";
    if (op === "ratio") next.denominator = usable(fields, [NUMBER]).find((f) => f.xpath !== field)?.xpath ?? field;
    setMeasure(next);
  };
  const field = fields.find((f) => f.xpath === m.field);
  return (
    <>
      <Labeled label={label}>
        <select value={m.op} onChange={(e) => setOp(e.target.value)}>
          {MEASURES.filter((x) => !ops || ops.includes(x.op)).map((x) => <option key={x.op} value={x.op}>{x.label}</option>)}
        </select>
      </Labeled>
      {m.op !== "count" && (
        <FieldPick label="Of" fields={fields} kinds={def.kinds} value={m.field}
          onChange={(v) => setMeasure({ ...m, field: v, ...(m.op.startsWith("pct_") ? { value: fields.find((f) => f.xpath === v)?.choices[0]?.name ?? "" } : {}) })} />
      )}
      {m.op.startsWith("pct_") && (
        field?.choices.length ? (
          <Labeled label="The answer">
            <select value={m.value ?? ""} onChange={(e) => setMeasure({ ...m, value: e.target.value })}>
              {field.choices.map((c) => <option key={c.name} value={c.name}>{c.label}</option>)}
            </select>
          </Labeled>
        ) : (
          <Labeled label="The answer">
            <input type="text" value={m.value ?? ""} onChange={(e) => setMeasure({ ...m, value: e.target.value })} />
          </Labeled>
        )
      )}
      {m.op === "ratio" && (
        <>
          <FieldPick label="Divided by" fields={fields} kinds={[NUMBER]} value={m.denominator}
            onChange={(v) => setMeasure({ ...m, denominator: v })} hint="The total of the first over the total of this." />
          <label className="ed-check">
            <input type="checkbox" checked={!!m.percent} onChange={(e) => setMeasure({ ...m, percent: e.target.checked || undefined })} />
            <span>As a percentage</span>
          </label>
        </>
      )}
    </>
  );
}

/** What hovering a mark shows: the usual line or chosen rows, values worked out per
 * mark from other questions, a caption, or nothing. Stored only when it differs. */
function TooltipFields({ w, fields, onChange }: Props) {
  const rows = TIP_ROWS[w.type];
  const t: Record<string, any> = w.tooltip ?? {};
  const setTip = (next: Record<string, any>, coalesce?: string) => {
    const tidy = tidyTooltip(next);
    const out = { ...w };
    if (tidy) out.tooltip = tidy;
    else delete out.tooltip;
    onChange(out, coalesce);
  };
  const extras: Record<string, any>[] = t.extra ?? [];
  const setExtra = (i: number, x: Record<string, any> | null, coalesce?: string) =>
    setTip({ ...t, extra: x ? extras.map((e, j) => (j === i ? x : e)) : extras.filter((_, j) => j !== i) }, coalesce);
  const addExtra = () => {
    const num = usable(fields, [NUMBER]).find((f) => !f.meta);
    const id = freshId(extras.map((e) => e.id), "v");
    const x = num
      ? { id, label: `Average ${num.label}`.slice(0, 60), measure: { op: "mean", field: num.xpath } }
      : { id, label: "Responses", measure: { op: "count" } };
    setTip({ ...t, extra: [...extras, x] });
  };
  const chosen: string[] | undefined = t.show;
  const tick = (name: string, on: boolean) =>
    setTip({ ...t, show: rows.map(([n]) => n).filter((n) => (n === name ? on : chosen!.includes(n))) });
  return (
    <details className="ed-advanced ed-tooltip" open={!!w.tooltip}>
      <summary>Tooltip</summary>
      <p className="ed-hint">What hovering a {w.type === "map" ? "dot" : w.type === "choropleth" ? "area" : "bar or slice"} shows.
        Extra values also appear in the table view.</p>
      <Check label="No tooltip" value={!!t.off} onChange={(v) => setTip({ ...t, off: v || undefined })} />
      {!t.off && (
        <>
          <Choice label="Shows" value={chosen ? "rows" : "usual"}
            onChange={(v) => setTip({ ...t, show: v === "rows" ? rows.map(([n]) => n).filter((n) => n !== "value") : undefined })}
            options={[["usual", "Its usual line"], ["rows", "Chosen rows"]]} />
          {chosen && (
            <fieldset className="ed-field">
              <legend className="ed-label">Rows</legend>
              {rows.map(([name, label]) => (
                <div key={name}>
                  <Check label={label} value={chosen.includes(name)} onChange={(v) => tick(name, v)} />
                  {chosen.includes(name) && name !== "value" && name !== "coords" && (
                    <TextBox label={`${label} is called`} value={t.labels?.[name]} placeholder="Its usual name"
                      onChange={(v) => {
                        const labels = { ...(t.labels ?? {}) };
                        if (v === undefined) delete labels[name];
                        else labels[name] = v;
                        setTip({ ...t, labels }, `${w.id}.tooltip.labels.${name}`);
                      }} />
                  )}
                </div>
              ))}
            </fieldset>
          )}
          {w.type !== "ranking" && extras.map((x, i) => (
            <fieldset key={x.id} className="ed-field ed-extra" aria-label={`Extra value ${i + 1}`}>
              <legend className="ed-label">Extra value {i + 1}</legend>
              <TextBox label="Label" value={x.label} onChange={(v) => setExtra(i, { ...x, label: v ?? "" }, `${w.id}.tooltip.${x.id}.label`)} />
              <MeasurePick m={x.measure} fields={fields} label="Value" onChange={(m) => setExtra(i, { ...x, measure: m })} />
              {!["count", "distinct", "mode"].includes(x.measure.op) && (
                <Num label="Decimals" value={x.decimals} min={0} max={6} placeholder="1"
                  onChange={(v) => { const next = { ...x }; if (v === undefined) delete next.decimals; else next.decimals = v; setExtra(i, next); }} />
              )}
              <button type="button" className="btn" onClick={() => setExtra(i, null)}>Remove this value</button>
            </fieldset>
          ))}
          {w.type !== "ranking" && (
            <button type="button" className="btn" disabled={extras.length >= MAX_TIP_EXTRAS} onClick={addExtra}
              title="From each bar's, area's or dot's own submissions, e.g. their average age">
              + Add a value
            </button>
          )}
          <TextBox label="Caption" value={t.caption} placeholder="Optional, under the values"
            onChange={(v) => setTip({ ...t, caption: v }, `${w.id}.tooltip.caption`)} />
        </>
      )}
    </details>
  );
}
