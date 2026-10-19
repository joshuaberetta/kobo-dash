# Custom tooltips — Plan

Status: **built** (2026-10-19, user's request: "customise the hover tooltip information displayed in the dashboard … also controlled through the MCP"). Branch `tooltips` here, `dash-tooltips` in kobo-mcp. `dashboards-plan.md` points here from "Built after the steps". The tables and sections below are the plan as written; where the build differs, "Changed while building" says how.

The owner, or an agent through `update_dashboard`, can choose what a chart's tooltip shows:
- which of the built-in values appear, and in what order;
- extra values for the hovered mark, worked out from other questions (e.g. "Average age" on each district's bar, or "% women" on each map area);
- a short caption;
- or no tooltip at all.

## What there is today

- **One tooltip per page** (`frontend/src/components/Tooltip.tsx`). Marks call `tipTarget(api, value, label, color)` on hover and focus. Each row is a bold value followed by a label, set through React, never `innerHTML`. A timeline calls `tip.show` from its crosshair.
- **The text is fixed per widget**, built in each widget file:

| Widget | Value | Label |
| --- | --- | --- |
| bar | `options.label` (count / pct / both) | category, `· series` with `by` |
| donut | `pct (count)` | category |
| histogram | count | the bin's range |
| timeline | count or cumulative | `what · period` |
| matrix | `pct (count)` | `row · choice` |
| ranking | `score points · first for n` | item |
| map | count | `lat, lon` |
| choropleth | count or pct | area |
| tiles, kpi, table | no tooltip | |

- **The payload carries only those numbers.** Nothing computes anything else per mark, so extra values need engine work.

## Decisions

1. **Structured rows, not a template string.** The dataviz skill's rule is "values lead, labels follow": the value is in bold and the label is secondary. A free template like `"{label}: {pct}"` would lose that, need a placeholder parser in two languages, and fail silently on typos. A tooltip is instead a heading (the mark's category) and a list of rows, each one a value and a label.
2. **No `tooltip` key, no change.** A spec without one renders exactly as it does today, down to the strings above. This works like house styles' "no look, no change", and the existing browser tests have to pass unchanged.
3. **Tooltips enhance, they never gate** (dataviz, interaction.md). Every extra value is also a column in the widget's table view, and keyboard focus shows the same tooltip as hover. The mark's `aria-label` is the tooltip's text.
4. **Extra values are typed measures, never formulas.** They reuse the KPI `Measure`, computed over the hovered mark's own submissions. A mark's submissions are:
   - for a bar, donut or tile, the ones that chose that answer (for select_multiple, the ones that include it);
   - with `by`, the ones in that category and that series;
   - for a choropleth area, a histogram bin, a timeline period (never cumulative), a map cell, or a matrix row's choice, the ones in that area, bin, period, cell or choice.
   - Ranking items get no extras, because an item's submissions aren't one group.
   Extras follow the widget's filters, `where`, `base` and cross-filters, as the mark does.
5. **Small groups stay hidden.** `min_n` (the widget's own, else the dashboard's) applies twice:
   - when the mark's group is suppressed, its extras are too;
   - an extra over fewer than `min_n` answers within the group is shown as "hidden".
   Within a small group, a mean, min, max or mode can be one person's answer. So:
   - The exposure list (`settings.exposure`) gains the extras that reach viewers almost as written:
     - `mode` on free text;
     - any extra on a map whose precision is 4 or finer, flagged sensitive as the map already is.
   - On a public dashboard without `min_n`, extras on maps are listed too, so the warnings in the tool results mention them.
6. **At most 4 extras per widget**, so the tooltip stays a glance. That also bounds the cost: 100 categories × 8 series × 4 extras is the worst case for a bar.
7. **Per widget only.** A dashboard-wide default tooltip is left out (see "Left out").

## The spec

Each chart widget (bar, donut, tiles, histogram, timeline, matrix, ranking, map, choropleth) takes an optional `tooltip`:

```json
"tooltip": {
  "show": ["pct", "count", "base"],
  "extra": [
    {"id": "age", "label": "Average age", "measure": {"op": "mean", "field": "age"}, "decimals": 0},
    {"id": "women", "label": "Women", "measure": {"op": "pct_of_respondents", "field": "sex", "value": "f"}}
  ],
  "caption": "Click to filter the other charts",
  "off": false
}
```

- **`show`** lists the built-in rows, in order. Leaving it out means today's rows. An empty list shows only the heading, the extras and the caption. Which names each widget type takes:

| Widget | `show` names (default first) |
| --- | --- |
| bar, donut, tiles | `value` (as `options.label`), `count`, `pct`, `base` ("of 412 respondents"; with `by`, the series' n) |
| histogram | `count`, `pct` |
| timeline | `count`, `cumulative` |
| matrix | `value`, `count`, `pct`, `base` |
| ranking | `score`, `first` |
| map | `count`, `coords` (owners can hide the coordinates) |
| choropleth | `value`, `count`, `pct` |

- **`extra`** is up to 4 items, each `{id, label: Text, measure: Measure, decimals: 0–6 (default 1)}`.
  - Percentage ops (`pct_of_respondents`, `pct_of_answers`, and `ratio` with `percent`) are shown with a %.
  - `mode` shows the answer's label.
- **`caption`** is Text, at most 120 characters, shown muted under the rows.
- **`off: true`** turns the hover tooltip off, but the `aria-label` stays, so keyboard and screen-reader users still get the value.
- `kpi`, `table`, `text` and `custom` refuse `tooltip`, as an unknown key (`extra="forbid"`).

**Validation** (`spec.py`):
- A `Tooltip` model on a `Tipped` mixin for the chart classes.
- A per-type `TIP_ROWS` table, with a validator that refuses names the type doesn't have (e.g. `coords` on a bar) and repeated names.
- Extra ids must be unique within the widget, and `Measure`'s own rules apply.
- Ranking refuses `extra`.

**`check()`:** each extra's measure field is checked against the form with `_MEASURE_KINDS`, the same code path as a KPI. Moving that into a `_measure(where, m)` helper serves both.

## Engine and payload

- **`engine.measure(m, rows, form)`** is factored out of `kpi()`, which then calls it. It returns `(value, answered)`.
- **The envelope gains `tooltip`**, resolved to the viewer's language, only when the spec has one:
  `{show, extra: [{id, label, decimals, percent, choice?}], caption, off}`
- **Each mark gains `tip: {<extra id>: value | null}`** (`null` when hidden by `min_n`):
  - bars, donuts and tiles: on `categories[]` and on `segments[]`;
  - choropleths: on `areas[]`;
  - histograms: on `bins[]`;
  - timelines: on `points[]`;
  - maps: on `points[]`;
  - matrices: on `rows[].segments[]`.
- `mode` values arrive as the choice name, with the labels in `choice` (as `_choices` gives them), so the viewer shows labels.
- **Grouping:** `categories()` and the other builders already walk their rows per mark. They collect each mark's rows when the widget has extras, and only then, so the cost without extras is unchanged.
- **Payload cache:** the widget's content (and so its tooltip) is already in the cache key. Nothing changes there.
- **Custom frames** that `use` a widget get its `tip` values with the rest of its payload.

## Viewer

- **`Tooltip.tsx`:**
  - `Tip` gains an optional `heading` and `caption`.
  - `tipTarget` takes a `Tip` (rows and heading) instead of `(value, label, color)`, and builds the `aria-label` from it.
  - The layout follows interaction.md: the heading in secondary ink, each row with its value in bold and its label after, a line key where there's a series colour, and the caption muted.
- **`frontend/src/tips.ts`** (new): `tipFor(payload.tooltip, mark, builtins)`.
  - Each widget passes its built-in rows as a name → `{value, label}` map. These are today's strings, split apart.
  - `tips.ts` orders and filters them by `show`, adds the extras (`num(v, decimals)`, a % for percentages, the choice label for `mode`, "hidden" for null), then the caption.
  - With no `tooltip` in the payload, it returns today's exact single row.
- **Every chart widget** switches to `tipFor`. Tiles get a tip target for the first time; only when the payload has a `tooltip`, so default tiles are unchanged.
- **Table view:** `Figure`'s table gains one column per extra, after the built-in columns (decision 3).

## Editor

A **"Tooltip"** `<details>` in the Inspector, for chart types. It's open when the widget has a `tooltip`.
- **Rows:** checkboxes for the type's `show` names, labelled in words ("Share", "Count", "Out of how many", …). Any other order is set through the Advanced JSON. Ticking them back to the default removes `show`.
- **Extra values:** a row each, with a label, a measure picker and decimals, plus a remove button. "Add a value" stops at 4. The measure picker is `KpiFields`' op and field picker, factored out into a `MeasurePick` that both use.
- **Caption:** a `TextBox`, so translations work.
- **"No tooltip":** sets `off`.
- When everything is back to the default, `tooltip` is removed, so the spec stays clean.
- The canvas already renders with the viewer's widgets, so hovering shows the draft's tooltip.

## MCP (kobo-mcp)

- **No new tool or op.** `update_widget` already deep-merges, e.g. `{op: update_widget, id: "w3", set: {tooltip: {extra: [...]}}}`. `null` removes the key (`tooltip: null` goes back to the default), and lists like `extra` and `show` are replaced whole, which the help says.
- **`SPEC_HELP`** gains one sentence group, roughly: "Chart widgets take tooltip {show: [row names, in order; by type: bar/donut/tiles value|count|pct|base|series, histogram count|pct|range, timeline count|cumulative, matrix value|count|pct|base, ranking score|first, map count|coords, choropleth value|count|pct], extra: [≤4 {id, label, measure (as kpi), decimals}] (a value per bar, area, bin, period or map cell, from that mark's own submissions; hidden under min_n), caption, off}. Extras also appear in the table view."
- **`get_dashboard_data`** returns the payloads, so the agent can read the `tip` values to check its work or describe them.
- `create_dashboard(layout="auto")` and `generate()` don't add tooltips; their output stays as it is.
- **Exposure warnings:** the tool results already repeat `exposure`, so decision 5's additions reach the agent without a change in kobo-mcp.
- kobo-mcp's own preview previews layout, not tooltips, and is left as it is (as for house styles).

## Build order

Each step ends with `uv run pytest`, `uv run ruff check` and the browser tests passing.

1. **Rows and switches, no extras.**
   - `Tooltip` in `spec.py` (`show`, `caption`, `off`), with `TIP_ROWS`.
   - `tooltip` in the envelope.
   - `tips.ts` and `Tooltip.tsx`, with every widget on `tipFor`.
   - kobo-mcp's `SPEC_HELP` for these fields.
2. **Extra values.**
   - `engine.measure()` factored out of `kpi()`.
   - Per-mark `tip` values for each builder, with `min_n`.
   - `check()` for the extras' fields.
   - Table-view columns.
   - The exposure additions.
   - Tiles' tip target.
   - `SPEC_HELP` for `extra`.
3. **Editor:** the Tooltip section and `MeasurePick`.
4. **Docs:**
   - `templates/home.html`: a "Tooltips" paragraph under widgets, and a prompt example such as "show the average household size when hovering over each district";
   - a line on kobo-mcp's homepage;
   - this plan's "Changed while building", and the entry in `dashboards-plan.md` moved from "Later" to "Built after the steps".

## Tests

- **`tests/test_spec.py`:**
  - a full tooltip is accepted;
  - refused: a `show` name of another type (`coords` on a bar), repeated names, 5 extras, repeated extra ids, `tooltip` on a kpi or table, and `extra` on a ranking;
  - a percentage extra without a `value` gets `Measure`'s own message.
- **`check()`:** an extra on a missing field, and a mean on a select_one, are both reported with the widget's id.
- **`tests/test_widgets.py` / `test_engine.py`:**
  - the mean age per category of a select_one;
  - a select_multiple category (rows that include it);
  - the `missing_label` category (rows without an answer);
  - per segment with `by`;
  - per choropleth area, histogram bin, timeline period (not cumulative), map cell and matrix segment;
  - `mode` with its label;
  - `min_n` hiding a small group's extras, and an extra over too few answers within a large group;
  - extras following a filter and a cross-filter;
  - **no `tooltip`, no new keys:** the existing payload tests pass unchanged.
- **`tests/test_settings.py`:** exposure lists `mode` on free text and map extras (sensitive at precision ≥ 4).
- **`tests/test_frames.py`:** a custom frame's used payload carries `tip`.
- **`tests/test_editor.py`:** a draft with a tooltip previews with `tip` values.
- **Browser:**
  - `test_viewer_browser.py`: hovering a bar shows the heading, the rows in `show` order, an extra and the caption; focusing it shows the same; the table view has the extra's column; `off` shows no tooltip but keeps the `aria-label`; the default tooltip's text is unchanged.
  - `test_editor_browser.py`: add an extra in the panel, hover it on the canvas, save, and check the revision.
- **kobo-mcp:** `test_update_widget_sets_a_tooltip` (merge, `null` reset, lists replaced whole) and `SPEC_HELP` mentions `tooltip`.
- **No live test is needed:** nothing new is asked of Kobo.

## Left out

- **A free template string** (decision 1).
- **A dashboard-wide default tooltip** (`spec.tooltip`). It can come later as a top-level setting that widgets override, if owners repeat the same extras across many charts.
- **Answers as written in a tooltip** (e.g. the names of the people in a map cell): that is a table, and it would make every chart an exposure.
- **Extras on rankings** (decision 4), and **tooltips on KPIs and tables**, which show their values already.

## Open questions (resolved 2026-10-19)

The user asked for these to be settled "with your best judgement":

1. **Extras were built now**, in the same branch as rows and switches. They are the useful part ("average age per district"), and the engine change is contained: `measure()` factored out of `kpi()`, plus a group of rows per mark, built only when a widget has extras.
2. **Map extras are flagged, not refused.** That follows the dashboards plan's decision not to enforce aggregates: the exposure is made visible rather than forbidden. Every map extra is listed under "Answers shown as written", sensitive at precision 4 or finer, so the tool results warn about it on public dashboards. A dashboard without `min_n` gets no extra refusal.

## Changed while building

- **No `series` or `range` rows.** The heading already names the mark ("Swimming · North", "2–4"), so those rows only repeated it. The map's `coords` row is the heading: without it, the tooltip has none.
- **`labels` was added**, to rename a built-in row (e.g. `count: "households"`). It is Text, so it can be translated. Its keys must be the widget's row names.
- **Hidden extras are listed in `tip_hidden`**, not only sent as `null`. That way the viewer can tell "hidden by min_n" from "no value" (a mark with no numbers to average), and shows "hidden" or "—".
- **`mode` arrives as the answer's label**, as a KPI's mode already does, so the payload has no `choice` map.
- **Exposure doesn't depend on access.** `settings.exposure` doesn't know whether a dashboard is public, so map extras are always listed. The existing warnings already apply only to public dashboards.
- **A count of every submission is never hidden by `min_n`** (the KPI's old behaviour, kept when `kpi()` moved onto `measure()`). An extra `count` is the mark's own count, so it isn't hidden either unless the mark is.
- **The viewer's tooltip was outside `.viz-root`.** Since house styles, the theme's variables are set there, so the tooltip had a transparent background and the wrong colours in dark mode. `TooltipProvider` now sits inside it, as it already did in the editor. The browser test checks the background.
- **Rows mode puts a real space between value and label.** A CSS margin isn't a space in `innerText`, so screen readers and copied text ran them together.
- **The editor lists rows in the type's own order.** Ticking a row adds it in that order, and a renamed row gets a "… is called" box. Any other order can be set in the Advanced JSON. "Chosen rows" starts with every row except `value`. `TIP_ROWS` is duplicated in `editor/spec.ts`, and `test_the_editor_offers_the_same_rows` keeps the two in step.
- **Tests:** `tests/test_tooltips.py` holds them all, rather than spreading them across `test_spec`, `test_widgets` and `test_settings`:
  - the spec and its refusals, and `check()`;
  - every builder: bars with select_multiple, the missing category and `by`, histogram, timeline, matrix, map and choropleth;
  - min_n, filters and cross-filters, the language;
  - exposure;
  - the page API, and a custom frame's data;
  - the editor's row names.

  `tests/browser/test_tooltips_browser.py` covers:
  - in the viewer: hover, focus, `aria-label`, the default line unchanged, `off`, and the table-view column;
  - in the editor: building a tooltip in the panel, hovering it on the canvas, and saving.

  kobo-mcp has `test_update_widget_sets_a_tooltip`.
