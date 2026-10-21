# kobo-dash

Live dashboards from KoboToolbox projects, at `dash.kobolabs.dev`. Owners design them
through the [kobo-mcp](../kobo-mcp) connector; the poller keeps them up to date from Kobo,
and open browsers update by themselves. The design and build order are in
[`plans/dashboards-plan.md`](plans/dashboards-plan.md).

Built so far:
- **Step 1:** owner sign-in through kobo-mcp, the owner API that kobo-mcp's tools will call,
  and a minimal admin page.
- **Step 2:** the poller worker (`worker.py`, `poller.py`), the submission cache, owners'
  dashboard accounts stored encrypted (`credentials.py`, `crypto.py`), and in the admin
  page each dashboard's data status, "Refresh now" and Kobo access.
- **Step 3:** the dashboard spec (`spec.py`), the engine that turns cached rows into widget
  payloads (`engine.py`, `views.py`), and the owner API to save a spec and preview pages.
- **Step 4:** the viewer (`frontend/`, React + Vite, built into `src/kobo_dash/viewer/`),
  public and password access (`access.py`, `viewer.py`), and live updates over
  Server-Sent Events (`live.py`). `examples/sports-survey.json` rebuilds the call's
  dashboard on `tests/sample.py`'s form.
- **Step 5:** the owner's settings page (`settings.py`): refresh, presentation, approved-only,
  what's shown as written, indexing and embedding, a new link, a logo, history and delete.
- **Step 6:** ordinal scales, Likert matrices, rankings, point maps, choropleths from uploaded
  boundary layers (`boundaries.py`), and sandboxed custom HTML frames.
- **Step 7:** the API kobo-mcp's dashboard tools call (`/api/me`, revisions, delete); the
  tools themselves are in kobo-mcp (`tools/dashboards.py`).
- **After the steps:** the homepage at `/` (user docs, styled as kobo-mcp's);
  OpenStreetMap basemaps under maps; a restyled admin; and the
  owner's layout editor at `/admin/d/{slug}/layout` (`editor.py`, `frontend/src/editor/`),
  a second Vite entry that previews an unsaved draft with the viewer's own widgets.
  Then calculated fields (`calc.py`), tiles and KPI targets; offline geocoding to areas
  (`geo.py`) and cross-filtering; house styles (`house.json`, `house.py`,
  [`plans/themes-plan.md`](plans/themes-plan.md)); and custom tooltips. A chart's
  `tooltip` picks its rows and adds values worked out per mark, such as the average age
  of those who chose an answer (`engine.tips`, `frontend/src/tips.ts`,
  [`plans/tooltips-plan.md`](plans/tooltips-plan.md)).
- **Several sources** ([`plans/datasets-plan.md`](plans/datasets-plan.md), all 6 steps
  done): a dashboard reads several projects (`dashboard_sources`), owned or managed in
  Kobo; each poll checks the role (`poller.may_read`). Datasets (`datasets.py`) append
  them as rounds and clean them in typed steps (rename, recode, cast, dedupe, …), read
  repeat groups as their own rows, and join datasets (`lookup`, `rollup`), with a data
  report for the owner. Owners upload CSV tables to a library (`tables.py`,
  `tables_admin.py`, `/admin/tables/…`), which dashboards read like projects.
  `describe.py` tells the owner's agent how sources' fields line up and which ids could
  link them, before it builds datasets. The editor picks a widget's dataset and shows
  each dataset's report in its Data panel, as the settings page does.
- **Desk research and narratives** ([`plans/secondary-evidence-plan.md`](plans/secondary-evidence-plan.md),
  steps 1–6 built; the acceptance chat in Claude Desktop is still to do): the owner's agent
  researches with its own tools and saves sources and findings to an evidence library
  (`evidence.py`, `/api/evidence`, `/admin/evidence`), where every figure in a claim must
  be a figure in its verbatim quote. `narrative` widgets (`narrative.py`) fill the
  survey's numbers from placeholders over live data and cite findings, checked in code;
  they are drafts until published (`publishing.py`), and flagged for review when their
  numbers move. `reference` markers put a source's figure beside a KPI, bar, tile or map
  area, and a `references` block lists the page's sources.

## Develop

```sh
uv sync
docker compose up -d db          # Postgres 17 on 127.0.0.1:5433
uv run alembic upgrade head
uv run pytest                    # creates and uses the kobo_dash_test database
uv run ruff check && uv run ruff format --check
```

Run it with kobo-mcp locally (two terminals; ports are examples):

```sh
# kobo-mcp: OAUTH_KEYS, DASH_SIGNING_KEY, DASH_URL=http://127.0.0.1:8101,
#           PUBLIC_URL=http://127.0.0.1:8100, PORT=8100
PYTHONPATH=src uv run python -m kobo_mcp http
# kobo-dash: DASH_PUBLIC_KEY, SECRET_KEY, PUBLIC_URL=http://127.0.0.1:8101,
#            MCP_URL=http://127.0.0.1:8100, PORT=8101
PYTHONPATH=src uv run python -m kobo_dash
```

Then open `http://127.0.0.1:8101/admin`, or run `scripts/smoke_signin.py` (see its
docstring) to drive the sign-in with a test token. The poller is a third process:
`PYTHONPATH=src uv run python -m kobo_dash.worker` (it needs `DATABASE_URL` and `CRED_KEYS`).

The viewer: `cd frontend && npm ci && npm run build` (the Docker image does this itself).
`npm run dev` serves it with hot reload against a kobo-dash on :8101. Browser test
(Chromium, against a real server; `uv run playwright install chromium` once):

```sh
uv run pytest -m browser     # screenshots land in /tmp/kobo-dash-shots
```

Live test (kf, makes and deletes a throwaway project through kobo-mcp's
`scripts/dash_fixture.py`):

```sh
set -a; source ../kobo-mcp/.dev.vars; set +a
uv run pytest -m live
```

## Several sources: datasets, joins and tables

A dashboard can read several sources and combine them; owners' docs are on the homepage
(`/#combining`), and the design, with what changed while building, is in
[`plans/datasets-plan.md`](plans/datasets-plan.md).

- **Sources** (`dashboard_sources`, `dashboards.py`): Kobo projects the owner owns or
  manages (`manage_asset`), and tables from the owner's library. The first project is
  `main`. A project row is per (server, asset, dashboard owner), read through that
  owner's dashboard account; each poll checks the role (`poller.may_read`) and moves a
  former manager's project to `not_manager` (data withdrawn, cache deleted after 7 days).
- **Datasets** (`spec.datasets`, `datasets.py`): typed pipelines from sources to one
  `(Form, rows)` pair each, so `engine.py` is unchanged. Inputs (a source, or a repeat
  group of one) are appended as rounds (`_round`, `_source`, `_row`); steps are rename,
  keep/drop, recode, choices, cast, set, coalesce, normalize, where, dedupe, lookup and
  rollup; then calculated fields. One code path builds rows and forms, or forms alone
  for `check()`. Every run makes a data report (`report_lines` turns it into sentences)
  for the owner only. Without `datasets`, `main` is the first project's rows as they
  were, and payloads are byte-identical to before.
- **Views** (`views.data`): each dataset the spec uses is built after what it reads,
  cached by its definition and the versions of its inputs, with its form per language.
  Widgets, filters (`dataset`, `also`) and cross-filter picks read their own dataset.
  A page's `data_version` is the sum of its projects' and tables' versions.
- **Tables** (`tables.py`, `tables_admin.py`): CSV/TSV uploads at `/admin/tables`, kinds
  inferred and editable, rows stored as written and read typed, a version per upload
  (`dash_updates` carries `table:<id>:<version>`, so open pages refetch).
- **The agent's aids** (`describe.py`): fields side by side, ambiguous matches, key
  candidates and links between sources, in plain code.
- **API for kobo-mcp:** `POST`/`DELETE /api/dashboards/{slug}/sources[/{alias}]`,
  `GET /api/dashboards/{slug}/sources` (the description), `POST
  …/datasets/preview`, `GET`/`PUT /api/tables/{key}`, `PATCH /api/tables/{key}/columns`.
  The tools are in kobo-mcp's `tools/dashboards.py` (`add_dashboard_source`,
  `preview_dataset`, `describe_dashboard_sources`, `put_dashboard_table`, …) with the
  `combine_projects` prompt.
- **Editor:** a widget's Dataset choice and the Data panel (`frontend/src/editor/`); the
  settings page has a Data card.
- **Tests:** hand-computed fixtures in `tests/sample_rounds.py` (two rounds) and
  `tests/sample_households.py` (households, members, a registry); `test_sources.py`,
  `test_datasets.py`, `test_joins.py`, `test_tables.py`, `test_describe.py`; browser tests
  for rounds, tables and the editor; live tests `test_live_sources.py` and
  `test_live_joins.py` (kobo-mcp's `scripts/dash_fixture.py setup-linked`). From a
  worktree, point the live tests at another kobo-mcp checkout with `KOBO_MCP_DIR`.
- **Homepage screenshots:** `HOME_SHOTS=1 uv run pytest -m browser
  tests/browser/test_home_browser.py` retakes them all, including the "Combining
  projects" ones (`rounds.jpg`, `datasets.jpg`, `data-report.jpg`, `table.jpg`).

## Desk research and narratives

The owner's agent does the research and the writing with its own tools and model;
kobo-dash stores what it hands over, checks it in code, and shows it. Owners' docs are on
the homepage (`/#narratives`); the design, with what changed while building each step,
is in [`plans/secondary-evidence-plan.md`](plans/secondary-evidence-plan.md).

- **Evidence library** (`evidence.py`, `evidence_sources`, `evidence_findings`): per
  owner. Every figure in a finding's claim, in each language, must be a figure in its
  verbatim quote (`figures` reads separators and scale words: "4,1 millones" = "4.1
  million"); saves are all or nothing, with each problem named by record. Records cited
  by a published text can't be archived or deleted. Admin page: `/admin/evidence`.
- **Narratives** (`narrative.py`, the `narrative` widget; kinds primary, secondary,
  synthesis and assessment, with an optional verdict): placeholders are typed paths into
  widget payloads (`{{w.pct:x}}`, `{{w.top1.label}}`, `{{w.group:g.n}}`,
  `{{w.area:c.pct}}`, `{{v.<id>}}` for the text's own typed values), computed over `base`
  on each widget's dataset, never the viewer's filters. `check` covers paths and
  languages, `check_evidence` citations and every written number (it must be a cited
  finding's, in the same sentence). Problems join `views.check`'s in
  `views.spec_problems`.
- **Reference markers** (`reference` on kpi, bar, tiles and choropleth) and the
  `references` block: a cited finding's figure beside ours, like with like, numbered
  with the page's citations (`views._cite`).
- **Publishing** (`publishing.py`, `narrative_publications`, `narrative_citations`):
  drafts appear only in the owner's views (`views.page(owner_view=True)`); a publication
  points at the spec revision it came from, so viewers see that text with today's
  numbers until it's published again or withdrawn. kobo-mcp's `publish_narrative` sits
  behind its confirmation gate, and the API needs a `publish` claim for the dashboard and
  the previewed revision.
- **Drift** (`narrative.drift`, `views.review`): a published text needs review when a
  share moves 5 points, another number 20% (`DRIFT_PCT_POINTS`, `DRIFT_RELATIVE`), a
  label changes, or a cited finding is edited; computed with the page, not by the
  poller. Viewers see when it was written, or nothing with `hide_stale_narratives`.
- **API for kobo-mcp:** `GET`/`PUT /api/evidence`, `POST /api/evidence/archive`,
  `GET /api/dashboards/{slug}/narrative-context`, `GET …/narratives`,
  `POST …/narratives/publish` and `…/withdraw`. The tools are in kobo-mcp's
  `tools/evidence.py` and `tools/dashboards.py`, with the `desk_review` prompt.
- **Tests:** `test_evidence.py`, `test_narrative.py` (placeholder values worked out by
  hand on `tests/sample.py`), `test_publishing.py`, `test_drift.py`,
  `test_triangulation.py`; browser tests `test_narrative_browser.py` and
  `test_triangulation_browser.py`; live `tests/live/test_live_drift.py`. kobo-mcp's
  `scripts/verify_desk_review.py` runs the whole flow live through the tools.
- **Homepage screenshots:** `HOME_SHOTS=1 uv run pytest -m browser
  tests/browser/test_home_browser.py` retakes `narratives.jpg` and `evidence.jpg` with
  the rest.

## How owners are identified

kobo-dash never receives an owner's own Kobo token. kobo-mcp signs short-lived Ed25519
assertions (kobo-mcp `auth/sso.py`), and kobo-dash checks them with `DASH_PUBLIC_KEY`
(`assertions.py`):

- **Browser sign-in:** `/auth/login` → kobo-mcp `/sso/authorize` → kobo-mcp's `/login` page
  → `/auth/callback`, where the code and PKCE verifier are exchanged at kobo-mcp
  `/sso/token` for a `login` assertion.
- **API:** each call from kobo-mcp's tools carries a fresh `api` assertion as a Bearer
  token. Creating a dashboard, or adding a project to one, also needs an `asset` claim,
  set by kobo-mcp once it has checked that the caller owns or manages the project.

Each assertion works once (`used_assertions`), lives 60 s, and must be for kf or eu.

## Maps and tiles

Point maps (and choropleths that ask for it) draw OpenStreetMap tiles underneath:
`TILE_URL`, `TILE_ATTRIBUTION`, `TILE_ATTRIBUTION_URL` and `TILE_MAX_ZOOM` in
`config.py`; an empty `TILE_URL` turns basemaps off. Viewers' browsers fetch the tiles
from that host directly, sending only this site's origin as the Referer. OSM's tile
policy discourages heavy traffic, so a busy production deployment should switch to a
tile provider meant for it (or self-hosted tiles) through the same settings.

## Deploying steps 3–7

Merging into `main` deploys web, the poller and the pre-deploy migrations (`0003`–`0006`)
with no new secrets. The web service's spec gained `CLIENT_IP_HEADER=do-connecting-ip`
(step 4); add it to the live app (console, or merge it into `doctl apps spec get`). The
viewer is built inside the Docker image. kobo-mcp's dashboard tools need its branch
`dashboards-step-7` on staging; they appear once `DASH_URL` and `DASH_SIGNING_KEY` are set
there (they already are).

## Deploying several sources

Merging into `main` deploys it. The pre-deploy job runs migrations `0007` (sources;
`dashboards.project_id` and `asset_uid` go) and `0008` (tables). No new secrets. Deploy
kobo-dash before kobo-mcp: today's kobo-mcp keeps working against the new kobo-dash,
whose summaries still carry `asset_uid`, while kobo-mcp's new tools need its new routes.

## Deploying desk research and narratives

Merging into `main` deploys it. The pre-deploy job runs migrations `0009` (the evidence
library) and `0010` (narrative publications). No new secrets; `DRIFT_PCT_POINTS` (5) and
`DRIFT_RELATIVE` (0.2) are optional. Deploy kobo-dash before kobo-mcp: kobo-mcp's
evidence and narrative tools need the new routes, and nothing old changes.

## Deploy (staging)

`.do/staging.yaml` creates the DO app with a dev Postgres and a pre-deploy migration job.
Before the first deploy:

1. Create the GitHub repo `joshuaberetta/kobo-dash` and push `main`.
2. `doctl apps create --spec .do/staging.yaml`, then set `SECRET_KEY` and `DASH_PUBLIC_KEY`
   in the console, and `CRED_KEYS` on both web and poller (one value, step 2).
3. On kobo-mcp staging, set `DASH_URL=https://staging.dash.kobolabs.dev` and the matching
   `DASH_SIGNING_KEY` (SECRET), and deploy the `dashboards-step-1` branch there.
