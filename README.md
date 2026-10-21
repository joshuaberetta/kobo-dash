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

## How owners are identified

kobo-dash never receives an owner's own Kobo token. kobo-mcp signs short-lived Ed25519
assertions (kobo-mcp `auth/sso.py`), and kobo-dash checks them with `DASH_PUBLIC_KEY`
(`assertions.py`):

- **Browser sign-in:** `/auth/login` → kobo-mcp `/sso/authorize` → kobo-mcp's `/login` page
  → `/auth/callback`, where the code and PKCE verifier are exchanged at kobo-mcp
  `/sso/token` for a `login` assertion.
- **API:** each call from kobo-mcp's tools carries a fresh `api` assertion as a Bearer
  token. Creating a dashboard also needs an `asset` claim, set by kobo-mcp once it has
  checked that the caller owns the project.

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

## Deploy (staging)

`.do/staging.yaml` creates the DO app with a dev Postgres and a pre-deploy migration job.
Before the first deploy:

1. Create the GitHub repo `joshuaberetta/kobo-dash` and push `main`.
2. `doctl apps create --spec .do/staging.yaml`, then set `SECRET_KEY` and `DASH_PUBLIC_KEY`
   in the console, and `CRED_KEYS` on both web and poller (one value, step 2).
3. On kobo-mcp staging, set `DASH_URL=https://staging.dash.kobolabs.dev` and the matching
   `DASH_SIGNING_KEY` (SECRET), and deploy the `dashboards-step-1` branch there.
