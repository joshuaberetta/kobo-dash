# Stories: a scrolling, narrated format for dashboards — Plan

Status: **steps 1–6 done, step 7 built; its acceptance chat is the user's** (2026-10-21). On branches `story-1` to `story-7` here, each from the one before; `story-5` merges `main` (the evidence and datasets work) on top of `story-7`. In kobo-mcp: `dash-story-1` to `dash-story-3`, `dash-story-6`, `dash-story-7` and `dash-story-5` (with `main` merged); step 4 needed nothing there. `dashboards-plan.md` points here from "Later". It builds on `secondary-evidence-plan.md` (narratives, citations, publication, drift) and fits `datasets-plan.md` (several sources, joins and tables), both on `main` since 2026-10-21.

Progress:
- **Step 1: done** (2026-10-21).
  - kobo-dash:
    - `spec.py`:
      - `format`, `Story` (dek, byline, date, toc, progress);
      - `Page.kicker`, `intro` and `explore`; `Row.id` and `width`;
      - `subtitle` on every chart, KPI and table (`Base`), and `TextBlock.style`.
      - Row ids must be unique and differ from page ids.
      - `story_problems` reports an `explore` chapter in a dashboard and in-page links to nothing. It runs on every save, even before the form is known.
    - `views.py`:
      - `page()` is split into `_context`, `_widget_rows` and `_around`, so `story()` computes every chapter with the same per-widget cache.
      - The page payload gains `format`, `row_options` (each row's id and width, beside the unchanged `rows`) and the pages' `kicker`, `intro` and `explore`.
    - `viewer.py`:
      - `GET /api/d/{slug}/story`.
      - The shell is filled in on the server: `<title>`, `<meta name="kd-format">` and, for public dashboards only, `og:*`, `twitter:card` and `description`.
    - Frontend:
      - `story/Story.tsx`: cover, chapters, sticky nav with scrollspy, progress, #links, the language switch keeping its chapter, and the reload pill;
      - `story/Explore.tsx` and `story/Rows.tsx`; `story/story.css`;
      - `components/Meta.tsx` and `components/Picks.tsx`, shared with the dashboard's `App.tsx`;
      - subtitles in `Figure`, the text styles in `theme.css`, and `#` links in `Markdown.tsx`.
    - `examples/sports-story.json`.
  - kobo-mcp:
    - `set` takes `format` and `story`; `add_page` takes kicker, intro and explore;
    - new `update_page` and `update_row` ops;
    - a story section in SPEC_HELP.
  - **Tests:**
    - kobo-dash:
      - `tests/test_story.py`, 17: the spec, refusals, problems, payloads, languages, access, share cards with hostile text, and the timing;
      - `test_house.py::test_story_contrast`: 120 cases, every colour mix in both modes, standard included;
      - `tests/browser/test_story_browser.py`, 3: the full walk, a landing link with mobile and reduced motion, and every style in both modes, with screenshots checked by eye.
      - 603 unit tests pass and all 13 browser tests pass (one skipped: the opt-in homepage reshoot).
    - kobo-mcp: `test_a_story_through_ops`; 907 pass. A spec built by the ops parses in kobo-dash with no problems.
  - **Acceptance: passed, 2026-10-21:**
    - the sample, as a story, renders every chapter;
    - scrollspy and #links work, and so do filters, but only in the explore chapter;
    - a dashboard's payload changes only by `format` and `row_options`;
    - the five styles in both modes pass contrast and were screenshotted.
    - **Timing:** `/story` on 15 chapters, 60 widgets (two point maps) and 5,000 rows took 0.45 s cold and 19 ms warm, for 0.54 MB. That is well under the 2 s and 3 MB threshold, so one request for every chapter stays.
  - **Changed from the design while building:**
    - **The scrollspy reads positions on scroll** (one `requestAnimationFrame` per frame), not through an `IntersectionObserver`. An observer's band misses the chapter you scroll back into when the one above it leaves. At the bottom of the page the last chapter is current, since a short one never reaches the line.
    - **The server tells the browser the format** (`kd-format` in the shell), so a story's first request is `/story`, not a `/page` thrown away.
    - **The page payload keeps `rows` as it was** and adds `row_options` beside it, so the editor and kobo-mcp's `get_dashboard_data` read it unchanged.
    - **In a story, any KPI alone in its row is a hero,** not only the first row.
    - **Figure titles are `h3` in a story** (`FigureHeading` context), under the chapters' `h2`.
    - **The text styles carry no label** ("Key finding", "Caveat"). The viewer's own words are English only, and a story is often not. Authors write the label in the text, as the example does.
    - **kobo-mcp has `update_page` and `update_row`.** Without them, setting a kicker or a row's width meant `replace`.
    - `/story` works on a dashboard too, read as one; only stories ask for it.
  - **Not done:** the live run of kobo-mcp's `scripts/verify_dash_tools.py` with a story (step 7's acceptance covers it in Claude Desktop). The homepage waits for step 7.
- **Step 2: done** (2026-10-21), on branch `story-2` (from `story-1`) and `dash-story-2`.
  - kobo-dash:
    - `spec.py`:
      - `Row` holds `widgets` or a `scrolly` (and then needs an id);
      - `Scrolly` (side, graphic, steps) and `Step` (id, text, show, highlight, alt);
      - highlights are `Top`, `Span` or a list of names;
      - `Row.all_widgets()` feeds `Spec.widgets()`;
      - step ids must be unique and differ from page and row ids.
      - **Checks:**
        - a graphic's type, a `show` that isn't in the graphic, and a highlight that doesn't fit the shown widget are refused;
        - answers the form doesn't have are soft problems (`_highlight_problems`);
        - `_typed_numbers` is the stale-number lint, on a story's texts and subtitles.
    - `views.py`:
      - `_scrolly` turns a scrolly row into one payload (`type: "scrolly"`), with each step's text, `show`, `marks` or `span`, and `alt`;
      - a `top` is resolved from that payload, so it follows the data.
    - Frontend:
      - `story/Scrolly.tsx`: the scroll view (sticky graphic, a step line at 50% of the screen, 80% on narrow screens, focus activates a step, an `aria-live` region) and the list view;
      - `story/view.ts`, the context that chooses between them;
      - `MarkContext` and `useMarks` in `cross.tsx`, read by bars, donuts, tiles, rankings, matrices, histograms (bins in the span) and timelines (a band);
      - "Read as a list" on the cover, kept in `sessionStorage`;
      - print switches to the list view on `beforeprint`;
      - `Widget.tsx` renders a scrolly payload, so dashboards and the editor show the list view.
      - The editor keeps scrolly rows: `fromServer`/`toServer` give them `widgets: []` only inside the editor, tidy keeps them, nothing can be dropped into them, and the canvas shows them read-only.
    - The example story's "What people play" chapter is now a four-step tour: top 2, two named answers, another graphic with its top 1, and a span on a histogram.
  - kobo-mcp:
    - `add_scrolly` and `remove_scrolly`; `add_step`, `update_step`, `remove_step` and `move_step`;
    - `add_widget` with `scrolly` adds to the graphic, and `update_widget` reaches graphics and step texts;
    - `update_row` sets `side`;
    - SPEC_HELP has the scrolly section and the writing rules.
  - **Tests:**
    - kobo-dash:
      - `tests/test_scrolly.py`, 22: the example, 14 refusals, rows, timeline spans, soft problems, links to steps, the lint, the payload with a `top` that follows new data, and the dashboard format;
      - in `tests/browser/test_story_browser.py`, `test_scrolly` (each step's graphic and marks, the pin, the live region, keyboard focus, a link to a step, the list view and its memory, print), `test_scrolly_on_mobile_with_reduced_motion`, and `test_a_dashboard_and_the_editor_show_a_scrolly_as_its_list` (the editor saves an edit with the scrolly kept whole).
      - 625 unit and 15 browser tests pass (one skipped, the homepage reshoot). Screenshots `story-scrolly-*.png` and `story-editor-scrolly.png` were checked by eye.
    - kobo-mcp: `test_a_scrolly_through_ops`; 908 pass. A scrolly built by the ops parses in kobo-dash with no problems.
  - **Acceptance: passed, 2026-10-21:**
    - a four-step scrolly on desktop and on a 390 px phone;
    - a scrolly built through kobo-mcp's ops;
    - a dashboard-format spec showing the list view.
  - **Changed from the design while building:**
    - **A scrolly row travels as one payload** in its row (`type: "scrolly"`), so the dashboard viewer and the editor needed only a `Widget` case to show the list view.
    - **The server works out each step's marks and alt text,** not the browser. A `top` then follows the data the way a narrative's `top1` does, and alt texts come out the same in every view. Generated alt texts are in English, like the viewer's other words. A written `alt` takes any language.
    - **A step's text is a `text` widget for now;** `narrative` joins it in step 5.
    - **Choropleth highlights wait for step 3,** with `focus`.
    - **Structural mismatches are refused, not reported:** a span on a bar, `top` on a matrix, a table as a graphic. Only answers the form lacks are soft problems, since the form can change.
    - **On a narrow screen a step is read below the graphic,** which is capped at 60% of the screen height: the step line is at 80% of the screen. At 50%, the card covered the lower half of the chart.
    - **The graphic gets the wider column** (3 : 2), on its side.
    - **The list view renders every step at once,** not lazily: with at most 20 steps that's cheap, and print needs them all anyway.
    - **The editor shows scrolly rows but doesn't edit them yet** (step 4). It saves them untouched.
    - **kobo-mcp also has `remove_scrolly`, `add_widget` with `scrolly`, and `side` in `update_row`,** which editing through ops needed.
- **Step 3: done** (2026-10-21), on branch `story-3` (from `story-2`) and `dash-story-3`.
  - kobo-dash:
    - `spec.py`:
      - `Step.focus` is `{area}`, `{areas}`, `{bounds: [w, s, e, n]}` or `"all"`, on map and choropleth graphics only;
      - a point map's area focus needs its `options.boundary`;
      - choropleths join `NAMED` and `RANKED` (area codes, and the top n areas);
      - area codes that the choropleth's field doesn't list are soft problems.
    - `views.py`:
      - each graphic widget's focus is carried from step to step until one moves it, so the list view agrees with the scroll view;
      - choropleth areas feed `top` and the alt text ("zoomed to North", "the whole map").
    - Frontend:
      - `geo.ts` gives `View.origin` and `focusBox`;
      - `MapFrame` eases between views with a FLIP transform on a new `.map-move` layer (tiles and SVG) and jumps under reduced motion;
      - `useZoomBy` resets the zoom buttons' offset when a step moves the map;
      - choropleths and point maps follow `useMarks().focus`, and choropleth areas take marks;
      - `Custom` posts `dash:step` with the step, marks, span and focus;
      - the frame bridge keeps `window.dash.step` and dispatches `dash:step`.
  - kobo-mcp: `update_step` sets `focus`, replaced whole like `highlight`; SPEC_HELP explains map tours and the frame's step messages.
  - **Tests:**
    - kobo-dash:
      - `tests/test_map_steps.py`, 11: the tour, 7 refusals, soft problems for codes, the payload with carried focus and alt texts, and the bridge;
      - `tests/browser/test_map_steps_browser.py`, 2: a tour of the north, the south, a box and back on stand-in tiles (zoom, centring, marks, the eased transform, tiles at the new zoom, the live region), a point map's own focus, and a custom frame logging its steps; then reduced motion jumping, with the list view showing each step's map.
      - 636 unit and 17 browser tests pass (one skipped). `story-map-north.png` and `story-map-list.png` were checked by eye.
    - kobo-mcp: `test_a_map_tour_through_ops`; 909 pass.
  - **Acceptance: passed, 2026-10-21:** the browser tests tour three stops (two areas and a box) on stand-in tiles, reduced motion jumps, and the custom frame logs the steps it receives.
  - **Changed from the design while building:**
    - **The easing is a CSS transform (FLIP), not `requestAnimationFrame`.** The new view is drawn at once, then started from the old view's place: Mercator views at two zooms differ by a scale and a move. That means no redraws while it eases, and tiles at the new zoom load straight away.
    - **Focus carries over on the server,** per graphic widget, rather than in the browser. Each step's payload says where its map is, which the list view and custom frames need too.
    - **Area codes are checked against the field's choices** (a choropleth's), not against the boundary layer. The server holds the layer's key, not its codes, when it checks a spec. A point map's area focus is not checked; codes the layer lacks leave the view as it was.
    - **A custom frame hears only the steps that show it,** since a hidden layer gets no marks.
- **Step 4: done** (2026-10-21), on branch `story-4` (from `story-3`).
  - kobo-dash (frontend only):
    - `editor/spec.ts`:
      - `locate` finds widgets in a scrolly graphic and in step texts. `replace` and `remove` work there; `move` and `nudge` don't move them out. Removing a graphic widget sends its steps back to the first graphic.
      - new: `setFormat`, `setStory`, `setPage`, `setRow`, `addScrolly`, `addGraphic`, `moveGraphic`, `addStep`, `duplicateStep`, `moveStep`, `removeStep` (the last step takes its section with it), `updateStep`, `shownBy` and `anchors`.
    - `editor/StoryPanels.tsx`:
      - `StorySection`: the format switch, the cover (standfirst, byline, date, toc, progress) and the chapter (label, introduction, explore);
      - `ScrollyCanvas`: steps as cards with the graphic in each step's state, or "Preview scrolling";
      - `ScrollyPanel`: side, graphic widgets, steps, delete;
      - `StepPanel`: text, shows, highlight, focus, alt, order, duplicate, delete. The highlight choices come from the preview's payload; the focus areas come from the boundary layer.
    - `Editor.tsx`: row and step selections beside widget ones, a width select on each row in a story, "+ Add a scrolly section", and an `AddPanel` limited to graphic types.
    - `Inspector.tsx`: a Subtitle field and a text Style; a graphic widget has no Position and goes back to its section.
    - `Scrolly.tsx` listens to scrolls in capture, so it works inside the editor's own scrolling pane; the sticky offsets fall back to 0 without a story nav.
  - **Tests:**
    - `tests/browser/test_story_editor_browser.py`: switch the sports dashboard to a story; fill its cover, a chapter, a row width and a subtitle; build a section of a bar and a donut; give it a top-1 step and a step that shows the donut with Golf highlighted, the marks checked on the canvas cards; preview the scroll; save; check the stored spec; and play the step in the viewer.
    - The step 2 editor test now finds the step cards. The older editor test's "Title" lookups are exact, since "Subtitle" also matched them.
    - 636 unit and 18 browser tests pass (one skipped). `story-editor-steps.png` was checked by eye.
  - **Acceptance: passed, 2026-10-21:** a two-step scrolly built from scratch in the editor, saved, and played in the viewer.
  - **Changed from the design while building:**
    - **The scroll preview is per section, inside the canvas,** not the whole story in another view. The canvas already shows chapters as pages, and a section is where scrolling needs checking.
    - **There is no "fit to the current map view" for focus.** A box takes four numbers, and areas come from the layer.
    - **Row ids aren't edited in the editor.** A scrolly section gets one when it's made; other rows' ids (for #links) stay an MCP or Advanced JSON edit.
    - **The format switch is in the page panel,** as planned, and the cover settings sit beside it. The admin page doesn't show them.
- **Step 5: done** (2026-10-21), on branch `story-5` and `dash-story-5`. These branches first merge `main` (the evidence and datasets work) into the story branches (step 7's).
  - **The merge:**
    - `views.page` was rebuilt on `main`'s: a `_Page` context (`main` has a `_Context` of its own, for datasets), `_one` (the cached payload), and an async `_shown` per widget (narratives' publications, frames, images, the about widget, reference markers), which rows and scrolly steps both use.
    - `_cite` runs over a scrolly row's step texts, then its graphic, where the row is.
    - The scrolly step is `ScrollyStep` (`main`'s `Step` is a dataset pipeline's).
    - `spec.check` takes `datasets` and then `images`. Highlights are checked against each graphic's own dataset. Image problems are added in `views.check`.
    - The images migration is `0011`, after `main`'s `0010`. The chain goes up, down and up again.
    - In kobo-mcp, `generate_dashboard_layout` takes both `format` and `main`'s `dataset`, and refuses both at once.
  - kobo-dash:
    - `ScrollyStep.text` is a `text` or a `narrative`. `narrative.narratives`, publishing, drift and the checks reach step texts through `Spec.widgets()`.
    - For viewers, a step whose narrative has no publication (or one that needs review, on a dashboard that hides those) is left out, along with its graphic state.
    - `views.story` numbers citations across all chapters, so a references block lists the whole story's sources.
    - `RefHighlight` (`highlight: {"reference": finding}`) must name one of the graphic's `reference` markers. The payload carries `reference`, marks the answer the marker compares with, and gets an alt text.
    - **Two real bugs fixed on the way:**
      - `publishing.listing` walked payload rows and missed narratives in scrolly steps; it now uses `views.flat`;
      - `narrative_context` walked `Row.widgets`, which is `None` on a scrolly row, so it failed on any story with one; it now uses `Row.all_widgets()`.
    - **Frontend:**
      - a step's text renders as a narrative too;
      - `useMarks().referenced` marks a reference note in `Refs.tsx` and a bar's reference tick;
      - step cards style any figure.
      - The editor's step panel switches a step's text between plain text and a narrative (keeping the text) and sets its kind; values and citations stay with the agent's tools, as for any narrative.
    - The homepage's Stories section adds sources beside the survey.
  - kobo-mcp:
    - SPEC_HELP: narrative steps, `{reference}` highlights, and story-wide numbering.
    - `write_story` adds the desk-review path: primary and secondary narrative steps, reference highlights, a references block, and publishing only after the user has seen `publish_narrative`'s preview.
  - **Tests:**
    - kobo-dash:
      - `tests/test_story_evidence.py`, 6: a narrative step, the reference highlight's refusal, drafts for the owner (story-wide numbers, the marker, the marks, the alt), viewers before and after publishing, the listing and the agent's context covering step texts, and a typed figure in a step refused at publish;
      - `test_story_browser.py::test_cited_steps_publish_and_number_across_chapters`: drafts hidden; after a publish, the narrative step's live value, its citation 1, the water chapter's citations 2 and 1, and the reference highlight marking the note, the tick and the answer;
      - the merge updated two tests (`narrative_version` in the payload, sources instead of `project_id`).
      - 804 unit and 26 browser tests pass (two skipped). `story-cited-step.png` was checked by eye.
    - kobo-mcp: 931 pass.
  - **Acceptance: passed, 2026-10-21:** draft steps hidden; a publish shows them with citations numbered across two chapters and one list of sources; the number check refuses a typed figure in a step.
  - **Changed from the design while building:**
    - **`highlight.reference` came with this step,** since `main` has the reference markers (evidence step 5).
    - **A step left out for viewers still moves the map for later steps.** A step's focus is the author's intent, so the steps after it look where the author meant them to.
- **Step 6: done** (2026-10-21), on branch `story-6` (from `story-4`) and `dash-story-6` (from `dash-story-3`).
  - kobo-dash:
    - `images.py`:
      - `encode` opens the file with Pillow (JPEG, PNG and WebP only). It refuses over 5 MB and over 50 M pixels, the second before decoding.
      - It turns the image upright by its EXIF orientation, scales it to 2400 px at most, and writes a fresh WebP at quality 85 (lower if needed to fit 2 MB), or a PNG when the image has transparency.
      - `save` (20 per dashboard; the same key replaces), `remove`, `listing` and `get`.
    - **Storage:** `DashboardImage` and migration `0007_images` (from `0006`); a deleted dashboard deletes its images; tests truncate the table.
    - `spec.py`:
      - `ImageWidget` (`image`, required `alt`, `caption`, `credit`), also allowed as a scrolly graphic;
      - `Story.cover` (`image`, `alt`);
      - `About`;
      - `image_problems` for keys not uploaded, reported where problems are (save, the editor's preview, `get_dashboard`).
    - `engine.py`:
      - the `image` payload;
      - the `about` payload: `n` after `base`, the `total`, `base` in words (`in_words`, with choice labels), `min_n`, and what each calculated field is;
      - `form.META_LABELS` is now shared with the editor, so metadata reads as "Validation status".
    - `views.py`:
      - an image's `src` (with its version), width and height, or `missing`, added outside the payload cache, since a re-upload changes the version, not the spec;
      - `about` gets `as_of` and `refresh_seconds`;
      - the story's `cover`;
      - `announce_layout` after an upload or removal.
    - **Routes:**
      - `GET /api/d/{slug}/images/{key}` under the viewer's access (immutable when public and at its version, else `private, max-age=3600`; `nosniff`; `default-src 'none'`);
      - `GET /admin/api/d/{slug}/images/{key}` for the owner, also offline;
      - `POST /admin/d/{slug}/images` and `/images/remove`.
    - The settings card is "Logo, images and map layers", with thumbnails, a key and a consent note.
    - The shell gives a public story with a cover `og:image` (absolute, with width, height and alt) and `summary_large_image`.
    - **Frontend:**
      - `Picture.tsx` and `About.tsx`;
      - the cover photo under a 58% black scrim with white text (a contrast test against a white photo);
      - the editor: Image and About in the type list, the image's key, alt, caption and credit, and the cover photo and its alt in the Cover section.
  - kobo-mcp: SPEC_HELP explains image, cover and about, and that uploads happen only in the admin page; `get_dashboard`'s description says it lists images.
  - **Tests:**
    - kobo-dash:
      - `tests/test_images.py`, 14: EXIF and GPS gone from a phone-like JPEG, orientation, scaling, transparency, the refusals (SVG, garbage, size, GIF, a decompression bomb), keys, the spec, upload, serve and replace, access (offline, the owner's route, signed out), the limit, payloads with the cover and the share card (and none behind a password), the about widget by hand (5 of 10 under GOOD's base), and conditions in words;
      - `test_house.py::test_cover_photo_scrim`;
      - `tests/browser/test_story_browser.py::test_cover_photo_image_and_about` (the photo loads under the CSP, white title, the image with its caption and credit, the about block, the editor's cover picker).
      - 651 unit and 19 browser tests pass (one skipped). The migrations go up, down and up again on a scratch database. `story-cover-photo.png` and `story-about.png` were checked by eye.
    - kobo-mcp: 910 pass.
  - **Acceptance: passed, 2026-10-21:** the EXIF test, the share card's cover image, and the about widget against the sample worked out by hand.
  - **Changed from the design while building:**
    - **No `alt` or `credit` on the image record.** They belong to where the image is used (the widget, the cover), so one photo can have different alt texts in two places.
    - **The callout, caveat and quote styles were already in step 1,** so this step had none left to add.
    - **Re-uploading under a key tells open viewers,** like a layout change, so they fetch the new version.
    - **Step 6 came before step 5,** which waits for the evidence work.
- **Step 7: built, acceptance waiting** (2026-10-21), on branch `story-7` (from `story-6`) and `dash-story-7` (from `dash-story-6`).
  - kobo-mcp:
    - `dashlayout.generate_story` reuses the dashboard generator's charts. It makes:
      - a cover with a placeholder standfirst;
      - an opening chapter (lede, responses, timeline);
      - a chapter per top-level form group (up to 6 charts), or per 4 charts in a flat form. Each is a scrolly section with a placeholder step per chart and `top: 1` on what ranks;
      - an explore chapter with the grid (ids `x_…`) and its filters;
      - About, with a caveat and the about widget.

      The placeholders type no numbers. A KPI's group comes from its measure's field.
    - `generate_dashboard_layout(format="story")`, saved as "Generated story outline".
    - The `write_story` prompt, "Write a story from a dashboard" (registered when dashboards are enabled):
      - get the dashboard and its data;
      - propose an outline and wait;
      - build it with the ops;
      - words, not typed numbers, and `top` highlights;
      - fix the problems; no respondents' free text in public;
      - hand over the link.
    - Homepage: stories in the dashboards section, the prompt, and the generator's story outline.
  - kobo-dash homepage:
    - a Stories section (`#stories`) with `static/home/story.jpg`, retaken by `HOME_SHOTS=1`;
    - two example prompts;
    - Image and About in the widgets table, subtitles and text styles;
    - the tools table, and the image and scrolly limits.
  - **Tests:**
    - kobo-mcp:
      - `test_a_story_outline` (a flat form) and `test_a_story_outline_by_group`;
      - `test_generate_dashboard_layout_as_a_story`;
      - `test_the_write_story_prompt`.
      - 914 pass. The outline for the test form parses in kobo-dash and has no problems against that form.
    - kobo-dash: the homepage tests pass with the new section and screenshot.
  - **Not yet accepted:** the Claude Desktop run ("turn my dashboard into a story with a desk review", ending in a published story with cited secondary steps). Step 5 is now done, so this only needs a person in the chat.

The idea: the same spec, the same widgets and the same live data, but read as **one long page that scrolls**, like an ArcGIS StoryMap or a newsroom explainer. It opens with a cover. Chapters run one after another. In scrollytelling sections a chart or map stays pinned while short passages of text scroll past it, and each passage changes what the chart shows. The narrative and desk research from the evidence work go in as step text, with live numbers and citations. An "explore" chapter at the end gives readers the filters.

## What the ebola-asr-mt-llm site did, and what carries over

`ebola-asr-mt-llm.kobolabs.dev` (built by `../swc-fr-mt-sweep/scripts/build_dashboard.py` and `build_site.py`, with the ASR pages copied from `../ebola-asr/docs/`) is a static page you read by scrolling. It has no scroll-driven graphics. What it does well:

- **A figure card that leads with its point:** title, a one-line takeaway (`.sub`), legend, chart, then a collapsible "Table view". "Show all tables" opens every one.
- **A sticky top nav listing the sections, with scrollspy.** An `IntersectionObserver` with `rootMargin: -60px 0px -65% 0px` marks the section in view. `scroll-margin-top` stops anchors landing under the bar. The bar scrolls sideways on mobile.
- **State switching with an attribute and CSS:** the map's cases/language toggle sets `data-view` on the figure, and CSS does the rest. This is the hook a scroll step should drive.
- **One shared tooltip, which also opens on keyboard focus** (we have this already: `Tooltip.tsx`).
- **A hero with a question as its headline,** a lede whose numbers come from the data, KPI tiles, then sections. Near the end: "What these numbers do not show" (caveats) and a provenance card.
- **Build guards:** nothing external is loaded (our CSP already enforces this), and the build fails if a snapshot drifts from its source (here, drift flags do that job).

**Carried over:** the takeaway subtitle, the sticky section nav with scrollspy, attribute-driven graphic state, the hero/lede/tiles opening, caveat and provenance sections, Table view on everything.

**New here, from scrollytelling and StoryMaps practice:**
- sticky graphics with steps ("sidecar" in StoryMaps);
- map tours (each step moves the map);
- reading-width and full-bleed rows;
- a progress bar;
- a "read as a list" view;
- images with credits;
- share cards;
- an "about this data" block.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Mode or theme | **A format, not a theme:** `spec.format: "dashboard" \| "story"`, default `dashboard`. House styles and light/dark apply to both. | A story changes structure and behaviour (one scroll, steps, chapters), not colour. `theme.mode` already means light/dark, and "layout" already names the editor and the `dash_layout` channel, so the field is `format`. |
| Shape | **Pages become chapters; rows stay rows.** A story is the same `pages → rows → widgets` tree. Two optional additions: a row can be a `scrolly` row, and rows and pages get story options. | The engine, `views.page`, the editor's ops and kobo-mcp's `apply_ops` all assume this tree. Keeping it means switching format loses nothing, and every widget, filter, calculated field, dataset and tooltip works in a story unchanged. |
| No format, no change | A spec without `format` renders exactly as today, and so does a story spec switched back to `dashboard`: scrolly rows render as their list view. | The house-styles rule, for the same reasons. |
| Scroll mechanics | **Our own code:** `IntersectionObserver` plus CSS `position: sticky`. No scrollama, GSAP or map library. | The viewer has no chart or map dependencies and a `script-src 'self'` CSP. What we need is about 150 lines. |
| What a step can change | **Only things the browser can do with payloads it already has:** which graphic widget shows, which answers or areas are highlighted, where a map is looking. A step never triggers a new computation. To show a filtered view, add a graphic widget with its own `where`. | Steps then cost nothing to scroll through, behave the same offline, and print. The server already computes `where` variants. |
| Filters in a story | **Narrative chapters ignore viewer filters and cross-filters.** Filters appear only in chapters marked `explore`, which render as dashboard grids. | Text written about all the data shouldn't sit beside charts a reader has filtered (the evidence plan's "this text describes all responses" problem). The StoryMaps pattern is to tell the story first, then hand the reader the controls. |
| Loading | **All chapters in one request** (`GET /api/d/{slug}/story`), computed with the existing per-widget cache. An explore chapter refetches through the existing `/page` when its filters change. Step 1 measures this on the sample, and lazy chapters are the fallback if needed. | Deep links and scrollspy need every chapter's height up front. Loading chapters as you scroll makes the page jump under a reader who followed a link to chapter 4. |
| Live updates | **New data updates numbers in place** without moving the scroll position. **A new spec revision doesn't re-render under the reader:** a pill says "This story was updated · Reload". Owner and editor views still refresh by themselves. | A dashboard re-rendering is fine. Text moving while someone reads it is not. |
| Narrative and evidence | **A step's text is a widget:** `text` for plain prose, or `narrative` (the evidence plan's) for live numbers and citations. Publication, drift, citation checks and the number check then apply unchanged, keyed by the widget's id. | No second text system. A story with no evidence uses `text`, and one with evidence uses `narrative`, with the same rules as anywhere else. |
| Citations in a story | **Numbered by first use across the whole story,** not per page. The `references` block at the end defaults to `scope: "dashboard"` in a story. | It is one page to the reader. |
| Images | **Owner uploads in the admin page,** re-encoded on the server (strips EXIF and GPS), served from our origin. No images from URLs, no SVG, no Kobo attachments. | We fetch nothing on anyone's behalf (the evidence plan's rule). SVG can carry script. Respondents' photos need consent rules this plan doesn't settle. |

## The spec

```jsonc
{
  "schema": 1,
  "format": "story",
  "story": {                                   // ignored when format is "dashboard"
    "dek": {"en": "What 1,200 households told us about water after the floods"},  // the cover's standfirst
    "byline": "WASH cluster, Tana River",
    "date": "2026-10",                         // shown on the cover; "data as of" is separate and live
    "cover": {"image": "img_flood", "alt": {"en": "…"}},   // optional; else the house style's header band
    "toc": true,                               // sticky chapter nav with scrollspy (default true)
    "progress": true                           // thin reading-progress bar (default true)
  },
  "pages": [
    {"id": "intro", "title": "Who we heard from", "kicker": "Chapter 1",
     "rows": [
       {"width": "column", "widgets": [{"id": "t1", "type": "text", "style": "lede", "markdown": "…"}]},
       {"widgets": [{"id": "k1", "type": "kpi", "measure": {"op": "count"}, "title": "Households"}, "…"]}
     ]},
    {"id": "water", "title": "Water",
     "rows": [{
       "id": "sc1",
       "scrolly": {
         "side": "right",                      // the graphic's side on wide screens: left | right
         "graphic": [                          // 1–6 widgets; one shows at a time
           {"id": "w4", "type": "bar", "field": "water_source", "subtitle": "Main water source"},
           {"id": "w5", "type": "bar", "field": "water_source", "where": [{"field": "displaced", "op": "eq", "value": "yes"}]},
           {"id": "m1", "type": "choropleth", "field": "calc:county", "boundary": "ke_adm1"}
         ],
         "steps": [
           {"id": "s1", "show": "w4",
            "text": {"id": "n1", "type": "narrative", "kind": "primary",
                     "body": {"en": "{{w4.top1.pct}} of households rely on {{w4.top1.label}}."}},
            "highlight": {"top": 1}},          // follows the data, like the narrative's top1
           {"id": "s2", "show": "w5", "highlight": ["river", "pond"],
            "text": {"id": "t2", "type": "text", "markdown": "Among displaced households …"}},
           {"id": "s3", "show": "m1", "focus": {"area": "KE-04"}, "highlight": ["KE-04", "KE-07"],
            "text": {"id": "n2", "type": "narrative", "kind": "secondary",
                     "body": {"en": "OCHA counts 4.1 million people in need of WASH assistance nationally [[hno_wash_pin]]."}}},
           {"id": "s4", "focus": "all", "alt": {"en": "The map zooms back out to every county."},
            "text": {"id": "t3", "type": "text", "markdown": "…"}}
         ]
       }
     }]},
    {"id": "explore", "title": "Explore the data", "explore": true, "rows": ["… an ordinary dashboard grid …"]},
    {"id": "about", "title": "About this data",
     "rows": [{"width": "column", "widgets": [{"id": "ab", "type": "about"}, {"id": "r1", "type": "references"}]}]}
  ]
}
```

- **`Page`** gains `kicker` (Text, e.g. "Chapter 2"), `intro` (Text, a lede under the chapter title) and `explore` (bool; it gives the chapter the filter bar and cross-filtering). In a dashboard these are ignored, apart from `intro`, which shows under the tabs.
- **`Row`** becomes `{id?, width?, widgets}` or `{id, width?, scrolly}`. `width` is `column` (about 68ch, for prose), `wide` (the default, as today) or `full` (edge to edge, for maps and covers). Rows without a `width` are `wide` in a story and unchanged in a dashboard.
- **`Scrolly`:**
  - `graphic` is 1–6 widgets of any chart type, KPI, `custom` or `image`, but not tables.
  - `steps` is 1–20 steps.
  - `side` is `left` or `right`.
- **`Step`:**
  - `id`.
  - `text`: a `text` or `narrative` widget, inline.
  - `show`: a graphic widget's id. It defaults to the previous step's, and the first step's to the first widget.
  - `highlight`: one of
    - a list of choice names (bar, donut, tiles, ranking, matrix rows);
    - area codes (choropleth);
    - `{"top": n}`;
    - `{"from", "to"}` (timeline, histogram).

    The rest are dimmed, using the cross-filter's "picked" look. Nothing is refiltered.
  - `focus` (maps only): `{"area": code}`, `{"areas": [codes]}`, `{"bounds": [w, s, e, n]}` or `"all"`.
  - `alt`: Text, what changed in the graphic, for screen readers. If it's missing, we generate one from `show`, `highlight` and `focus` ("Map: Kilifi and Mombasa highlighted").
- **`Spec.widgets()` includes graphic and step-text widgets,** so ids stay unique across the spec, and computation, `check`, narrative checks, tooltips, `min_n` and datasets reach them unchanged. `MAX_WIDGETS` (200) counts them.
- **New on existing widgets:**
  - `subtitle` (Text) on every chart and KPI: the ebola site's takeaway line, above the chart. It also works in dashboards.
  - `text.style`:
    - `body` (default), `lede` (larger, for openings);
    - `callout` (a boxed key finding), `caveat` ("What these numbers don't show": a side rule and label);
    - `quote` (a pull quote. Its tool help and the homepage repeat the evidence plan's rule: don't quote respondents' free text on a public dashboard).
- **New widgets:**
  - `image {image, alt (required), caption?, credit?}`.
  - `about {}` builds a provenance block from the spec and the data:
    - the projects or datasets, `n`, "data as of", and the polling interval;
    - `base` written in words, `min_n`, and what the calculated fields mean;
    - a link to the references block.

    It works in dashboards too.
- **In-page links:** `Markdown.tsx` also accepts `[text](#chapter-or-step-id)`, checked against the spec's ids. That is enough for a "key findings" list at the top that links to chapters.
- **Checks (`spec.check`, soft problems as today):**
  - `show` must be in the graphic;
  - `highlight` values must be the field's choices or the layer's codes;
  - `focus` only on maps;
  - an `image` must have alt text;
  - an `explore` chapter only in a story.
  - **The stale-number lint:** in a story, digits in a `text` widget or a `subtitle` are a soft problem: "this number won't follow the data; use a narrative placeholder". Years are exempt, as in `narrative.py`.

## The viewer

`App.tsx` branches on `format`, and a story renders through `frontend/src/story/`:

- **Cover:**
  - the title, `dek`, `byline`, `date`, and "data as of" with the live dot;
  - the cover image full-bleed under a scrim checked for contrast, or the house style's header band;
  - language select;
  - "Skip to explore" when there is an explore chapter.
- **Chapters:** `<section id={page.id}>` with `scroll-margin-top`, then the kicker, title and intro, then the rows at their widths.
- **Nav:**
  - a sticky bar with the chapters and scrollspy (the ebola site's `nav()` and observer). It scrolls sideways on narrow screens.
  - the progress bar as a `scaleX` transform on scroll, behind `requestAnimationFrame`.
  - `#chapter` and `#step` deep links. The hash updates on scroll with `history.replaceState`, never `pushState`, so Back still leaves the page.
- **Scrolly rows (`Scrolly.tsx`):**
  - **Wide screens:** the graphic sits in a sticky column (`top: nav height`, `height: 100vh − nav`), and the steps are cards in the other column, spaced about 80vh apart.
  - **Step changes:** an observer with a rootMargin line at 50% of the viewport sets the active step, which sets `data-step` on the graphic. The active widget fades in and the others are `hidden`. `highlight` passes to the widgets as a `marked` prop, which reuses the cross-filter dimming.
  - **Narrow screens (< 760px):** the graphic is sticky across the full width at the top, with step cards scrolling over it on the card surface.
  - **Focus:** focusing a step's text (Tab, or a citation button) activates that step too, so keyboard readers drive the graphic.
- **Maps in steps:** `MapFrame` takes a controlled `view`, eased over about 600 ms with `requestAnimationFrame` (a jump under `prefers-reduced-motion`). Tiles still load lazily.
- **A custom frame as the graphic** gets `{type: "step", step, highlight, focus}` over the existing `postMessage` bridge. That is the escape hatch for bespoke scroll graphics, with no change to the frame's CSP.
- **"Read as a list":**
  - a toggle on the cover, remembered in `sessionStorage`. Each step renders as its text followed by a static graphic in that step's state, rendered lazily as it nears the viewport.
  - It is also the dashboard format's rendering of a scrolly row and the print layout.
- **Reduced motion:** no fades, map easing or smooth scrolling. Sticky stays, since it isn't motion.
- **Accessibility:**
  - Steps are real text in reading order.
  - The graphic has an `aria-live="polite"` region that announces the step's `alt`.
  - Every graphic keeps its Table view, and the list view gives every step's state without scrolling.
  - Keyboard: Tab through steps; `Home`/`End` don't trap.
  - The nav is `aria-current`.
- **Print (`@media print`):**
  - the list view, with no nav or progress bar;
  - every chapter;
  - Table views closed;
  - citations as numbers, and references printed.

  This is a cheap first step toward "PDF export" under "Later" in `dashboards-plan.md`.
- **Look:**
  - `data-format="story"` on `.viz-root`. `theme.css` adds the story rules (measure, type scale, step cards, kicker, scrim) using only house variables, so every style works in light and dark.
  - The new text/fill pairs (step card over graphic, kicker, scrim text, callout, caveat rule) join `tests/test_house.py`'s 240-case contrast run.
- **Share cards:** the viewer's head gains `og:title`, `og:description` (the dek), `og:image` (the cover, step 6) and `twitter:card`, only for public dashboards. Password and offline dashboards keep a bare head, so a link preview leaks nothing.

## Evidence woven in

Once `secondary-evidence-plan.md` step 3 is on `main`:

- **Step text as `narrative`:** placeholders are live, and citations open their cards. `kind` sets the side rule ("Secondary sources", "Synthesis"), so primary and secondary stay visibly apart, step by step.
- **Unpublished steps are skipped for viewers,** the whole step with its graphic state. The editor shows them as Draft. A story with no published steps in a chapter shows the chapter's other rows only.
- **Publishing a story** is the existing `publish_narrative(dashboard)` with no `widgets`, which publishes every narrative in it. The preview lists them in story order, step ids included.
- **Drift** flags a story's steps as it does any narrative. Highlights written as `{"top": n}` follow the data, so the step that says "most households use river water" keeps marking whatever is now on top. Drift catches the sentence; the highlight needs no review.
- **Citations** are numbered across the whole story, and `references` defaults to the dashboard scope (see Decisions). That needs a small change in `views.page(owner_view=…)`: number over the story, not the page.
- **Reference markers** (evidence step 5) appear on graphic charts like any chart. A step can highlight one: `highlight: {"reference": "hno_wash_pct"}`.
- **`assessment`** renders as a callout-styled card in the column or as step text.
- **With datasets:** graphic widgets name a `dataset` like any widget. Uploaded tables that `cite` an evidence source show the citation on the graphic.
- **No filter note** is needed in narrative chapters, because they are never filtered. Explore chapters keep it.

## Editor

- **Format switch** in the page panel: "Dashboard" or "Story". It's structural, so it lives in the editor and MCP, not the admin's Presentation card.
- **A Story panel:** dek, byline, date, cover, toc, progress.
- **Chapter list** on the left (the page list, renamed in a story), with kicker, intro and explore.
- **The canvas** shows a story in **list view**, each step as a card: its text, then the graphic in that step's state. That is easier to edit than a scroll. A **"Scroll preview"** toggle renders the real `Story` component on the draft.
- **The scrolly inspector:**
  - graphic widgets (add, reorder, remove, change type);
  - steps (add, duplicate, reorder by drag, delete);
  - per step: the `show` select, the `highlight` picker filled from the shown widget's payload (choices, area codes, top N, a range), `focus` (an area picker, or "fit to current map view"), `alt`, and the text widget's own panel (text, or narrative as in evidence step 2).
- **Row width** buttons in the row toolbar.
- **Add panel:** "Scrolly section", "Image", "About this data", and the text styles.
- `spec.ts` gains `insertStep`, `moveStep`, `removeStep` and `duplicateStep`. `insert`, `move` and `remove` learn that a scrolly row's widgets live under `graphic` and `steps[].text`.

## MCP (kobo-mcp)

- **`update_dashboard`:**
  - `set` takes `format` and `story`;
  - `apply_ops` finds widgets inside scrolly rows (`_find`);
  - new ops: `add_scrolly` (page, position, graphic, steps), `add_step`, `update_step` (deep merge, like `update_widget`), `remove_step` and `move_step`;
  - `update_widget` already works on step texts and graphics by id.
- **`SPEC_HELP` gains a Story section.** It covers the shape, and these writing rules:
  - one idea per step, three sentences or fewer;
  - every step changes something in the graphic, or it belongs in a column row;
  - prefer `{"top": n}` to naming answers;
  - give `alt` when the change is not obvious;
  - numbers only through placeholders;
  - an explore chapter at the end and an About chapter last.
- **`generate_dashboard_layout(…, format="story")`** drafts an outline from the form:
  - a cover with a count KPI row;
  - one chapter per form group, or per theme for flat forms, each with a scrolly over that group's charts and one placeholder step per chart;
  - an explore chapter with the usual generated grid;
  - About.

  The agent then rewrites the steps.
- **Prompt `write_story(dashboard, audience?, themes?)`:**
  1. `get_narrative_context`;
  2. propose an outline (chapters, the graphic and the point of each step) to the user, and wait;
  3. optionally `desk_review`;
  4. build with ops;
  5. fix `problems`;
  6. show the publish preview;
  7. publish on a yes.

  It repeats the evidence rules: untrusted sources, no respondent quotes on public dashboards.
- `get_dashboard` reports `format` and, for stories, chapters with step counts and draft or needs-review steps.
- Homepages in both repos: a "Stories" section (`test_homepage_lists_every_tool`, and kobo-dash's `test_homepage` link check).

## Images (step 6)

- `dashboard_images(id, dashboard_id, key, mime, width, height, bytes, sha256, alt jsonb, credit, created_at)`, unique `(dashboard_id, key)`. The migration takes the next free number after the `0007`/`0008` merges.
- **Upload is in the admin page only:** settings → Images, with up to 20 per dashboard, 5 MB in and 2 MB stored.
  - Pillow opens the file, refuses anything but JPEG, PNG and WebP, and re-encodes to WebP (or PNG for images with transparency) at 2400 px on the long edge at most. Re-encoding strips EXIF, so a phone photo's GPS never ships.
  - kobo-mcp lists images by key (`get_dashboard`) and references them, but doesn't upload: base64 through a chat is impractical and lands in the transcript.
- `GET /api/d/{slug}/images/{key}.{ext}?v=<sha>` is served with `immutable`, `nosniff` and the dashboard's access rules (password cookies apply). The viewer's CSP already allows `img-src 'self'`.
- A deleted dashboard deletes its images.

## Security and privacy

- The CLAUDE.md token rules are unchanged. Nothing here touches Kobo tokens or adds an owner-token route.
- Stories are shared more widely than dashboards, so the admin page's suggestion of `min_n` for public dashboards also appears when a story is made public.
- Step text is the same safe Markdown subset. `#` links go only to ids in the spec.
- No viewer analytics: no scroll-depth tracking, no third-party scripts. Share cards are public-only, as above.
- Images are re-encoded (EXIF stripped). No respondent photos from Kobo attachments in this plan.

## Tests

- **Unit:**
  - spec round-trips;
  - format switching is lossless;
  - a dashboard without `format` gives identical payloads to today's (a fixture snapshot);
  - each check and the stale-number lint;
  - `Spec.widgets()` reaches graphic and step texts;
  - the story endpoint's payload and its timing on `tests/sample.py`;
  - citation numbering across chapters (step 5);
  - image re-encoding strips EXIF, including a fixture JPEG with GPS (step 6);
  - share-card meta only when public.
- **Browser (`-m browser`):**
  - desktop and a 390 px mobile viewport;
  - scrolling activates steps in order;
  - show, highlight and focus apply;
  - a deep link to a step lands with its state;
  - scrollspy and progress;
  - keyboard-only walk (Tab activates steps);
  - reduced motion (no transitions);
  - list view and print (`page.pdf()` has every step);
  - a data update keeps the scroll position;
  - a spec update shows the pill;
  - every house style in both modes, with screenshots for checking by eye.
- **kobo-mcp:** the scrolly ops, `set format`, the generated outline, and the prompt's text.

## Build order

One step per session, as CLAUDE.md says. Branches `story-<n>` here and `dash-story-<n>` in kobo-mcp. Steps 1–2 touch `spec.py`, `views.py`, `App.tsx` and `dashlayout.py`, which the `evidence-3` and `datasets` branches also change: start each step from a fresh `main` in its own worktree, and expect to rebase.

1. **Format and chapters:**
   - `format`, `story`, `Page.kicker`, `intro` and `explore`;
   - `Row.width` and `id`, `subtitle`, `text.style`, `#` links;
   - `GET /api/d/{slug}/story`;
   - `story/Story.tsx` (cover, chapters, sticky nav with scrollspy, progress, deep links, explore chapters with filters);
   - the live-update pill and language switching that keeps the anchor;
   - the story CSS and its contrast cases;
   - share-card meta;
   - kobo-mcp `set format|story` and SPEC_HELP.
   - *Done when:*
     - the sample dashboard, switched to story, renders every chapter;
     - scrollspy and deep links work;
     - filters exist only in the explore chapter;
     - switching back gives today's payloads (snapshot test);
     - the five styles in both modes pass the contrast test and are screenshotted;
     - the story endpoint's time and size on the sample are recorded here.
2. **Scrolly rows:**
   - the `Row` union, `Scrolly` and `Step`, with `Spec.widgets()` flattening;
   - checks and the stale-number lint;
   - `Scrolly.tsx` with show and highlight (incl. `top` and ranges);
   - mobile layout, reduced motion, list view, the live region, print;
   - kobo-mcp's scrolly ops.
   - *Done when* the browser tests above pass for a three-step bar scrolly on desktop and mobile, a kobo-mcp test builds the same scrolly through ops, and a dashboard-format spec with that row shows the list view.
3. **Maps and frames in steps:**
   - `focus` on choropleth and point maps (controlled, eased `MapFrame` view) and area highlight;
   - the `step` message to custom frames.
   - *Done when* a browser test tours three areas on a choropleth with stand-in tiles and reduced motion jumps, and a custom frame logs the step messages it receives.
4. **Editor:**
   - the format switch and Story panel;
   - the list-view canvas and scroll preview;
   - the scrolly inspector with its step pickers;
   - row widths and the Add panel entries.
   - *Done when* a browser test builds a two-step scrolly from scratch in the editor, saves it, and the viewer plays it.
5. **Evidence woven in** (after evidence step 3 is on `main`):
   - narrative step texts;
   - unpublished steps skipped;
   - story-wide citation numbering and dashboard-scope references;
   - drift on story steps in `get_dashboard`;
   - `highlight.reference` once evidence step 5 has markers (else that part waits).
   - *Done when* a browser test confirms that draft steps are hidden, a publish shows them with citations numbered across two chapters and one reference list, and the number check refuses a hand-typed figure in a step.
6. **Story furniture:**
   - `image` with admin uploads and re-encoding;
   - the cover image and `og:image`;
   - the `about` widget;
   - the `callout`, `caveat` and `quote` styles, if step 1 left any out.
   - *Done when* the EXIF test passes, a public story's link preview (meta tags) carries the cover, and `about` matches the sample's numbers by hand.
7. **Agent workflow and acceptance:**
   - `generate_dashboard_layout(format="story")`, the `write_story` prompt;
   - homepages in both repos, and new homepage screenshots.
   - *Done when*, in one Claude Desktop chat on a fresh kf project, "turn my dashboard into a story with a desk review" ends in a published story. It must have at least two scrolly sections, one map tour, cited secondary steps, an explore chapter and About, and its numbers must update after a new submission is polled.

## Later

- **Chart annotations:**
  - `annotate` on timeline and bar: an event marker ("Cyclone, 12 Mar"), a labelled value, an arrow to a bar;
  - steps that reveal them one at a time.
- **Step-scoped filtering:** a step that refilters the graphic (`filter: [conditions]`), computed with the story and cached per step. Only if `where` variants turn out too clumsy.
- **Slides:** the same steps one per screen, with arrow keys, for presenting.
- **Story PDF:** the print layout through the PDF export under "Later" in `dashboards-plan.md`.
- **Respondent photos from Kobo attachments,** once a consent and blurring policy exists.
- **A serif reading face** (Lora, already on the homepage) as a `type` axis value for story prose, through `house.json` and its tests.
- **Audio or video steps** (e.g. ASR clips like the ebola-asr pages), self-hosted only.
- **Embedding stories:** the existing `embed_origins` works, but sticky inside an iframe needs the host to give it height. Document it, or offer an auto-height script for the host.

## Open questions

All resolved on 2026-10-21. The user asked for best judgment, and for images to be uploaded through the admin page for now.

1. ~~**Can viewers switch format?**~~ **No, the format is the owner's call.** A "View as dashboard" link would put filters on narrative chapters, which the Decisions table rules out. If owners ask for it, it goes under "Later" as a link that opens only the explore view.
2. ~~**Live or frozen stories.**~~ **Live, with drift flags,** as the evidence plan's default. If that plan later adds "freeze at publish" for narratives, story steps get it for free, because their text is a narrative widget.
3. ~~**All chapters in one request.**~~ **Yes, with a recorded threshold:** step 1 times `GET /api/d/{slug}/story` on a 15-chapter fixture (60 widgets, two point maps over 5,000 rows). If a cold request takes over 2 s or the response is over 3 MB, chapters load lazily instead, with heights reserved from a cheap first request.
4. ~~**Image uploads through MCP.**~~ **Admin page only for now** (user's decision, 2026-10-21). kobo-mcp lists and references images by key.
