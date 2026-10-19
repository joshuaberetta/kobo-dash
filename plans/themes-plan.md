# House styles for dashboards — Plan

Status: **built** (2026-10-19), on branch `house-styles` here and `dash-house-styles` in kobo-mcp. The owner picks a prebuilt style for a dashboard in the admin page, as posts, reports and decks pick a house style in `../hum-comms` (`src/core/house.ts`, PLAN.md §9 "Decided 9 Oct: house styles"). This plan takes that model and its palettes as the guide for the first styles. `dashboards-plan.md` points here from "Built after the steps". What changed from the first draft of this plan is under "Changed while building".

## What hum-comms did, and what carries over

- **Named house styles over a few axes.** `look.preset` picks one of five styles (`classic`, `daylight`, `ocean`, `lagoon`, `sticker`). Each style sets every axis (`palette`, `type`, `backdrop`, `pills`, `align`), and a spec can override any one axis. `resolveHouse()` fills in the gaps and `compactLook()` stores only what differs.
- **Every colour is a kobo.ngo token** (`src/core/tokens.ts`: the `kobo`, `navy`, `teal` and `gray` scales, plus alice blue and the wordmark navy). Every text/fill pair has its contrast ratio noted beside it.
- **No look, no change.** A spec without a look renders exactly as it did before.
- **Every style is tested** (`evals/house.test.ts`): each one must pass the contrast lint on real output.

**Carried over:** the preset-plus-axes model, the token scales, the four colour palettes (navy, Kobo blue, dark teal, light), "no look, no change", the contrast ratios noted in the table, and a test for every style.

**Not carried over:** motifs and backdrops, highlights, duotones, photo scrims and `align`. They belong to graphics, not to a data page. The `sticker` style is a post look and isn't needed here.

## Decisions

1. **Style and mode are two settings.** `theme.preset` (`kobo` / `plain` / `dark`) was really a light/dark mode, and "kobo" just meant "follow the device". The spec is now `theme: {style, mode, accent, …axes}`:
   - `style` is `standard | classic | daylight | ocean | lagoon`, and the default is `standard`.
   - `mode` is `auto | light | dark`.
   - A pydantic before-validator reads the old `preset` as `mode` (`kobo`→`auto`, `plain`→`light`, `dark`→`dark`). Stored revisions and older `set theme` calls keep working, no data migration is needed, and the spec stays at `"schema": 1`. New writes store `mode`.
2. **`standard` is the old look, unchanged:** the dataviz skill's neutral warm greys, system fonts and the validated palette. A dashboard that doesn't pick a style gets no variables in its payload, so only `theme.css` applies and the page renders exactly as before.
3. **The four Kobo styles change the page and the chart surroundings, not what the data means.** Colour slots still follow the answer's place in the form, there are still at most 8 series, status colours stay reserved, and diverging scales stay blue and red around a neutral grey.
4. **The owner's accent still wins over the style's accent**, for page elements only.
5. **One source of truth, resolved on the server.** `src/kobo_dash/house.json` holds the axes, the styles, and the CSS variables for each palette, series and type, in light and dark. `house.py` resolves a theme, and the page payload's `theme` carries the variables for both modes, so the viewer has no style logic of its own.
   - Its `defaults` mirror `theme.css`'s `.viz-root` and `.viz-dark`, and a test keeps them in step.
   - The viewer sets the variables through the CSSOM on `.viz-root` (`frontend/src/house.ts`); the CSP allows that. The axes that change shape rather than colour (`header`, `type`, `pills`) go on as `data-` attributes, which `theme.css` styles.
   - With `style-src 'self'`, the admin page can't use inline style attributes. `/house.css?v=<digest>` serves one class per style for the swatches. It is generated from the JSON on import and cached as immutable.

## The styles

Token names are hum-comms' (`kobo[8]` is `#00599d`). Ratios are WCAG, as measured by `tests/test_house.py`.

| Style | From hum-comms | Header | Page / cards (light) | Accent | Type | Pills (filter chips, page tabs) |
| --- | --- | --- | --- | --- | --- | --- |
| `standard` | none (the old look) | card surface, 3 px accent rule | `#f9f9f7` / `#fcfcfb` | `#2a78d6` | system | outline |
| `classic` | navy | a `navy[9]` band: white title (17.5), `kobo[2]` meta (10.7) | `gray[0]` / white | `kobo[8]` (7.2 on white) | Inter | tint |
| `daylight` | light, solid pills | a `kobo[0]` band with a `kobo[3]` rule: `navy[9]` title, `navy[7]` meta (8.9) | alice blue / white | `kobo[8]` (6.7 on alice blue) | Inter | solid: `kobo[8]` on `kobo[1]` (5.8); a solid `kobo[8]` tab |
| `ocean` | blue, band | a `kobo[8]` band: white title (7.2), `kobo[1]` meta (5.8), a `kobo[6]` rule | `gray[0]` / white | `kobo[8]` | Inter | solid; the tab is white with `kobo[8]` text |
| `lagoon` | teal, light type, outline | a `teal[9]` band: white title (8.6) at a lighter weight, `teal[1]` meta (7.2) | `teal[0]` / white | `teal[8]` (6.0 on white) | Inter, lighter headings | outline |

**Axes** (a spec can override one at a time, as in hum-comms):
- `palette`: `neutral | navy | blue | teal | light`. This sets the page, surfaces, text, accent, ordinal ramp and the header band's colours.
- `header`: `rule | band`
- `type`: `system | inter | light`
- `pills`: `outline | tint | solid`
- `series`: `default | kobo`

Each style is a full set of axis values, as `HOUSE_STYLES` is. A spec stores `style` plus any axes that differ from it (`house.compact()`, like `compactLook()`).

**Dark mode** is a set of steps for each palette, validated against that palette's dark surface, never an automatic flip of the light steps.
- `standard` keeps its old dark.
- The Kobo palettes use `gray[9]` (`#1e2129`) cards on a `#14161c` page, with `gray[1]`/`gray[3]`/`gray[4]` text.
- The navy, blue and teal header bands stay as they are. Daylight's band becomes the dark card surface, keeping the `kobo[3]` rule.

## Chart colours: what the validator said

Checked with the dataviz skill's validator (vendored as `tests/validate_palette.py`). The test runs it on every mix of the colour axes in both modes, against that mix's own card surface.

- **Categorical, `series: kobo`:** Kobo blue goes in slot 1, and slots 2–8 stay the validated palette.
  - Light: `kobo[7]` `#1077c8`, `#eb6834`, `#1baf7a`, `#eda100`, `#e87ba4`, `#008300`, `#6250d6`, `#e34948`. **Passes.** The worst CVD pair has ΔE 9.1. Slots 3–5 are under 3:1 (and slot 2 too on alice blue), as before, so the direct labels and Table view stay required.
  - Dark: `kobo[6]` `#2095f3` in slot 1, then the old dark slots 2–8. **Passes.** (`kobo[5]` `#3fa9f7` fails the dark lightness band.)
- **Teal can't be a categorical slot.** `teal[6]` `#239aa4` fails the chroma floor (0.099 < 0.1; it reads as grey). So lagoon's identity comes from the page around the charts and its ordinal ramp, not from slot 1. Lagoon uses `series: kobo`.
- **Ordinal ramps** are one hue, light to dark (dark to light in dark mode). Each step's ink is ≥ 4.5:1.
  - **Kobo blue** (navy, blue and light palettes):
    - light `#3fa9f7, #2890e0, #1077c8, #00599d, #003870` (step 2 is mixed halfway between `kobo[5]` and `kobo[7]`);
    - dark `#00599d, #1077c8, #3fa9f7, #94cfff, #c0e3ff`.
  - **Teal:**
    - light `#3bb3bf, #239aa4, #1e7c85, #186067, #10454a`;
    - dark `#1e7c85, #239aa4, #52c5d0, #a0e6ee, #effcfc`.
    - The mixed steps fix two things: white on `teal[7]` `#1f838c` is 4.48:1, and the token steps near the ends are too close in lightness.
  - Ramps straight from the tokens failed: `kobo[4]` and `teal[3]` at the light end are under 2:1, and `navy[8]`/`navy[9]` are too close. A navy ramp also has no ink that reaches 4.5:1 on its second step. So the navy palette uses the Kobo blue ramp.
- **Diverging and status palettes are unchanged** in every style (decision 3).
- **Choropleth fills** use the ordinal ramp, so they take the palette's hue.

## Admin

- In the Presentation card, **"Theme" became "Style" and "Light or dark"**:
  - **Style** is a grid of radio cards, each with a swatch: a header strip, a card and three series bars, drawn with `/house.css` classes. The admin page stays script-free.
  - **Light or dark** keeps the three old choices: "Light, dark when the viewer's device is" / "Always light" / "Always dark".
- **Accent colour** stays: "Overrides the style's accent on the header and links; charts keep their palette."
- **"Adjust the style"** is a `<details>` element, open when the theme overrides an axis, with one select per axis, each defaulting to "From the style". Saving stores only the axes that differ from the style.
- `settings.presentation()` takes `style`, `mode` and the axes, and validates them against `house.json`. It still saves a spec revision by "admin", so History can undo it.
- **Live update:** saving changes the spec, so `dash_layout` makes open viewers refetch. The new look shows without a reload (browser-tested).

## Viewer, editor and custom HTML

- `frontend/src/house.ts`:
  - `useDark` reads `mode`, and `preset` from older payloads.
  - `houseAttrs` gives `.viz-root` its `data-style`, `data-header`, `data-type` and `data-pills`.
  - `useHouseVars` sets the mode's variables and then the owner's accent, removing whatever the last style set.
- **`theme.css`:**
  - The header, tabs, language select, live dot and status note now use variables (`--header-bg`, `--header-text`, `--header-meta`, `--header-tab`, `--header-rule`, `--header-alert`, `--header-live`, `--header-mark-fill`/`-ink`, `--header-control-border`), plus `--mark-fill`/`--mark-ink` for solid pills on the surface and `--font`. Standard's values for these are the old ones.
  - Tinted and solid pills, and the lighter headings, are rules on the `data-` attributes.
- **Inter** is the variable latin subset from hum-comms (`fonts/Inter-latin.ttf`, weights 100–900), converted to a 48 KB woff2, with its OFL license, in `frontend/src/fonts/`. Vite bundles it. The viewer's CSP already allows `font-src 'self'`. `system-ui` is the fallback for scripts the latin subset doesn't cover, such as Arabic labels from a form.
- **The editor** previews in the saved style: the load response carries `theme`, as the viewer gets it. The editor doesn't change the style; the admin page does. Its own panels keep the admin look.
- **The custom HTML frame:**
  - The bridge message gains `style` and the page's computed variables (`--page`, `--surface-1`, `--text-*`, `--grid`, `--border`, `--accent`, `--series-1…8`, `--font`).
  - `FRAME_BRIDGE` sets them on `:root` (names checked against `^--[a-z0-9-]+$`) and `data-style` on `<html>`, so an owner's HTML can match the page.
  - The frame's CSP is unchanged: it loads no fonts, so it stays on system fonts.

## MCP (kobo-mcp)

- `set theme` passes `{style, mode, accent, …axes}` through; kobo-dash validates it. `SPEC_HELP` lists the styles, the modes and the axes, and says that a style colours the page around the data and the first chart colour, and never changes which colour means which answer.
- **kobo-mcp's own preview** (`preview/preview.css`) is left as it is; it previews layout, not look.

## Tests

- **`tests/test_house.py`, like `evals/house.test.ts`.** It covers every mix of `palette × header × series × pills`, in light and dark (240 cases):
  - **WCAG ratios.** AA is 4.5 for text and 3 for the tab indicator and live dot. The pairs checked:
    - the header's title, meta, status note, tab indicator and live dot on its background;
    - the solid pill's ink on its fill, in the filter row and in the header;
    - text on the tinted chip;
    - primary, secondary and muted text and the accent, on both the page and the cards;
    - each ordinal step's ink on that step.
    - The standard palette's own variables are the old ones, kept as they were (muted text at 3.4–3.5:1 and the accent at 4.2–4.3:1 are under 4.5). On standard, only the new header band and the solid pills are checked.
  - **The palette validator.** The 8 categorical colours and the 5-step ordinal ramp, against that mix's card surface.
- **Also covered:**
  - `house.json`'s `defaults` match `theme.css`;
  - every style names a value on every axis;
  - standard sends no variables, while a style sends them plus the owner's accent;
  - an axis overrides its style;
  - legacy `preset` → `mode`;
  - unknown styles, axes and modes are refused;
  - the compact step;
  - swatches for every style.
- **Settings and admin** (`tests/test_settings.py`):
  - a style plus an override saves only the override;
  - the page payload carries the variables;
  - the refusals;
  - the style cards, with the current one checked and "Adjust" open;
  - `/house.css` is served as immutable at its digest.
- **Elsewhere:** the editor's load carries the saved style (`tests/test_editor.py`), and the frame bridge sets the style and variables (`tests/test_frames.py`).
- **Browser** (`tests/browser/test_house_browser.py`, `-m browser`):
  - each of the five styles in light and dark, with the header colour read from the computed style and a screenshot each (`house-<style>-<mode>.png`, checked by eye);
  - Inter loaded from our origin;
  - an open viewer repainting from classic to ocean with a tint override, and back to standard with no inline variables left, all without a reload;
  - the admin's style cards (`house-admin.png`);
  - the editor previewing lagoon (`house-editor.png`).
  - The existing viewer, editor and cross-filter browser tests pass unchanged.
- kobo-mcp: `test_set_theme_takes_a_house_style`.

## Changed while building

- **The server resolves styles, not the viewer.** The first draft had the viewer import `house.json` at build time. Sending the variables in the payload keeps the resolver in one place (Python), and the editor and the custom frame get it for free.
- **A `palette` axis instead of `surface`, and no `tint` header.** Without a colour axis, classic and ocean (both `header: band`) couldn't differ. Daylight's light header is `palette: light` with `header: band`, so `header` needs only `rule | band`.
- **Ocean's accent is `kobo[8]`, not `kobo[7]`.** `kobo[7]` is 4.44:1 on the `gray[0]` page.
- **Daylight's header is `kobo[0]` on an alice-blue page**, so the band still shows against the page.
- **Navy uses the Kobo blue ramp** (see "Chart colours"), and the teal ramps are mixed steps, not tokens.
- **The status note on the Kobo palettes** is `#b8322f` in light and `#ffa3a3` in dark. The old `--critical` is under 4.5:1 on the cool surfaces.
- **The validator is the skill's Python version, vendored into `tests/`** (exempt from ruff, unchanged), so the test needs no `node`.
- **The swatch CSS is a route (`/house.css`), not a file in `/static`.** It's linked from the Presentation card itself, so the shared page head (`pages.py`) is unchanged.
- **`--on-series-1` isn't checked.** Nothing in the viewer draws text on the first series colour.

## Left out

- The logo's treatment on dark bands, and a sign-off on the dashboard versions of the styles: the user decided these don't matter here (2026-10-19).
- More styles (e.g. per-partner palettes): `house.json` takes them without code changes, and `test_house.py` checks each one. For now that stays a developer step, not an owner upload.
