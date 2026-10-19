# House styles for dashboards — Plan

Status: **planned** (2026-10-19), not built. The owner picks a prebuilt style for a dashboard in the admin page, as posts, reports and decks pick a house style in `../hum-comms` (`src/core/house.ts`, PLAN.md §9 "Decided 9 Oct: house styles"). This plan takes that model and its palettes as the guide for the first styles. When it's built, `dashboards-plan.md` gets an entry under "Built after the steps" that points here.

## What hum-comms did, and what carries over

- **Named house styles over a few axes.** `look.preset` picks one of five styles (`classic`, `daylight`, `ocean`, `lagoon`, `sticker`). Each style sets every axis (`palette`, `type`, `backdrop`, `pills`, `align`), and a spec can override any one axis. `resolveHouse()` fills in the gaps and `compactLook()` stores only what differs.
- **Every colour is a kobo.ngo token** (`src/core/tokens.ts`: the `kobo`, `navy`, `teal` and `gray` scales, plus alice blue and the wordmark navy). Every text/fill pair has its contrast ratio noted beside it.
- **No look, no change.** A spec without a look renders exactly as it did before.
- **Every style is tested** (`evals/house.test.ts`): each one must pass the contrast lint on real output.

**Carried over:** the preset-plus-axes model, the token scales, the four colour palettes (navy, Kobo blue, dark teal, light), "no look, no change", the contrast ratios noted in the table, and a test for every style.

**Not carried over:** motifs and backdrops, highlights, duotones, photo scrims and `align`. They belong to graphics, not to a data page. The `sticker` style is a post look and isn't needed here.

## Decisions

1. **Style and mode become two settings.** Today `theme.preset` (`kobo` / `plain` / `dark`) is really a light/dark mode, and "kobo" just means "follow the device". The new spec is `theme: {style, mode, accent, …axes}`:
   - `style` is `standard | classic | daylight | ocean | lagoon`, and the default is `standard`.
   - `mode` is `auto | light | dark`.
   - A pydantic before-validator reads the old `preset` as `mode` (`kobo`→`auto`, `plain`→`light`, `dark`→`dark`). Stored revisions and kobo-mcp's current `set theme` keep working, no data migration is needed, and the spec stays at `"schema": 1`. New writes store `mode`.
2. **`standard` is today's look, unchanged:** the dataviz skill's neutral warm greys, system fonts and the validated palette. Existing dashboards are pixel-for-pixel as before ("no look, no change"), and the existing browser screenshots stay the baseline.
3. **The four Kobo styles change the page and the chart surroundings, not what the data means.** Colour slots still follow the answer's place in the form, there are still at most 8 series, status colours stay reserved, and diverging scales stay blue and red around a neutral grey.
4. **The owner's accent still wins over the style's accent**, for page elements only, as today.
5. **One source of truth for the tokens:** `src/kobo_dash/house.json` holds the styles, the axes and each style's resolved CSS variables for light and dark. The viewer imports it at build time; the server reads it for the admin swatches and the tests.
   - With `style-src 'self'`, the admin page can't use inline style attributes. The server therefore serves `/static/house.css`, generated from the JSON once at startup and fingerprinted by a hash of its contents, with one class per style for the swatches.
   - The viewer sets the variables through the CSSOM on `.viz-root`, as it already does for `--accent`. The CSP allows CSSOM changes.

## The styles

Token names are hum-comms' (`kobo[8]` is `#00599d`). Ratios are WCAG; they are confirmed or corrected by the build's contrast test, not taken on trust.

| Style | From hum-comms | Header | Page and cards (light) | Accent (links, focus, active tab) | Type | Pills (filter chips, page tabs) |
| --- | --- | --- | --- | --- | --- | --- |
| `standard` | none (today's look) | card surface, 3 px accent rule | `#f9f9f7` / `#fcfcfb` | `#2a78d6` | system | outline |
| `classic` | navy | a `navy[9]` band: white title (17.5), `kobo[2]` meta (10.7) | `gray[0]` / white | `kobo[8]` (7.2 on white) | Inter, sentence case | tint |
| `daylight` | light, solid pills | alice blue: `navy[9]` title (13.4), `navy[7]` meta | alice blue / white | `kobo[8]` (6.7 on alice blue) | Inter | solid: `kobo[8]` on `kobo[1]` (5.8) |
| `ocean` | blue, band | a `kobo[8]` band: white title (7.2), `kobo[1]` meta (5.8), a `kobo[6]` rule | `gray[0]` / white | `kobo[7]` | Inter | solid in the header: `kobo[8]` on white |
| `lagoon` | teal, light type, outline | a `teal[9]` band: white title (8.6) at a lighter weight, `teal[1]` meta (7.2) | `teal[0]` / white | `teal[8]` (6.0 on white) | Inter, light headings | outline |

**Axes** (a spec can override one at a time, as in hum-comms):
- `header`: `rule | band | tint`
- `surface`: `neutral | cool | teal`
- `type`: `system | inter | light`
- `pills`: `outline | tint | solid`
- `series`: `default | kobo`

Each style is a full set of axis values, as `HOUSE_STYLES` is. A spec stores `style` plus any axes that differ from it, through the same "compact" step as `compactLook()`.

**Dark mode** is a set of steps chosen for each style and validated against that style's dark surface, never an automatic flip of the light steps.
- `standard` keeps today's dark.
- The Kobo styles use cool dark surfaces, starting from `gray[9]` (`#1e2129`) for cards, with a darker page.
- The header bands are already dark and stay as they are. Daylight's alice-blue header becomes the dark card surface with a `kobo[3]` rule.

## Chart colours: what the validator said (run 2026-10-19)

Checked with the dataviz skill's `validate_palette.js`:

- **Categorical, `series: kobo`:** Kobo blue goes in slot 1, and slots 2–8 stay the validated palette.
  - Light: `kobo[7]` `#1077c8`, `#eb6834`, `#1baf7a`, `#eda100`, `#e87ba4`, `#008300`, `#6250d6`, `#e34948`. **Passes** against `#fcfcfb`. The worst CVD pair has ΔE 9.1, and slots 3–5 are under 3:1, as today, so the direct labels and Table view stay required.
  - Dark: `kobo[6]` `#2095f3` in slot 1, then today's dark slots 2–8. **Passes** against `#1a1a19`. (`kobo[5]` `#3fa9f7` fails the dark lightness band.)
  - Both must be re-run against each style's own surfaces (white, alice blue, `gray[9]`). The test does that.
- **Teal can't be a categorical slot.** `teal[6]` `#239aa4` fails the chroma floor (0.099 < 0.1; it reads as grey). So lagoon's identity comes from the page around the charts and its sequential ramp, not from slot 1. Lagoon uses `series: kobo`.
- **Sequential (ordinal) ramps in the style's hue.** The skill's rule is one hue, light to dark.
  - Kobo blue `#3fa9f7, #1077c8, #00599d, #003870` passes at 4 steps.
  - Navy `#72a1d1, #2766a8, #064380, #002a55` passes at 4 steps.
  - The 5-step ramps made straight from the tokens fail at the light end (`kobo[4]` 1.94:1, `teal[3]` 1.64:1, below the 2:1 floor), and adjacent `navy[8]`/`navy[9]` are too close.
  - The build snaps each 5-step ramp to passing steps by mixing between tokens (hum-comms' `mix()`), and records the result in `house.json`.
  - Teal needs its light end darker than `teal[4]`. `#52c5d0` is at 1.99:1, a hair under the floor.
- **Diverging and status palettes are unchanged** in every style (decision 3). The blue arm may take Kobo blue steps if they pass, the same way as the ordinal ramp.
- **Choropleth fills** use the ordinal ramp, so they take the style's hue. The basemap's dark-mode invert is unchanged.

## Admin

- In the Presentation card, **"Theme" becomes "Style" and "Mode"**:
  - **Style** is a row of radio cards, each with a small swatch: a header strip, a card and three series dots, drawn with `house.css` classes. The admin page stays script-free.
  - **Mode** keeps today's three choices: "Light, dark when the viewer's device is" / "Always light" / "Always dark".
- **Accent colour** stays. Its hint changes to "Overrides the style's accent on the header and links; charts keep their palette."
- **"Adjust the style"** is a closed `<details>` element with one select per axis, each defaulting to "From the style". Saving stores only the axes that differ from the style (the compact step).
- `settings.presentation()` takes `style`, `mode` and the axes, and validates them against `house.json`. It still saves a spec revision by "admin", so History can undo it.
- **Live update:** saving changes the spec, so `dash_layout` already makes open viewers refetch. The new look shows without a reload.

## Viewer, editor and custom HTML

- `App.tsx`'s `useTheme` reads `mode`, and also `preset` while old payloads are still around. The app sets `data-style` and the resolved variables on `.viz-root`.
- In `theme.css`, the hard-coded header, tab and chip rules move onto variables (`--header-bg`, `--header-text`, `--header-meta`, `--header-rule`, `--chip-bg`, `--chip-ink`, `--chip-border`, `--heading-weight`). `standard`'s values for these are today's, so it doesn't change.
- **Inter** is self-hosted as a latin woff2, under OFL like hum-comms' copy (license file included), and served from `/static`. The viewer's CSP already allows `font-src 'self'`. `system-ui` is the fallback for scripts Inter's latin subset doesn't cover, such as Arabic labels from a form.
- **The editor** (`Editor.tsx` `useDark`, the canvas root) applies the same style, so the preview matches the published page. The editor's own panels keep the admin look.
- **The custom HTML frame:** the bridge message gains `style` and a handful of variables (`accent`, `series-1…8`, `text-*`, `surface-1`). `FRAME_BRIDGE` sets them on `:root` and `data-style` on `<html>`, so an owner's HTML can match the page. The frame's CSP is unchanged: no font loads, so it stays on system fonts.

## MCP (kobo-mcp)

- `set theme` takes `{style, mode, accent, …axes}`. `SPEC_HELP` lists the styles in one line each, as the table above does, and says that a style sets the colours for the page and the charts around the data, never the data's colours.
- `dashlayout.py`'s validation accepts the legacy `preset` because the spec does.
- **kobo-mcp's own preview** (`preview/preview.css`) is left for later; it previews layout, not look.

## Tests

- **`tests/test_house.py`, like `evals/house.test.ts`.** For every style × mode:
  - WCAG ratios for each text/fill pair the page uses: title, meta, links, active tab, chip ink on chip fill, and muted text on the surfaces. AA is 4.5 for text and 3 for borders and focus.
  - `validate_palette.js` run through `node` on the categorical palette against that style's chart surface. It must pass (a CVD floor band is allowed with the direct labels, which exist). The ordinal ramp runs with `--ordinal`. The validator is vendored into `scripts/` with a note of where it came from, so the test doesn't depend on a skill path. If `node` is missing, the test is skipped with a message, as the browser tests are.
- **Spec:**
  - legacy `preset` → `mode`, and an old spec's round trip;
  - the compact step stores only overrides;
  - unknown styles and axes are refused with a clear message;
  - `presentation()` saves a revision.
- **Admin:** the form renders the style cards with the current one checked, saving changes the spec, and `house.css` is served and fingerprinted.
- **Browser** (`-m browser`):
  - `standard` matches today's look (the existing tests are unchanged);
  - each Kobo style renders in light and dark, with the header colour read from the computed style;
  - switching style in admin repaints an open viewer without a reload;
  - the editor preview takes the style.
  - Screenshots of every style × mode are checked by eye.

## Build order (one session; branch `house-styles`)

1. **Tokens and checks.** Write `house.json`: the hum-comms tokens, the five styles, the axes, and light and dark variables. Vendor the validator. Write `test_house.py`, and snap the 5-step ramps until the test passes. *Done when* every style × mode passes contrast and the validator.
2. **Spec and settings.** `Theme` gets `style`, `mode` and the axes, plus the legacy `preset` validator and the compact step. Update `settings.presentation()` and its tests.
3. **Viewer and editor.** Move `theme.css` onto variables, apply the resolved style through the CSSOM, add the Inter woff2, and send the style to the frame bridge. *Done when* the browser tests pass and `standard` looks as it does today.
4. **Admin.** Add the Style cards with swatches (`/static/house.css`), the Mode select and "Adjust the style".
5. **kobo-mcp.** Update `set theme`, SPEC_HELP and a test.
6. **Plan.** Add the "Built after the steps" entry in `dashboards-plan.md`, and fix the spec example's `theme` line to read `{"style": "classic", "mode": "auto", "accent": null}`.

*Done when* an owner can pick each of the five styles and each mode in admin, an open viewer repaints in it, the editor previews it, an agent can set it through MCP, and every style passes contrast and the palette validator in both modes.

## Open questions

1. **Do Jess's or the brand team's sign-offs on the hum-comms styles cover dashboards,** or do the dashboard versions need their own look-over? Suggestion: screenshots of the five styles go to whoever signed off the house styles before merging.
2. **Should a dashboard's logo get the light/dark treatment** the wordmark gets in hum-comms (white on dark bands)? An uploaded PNG can't be recoloured. Suggestion: on a dark band, the logo sits on a small white rounded plate, and the owner can turn that off.
3. **Should more styles be added later,** for example per-partner palettes? The JSON takes them without code changes, but each needs the validator run. For now that stays a developer step, not an owner upload.
