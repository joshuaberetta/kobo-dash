# Several sources in one dashboard: joins, rounds and uploaded tables — Plan

Status: **all 6 steps built** (2026-10-21), each on a branch from the one before: `sources`, `datasets`, `joins`, `tables`, `aids` and `datasets-editor` here, and `dash-sources`, `dash-datasets`, `dash-joins`, `dash-tables` and `dash-aids` in kobo-mcp (step 6 changed nothing there). One check is left, to run by hand: step 5's chat (see its entry). None of it is merged or deployed yet. `dashboards-plan.md` points here from "Later".

Progress:
- **Step 1, sources: done** (2026-10-19).
  - Built:
    - `dashboard_sources` (migration `0007`, which backfills each dashboard's project as `main` and drops `dashboards.project_id` and `asset_uid`), loaded with the dashboard (`Dashboard.sources`);
    - `dashboards.add_source`, `remove_source`, `main`, `refresh_all`;
    - `POST /api/dashboards/{slug}/sources` and `DELETE …/sources/{alias}`;
    - a Projects card in the admin settings page, with Remove;
    - projects keyed per `(server, asset, dashboard owner)`;
    - `poller.may_read`, and the `not_manager` state with its 7-day purge;
    - live streams that subscribe to every project.
  - kobo-mcp:
    - `create_dashboard` and `generate_dashboard_layout` take owners or managers (`_readable_asset`);
    - `add_dashboard_source` and `remove_dashboard_source` are new;
    - `scripts/dash_fixture.py` gains `grant-manage`, `revoke-manage` and `perms-as-dash`;
    - `scripts/verify_dash_tools.py` gains a second project, and `KOBO_DASH_DIR`.
  - **Tests:** kobo-dash has 476 unit tests (`tests/test_sources.py`), the browser tests, and 3 live tests (`tests/live/test_live_sources.py` is new). kobo-mcp has 908 unit tests.
  - **Acceptance: passed, 2026-10-19:**
    - every existing test passes. Its assertions are unchanged; helpers and the fake Kobo changed, since the fake now sends `owner__username` and `permissions` as Kobo does.
    - In unit tests, a dashboard with two projects polls both, and an event from either reaches a stream. Deleting keeps a cache another dashboard reads.
    - Live on kf (`test_live_sources.py`):
      - two projects are read through the owner's dashboard account, and a new submission in the second bumps the dashboard's version;
      - the dashboard account's user, given only "Manage project" on the second project, reads it through its own dashboard account;
      - revoking the role gives `not_manager` on the next poll.
    - Live on kf through the MCP tools (`verify_dash_tools.py`, kobo-dash's web and worker running from this branch on a scratch database): `add_dashboard_source` shared a second project view-only and added it, the poller read it (`ok`, 1 submission), and the widgets still read the first project.
  - **Answered (the ⚠ under "Managed projects"):** a view-only account's asset detail lists everyone's permission rows, the owner's `manage_asset` included (kf, 2026-10-19). That is now in KB §10. **Wrong, corrected 2026-11-03:** the reader sees only its own, the owner's and AnonymousUser's rows; see "Managed projects".
  - **Changed from the design while building:**
    - **No `role` on the source and no `role` claim.** The poller checks the role on every run from the asset detail it already reads, so a stored role would only go stale. That check also covers ownership moving in Kobo.
    - **`data_version` stays a number:** the sum of the projects' versions, not a string `data_key`. Each version only goes up, so the sum changes whenever any of them does, and for one project it is that project's version, so existing payloads and tests are unchanged. Step 2's dataset caches key on the per-project versions.
    - **`not_manager` holds until a poll confirms the role.** A Kobo outage or a refused token after `not_manager` would otherwise switch the state to `failing` or `token_refused`, and the data would be served again. The 7-day clock doesn't restart either.
    - **Entering or leaving `not_manager` bumps `data_version`,** so open pages refetch and show the note, or the figures again.
    - **The dashboard's state is its worst project's,** and "Updated … ago" uses the oldest last success. When the main project is `not_manager`, the page answers 409 with the reason; any other project in that state gets a status note.
    - **`table_id` comes with step 4,** and the spec's `dataset` key with step 2. With only `main`, neither would do anything yet.
- **Step 2, datasets (rounds and cleaning): done** (2026-10-19).
  - Built:
    - `spec.py`: `datasets` (`DatasetDef`, `Input` and the ten steps), `dataset`, `dataset` on widgets, and filters' `dataset` and `also`. Still schema 1.
    - `datasets.py`: `run`, one code path for rows and forms, or forms alone; `check`.
    - `views.data`, which builds and caches every dataset the spec uses (rows per definition and input versions, forms per language); `views.check`; `views.preview_dataset`.
    - The engine maps filters to the widget's dataset, applies `base` to the default dataset only, and adds `not_filtered` to a payload whose dataset a filter doesn't reach. The viewer's Details tab shows it as "Not filtered by …".
    - Exposure per dataset. `POST /api/dashboards/{slug}/datasets/preview`, and `get_dashboard` lists each dataset's report.
    - kobo-mcp: `preview_dataset`, `set` on `datasets` and `dataset`, `DATASETS_HELP`, and a live rounds step in `verify_dash_tools.py`.
  - **Tests:** kobo-dash has 488 unit tests and 10 browser tests (`tests/sample_rounds.py` by hand, `test_datasets.py`, `tests/browser/test_datasets_browser.py`, whose screenshot was checked). kobo-mcp has 909.
  - **Acceptance: passed, 2026-10-19.**
    - `tests/sample_rounds.py`'s two rounds give the hand-computed rows, ids, bar by `_round`, mean and filter count. The report names the uncovered code (`well`), the field missing from round 1 (`test`), the dropped test submission and the merged visit.
    - **Old specs give identical payloads:** the owner API's page payloads for `GOOD` (`tests/sample.py`) and `sample2.SPEC`, in two languages and filtered, were dumped at the step 1 commit and at this one. They are byte-identical apart from the random slug in a custom frame's URL. A permanent test also checks every widget of both specs through an explicit single-input dataset.
    - **Live on kf** (`verify_dash_tools.py`): `preview_dataset` appended the two throwaway projects (3 + 1 rows, no problems), `update_dashboard` saved the dataset and a bar `by: _round`, and the bar read swim 2 / 0, golf 1 / 1.
  - **Changed from the design, or settled, while building:**
    - **`main` always exists** next to explicit datasets, unless one is named `main`; then the top-level `calculated` must be empty. Existing widgets keep working when datasets are added.
    - **`main` is the project's rows as they are, never copied.** `_source` and `_row` come only in explicit datasets, and `_round` only when appending. That keeps old payloads and memory as they were.
    - **`_round`'s value is the input's alias,** labelled by its `round` text, so a condition reads `{field: _round, value: r2}`. A dataset can't read the same source twice.
    - **`keep` always keeps metadata** (names starting with `_`). **Metadata can't be renamed:** use `coalesce`.
    - **A step with a spec problem is skipped,** and the problem names the dataset, the input and the step.
    - **A recode's "uncovered" values** are the ones neither in its map nor already a choice of the field.
    - **The report's `inputs` counts rows after each input's own steps.**
    - **`normalize` takes out `remove` before stripping leading zeros**, so `A-001-02` becomes `A102`.
    - **Cross-filter picks apply to the datasets that chart the picked field,** worked out on the server, so the viewer needed no change.
    - **An input whose owner is `not_manager` contributes no rows** (the report lists it under `withdrawn`). The implicit `main` still answers 409, as in step 1.
    - **Fix found on the way:** in a grouped bar, an answer outside the form's choices (often a code only one round used) read as "hidden" in the groups without it, as if `min_n` had hidden it. It is now 0.
    - **Not yet:** the editor lists the default dataset's fields only, and the admin page doesn't show the report. Both come in step 6.
- **Step 3, joins and repeats: done** (2026-10-19).
  - Built:
    - `spec.py`: `Input.repeat`; the `lookup` and `rollup` steps (`On`, `RollupMeasure`). A dataset may read only `main` or a dataset defined before it, and a prefix can't be `calc`.
    - `datasets.py`:
      - `entries` (repeat entries, nested ones too), `_repeat_form`, `Other` and `keyed`;
      - the two steps and their report entries: lookup (matched, unmatched, ambiguous, the share matched, duplicate, unmatched and unused keys with samples, rows dropped) and rollup (rows with and without matches, orphans with samples);
      - `check` in definition order.
    - `views.data` builds what a dataset reads first, and caches each by its definition with the keys of what it reads. `preview_dataset` builds after the saved spec's other datasets, so a join can be tried on them.
    - kobo-mcp: the join and repeat help, and `dash_fixture.py setup-linked`.
  - **Tests:** kobo-dash has 500 unit tests (`tests/sample_households.py` by hand, `test_joins.py`) and 4 live tests (`tests/live/test_live_joins.py` is new). kobo-mcp has 909.
  - **Acceptance: passed, 2026-10-19.**
    - `sample_households.py`: household sizes 3, 1, 0, 2 and 1, with 3 under-5s; members by district (4 and 3) through a lookup of their submission; the registry lookup matched 2 of 5 (40%), refused HH04's duplicate key, and listed HH09 as unused. With `first` and `latest` HH04 gets v1 and v3. `keep: matched` drops the 2 unmatched; orphans are counted when households are filtered.
    - **Live on kf:** two throwaway projects with ids typed differently ("HH-01" / "hh01", "hh02" / "HH 02") matched 100% after `normalize`. The members repeat (ages 3, 40 and 70) rolled up to sizes 2 and 1 and one under-5.
  - **Changed from the design, or settled, while building:**
    - **The "messy registry list" is a second Kobo project** (a registration form), since uploaded tables come in step 4. The joins don't care where a dataset's rows come from.
    - **A repeat entry's `_parent` is its submission's `_row`,** even inside another repeat, and its `_row` is `<alias>:<_id>:<repeat>:<n>`. Entries carry their submission's metadata (`_submission_time`, `_validation_status`, …), so date filters work on them. Questions in a repeat nested inside the one read stay out of the dataset.
    - **Main has `_row` only for joins:** when a lookup or rollup reads `main`, its `_row` is worked out as `<alias>:<_id>`. Main's rows and form stay as they are.
    - **Keys:** numbers and text match when they read the same (12, 12.0 and "12"). Text is otherwise compared exactly, so `normalize` both sides first.
    - **Rollup with no matching rows:** `count` and `any` give 0, the rest no value, and `all` no value (not a vacuous yes).
    - **Lookup with duplicates refused:** those rows get no values and are counted as `ambiguous`, not `unmatched`.
- **Step 4, uploaded tables: done** (2026-10-19).
  - Built:
    - `tables` and `table_rows` (migration `0008`, which also lets a source be a table: `dashboard_sources.table_id`, with a check that a source is a project or a table).
    - `tables.py`: decoding, the separator sniffed, column ids, kinds inferred, `merge` on re-upload, `typed`, `put`, `declared` (an agent's table), `set_columns`, and `remove` behind the refusal.
    - `tables_admin.py`: the Tables card on the admin home (upload), a table's page (columns' labels, kinds and date formats; first rows; replace; delete), and "Add a table" under a dashboard's Projects.
    - The API: `GET /api/tables`, `GET` and `PUT /api/tables/{key}`, `PATCH /api/tables/{key}/columns`, and `POST …/sources` with `{table, alias}` (the owner's own library, so no project assertion).
    - Tables as dataset inputs (`views.table_rows`, cached per version). A table's version counts in the page's `data_version`. `dash_updates` carries `table:<id>:<version>`, and streams subscribe to their tables.
    - Exposure flags for table columns (`Question.origin`) and join keys.
    - kobo-mcp: `put_dashboard_table`, `set_table_columns`, `list_dashboard_tables`, `add_dashboard_table`.
  - **Tests:** kobo-dash has 516 unit tests (`test_tables.py`) and 11 browser tests (`tests/browser/test_tables_browser.py`, whose screenshots of the table page and the Projects card were checked). kobo-mcp has 910.
  - **Acceptance: passed, 2026-10-19.**
    - A Kobo semicolon export (all quoted, CRLF, labels as headers) and a BOM'd UTF-8 file with accents, dd/mm/yyyy dates and leading-zero codes are read with the right kinds. A cp1252 file is refused with "save it as CSV UTF-8", in the parser and in the admin page.
    - **Replacing a table updates an open tab:** in Chromium, a KPI on a table-backed dataset went from 2 to 3 sites, and the total target from 30 to 75, with no reload.
    - **A targets table written by the agent** (`PUT /api/tables/targets`) is looked up by area code in a dataset over the survey. The choropleth's tooltip shows each area's target (N1 10, S1 4), and the report lists XX as unmatched.
  - **Changed from the design, or settled, while building:**
    - **`add_dashboard_table` is its own tool,** not `add_dashboard_source(table=…)`: making `uid` optional would have broken that tool's positional arguments, and one tool per kind of source is clearer for an agent.
    - **`main` is always the first project source,** and a dashboard keeps at least one project.
    - **Rows are stored as written and read typed** by the columns' kinds (`typed`, cached per version), so changing a kind needs no re-upload. A value that doesn't fit its kind is left out. A row's `_id` is its line number, so datasets give table rows a `_row` as they do submissions.
    - **Inference details:**
      - values with leading zeros ("007") make a column text, since they are ids, not numbers;
      - headers starting with `_` lose it (`_submission_time` → `submission_time`), since those names are dataset metadata;
      - `select_one` is chosen only when values repeat.
    - **Re-uploading keeps what the owner set** (kind, label, date format, choice labels) for columns the table already had.
    - **Choice labels are set through `set_table_columns`.** The admin page edits labels, kinds and date formats only; a choice-labels editor can come with step 6's editor work.
    - **No delete through MCP:** a table is deleted only in the admin page, and only once no dashboard reads it.
- **Step 5, the agent's aids and the generator: built** (2026-10-21), on branches `aids` and `dash-aids`.
  - Built:
    - `describe.py`, with `GET /api/dashboards/{slug}/sources` and kobo-mcp's `describe_dashboard_sources`:
      - each source's fields (kind, choices, share answered), repeat groups (with their entry counts) and key candidates;
      - for every pair of sources, the field alignment (same name, same label, similar choices; `ambiguous` when a field could match more than one; choice codes only on one side);
      - links: the share of each side's ids found in the other after `links_assume` (trim, upper case, no spaces, dashes or underscores), the share as written, whether each side is unique, and unmatched examples.
    - kobo-mcp:
      - the `combine_projects` prompt, registered when dashboards are on: describe, tell the user, ask about every ambiguous pair, never guess a key, preview and report, save, lay out;
      - `generate_dashboard_layout(dataset=…)` and `dashlayout.generate_for`: from a saved dataset's fields (through `preview_dataset`), responses by round and each select_one by `_round`, with Round and date filters; the spec's datasets are kept.
    - `preview_dataset` lists the submission metadata the rows carry (`_submission_time`, …), so layouts know whether dates exist.
    - DATASETS_HELP and the server instructions point to `describe_dashboard_sources` and the prompt. Both homepages list the tool.
  - **Tests:** kobo-dash has 520 unit tests (`test_describe.py`: the households and registry link at 60% / 75% after normalizing and 0% as written, with HH03, HH05 and HH09 as examples; an ambiguous label; similar choice lists with their differing codes). kobo-mcp has 913: the layout, keeping datasets, the tool, and the prompt.
  - **Live on kf** (`verify_dash_tools.py`): `describe_dashboard_sources` lined up the two throwaway rounds by name. `generate_dashboard_layout(dataset="rounds")` laid them out (responses by round, sport by round, hours) with no problems.
  - **Acceptance: not yet run.** The criterion is a real chat (an agent in Claude or another MCP client) that adds a round 2 project, merges it, links a beneficiary list, asks about an ambiguous field and reports unmatched ids before saving. That depends on the model following the prompt and the tool help, so it has to be run by hand:
    1. Run kobo-dash and kobo-mcp from these branches.
    2. Use two kf projects with a renamed question, and a registry with messy ids.
    3. Use the `combine_projects` prompt.
  - **Found and changed while building:**
    - **Small samples make fields look unique:** on 3 rows, `hours` was a key candidate. Decimal and range questions are now never key candidates, and a source with under 20 rows gets a `caution` on each.
    - **Averages aren't split by round:** a KPI has no `by`. The generated layout says so and points to the Round filter.
- **Step 6, editor and docs: done** (2026-10-21), on branch `datasets-editor`.
  - Built:
    - The editor's load and preview return each dataset with its fields, rows and report (`editor.datasets_of`), and the dashboard's sources.
    - The Inspector has a **Dataset** choice when there are several. The question pickers show that dataset's fields; main's also include the draft's top-level calculated fields at once, as before.
    - A **Data** section in the page panel:
      - the default dataset;
      - each dataset with its rows, report sentences, or why it can't be built;
      - "Edit" opens its definition as JSON (Advanced);
      - "Add a dataset" starts one that appends every source;
      - "Remove" takes a dataset out.
    - `datasets.report_lines`, the report as sentences, shared by the editor and the settings page's new **Data** card (`views.dataset_reports`), which shows only when the layout defines datasets.
    - The homepage's "Combining projects" section, with an editor bullet, an example prompt, and limit rows for combining and tables. The repeat-group limit now points to datasets.
  - **Tests:** kobo-dash has 522 unit tests (`report_lines` for rounds and joins) and 12 browser tests. `tests/browser/test_datasets_editor_browser.py` checks the editor and the settings page, and its screenshots were checked.
  - **Acceptance: passed, 2026-10-21.** In Chromium, a bar on the first project (2 regions) was switched to the rounds dataset (3 regions), then to the merged water question (6 answers, Borehole 3). The Data panel reported "1 answer the recode didn't cover: well (1)". Adding `"well": "borehole"` to the recode as JSON made the bar 5 answers with Borehole 4, and the line went away. The save stored the widget's dataset and the recode, and the settings page's Data card showed the same report.
  - **Not built:**
    - a visual step builder ("Later");
    - a choice-labels editor for tables (step 4 notes it; `set_table_columns` covers it);
    - the editor previewing a dataset other than through its widgets.

## What is left

- **Step 5's chat check,** by hand, in Claude or another MCP client (see step 5).
- **Merging** the branches, in order, in both repos. Then deploying, **kobo-dash first:**
  - migrations `0007` and `0008` run in the pre-deploy job;
  - `0007` drops `dashboards.project_id` and `asset_uid`, but the API's summary still carries `asset_uid` (from the main project), so today's kobo-mcp keeps working against it;
  - then kobo-mcp, whose new tools need kobo-dash's new routes.
- **⚠ Memory** on the staging instance size, with large datasets (see "Computation and caching").

Asked for (2026-10-19):
- a dashboard can draw on **more than one Kobo project**;
- **joins on a shared key** (an individual's or a household's id) between two or more projects;
- **appending projects that are rounds** of the same or a similar form;
- **cleaning logic** that merges data which means the same thing but is named or coded differently in each project;
- the owner's **agent builds this logic through MCP**, since it is often too complex for most owners (the role DAX and Power Query play in Power BI);
- **non-Kobo data** (an uploaded CSV, say) that can be shown and joined like a project.

Answered (2026-10-19), on the plan's first draft:
- **Projects the owner manages** (`manage_asset`, "Manage project" in Kobo) can be sources too, not only projects they own. See "Managed projects".
- **One server** per dashboard for now.
- **No expression language** until a real case needs one ("Later").
- The two judgement calls, agent-written tables through MCP and a table library per owner, are settled as this plan had them.

## How it fits what exists

Today a dashboard has one `project_id`. `views.computed()` turns that project's cached rows and deployed form into one `(Form, rows)` pair, adds the spec's calculated fields (`calc.py`) as more questions and values, and every widget is computed from that pair (`engine.compute`).

This plan keeps that pair as the engine's only input. What changes is how the pair is made:
- A dashboard gets several **sources**: Kobo projects and uploaded tables.
- The spec gets **datasets**: each is a typed pipeline that builds one `(Form, rows)` pair from sources and from the datasets defined before it.
- Each widget names the dataset it is computed from.

The engine, the widgets, the viewer and the payload caching change very little. Calculated fields already work this way: "they become questions of the form and values of the rows, so the engine needs no other change".

```
 Kobo project r1 ─┐                                   ┌─► widgets on "households"
 Kobo project r2 ─┼─► sources ─► datasets (pipelines) ┼─► widgets on "members"
 uploaded table ──┘     (DB)       (spec, typed)      └─► widgets on "registry"
                                        │
                     each dataset = one (Form, rows) pair, as today
```

### The Power BI parallel, and where we differ

| Power BI | Here |
|---|---|
| Power Query (M): rename, change type, replace values, append, merge | A dataset's **steps** (`rename`, `cast`, `recode`, `append`, `lookup`, …) |
| Relationships between tables | **`lookup`** (many-to-one: bring fields across) and **`rollup`** (one-to-many: aggregate the many side) |
| DAX measures and calculated columns | The existing **measures** and **calculated fields**, now per dataset |
| A formula bar the user types into | **None.** The agent writes typed JSON, and the editor shows it. |

**No formula language,** for the same reasons measures and calculated fields are typed today:
- every step is validated, and `check()` names the step that is wrong;
- the Details tab and the data report can explain each step in words;
- the editor can show and edit steps;
- there is nothing to `eval`;
- an agent gets a precise error to fix, not a parse failure.

If the typed steps turn out not to cover real cases, a small arithmetic and text expression kind can come later ("Later"); it would be parsed, never `eval`ed.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Unit of combination | **Datasets in the spec**, each a pipeline of typed steps, ending in one `(Form, rows)` pair | The engine stays as it is. Revisions, undo, the editor, `update_dashboard` and agent edits all already work on the spec. |
| Where sources live | **In the database** (`dashboard_sources`, an alias per source), not in the spec | Adding a Kobo project needs an ownership check and a share (kobo-mcp), and a table is the owner's data. The spec only names aliases, so an edited spec can't reach a project the owner didn't add. |
| Whose projects | **Projects the dashboard's owner owns or manages** (`manage_asset`), **on the dashboard's server** (user's decision, 2026-10-19). `create_dashboard` gets the same rule | Teams often run each round in a project made by whoever set it up. A manager can already export and share the data in Kobo, so a dashboard of it gives them nothing new. Mixing kf and eu would need one owner identity across servers, since an owner is `(server, username)`. |
| Who polls a managed project | **The dashboard owner's own dashboard account,** shared view-only by the owner of the dashboard, not by the project's Kobo owner. **The cache is per (project, dashboard owner)** | Each owner's dashboards keep reading through their own account, as today. A Kobo owner who shares their account row-level (approved submissions only, for a public dashboard) never has a manager's full-view cache served on their dashboard, nor the reverse. |
| Joins | **`lookup` (many-to-one) and `rollup` (one-to-many) only.** No many-to-many, no row explosion | Each dataset keeps one row per thing (a household, a member), so counts and percentages stay meaningful. A household–member join is a lookup on the members dataset, or a rollup on the households dataset. |
| Duplicate keys on the "one" side | **Reported, never silent:** `duplicates: "refuse" (default) \| "first" \| "latest"` | A silent first match is how a join quietly double-counts or drops people. |
| Unmatched rows | `keep: "all"` (left join, the default) or `"matched"` (inner). Always counted in the data report | The owner should see "212 of 1,480 members have no household". |
| Rounds | **`append`** of several inputs, each with its own steps (renames, recodes), plus a `_round` field | The common case is round 2 renaming a question or changing a choice code. Fixing that per input before appending keeps the merged fields clean. |
| Repeat groups | **A repeat is a dataset input** (`{source, repeat: "members"}`): one row per repeat entry, with `_parent` and `_index` | It gives the household → member link for free, and lifts "fields inside repeats are refused" (dashboards-plan, "Later: full repeat support"). |
| Uploaded tables | **An owner library** (`(owner, key)` unique), used by any of the owner's dashboards as a source. CSV first (settled 2026-10-19) | The same beneficiary list or targets table serves several dashboards, as the evidence library does in `secondary-evidence-plan.md`. The cost, refusing to delete a table that is in use, is one message listing the dashboards. |
| How tables arrive | **The admin page for files.** Through MCP, only **small tables the agent writes** (targets, code lists), up to 5,000 rows and 1 MB (settled 2026-10-19) | A file can be large or hold personal data, so it shouldn't pass through a chat. A targets table the agent read from a PDF is already in the chat, and 5,000 rows covers code lists down to a country's wards. |
| Back compatibility | **Still `"schema": 1`.** A spec without `datasets` has one implicit dataset `main`: the first source, with the top-level `calculated` | Every stored revision renders exactly as before, as with the theme change. |
| Who sees cleaning details | **The owner and their agent only:** unmatched key samples and uncovered values appear in the data report, never in viewer payloads | Samples are raw values, often identifiers. |

## Sources

A source is a row of `dashboard_sources` with an alias (`r1`, `r2`, `registry`). It points at one of:
- **a Kobo project the dashboard's owner owns or manages:** polled as today, one job per `(server, asset, dashboard owner)`, shared with that owner's other dashboards;
- **an uploaded table:** from the owner's library, at its current version.

Adding a Kobo project goes through kobo-mcp, as creating a dashboard does:
1. `add_dashboard_source(dashboard, project, alias, dry_run=True)` checks, with the caller's own token, that the caller owns the project (`owner__username`) or holds `manage_asset` on it (`permission-assignments/`, matched on the exact username, KB §10). It refuses anyone else and names the project's owner.
2. It shares the project view-only with the caller's dashboard account, reusing `create_dashboard`'s sharing code. A manager may share, since `manage_asset` implies every permission but `partial_submissions` (KB §10). The dry run lists what will happen, and for a managed project it says the share will appear in the Kobo owner's sharing list.
3. kobo-dash's `POST /api/dashboards/{slug}/sources` needs an assertion whose `asset` claim is that project, as `POST /api/dashboards` does now. (Built without a `role` claim: the poller checks the role itself; see "Progress".)

Adding a table is the admin page's "Add a table", or `add_dashboard_source(dashboard, table=key)` for a table already in the library.

**Removing a source** is allowed while the spec uses it. As with form drift, the spec is kept and its problems list what broke; the dry run names the widgets affected.

**Polling and status:**
- Each project's interval is the shortest among the dashboards that use it, through `dashboard_sources`.
- The admin page shows each source's status.
- The viewer's "Updated … ago" uses the **oldest** last success among the dashboard's Kobo sources, so it never overstates freshness. Its status note names a failing source by alias.

### Managed projects

Example: alice owns the round 2 project on kf, and bob holds "Manage project" on it. Bob adds it to his round 1 dashboard.

- **Who reads it:** bob's dashboard account `bob_dash`, which bob shared the project with. Alice's own dashboards on the project, if any, keep reading through `alice_dash`.
  - That is why a project's cache becomes **per (server, asset, dashboard owner)**: `projects` is unique on `(server, asset_uid, owner_id)` instead of `(server, asset_uid)`, and `owner_id` now means "the dashboard owner whose account reads it".
  - Two owners with dashboards on one project means two polls. That is the price of never serving one account's view of the data on another owner's dashboard, and it matters most with row-level shares.
- **Losing the role:** the poller already fetches the asset detail each run. For a manager's source, each run checks that the dashboard's owner is still the Kobo owner or holds `manage_asset`.
  - **The dashboard account can't see a manager's role** (eu, 2026-11-03, HILA): a view-only reader sees only its own, the owner's and AnonymousUser's permission rows (KB §10, corrected). So every managed source went `not_manager` on its first poll.
  - **Fix (user's choice, 2026-11-03, branch `manager-claim` in both repos):** kobo-mcp confirms the role with the manager's own token, which never comes here, and kobo-dash records it as `projects.role_confirmed_at`. It is set when an `asset` claim creates a dashboard or adds a source, and renewed by `POST /api/dashboards/{slug}/roles` (an `assets` claim listing exactly the body's uids), which kobo-mcp's `get_dashboard` and `refresh_dashboard` call after checking each source. The poller accepts the owner, a visible `manage_asset` row, or a confirmation under `poller.ROLE_CONFIRMED_FOR` (30 days). A confirmation polls a `not_manager` source at once. So a manager who loses the role in Kobo keeps the data for up to 30 days after their last MCP call on the dashboard; the user accepted that lag. The `not_manager` message now says to ask the assistant to refresh.
  - If not, the source goes to a new status, **`not_manager`**: "bob no longer manages this project in Kobo". Its rows stop being served (the widgets on it show that note) and polling stops, as for `no_access`.
  - It retries every 6 hours, so a restored role is picked up.
  - Unlike `no_access`, **the cached rows are deleted** after 7 days in `not_manager`: bob is no longer entitled to them, and the dashboard account's share may outlive his role.
  - ~~Verified on kf (2026-10-19): the `permissions` list a view-only account reads includes other users' `manage_asset` rows.~~ It saw the owner's row only; see above.
  - Until a poll confirms the role again, `not_manager` holds even if Kobo is down or the token is refused, so the data is never served again by accident.
- **Ownership moves:** today the next `create_dashboard` moves a project row to its new owner. With the cache per dashboard owner, nothing moves. The new owner's dashboards get their own row, and a former owner who isn't a manager becomes `not_manager` by the check above.
- **`create_dashboard`** takes the same rule (owner or manager), so a manager can also make a dashboard whose first project is someone else's. Its result names the Kobo owner, as the dry run does.
- **What Alice can see:** `bob_dash` in the project's sharing list in Kobo. Alice can remove it, which gives bob's source `no_access` as today.

## Datasets

```jsonc
{
  "schema": 1,
  "dataset": "households",                 // widgets without `dataset` use this one; default "main"
  "datasets": [                            // in order: each may use the datasets before it
    {"id": "registry", "label": "Beneficiary list",
     "from": [{"source": "registry"}],     // an uploaded table
     "steps": [{"op": "normalize", "fields": ["household_id"], "trim": true, "case": "upper", "remove": " -"}]},

    {"id": "members", "label": "Household members",
     "from": [{"source": "r1", "repeat": "members"}]},       // one row per repeat entry

    {"id": "households", "label": "Households",
     "from": [                             // several inputs are appended (rounds)
       {"source": "r1", "round": "Round 1", "steps": [
         {"op": "rename", "fields": {"hh_code": "hh_id", "water/q_source": "water_source"}},
         {"op": "recode", "field": "water_source", "map": {"borehole_pump": "borehole"}}
       ]},
       {"source": "r2", "round": "Round 2"}
     ],
     "steps": [
       {"op": "normalize", "fields": ["hh_id"], "trim": true, "case": "upper", "remove": " -"},
       {"op": "dedupe", "by": ["hh_id", "_round"], "keep": "latest"},
       {"op": "lookup", "dataset": "registry", "as": "reg",
        "on": [{"field": "hh_id", "other": "household_id"}],
        "fields": ["district", "target_group"], "keep": "all", "duplicates": "refuse"},
       {"op": "rollup", "dataset": "members", "as": "m",
        "on": [{"field": "_row", "other": "_parent"}],
        "measures": [{"id": "size", "op": "count"},
                     {"id": "under5", "op": "count", "where": [{"field": "age", "op": "lt", "value": 5}]}]}
     ],
     "calculated": [{"id": "dep", "kind": "ratio", "fields": ["m:under5", "m:size"], "percent": true}]}
  ],
  "filters": [{"id": "f1", "field": "reg:district", "kind": "select",
               "also": {"members": "hh:reg:district"}}],
  "pages": [{"id": "p1", "rows": [{"widgets": [
    {"id": "w1", "type": "bar", "field": "water_source", "by": "_round"},
    {"id": "w2", "type": "histogram", "dataset": "members", "field": "age"}
  ]}]}]
}
```

### Field names

- A dataset's fields keep their source names (xpaths) after its renames.
- **Fields brought in by `lookup` or `rollup` are prefixed with their `as` and a colon** (`reg:district`, `m:size`), like the existing `calc:` prefix. `calc` and names starting with `_` are reserved as `as` values.
- Every dataset has the metadata it can carry, plus:
  - `_source`: the input's alias;
  - `_round`: a select_one of the inputs' `round` labels, in order (only when appending);
  - `_row`: `<alias>:<_id>`, unique across sources;
  - for repeat inputs, `_parent` (the parent's `_row`) and `_index` (1-based).

  ⚠ Check whether Kobo's `_id` is unique across projects on one server (KB §5.4 says "per-server"). `_row` doesn't depend on it.

### Steps

Steps run in order: an input's own steps first, then the append, then the dataset's steps, then its `calculated`. A field reference in a step means the name at that point, after earlier renames.

| Op | Shape | What it does to the form |
|---|---|---|
| `rename` | `{fields: {old: new}}` | Moves the question to its new name. Labels and choices go with it. |
| `keep` / `drop` | `{fields: [...]}` | Removes questions. A dataset that drops personal fields early can never expose them. |
| `recode` | `{field, map: {old: new}, labels?: {new: label}, other: "keep" \| "missing" \| <value>}` | Rewrites choice names; for select_multiple, each name. The choices become the mapped set, in form order, with `labels` overriding. |
| `choices` | `{field, order: [...], labels?: {...}}` | Sets the merged choice list's order and labels after recodes and appends. |
| `cast` | `{field, to: "number" \| "date" \| "text" \| "select_one", format?: "dd/mm/yyyy"}` | Changes the kind. Values that don't parse become no answer and are counted in the report. `select_one` takes its choices from the values that occur. |
| `set` | `{field, value, label?}` | A constant, e.g. a site name for a whole table. |
| `coalesce` | `{field, from: [a, b, …]}` | The first answered value, e.g. an id question that moved between rounds. |
| `normalize` | `{fields, trim?, case?: "upper" \| "lower", collapse_spaces?, remove?: "<characters>", strip_leading_zeros?}` | Cleans text: ids above all, so `hh-0012 ` matches `HH0012`. |
| `where` | `{conditions: [...]}` | Keeps the rows that match (existing `Condition`s), e.g. drops test submissions. |
| `dedupe` | `{by: [...], keep: "first" \| "last" \| "latest" \| "earliest", order?: field}` | One row per key. `latest` and `earliest` go by `order`, which defaults to `_submission_time`. |
| `lookup` | `{dataset, as, on: [{field, other}], fields: [...], keep, duplicates}` | Many-to-one. Each row gets the named fields of the one matching row of an earlier dataset, prefixed. `on` may have several pairs (a composite key). |
| `rollup` | `{dataset, as, on, measures: [{id, op, field?, where?}]}` | One-to-many. Per row, an aggregate of its matching rows in an earlier dataset. Ops: `count`, `sum`, `mean`, `min`, `max`, `distinct`, `any` and `all` (with `where`), `latest` (a field's value on the latest row). Numbers, except `latest`, which keeps the field's kind. |

**Append** of several inputs:
- A field missing from some inputs is no answer for their rows. The report lists such fields per input, because one usually means a missed rename.
- A field whose kind differs between inputs is a problem until a `cast` or `rename` resolves it.
- Choices are merged in order: the first input's, then each new one. A label comes from the first input that has one.
- Languages are merged by name, and a label missing in one language falls back as spec texts do today.

**Calculated fields** (`calc.py`) run per dataset, after its steps, unchanged. The top-level `calculated` belongs to the implicit `main` dataset.

**Widgets, filters and cross-filtering:**
- Every widget can take `dataset` (default `spec.dataset`). Its fields are checked against that dataset's form.
- A filter applies to its own `dataset`, and to the datasets in `also` (a map of dataset → field). A widget on a dataset the filter doesn't reach says so in its Details tab ("Not filtered by District").
  - Filters are explicit, not matched by name: a lookup table's `region` may not mean the survey's `region`. The agent fills in `also` when it builds the datasets.
- A cross-filter pick applies to widgets on the same dataset. Propagating it through lookups is "Later".
- `base` applies to the default dataset; datasets filter their own rows with `where` steps.

### The data report

Every dataset has a report, computed with its rows and cached with them. The owner sees it in the admin page, and the agent gets it from `preview_dataset` and `get_dashboard`:
- rows per input; rows dropped by `where`; rows removed by `dedupe`;
- per lookup and rollup: matched and unmatched counts, the share matched, duplicate keys on the other side, and up to 20 sample unmatched keys;
- per recode: values the map didn't cover, the 20 most common, with counts;
- per cast: values that didn't parse, with counts and samples;
- per append: fields missing from some inputs, and kind conflicts.

Samples go only to the owner's admin page and the owner's own tools, never to viewer payloads. The checks that are about the spec, not the data (unknown fields, wrong kinds, a lookup of a dataset defined later, an unknown source alias) are `problems`, as today.

### Computation and caching

`datasets.py` builds a dataset from its inputs' rows and forms:
- Each step is a pass over rows, or a hash join for `lookup` and `rollup`. The forms are built alongside.
- **Rows are cached per (dataset definition digest, the versions of every input).** Those versions are each project's `data_version` and each table's version, recursively through the datasets used. The shared per-project row cache is never changed, as with `_calculated` now.
- The payload cache key carries every source's version, recursively. The page payload's `data_version` stays the sum of the projects' versions, as built in step 1.
- **Limits:** 10 sources and 10 datasets per dashboard, 300,000 input rows and 200,000 rows per dataset. A spec over a limit is refused with a clear message.
  - ⚠ Measure memory on the staging instance size. `ROW_SETS` (8) may need to become a budget in rows rather than a count of sets.

### Live updates

- A stream subscribes to every project and table its dashboard uses.
- A table upload notifies `dash_updates` as `table:<id>:<version>`, alongside the projects' `<project_id>:<data_version>:<status>`.
- Open pages refetch on any of them, as today.

## Uploaded tables

- **Formats:** CSV and TSV, with the separator sniffed (`,`, `;` or tab). Kobo's own CSV exports use `;` (KB §7.1), so an export from another Kobo server can be uploaded too. Encoding: UTF-8, BOM or not; anything else is refused with "save it as CSV UTF-8". XLSX is "Later" (openpyxl, with a zip-bomb guard).
- **Limits:** 10 MB, 50,000 rows and 200 columns per table.
- **Headers:**
  - a header row is required, and duplicate headers are refused;
  - column names become safe ids (`Household ID` → `household_id`), and the header is kept as the label.
- **Column kinds** are inferred, and the owner confirms them on the upload page:
  - `number` if every value parses;
  - `date` if every value is ISO or fits one declared format;
  - `select_one` if a column has at most 50 distinct values and they repeat;
  - `text` otherwise.

  Choice labels can be added (`set_table_columns`, or the upload page).
- **Versions:** a new upload replaces the rows in one transaction and bumps the version. Dashboards using the table update live. The rows are never edited in place.
- **Deleting** a table is refused while a dashboard's sources include it, and the refusal lists those dashboards.
- **Small tables from the agent:** `put_dashboard_table(key, columns, rows)` takes at most 5,000 rows and 1 MB. Its description says the rows pass through the chat, and points to the admin upload for files with personal data.

## Exposure

The rules carry over (dashboards-plan, "Data exposure"):
- the API serves only the fields widgets reference;
- the "shown as written" list now names each field with its dataset and source.

New flags:
- **join keys** shown in a table (ids are personal data more often than not);
- **any field from an uploaded table** shown as written;
- a `latest` rollup of free text.

`rollup`'s numbers are aggregates and aren't flagged.

## MCP tools (kobo-mcp)

New tools, all owner-only, each carrying a fresh assertion as the existing dashboard tools do:

| Tool | What it does |
|---|---|
| `add_dashboard_source(dashboard, project? \| table?, alias, dry_run=True)` | The owner-or-manager check and the view-only share, then the kobo-dash call (see "Sources"). |
| `remove_dashboard_source(dashboard, alias, dry_run=True)` | Lists the widgets and datasets it would break, then removes it. |
| `describe_dashboard_sources(dashboard, aliases?)` | Each source's fields (name, label, kind, choices, % answered), and the two aids below. |
| `preview_dataset(dashboard, dataset)` | Builds an unsaved dataset definition and returns its fields, row count, report and problems. Nothing is saved. |
| `put_dashboard_table(key, columns, rows)`, `set_table_columns(key, columns)` | Small agent-written tables, and column kinds and labels for any table. |
| `update_dashboard` (existing) | `set` takes `datasets` and `dataset`; widgets and filters take `dataset` and `also`. |

**The two aids, computed by kobo-dash in plain code, not by a model:**
- **Field alignment** between sources:
  - pairs matched by the same name, then by the same label (normalised, in any shared language), then by choice lists that mostly overlap;
  - each pair comes with its reason, and with the choice codes that differ.
- **Key candidates:**
  - fields at least 99% distinct and 95% answered;
  - for pairs across sources, the share of one side's values found in the other's, after a default `normalize` (trim, upper case, no spaces or dashes).

The agent makes the decisions, and the user confirms them.

**How the agent is told to work** (SPEC_HELP and a `combine_projects` prompt):
1. Read `describe_dashboard_sources`.
2. Tell the user, in plain words, which questions look the same, which codes differ and which field links the projects. Ask about anything ambiguous, and never guess a key.
3. Build the datasets and check them with `preview_dataset`. Repeat until the report is clean, or until what is left has been explained to the user, e.g. "212 members (14%) have no household in round 1. Here are 5 of their ids."
4. Save with `update_dashboard`, then add or retarget widgets: a bar `by: "_round"` for round comparisons, and widgets on the members dataset.

`create_dashboard` stays single-project. More projects are an `add_dashboard_source` away, and the generator learns about datasets in step 5.

## Data model

- **`dashboard_sources(id, dashboard_id, alias, project_id, position, created_at)`** (built in step 1; step 4 adds `table_id`, with `project_id` then optional):
  - unique `(dashboard_id, alias)`;
  - from step 4, a check that exactly one of `project_id` and `table_id` is set.
- **`projects`:** unique on `(server, asset_uid, owner_id)` instead of `(server, asset_uid)` (see "Managed projects"); a new status `not_manager`, and `not_manager_since`.

  The step 1 migration backfills alias `main` from `dashboards.project_id`, then drops `dashboards.project_id` and `asset_uid`, so there is one place that says what a dashboard reads.
- **`tables(id, owner_id, key, name, columns jsonb, version, row_count, created_at, updated_at)`**, unique `(owner_id, key)`. `columns` holds the id, label, kind and choices of each.
- **`table_rows(table_id, n, data jsonb)`**, primary key `(table_id, n)`. It is replaced whole on each upload.
- **Code that changes to read sources:**
  - `poller.interval` and the worker's "who uses this project";
  - `settings.py`'s delete, which keeps a project's cache while another dashboard's sources use it;
  - `live.py`'s per-stream subscriptions;
  - `dashboards.describe`, and the admin cards' "Project …" line.

## Build order

One step per session, branch per step, here and in kobo-mcp where noted. Each step ends when its acceptance criteria pass.

1. **Sources** (branch `sources`; `dash-sources` in kobo-mcp).
   - Migration: `dashboard_sources`, the backfill, dropping the old columns, and the new `projects` key. Every reader of `project_id` moves to sources (see "Data model").
   - `POST`/`DELETE /api/dashboards/{slug}/sources`.
   - kobo-mcp `add_dashboard_source` and `remove_dashboard_source`, with the owner-or-manager check; `create_dashboard` takes the same check.
   - Managed projects: the poller's per-run check, `not_manager` and its 7-day purge.
   - The admin settings page gets a Sources card.
   - *Done when:*
     - every existing test passes unchanged;
     - a dashboard with two projects polls both, and a new submission in either reaches an open tab;
     - deleting it keeps a cache another dashboard uses;
     - live on kf, `add_dashboard_source` shares a second throwaway project and the poller reads it;
     - live on kf, with a second test account that only holds `manage_asset` on that project: the account adds it, the poller reads it through that account's own dashboard account, and removing `manage_asset` in Kobo gives `not_manager` on the next poll. That run answers the ⚠ under "Managed projects". kobo-mcp's `scripts/dash_fixture.py` gains `grant-manage` and `revoke-manage`.
2. **Datasets: rounds and cleaning** (branch `datasets`).
   - `datasets.py`: inputs, append with `_round`, `_source` and `_row`, and the steps `rename`, `keep`/`drop`, `recode`, `choices`, `cast`, `set`, `coalesce`, `normalize`, `where` and `dedupe`.
   - The spec's `dataset` key (default `main`) and `dataset` on widgets; the form derivation, problems, the report, per-dataset `calculated`, filters with `also`, and the cache keys.
   - `preview_dataset` in kobo-mcp.
   - *Done when:*
     - `tests/sample_rounds.py`, two rounds worked out by hand (round 2 renames a question, changes a choice code and repeats a household), gives the expected merged counts, a bar by `_round`, and a report naming the uncovered code and the missing field;
     - old specs produce identical payloads (a test over `tests/sample.py` and `sample2.py`).
3. **Joins and repeats** (branch `joins`).
   - `lookup` and `rollup` with `keep` and `duplicates`, and repeat inputs with `_parent` and `_index`.
   - `check()` stops refusing repeat fields that are read through a repeat dataset.
   - The join report.
   - *Done when:*
     - `tests/sample_households.py` (households, a members repeat and a messy registry list, all worked out by hand) gives the expected household sizes, under-5 counts and matched shares, and a refused duplicate key;
     - a live test joins two throwaway kf projects on an id typed differently in each. kobo-mcp's `scripts/dash_fixture.py` gains a repeat and a second project.
4. **Uploaded tables** (branch `tables`).
   - `tables` and `table_rows`, and the admin upload page: sniffing, typing, confirming kinds, replacing, and deleting behind the refusal.
   - Tables as sources, and their live updates.
   - kobo-mcp `put_dashboard_table` and `set_table_columns`.
   - The exposure flags.
   - *Done when:*
     - a semicolon CSV export, a BOM'd UTF-8 file and a cp1252 file (refused) each behave as described;
     - replacing a table updates an open tab;
     - a targets table written by the agent joins a choropleth's districts.
5. **The agent's aids and the generator** (kobo-mcp `dash-datasets`).
   - `describe_dashboard_sources` with field alignment and key candidates.
   - SPEC_HELP's datasets reference and the `combine_projects` prompt.
   - The generator's round comparison layout when sources are appended.
   - The homepage's tool list.
   - *Done when,* in one chat on kf: "add my round 2 project to this dashboard, merge it with round 1, and link it to this beneficiary list" ends with a working dashboard. On the way, the agent asks about one ambiguous field and reports the unmatched ids before saving.
6. **Editor and docs** (branch `datasets-editor`).
   - The editor's dataset picker per widget, with field pickers for that dataset.
   - A Data panel: datasets with their reports, and steps edited as JSON under "Advanced". A visual step builder is "Later".
   - The admin page's data report.
   - The homepage's "Combining projects" section.
   - *Done when:* a browser test switches a widget to another dataset, edits a recode, and sees the bar and the report change.

## Later

- Cross-filter picks that follow lookups (a pick on a household's district filters the members' widgets).
- XLSX uploads. A table from an https CSV link, polled like a project (a Google Sheet published as CSV).
- `unpivot`, for wide forms that repeat a block as `q1_m1, q1_m2, …` instead of using a repeat.
- A "change between rounds" KPI (round 2 minus round 1, per key or overall).
- A visual step builder in the editor.
- **An expression kind,** if the typed steps leave real gaps (user's decision, 2026-10-19: later, if needed): a small arithmetic and text expression (`concat`, `if`) as a calculated kind, parsed and never `eval`ed.
- Sources on two servers (kf and eu): this needs one owner identity across servers (user's decision, 2026-10-19: one server for now).
- Projects shared with the owner at less than `manage_asset`. Those owners can't share a project with their dashboard account themselves.

## Open questions

Resolved 2026-10-19:
- colleagues' projects: yes, when the owner holds `manage_asset` (see "Managed projects");
- one server per dashboard;
- an expression kind: later, if needed;
- agent-written tables: up to 5,000 rows through MCP;
- tables: an owner library;
- a former manager's cached rows: deleted after 7 days in `not_manager` (judgement call, 2026-10-19). They stop being served at once, and re-adding the project polls it again.

None are open.
