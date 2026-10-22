# Shading by a measure — Plan

Status: **built** (2026-10-22, user's request: item 2 of the ven-eq-rna comparison, "shading by a measure"). Branch `shading` here, `dash-shading` in kobo-mcp. `dashboards-plan.md` points here from "Later". The sections below are the plan as written; "Changed while building" says where the build differs.

ven-eq-rna's two most-read figures colour areas by how severe things are:
- the overview map, each state shaded by its severity;
- the cross-sectoral matrix, sectors × states, each cell shaded by that sector's severity there.

kobo-dash can't draw either today:
- a choropleth shades by `count` or `pct` of answers naming an area;
- a `matrix` is a Likert block (questions × choices, 100% bars), not a grid of values.

This plan adds:
1. **Choropleths shaded by a measure:** `measure` also takes a KPI `Measure`, worked out over each area's own submissions (e.g. the mean level of "How damaged is housing?" per state).
2. **A `heatmap` widget:** questions as rows, the groups of a `by` field as columns (e.g. states), each cell a measure over that group's answers to that question.

Both work on submissions as they are (key informants, in an RNA). Grouping submissions into communities first is item 1 of the comparison, left for later; once it exists, these widgets read its rows unchanged.

## Decisions

1. **One `measure` key on a choropleth.** It stays `"count"` (default) or `"pct"`, or becomes a measure object like a KPI's: `{"op": "ordinal_mean", "field": "shelter/damage"}`. Payloads and specs without it are byte-identical to today's.
2. **Every op but `mode` shades.** `mode` is an answer, not a number, so the spec refuses it. `min`/`max` on a date is a `check()` problem, for the same reason.
3. **An ordinal mean is shaded by its place on its scale, not by the data's range.** 5 equal classes from the scale's lowest level to its highest, so a colour means the same level on every view, filter and page. That is how ven-eq-rna's fixed severity ramp read, but here the ramp is sized to the question's own scale. The legend is labelled with the scale's lowest and highest labels.
4. **Other measures shade from 0 to the largest value shown**, in 5 equal classes (from the smallest value instead, when one is negative), as `count` and `pct` do today. A 0 is a value, shaded at the bottom of the scale; only an area with no value gets the no-data fill.
5. **The heatmap's rows are questions and its columns are groups**, because question labels are long and area names are short. Columns scroll sideways on a narrow screen, with the row labels kept in view.
6. **A heatmap's measure is one op for every row:** `ordinal_mean`, `mean`, `median`, `sum`, `min`, `max`, `pct_of_respondents` or `pct_of_answers` (these two with the `value` to count). The field is each row's question. For an ordinal mean, each row is shaded on its own scale (decision 3), so a 5-level question and a 7-level one compare by position. Other ops share one range across the grid (decision 4).
7. **`min_n` as everywhere:** a column whose group has fewer submissions than `min_n` is hidden; so is a cell answered by fewer.
8. **Columns follow the form's choice order** by default. `options.sort` can be `count` (most submissions first) or `value` (highest row mean first, on scale positions for an ordinal mean). `options.top` (default 30) keeps the first ones and counts the rest in `more`. `options.total` adds an "All" column first.
9. **Cross-filtering:** clicking a heatmap's column (its header or a cell) picks that group of `by`, as clicking an area picks it on a choropleth. The engine accepts `by` as a cross-filter field when a heatmap shows it.
10. **Everything around a widget comes too:**
    - tooltips: `value` and `n` rows, plus extras over the cell's own submissions;
    - narratives: `{{w.area:<code>.value}}` on a measure choropleth, and `{{w.cell:<field>:<group>.value|n}}` on a heatmap;
    - scrolly highlights: a heatmap's names are its questions or its groups; `top` ranks a measure choropleth's areas by value;
    - the table view and Copy-as-TSV, with each cell's n;
    - the editor's panels;
    - kobo-mcp's `SPEC_HELP`.

## The spec

```json
{"id": "sev_map", "type": "choropleth", "field": "admin1", "boundary": "states",
 "measure": {"op": "ordinal_mean", "field": "shelter/damage"}}

{"id": "sev_grid", "type": "heatmap", "by": "admin1",
 "fields": ["shelter/damage", "wash/access", "health/access"],
 "measure": {"op": "ordinal_mean"},
 "options": {"sort": "value", "top": 30, "total": true}}
```

- `Choropleth.measure: Literal["count", "pct"] | Measure`, with `mode` refused.
- `Heatmap(Tipped)`:
  - `type: "heatmap"`;
  - `fields` (1–30);
  - `by`;
  - `measure: CellMeasure {op, value?, order?}`, with `value` required for the two percentage ops, and `order` for an ordinal mean, applied to every row;
  - `options: HeatmapOptions {sort: form|count|value, top: 1–100 | null, total: bool}`.
- `TIP_ROWS["heatmap"] = ("value", "n")`.
- **`check()`:**
  - each row's field against `_MEASURE_KINDS[op]`;
  - `by` against `_BY_KINDS`;
  - a percentage op's `value` must be a choice of at least one row's question, when they have choices;
  - a choropleth measure's field as a KPI's;
  - date `min`/`max` on either widget.

## Engine and payload

- **Choropleth with a measure:**
  - each area also gets `value` and `answered`, from `engine.measure` over its rows; `value` is null when `answered < min_n`;
  - the envelope gets `measure: "value"` and `shade`: `{op, percent, scale?: [{name, label}]}` (`scale` for an ordinal mean);
  - each area also gets `nearest`, the label of the closest level.
- **Heatmap:**
  - groups the rows by `by` (choice order, then other answers as they come);
  - per cell: `{value, n, nearest?, suppressed?, tip?}`;
  - the envelope:

```json
{"columns": [{"name": "VE01", "label": "Amazonas", "n": 40}],
 "rows": [{"field": "shelter/damage", "label": "…", "levels": 5,
           "scale": [...], "cells": [...]}],
 "shade": {"op": "ordinal_mean", "percent": false},
 "total": {...column...} | null, "more": 0, "n": …, "denominator": …}
```

- `CROSS_TYPES`-style handling of `by`: `engine.compute`'s `own` and `cross_conditions`' accepted fields, and `Spec.cross_datasets`.

## Viewer

- `widgets/shade.ts` (new): `classOf(v, lo, hi)` (5 classes) and `shadeRange(payload)`, used by both widgets so a choropleth and a heatmap of the same measure use the same colours.
- **`Choropleth.tsx`:**
  - `value` reads `a.value` when `shade` is set;
  - the legend shows the scale's end labels for an ordinal mean;
  - Details: "5 equal steps from <low label> to <high label>";
  - the table view gains Value and Answered columns.
- **`Heatmap.tsx`** (new):
  - a CSS grid: sticky row labels, column headers (rotated when there are more than 8);
  - each cell coloured `var(--ord-k)` with its value printed in `onFill` ink, so colour never carries the number alone;
  - a scale legend;
  - the table view;
  - Details on how the colours are worked out;
  - cross-filter props on column headers and cells;
  - `useMarks` on rows and columns.

## Editor

- **Choropleth:** a "Shade by" select (count, share, a measure), with `MeasurePick` for the measure.
- **Heatmap:**
  - a widget card ("Heatmap: several questions across groups");
  - `FieldList` of rows, a `by` picker and an op select (with a choice picker for percentages);
  - sort, top and total.
- `spec.ts`:
  - `TIP_ROWS`, `GRAPHIC` and `NAMED`;
  - a new widget's defaults (the first list of several select_ones, by the first select_one with choices);
  - `StoryPanels` names.

## MCP (kobo-mcp)

- **`SPEC_HELP`:** a sentence each, on the choropleth `measure` and on the heatmap.
- **`CONTEXT_HELP`** (narrative paths, served from here): the two new paths.
- No new tool or op: `add_widget`/`update_widget` carry them.

## Build order

1. **Choropleth measure:** spec, check, engine, narrative paths, `_items`, viewer, tests.
2. **Heatmap:** spec, check, engine, cross, narrative, highlights, viewer, tests.
3. **Editor** for both, and a browser test each.
4. **kobo-mcp `SPEC_HELP`; docs:** README, the homepage's widgets section, this plan's "Changed while building", and `dashboards-plan.md`.

## Tests

On `tests/sample2.py` (agree scale sd < d < n < a < sa, levels 1–5), by hand:

| | N1 (rows 1, 2, 5) | S1 (rows 3, 4) | XX (row 6) | All |
|---|---|---|---|---|
| q1 | (5+4+5)/3 = 4.67, n 3 | (3+2)/2 = 2.5, n 2 | none, n 0 | 3.8, n 5 |
| q2 | (4+4+3)/3 = 3.67, n 3 | (2+1)/2 = 1.5, n 2 | 4.0, n 1 | 3.0, n 6 |

- **`tests/test_shading.py`:**
  - the spec and its refusals (`mode`, a percentage without `value`, 31 rows);
  - `check()`: wrong kinds, a `value` that's no choice, date min/max;
  - the payloads above;
  - `min_n` hiding XX;
  - sort by value (N1, then S1) and by count;
  - `total`;
  - `pct_of_respondents` cells;
  - a filter, and a cross-filter pick by `by` reaching other widgets;
  - tooltip extras per cell;
  - narrative paths and their problems;
  - a scrolly highlight's names and `top` on a measure choropleth;
  - a choropleth without `measure` unchanged (the existing tests);
  - the language (`sample.py`'s Spanish labels in a heatmap).
- **Browser** (`tests/browser/test_shading_browser.py`):
  - the shaded map's legend and fills;
  - the heatmap's cells, printed values, tooltip and table view;
  - clicking a column filters another widget;
  - the editor building a heatmap and saving it.
- **kobo-mcp:** `SPEC_HELP` mentions `heatmap`.
- **No live test is needed:** nothing new is asked of Kobo.

## Left out

- **Severity as a dashboard concept** (sectors from form groups, "worst observed severity per sector", compounding needs). With item 1's community rows, those are calculated fields read by these widgets.
- **Diverging shading** for a measure around a midpoint. It can come as `options.diverging`, as on a matrix.
- **Categorical shading by `mode`** (decision 2).

## Changed while building

- **The "All" column isn't a column in the payload.** Each row carries it as `total` (a cell), and the envelope has `total: {n}`, so `columns` stay the groups of `by` that `top` and `sort` apply to.
- **`shade.scale` only on a choropleth.** A heatmap's rows can be on different scales, so each row carries its own `scale`, and `shade` is `{op, percent}`.
- **Hidden values:**
  - an area whose measure has fewer than `min_n` answers gets `value: null`, `answered: null` and `suppressed`;
  - a cell hidden by `min_n`, alone or with its column, gets `suppressed`;
  - the column gets `n: null`.
- **Cells print short values:** an ordinal mean to 1 place and a share as a whole percentage. The tooltip and the table view carry the full value (to 2 places), with the nearest level's label.
- **The heatmap is an HTML table,** with `th` headers, so screen readers read it by row and column. Its headers turn vertical past 8 columns.
- **kobo-mcp's `NARRATIVE_RULES`** (the narrative-writing help) also gained the two placeholders, as well as `SPEC_HELP`.
- **Tests:**
  - `tests/test_shading.py`: 26 tests;
  - `tests/browser/test_shading_browser.py`: the viewer and the editor;
  - in kobo-mcp, `test_a_heatmap_and_a_shaded_choropleth_through_the_ops`.

  kobo-dash: 831 pass, and 28 browser tests (6 homepage-shot tests skipped without `HOME_SHOTS`). kobo-mcp: 932 unit tests.
- **Homepage:** the widgets table describes both, with `shading.jpg` under it, drawn from `tests/sample_needs.py` (a needs assessment of 8 districts and 5 sectors) by `test_retake_the_shading_screenshot`.
