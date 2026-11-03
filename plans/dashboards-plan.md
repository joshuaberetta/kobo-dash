# Live dashboards from Kobo projects — Plan

Status: **all build steps (0–7) done** (2026-10-19), plus the map basemap and the layout editor with a restyled admin (2026-10-19). What's left is under "Later" and "Open questions"; deploying steps 3–7 to staging is a merge away (see the README). This file lives in `kobo-dash`; kobo-mcp's `plans/dashboards-plan.md` points here. kobo-mcp holds the sign-in routes (`auth/sso.py`), the step 0 script (`scripts/verify_dash.py`) and, in step 7, the MCP tools. Section numbers such as §5.1 refer to kobo-mcp's `docs/kobo-api-knowledge-base.md`.

Progress:
- **Step 0: done** (2026-10-18). See the step's entry under "Build order".
- **Step 1: done** (2026-10-18), on branch `step-1` here and `dashboards-step-1` in kobo-mcp.
  - kobo-mcp `auth/sso.py`: `/sso/authorize` and `/sso/token` reuse the `/login` page with PKCE and return a 60-second Ed25519-signed assertion `{iss, aud, sub, srv, usr, pur, iat, exp, jti}`. The provider refuses these codes at `/token`, and `/sso/token` refuses MCP codes. `assertion(creds, "api", asset=…)` is ready for the step 7 tools. 12 unit tests.
  - kobo-dash:
    - Starlette, async SQLAlchemy on Postgres 17, Alembic (`0001`: owners, dashboards, used assertions);
    - `assertions.py`: signature, issuer, audience, purpose, lifetime, kf/eu only, and single use through `used_assertions`;
    - `login.py`: sign-in via kobo-mcp, a 12 h session cookie;
    - `api.py`: `POST /api/dashboards`, which needs an `asset` claim for that project, and `GET /api/dashboards`;
    - `admin.py`: a minimal `/admin` listing;
    - Dockerfile, `.do/staging.yaml` with a pre-deploy migrate job. 31 tests.
  - **Acceptance, run locally rather than on staging** (staging needs the DO app, its secrets and DNS: see the README):
    - `scripts/smoke_signin.py` signed in end to end against real kf, through a local kobo-mcp;
    - an assertion from kobo-mcp's `assertion()` created an offline dashboard for a project the account owns;
    - a replayed assertion got 401.
  - **Changed from the design while building:**
    - **Custom routes, not the SDK provider.** The SDK's token endpoint couldn't return the assertion, so the sign-in is two custom routes on kobo-mcp, as the fallback in "Owner identity" allowed.
    - **Owners are identified by server and username, not user uid:** `/me/` gives the username directly, and Kobo usernames don't change.
    - **No client secret.** kobo-dash proves the exchange with PKCE alone, and the assertion is signed, so kobo-mcp and kobo-dash share no secret. kobo-dash has only the public key.
  - **Staging, 2026-10-18:** kobo-dash-staging is live at `staging.dash.kobolabs.dev`, with kobo-mcp staging's `/sso` routes; the user signed in through the browser.
- **Step 2: done** (2026-10-18), on branch `step-2` here and `dashboards-step-2` in kobo-mcp.
  - `kobo.py`: a read-only client with retries, `next` paging, a host guard (no `next` or redirect to another host) and errors that never carry the token.
  - `poller.py`: one poll, as under "Polling".
  - `worker.py`: claims due projects with `FOR UPDATE SKIP LOCKED` and a 15-minute lease, so more than one worker is safe.
  - `crypto.py` and `credentials.py`: the owner's dashboard account. It is checked with `/me/`, the owner's own account is refused, and the token is AES-GCM encrypted under `CRED_KEYS`, bound to owner, server and username.
  - Admin page: the Kobo access form (add, replace, remove), each dashboard's data status and "Refresh now", with CSRF tokens on the forms.
  - API: `GET /api/dashboards/{slug}` (with a `data` status block) and `POST /api/dashboards/{slug}/refresh` (202, or 429 within a minute).
  - Migration `0002`: projects, form versions, submissions, poll runs, credentials, and `dashboards.project_id`.
  - `.do/staging.yaml` gains the `poller` worker and `CRED_KEYS`.
  - Tests: 72 unit tests against an in-memory fake of Kobo's `/data/` (`tests/fake_kobo.py`), plus `tests/live/test_live_poll.py`.
  - **Acceptance: the live test passed on kf, 2026-10-18.** On a throwaway project shared view-only with the dashboard account, an added, an edited and a deleted submission each showed after one poll. Unsharing gave `no_access` with its message, and the cached rows were kept. kobo-mcp's `scripts/dash_fixture.py` makes and deletes the project, since only kobo-mcp can create submissions.
  - **Changed from the design while building:**
    - **Kobo access is built now, not in step 5:** the poller can't run without the dashboard account's token.
    - **Validation changes are refetched,** like edits, not patched in place. The cached JSON then always matches Kobo's.
    - **The reconcile runs on every poll below 5,000 cached rows.** Above that it runs on every 6th poll since the last one, and the first poll of a large project doesn't reconcile.
    - **`no_access` retries every 6 hours,** so a re-share is noticed without the owner doing anything. `token_refused` and `needs_account` wait for the owner to save a token, which makes their projects due at once.
    - **A dashboard poll is triggered by `next_poll_at = now`,** which the worker picks up within `POLL_TICK` (5 s). There is no separate queue.
    - **One project row per (server, asset)** carries the owner. If ownership moves in Kobo, the next `create_dashboard` (checked by kobo-mcp) moves it here too.
- **Step 3: done** (2026-10-18), on branch `step-3` here and `dashboards-step-2` in kobo-mcp.
  - `form.py`: questions from the stored form, trimmed from kobo-mcp's `describe.py`, with labels in any form language and metadata fields.
  - `spec.py`: the schema-1 spec (pydantic, unknown keys refused, unique ids) and `check()` against the form: missing fields, fields inside a repeat, wrong types.
  - `engine.py`: the KPI, bar (with `by`), donut, histogram, timeline, table and text widgets, plus conditions, filters and `min_n`.
  - `views.py`: the caches, `save_spec` (a new revision, and NOTIFY `dash_layout`) and page and table computation.
  - API: `GET`/`PUT /api/dashboards/{slug}/spec`, `GET …/widgets` and `GET …/widgets/{id}/rows`.
  - Migration `0003`: `spec_revisions` and `dashboards.spec_revision_id`.
  - Tests:
    - 115 unit tests, including `tests/sample.py`, a 10-row table whose numbers are worked out by hand;
    - `tests/live/test_live_engine.py`.
  - **Acceptance: passed, 2026-10-18.**
    - The unit tests match the hand-computed numbers.
    - Live on kf, the engine's choice counts and percentages, and the mean, median, min and max, equal kobo-mcp's `summarize_submissions` on the same throwaway project. That tool replaced `get_submission_stats` in the criterion, since it is the one with per-question numbers.
    - kobo-mcp's `scripts/dash_fixture.py` gained `summary` and `add <uid> [sport] [hours]`.
  - **Changed from the design while building:**
    - **Plain Python instead of Polars** (see "Computation").
    - **`base` is a list of conditions, not a Mongo `base_query`.**
    - **Bar `sort` is `count`, `form` or `label`.**
    - **Stacked bars:** with `by`, each category carries `segments` per group, with `pct` as the share of that group's respondents, so grouped and stacked charts read the same payload. There are at most 12 groups.
    - **Fields inside repeats** are refused by `check()` for now, and so are timelines on non-date fields.
    - **A spec that doesn't fit the form is still saved,** with its `problems` listed: a form may change after the spec is written. Only a spec that is invalid in itself is refused (400).
- **Step 4: done** (2026-10-19), on branch `step-4`.
  - **Viewer** (`frontend/`): React + Vite with hand-drawn SVG and HTML charts (no chart library), built into `src/kobo_dash/viewer/` (git-ignored; the Dockerfile builds it in a Node stage).
    - Widgets: KPI tiles, with the first row's lone KPI as the hero figure; bars (single, stacked or grouped by another question); donut; histogram; timeline; a server-paged table; markdown text.
    - Every figure has Chart, Table and Details tabs and Copy-as-TSV. There is a filter row (date presets first), page tabs, a language switch, a light and dark theme, and an "Updated … ago" stamp with a status note when polling is failing.
    - Colours are the dataviz skill's validated categorical palette, run through its validator in both modes. Light slots 3–5 are under 3:1, so the direct labels and the Table view are required, and both exist.
    - Colour slots follow the answer's or group's place in the form, never its rank, so a filter never repaints them. There are at most 8 series, and donuts are for single answers only, with at most 6 segments plus "Other".
  - **Access** (`access.py`, `viewer.py`):
    - `offline`, `public` or `password`; `password` without a password set is served as offline.
    - argon2id hashes, and a signed viewer cookie `{dashboard, password_version}` lasting 7 days. A new password bumps the version and signs everyone out.
    - 10 attempts per IP per dashboard in 10 minutes. `noindex` unless the owner allows indexing (setting `allow_indexing`, public only).
    - A strict CSP (`script-src 'self'`, `connect-src 'self'`, `frame-ancestors 'none'`). An unknown or offline slug is a 404 everywhere.
  - **Live** (`live.py`): one LISTEN connection per web process, with reconnects and a health check every 60 s. It hears `dash_updates` ("project:data_version:status"; the poller now also announces status changes), `dash_layout` and `dash_access`.
    - `GET /api/d/{slug}/events` sends `hello` (the current versions), `data`, `layout`, `status` and `auth`, with a ping every 25 s, under the per-IP and per-instance stream caps.
    - The page refetches only what is on screen and keeps filters, the page, and each table's page, search and sort, showing an "N new rows" pill.
    - A hidden tab only notes changes and refetches once when shown. After 3 failed connects it polls `/version` every 60 s.
  - **Owner controls brought forward from step 5:** in the admin page, `/admin/d/{slug}` sets access and sets or changes the password. For MCP, `PATCH /api/dashboards/{slug}/settings` takes `access` and `refresh_seconds` (0, 5 min, 15 min, 1 h, 6 h or 24 h) and refuses a password.
  - Migration `0004`: `dashboards.password_hash` and `password_version`.
  - **Tests:** 125 unit tests, and `tests/browser/test_viewer_browser.py` (`-m browser`, Chromium via Playwright against a real server subprocess). Screenshots of both themes were checked by eye.
  - **Acceptance: passed, 2026-10-19,** in that browser test:
    - `examples/sports-survey.json` rebuilds the call's dashboard and renders public.
    - With the North filter on and the table on page 2, a new submission arrives and is polled. The hero KPI goes 5 → 6 with no reload, the filter and table page are kept, and the "1 new row" pill shows.
    - A hidden tab stays at 6 through another poll and shows 7 when made visible.
    - Switching to password access sends the open page to the password form by itself; the right password shows the dashboard. A password change signs the viewer out again.
  - **Changed from the design while building:**
    - **Viewer API names:** `GET /api/d/{slug}/page` (a whole page), `…/widgets/{id}/rows`, `…/version` and `…/events`.
    - **No "live updates off" setting yet.** Live updates are always on; the setting can come with step 5's other settings if it's wanted.
    - **"Due now" uses the database's clock** (`func.now()`) everywhere the app schedules a poll, so the app and the worker never disagree about whether something is due.
    - **`CLIENT_IP_HEADER`** (`do-connecting-ip` on DO) is new in the web service's spec.
- **Step 5: done** (2026-10-19), on branch `step-5`. `/admin/d/{slug}` holds every v1 setting; `settings.py` has the logic.
  - **Who can see it:** access, the password, and the link (from step 4). Also "let search engines list it" (public only), up to 10 https origins allowed to embed it (public only, since the password cookie isn't sent in a cross-site frame), and **"Make a new link"**: a new slug, with open viewers of the old one closed. That is how an owner revokes a leaked link.
  - **Updates:** the refresh interval (manual, 5 min, 15 min, 1 h, 6 h, daily) and "Refresh now".
  - **Presentation and data** (saved as a spec revision by "admin", so it can be undone): title, default language (the form's languages), theme (light with OS dark, always light, always dark), accent colour, the minimum group size, and **"Only approved submissions"**, which adds or removes one `base` condition and keeps the others.
  - **Answers shown as written** (`settings.exposure`): table columns, free-text fields in bars, and free-text select filters, whose values become choices. Free text, geopoints and `_submitted_by` are flagged, with a warning when the dashboard is public.
  - **Logo:** PNG, JPEG or WebP (checked by magic bytes, not just the type), at most 200 KB. It is stored on the row and served at `/logo/{slug}/{digest}` to whoever may view the dashboard. It appears in the viewer's header.
  - **History:** the last 20 revisions, with "Restore", which saves the old spec as a new revision.
  - **Delete:** two steps. The first shows what goes, and that Kobo is untouched, and carries a 10-minute token bound to the dashboard and its current revision; the second deletes. The dashboard and its revisions go. The project's cache (submissions, form versions, poll runs) goes too, unless another dashboard uses it. Open viewers are closed.
  - Forms redirect after saving (a flash message in the session), carry the session CSRF token, and run no scripts.
  - Migration `0005`: `dashboards.logo`, `logo_type`, `logo_digest`.
  - **Tests:** 139 unit tests (`tests/test_settings.py` covers each setting, the refusals, restore, the delete token's binding, and keeping a shared cache). The browser test still passes.
  - **Not built:** a "live updates off" switch (nobody needs it yet) and a custom slug. A new random slug covers the leaked-link case without making links guessable.
- **Step 6: done** (2026-10-19), on branch `step-6`.
  - **Ordinal scales:** `bar` with `options.ordinal` (and an optional `order`, low to high) keeps the scale order and shades on the ordinal ramp. The ramp is 5 steps, validated with the dataviz skill's `--ordinal` check in both modes; 7 steps failed its gap check. Scales over 5 levels use one hue and let the order carry the meaning.
  - **New measures:** `ordinal_mean` (mean level, with the nearest level's label), `mode`, and `pct_of_answers` (its denominator is the answers given, not the respondents).
  - **`matrix`** (a Likert block): one 100% bar per question on a shared scale. Ordinal, or `diverging`: red and blue arms of up to 3 validated steps around a neutral gray middle. Labels sit inside a segment only when it is at least 12%, in a per-mode ink chosen for that fill.
  - **`ranking`:** Borda scores from 1st/2nd/3rd choice questions or a rank block's levels. Weights default to n…1 and can be given.
  - **`map`:** geopoints (or `_geolocation`) grouped into cells of `precision` decimal places (default 2, about 1 km), drawn as area-scaled dots in SVG. The owner's boundary layer can be drawn as outlines.
    - **No tile basemap:** that would load from another host, which the CSP forbids. A basemap is "later", with an allowed tile host.
    - Unset fixes (0, 0) and unreadable points are counted, not drawn. A precision of 4 or finer is flagged in the exposure list.
  - **`choropleth`:** answer codes joined to a boundary layer's code property (never names), in 5 equal classes from 0 to the maximum. Areas with no answers get a neutral fill. Codes missing from the layer are listed in Details.
  - **Boundary layers** (`boundaries.py`):
    - Owners upload GeoJSON polygons in the admin page (3 MB and 5000 features at most), naming the layer's key and the property holding the codes.
    - Only the code, a name and the geometry (rounded to 5 places) are kept, so no other property reaches viewers.
    - They are served at `GET /api/d/{slug}/boundaries/{key}`. `check()` reports a spec naming a layer that doesn't exist.
  - **`custom`** (owner HTML), as designed under "Custom HTML":
    - `/frame/{slug}/{widget}` answers only `Sec-Fetch-Dest: iframe` and checks viewer access. It sends `Content-Security-Policy: sandbox allow-scripts; connect-src 'none'; frame-ancestors 'self'`, and the iframe has `sandbox="allow-scripts"`.
    - A bridge script is prepended to the owner's HTML: `window.dash.data`, a `dash:data` event, `<html data-theme>`, and base styles for light and dark.
    - The page posts the payloads of the widgets in `uses` on load, after each live update, and on a theme change. The HTML itself never appears in the page payload.
  - **Free-text "top values"** needed no new widget: it is a `bar` on a text field, already flagged in the exposure list.
  - Migration `0006`: `boundaries`.
  - **Tests:**
    - 154 unit tests: `tests/sample2.py`, whose numbers are worked out by hand; `test_widgets.py`; `test_frames.py`.
    - 2 browser tests. The new one renders every step 6 widget and reads the frame's own DOM ("Top: Swim"). Screenshots were checked in both themes.
- **Step 7: done** (2026-10-19), on branch `step-7` here and `dashboards-step-7` in kobo-mcp.
  - **kobo-mcp `tools/dashboards.py`:** `create_dashboard`, `generate_dashboard_layout`, `get_dashboard`, `list_dashboards`, `update_dashboard`, `set_dashboard_settings`, `refresh_dashboard`, `get_dashboard_data`, `list_dashboard_revisions`, `revert_dashboard` and `delete_dashboard`.
    - They are registered only when dashboards are on. The homepage documents them between `<!-- dash -->` markers, and the server instructions gain a dashboards paragraph.
    - Each call to kobo-dash carries a fresh 60-second assertion. The Kobo token is never sent: the fake kobo-dash in the unit tests asserts that on every request.
  - **`create_dashboard`:**
    - Owner only (`owner__username`), kf and eu only. It has a dry run by default, which lists what would happen.
    - It shares the project with the named dashboard account, view-only, unless that account can already view it, and warns if the account can do more than view. It refuses the owner's own account.
    - `layout="auto"` saves a first layout. The result tells the agent the dashboard starts offline, and whether the owner still has to add the account's token in Kobo access.
  - **The generator** (`dashlayout.generate`): a responses KPI and a cumulative timeline, then by type, two to a row: bars for select_one and select_multiple, a mean KPI for numbers, a timeline for dates, a map for geopoints.
    - Filters: a date range on `_submission_time`, plus up to two select_ones with 2–20 choices.
    - **Free text is left out on purpose**, since its answers would show as written, and the result says so.
    - Select_ones whose labels read like a scale are listed as ordinal candidates for the user to confirm; they are never assumed.
  - **`update_dashboard`'s ops:** `add_widget`, `update_widget` (a deep merge; `null` removes a key), `remove_widget`, `move_widget`, `add_page`, `remove_page`, `set` (title, language, theme, filters, base, min_n) and `replace`. The tool's description carries a compact widget reference.
  - **`set_dashboard_settings`:** access and refresh in minutes, never a password. **`delete_dashboard`** sits behind `tools/confirm.py`, and its token is bound to the dashboard and its current revision. kobo-dash's `DELETE` needs an assertion with `delete` set to that slug, which kobo-mcp signs only after the gate.
  - **kobo-dash API added:** `GET /api/me`, a fuller `GET /api/dashboards/{slug}` (problems, `shown_as_written`, boundaries, `effective_access`), `GET …/revisions`, `POST …/revisions/{id}/restore`, and `DELETE /api/dashboards/{slug}`.
  - **Tests:** kobo-mcp has 902 unit tests (13 new in `test_dashboards.py`, plus the homepage test with dashboards on); kobo-dash has 155.
  - **Acceptance: passed live on kf, 2026-10-19** (kobo-mcp `scripts/verify_dash_tools.py`, with kobo-dash's web and poller running locally):
    1. A fresh project went through `create_dashboard`: the dry run, then the view-only share and a 4-widget layout.
    2. The owner's one manual step (the dashboard account's token) was done directly in kobo-dash.
    3. `set_dashboard_settings` made it public.
    4. The public viewer API showed 2 responses after the first poll, then 3 after a new submission was polled.
    5. `update_dashboard` added a table, after which `comment` appeared in `shown_as_written`. `revert_dashboard` restored the first layout.
    6. The two-step `delete_dashboard` removed it, and the viewer then answered 404. The project was deleted.
  - **Changed from the design while building:**
    - **`set_dashboard_settings` takes `refresh_minutes`** (0, 5, 15, 60, 360, 1440), which is easier for an agent than seconds.
    - **The generator puts every question on one page** rather than one per form group: simpler to edit, and pages are one `add_page` away.
    - **`get_dashboard_data` was added**, so the agent can read the numbers it built and describe them.

Asked for (2026-10-18): during a team call, Claude Desktop used this MCP to read a Kobo project, designed an HTML dashboard and published it as a public artifact; "refresh the data" re-pulled the submissions and republished at the same link (9 → 14 responses). Do the same **outside Claude's artifact hosting**:

- dashboards hosted by us, designed and managed through MCP from any client;
- they **poll the Kobo project** and update by themselves, on a schedule the owner sets;
- **only the dashboard owner signs in**, with the same OAuth flow as this MCP. Viewers never touch Kobo;
- each dashboard is **public or protected by a password**, which the owner can set, change and reset;
- owner admin settings: refresh frequency, access, and more to be added as we go;
- **not aggregates-only:** fine-grained customisation (tables of rows, maps of points, filters), so it can replace a simple Power BI dashboard and be quick to spin up;
- reuse the widgets built for `../ven-eq-rna`, chosen by question type.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Where | New service `kobo-dash` at `dash.kobolabs.dev`, plus MCP tools in kobo-mcp | It needs a database, a poller, public traffic and a frontend. kobo-mcp is deliberately stateless (brief, "OAuth mode"), and that property is worth keeping. One connector and one sign-in for users. |
| Who signs in | Only owners. kobo-mcp is the **identity provider**: kobo-dash's admin pages use "sign in with kobo-mcp" (OAuth code + PKCE) | One login page, one OAuth flow. kobo-dash never sees the owner's Kobo token. |
| Viewer access | `public` or `password`. Viewers never sign in to Kobo | User's decision, 2026-10-18. |
| How the poller reads Kobo | **Each owner brings their own dashboard account** (user's decision, 2026-10-18): bob owns the project, creates a second Kobo account `bob_dash`, shares the project with it as view-only, and gives kobo-dash `bob_dash`'s token. kobo-dash stores that token encrypted | Kobo tokens have no scopes, so storing bob's own token would store full access to his account. `bob_dash` can only read what bob shared with it, bob can see and revoke that in Kobo's sharing UI, and a leak is limited to one owner's shared projects instead of everyone's. |
| Data exposure | **Not enforced to aggregates** (user's decision). The data API serves only what the spec references, and the admin page and tool results say which raw fields a dashboard exposes | Tables and point maps are legitimate needs. The exposure is visible rather than forbidden. |
| Dashboard format | A **declarative JSON spec** that our frontend renders, with sandboxed custom HTML as an escape hatch | The spec is quick to generate from a form, safe to host, cheap to edit through MCP, and re-renders with new data. Freeform HTML (like the Halloween one from the call) still fits in the sandbox. |
| Open browsers | Update by themselves: Server-Sent Events carry version bumps, and the page refetches what is on screen | User's request, 2026-10-18. See "Live updates in open browsers". |
| Servers | kf and eu only (user's decision, 2026-10-18) | Private instances are out of scope for now. The per-owner dashboard account would work on them unchanged, so adding one later is an allow-list change. For an offline field box (kobo-in-a-box W9), `ALLOWED_SERVERS` may list a plain `http://` URL such as `http://kf.kobo.local`: the token then goes to that exact server over http, and nowhere else (kobo-mcp's `HTTP_KOBO_HOSTS` is the other half). A `next` link that switches scheme on an https server is fetched over https. |
| Polling load on Kobo | Assumed acceptable (user's decision, 2026-10-18) | The limits under "Polling" stay as a safety margin. |
| Domain | `dash.kobolabs.dev` for everything, including the custom-HTML sandbox (user's choice, 2026-10-18) | A separate sandbox domain isn't required if custom HTML is served only into iframes, with a CSP `sandbox` header; see "Custom HTML". |

## Architecture

```
 Owner's MCP client ──OAuth──► kobo-mcp (mcp.kobolabs.dev)
                                 │  dashboard tools; signed owner assertion
                                 ▼
 Owner's browser ──login via kobo-mcp──► kobo-dash API + admin (dash.kobolabs.dev) ◄── viewers
                                 │                                   │
                                 ▼                                   ▼
                       Postgres (specs, settings,          viewer pages: /d/{slug}
                       submission cache, encrypted         custom HTML: /frame/…, iframe only,
                       dashboard-account tokens)           opaque origin (see Custom HTML)
                                 ▲
                                 │
                       poller worker ──bob_dash's token──► Kobo (kf / eu)
```

### Owner identity

- **In MCP:** kobo-mcp already knows the user (`current_creds()`). Its dashboard tools call the kobo-dash API with a short-lived **signed assertion** `{srv, usr, pur: "api", aud: kobo-dash's URL, exp: 60 s}` (Ed25519; kobo-mcp holds the private key, kobo-dash the public key). The Kobo token is never sent. That keeps the §6.2 rule: tokens go only to the Kobo server.
- **In the browser:** kobo-dash is a confidential OAuth client of kobo-mcp with one registered redirect URI. kobo-mcp's login page is the existing token-paste page (and "Log in with KoboToolbox" once that spike lands). kobo-mcp's token response for this client carries the same signed identity. kobo-dash sets its own session cookie (HttpOnly, Secure, SameSite=Lax, 12 h).
  - ⚠ The SDK's auth provider must allow a confidential client registered from config, with a custom token response. Check the installed SDK before building; if it can't, put a small `/sso/authorize` + `/sso/token` pair on kobo-mcp as custom routes that reuse `auth/login.py`.
- **Who owns a dashboard:** whoever made it, who must own the Kobo project or hold `manage_asset` on it. This changed on 2026-10-19 (`plans/datasets-plan.md`, "Managed projects"); until then managers were refused.
  - kobo-mcp checks the asset's `owner__username`, or the caller's `manage_asset` row, with the caller's own token when it runs `create_dashboard` or `add_dashboard_source`.
  - The poller checks the same on every run. If the role is gone, the state is `not_manager`.
  - kobo-dash records `(server, username)` as the owner.

### The owner's dashboard account

Example: bob owns the project on kf.

1. **Bob creates a second Kobo account,** e.g. `bob_dash`, used only for dashboards. The admin page and `create_dashboard` explain why, and link to Kobo's sign-up page.
2. **Bob shares the project with `bob_dash`, view-only** (`view_submissions`). `create_dashboard` can do this for him: it runs with bob's own credentials in kobo-mcp and reuses `tools/sharing.py`, previewing the share first.
   - Bob can share **row-level** instead (`partial_submissions`), and the dashboard then sees only those rows. That gives "a public dashboard of approved submissions only" with no new code.
3. **Bob gives kobo-dash `bob_dash`'s token, in the admin page only** (Kobo access → "Add dashboard account"). It never goes through the agent, so it never lands in a chat transcript or a tool argument, the same rule as dashboard passwords.
4. **kobo-dash checks the token** before saving it:
   - `GET /me/` must succeed (§2), on the server bob chose.
   - **Refused if it is bob's own account** (same username or uid as the owner). That is the one mistake that would store full account access.
   - For each of bob's dashboards that would use it, `bob_dash` must be able to read `data/?limit=1`.
   - kobo-mcp, with bob's credentials, reads the project's permissions: if `bob_dash` holds more than view (change, delete, validate or manage), the tool and the admin page warn and suggest view-only. Warn, don't block: bob may want that.
5. **One dashboard account per owner per server.** All of bob's dashboards on kf use `bob_dash`. Bob can replace the token (e.g. after regenerating it in Kobo) or remove the account, which takes those dashboards offline.

Storage and use:
- The token is encrypted with AES-GCM under `CRED_KEYS` (`kid:base64key,...`, current key first, rotated like `OAUTH_KEYS`), with the credential id, owner and server as associated data, so a ciphertext can't be moved to another row.
- Only the poller decrypts it, in memory, per run. It is sent only to the server it was entered for (§6.2), never logged, never returned by any API or tool. The admin page shows only the account's username and when it was last used.
- **Failures the owner sees:**
  - 401/403 on any call: "bob_dash's token no longer works: replace it in Kobo access". Polling for those dashboards stops until it is replaced.
  - 404 on `data/` (the share was removed, §10): the dashboard keeps its last data, shows "data access was removed on …" and stops polling until access returns.
- **Verified (step 0, kf):** with only `view_submissions`, the second account reads the asset detail (`deployed_version_id`, `deployment__last_submission_time`, `content`, `owner__username`) and `data/`. Unshared, both are 404 (KB §10).
- ⚠ Still open: whether kf and eu accept a plus-address (`bob+dash@…`) for the second account's email, so owners don't need a second mailbox. That needs a manual sign-up; the API can't test it.

## Polling

One job per **(server, asset, dashboard owner)**, shared by every dashboard of that owner that reads the project (`dashboard_sources`). Its interval is the shortest one among those dashboards, and it reads through that owner's dashboard account.

Until 2026-10-19 it was one job per (server, asset), since only the Kobo owner could make dashboards. With managers allowed, two people can have dashboards on one project, and each copy is read through its own owner's account (`plans/datasets-plan.md`, "Managed projects").

- **Intervals the owner can choose:** 5 min, 15 min, 1 h (default), 6 h, daily, or manual only. Plus "refresh now" (rate-limited to once a minute). The floor is configurable (`MIN_POLL_SECONDS`, default 300). Jobs get ±10% jitter.
- **Each run:**
  1. `GET /assets/{uid}/`. If `deployed_version_id` changed, store the new `content` as a form version and re-check the spec against it (fields that are gone are flagged, not silently dropped; this is the v49 lesson from ven-eq-rna).
  2. If `deployment__last_submission_time` is unchanged and no reconcile is due, stop.
  3. **Incremental pull:** `query={"_id": {"$gt": cursor}}`, `sort={"_id": 1}`, `limit=1000`, following `next` verbatim (§5.1, §12.1, §12.19). Upsert by `_id`. Not `_submission_time`: it has one-second resolution, so a time cursor misses or repeats rows (step 0).
  4. **Reconcile** every 6th run, or on every run if there are fewer than 5,000 submissions (a 1469-row scan took 2.8 s on kf, so about 95 s at 50k): a projection scan `fields=["_id","meta/instanceID","_validation_status"]` (§5.1, which says this is cheap). `_id`s that are gone are deleted from the cache. A changed `instanceID` means an edit (`_uuid` changes on edit, §12.5), and those `_id`s are refetched. A changed validation status is updated in place.
- **Limits:** a global concurrency cap (4 Kobo requests at a time per server), backoff on 429/5xx with `Retry-After` (implementation-plan defaults), and 100,000 submissions per project in v1. Above that the dashboard refuses to create, with a clear message.
- **Status, shown to the owner:** last run, last success, rows, duration, and the last error as a mapped message, never a traceback.
- **Verified (step 0, kf, KB §5.1):** an edit keeps `_id` and `_submission_time` and changes `meta/instanceID`, so only the reconcile sees edits. The projection also shows validation changes and drops deleted `_id`s.
- **Later:** a REST service hook as an accelerator, so a new submission triggers a poll at once (the relay pattern from `email-notifications-plan.md`). Polling stays the source of truth, because hooks don't fire on edits or deletes.
- **Attachments** (photos for a gallery widget) are not cached in v1.

## Dashboard spec

Versioned JSON (`"schema": 1`), validated with pydantic on every write. Each write stores a **revision**, so an agent's edit can be undone.

```jsonc
{
  "schema": 1,
  "title": {"English (en)": "Sports survey", "es": "Encuesta deportiva"},  // or plain text
  "language": "es",                      // default for viewers; they can switch
  "theme": {"style": "classic", "mode": "auto", "accent": null},  // plans/themes-plan.md
  "filters": [                           // global, apply to every widget
    {"id": "f1", "field": "region", "kind": "select"},
    {"id": "f2", "field": "_submission_time", "kind": "date_range"}
  ],
  "base": [                              // optional, ANDed, before every filter
    {"field": "_validation_status", "op": "eq", "value": "validation_status_approved"}
  ],
  "pages": [{
    "id": "p1", "title": "Overview",
    "rows": [
      {"widgets": [
        {"id": "w1", "type": "kpi", "measure": {"op": "count"}, "title": "Responses"},
        {"id": "w2", "type": "bar", "field": "sport_now", "options": {"top": 10, "sort": "count", "label": "pct_count"}},
        {"id": "w3", "type": "bar", "field": "sport_now", "by": "gender", "options": {"stack": true}}
      ]},
      {"widgets": [
        {"id": "w4", "type": "table", "columns": ["_submission_time", "region", "sport_other"], "options": {"page_size": 25, "search": true}}
      ]}
    ]
  }]
}
```

- **Fields** are referenced by full xpath (`group/question`). Labels and choice labels come from the stored form version in the chosen language (every `label::lang` column, not just es/en).
- **Measures** are a typed enum, never free text (ven-eq-rna parsed rules out of strings, which broke easily). Built in step 3: `count`, `pct_of_respondents`, `mean`, `median`, `sum`, `min`, `max`, `distinct`. To come with the step 6 widgets: `pct_of_answers`, `mode`, `ordinal_mean`, `borda`.
- **Conditions** (`base`, and a widget's own `where`) are `{field, op, value}`, ANDed, with `op` one of `eq ne in nin gt gte lt lte exists missing has`. This is our own small language, not Mongo, so a spec can only ask for what the engine supports. `has` means "this choice is among the answers" for select_multiple; `eq` there compares the whole answer. Number tests never match a non-numeric answer.
- **Filters** are `select` (any of the chosen values), `date_range` (`{from, to}`, inclusive, on the date part as written) and `number_range` (`{min, max}`).
- **Spec texts** (titles, notes, markdown) are plain strings, or maps keyed by the form's language name, its code or its bare name, with `default` as the fallback.
- **Every widget payload carries its `n` and denominator**, so the Chart, Table and Details tabs can show where each number comes from (ven-eq-rna's `chart-data-tables` and `chart-calculation-details`).
- **An optional `min_n` per widget or dashboard** hides small groups. Off by default and not enforced, as decided; the admin page suggests it for public dashboards.

### Widgets by question type

The widget library is adapted from ven-eq-rna (`frontend/src/components/charts/`, `map/`). The default is what `generate_dashboard` picks; the others are what an owner or agent can switch to.

| Question type | Default widget | Also available | ven-eq-rna source |
|---|---|---|---|
| `select_one` | bar (counts + %) | donut, stacked/grouped bar by another field, KPI (% choosing X) | `TopNeedsBar`, `CategoryDonut`, `ChartTypeMenu` |
| `select_one`, marked ordinal | ordered bar on a sequential scale | severity bar, mean KPI, matrix across a group of questions (Likert) | `SeverityBar`, `SeverityMatrix` |
| `select_multiple` | bar, % of respondents (top 10, "show more") | donut, co-occurrence grid | `QuestionChart`, `CooccurrenceGrid` |
| `rank` / 1st-2nd-3rd select_ones | ranked bar by Borda score (weights configurable, default 3/2/1) | — | `TopNeedsBar` on `PriorityNeedsPage` |
| `integer`, `decimal`, `range` | KPI (mean, median, n) | histogram (new), box summary | `NumericReadout`, `StatTiles` |
| `date`, `datetime`, `_submission_time` | line, count per day/week/month | — | new (kobo-mcp `get_submission_stats` already buckets dates) |
| `geopoint` | point map (clustered) | heat map | new, MapLibre as in `map/Choropleth.tsx` |
| select_one holding area codes | choropleth, from a boundary file the owner uploads (GeoJSON/TopoJSON, joined on **code, never name**) | small multiples with linked pan and zoom | `Choropleth`, `LayerGrid` |
| `text` | top values / word list | table of answers | — |
| `calculate` | treated by its result: numeric if it parses, else text | — | — |
| fields inside a repeat | v1: counted per repeat row in a table only | later: full support | not handled in ven-eq-rna either |
| any | table of rows (chosen columns, sort, search, paging) | — | `ChartTable` |
| — | text / markdown block, header, stat row | custom HTML (sandboxed) | — |

Shared across all widgets (from ven-eq-rna): `Figure` with Chart / Table / Details tabs, Copy-as-TSV (`tableToTSV`), the `n` shown on every figure (`NKis`), a "data as of" stamp (`SnapshotStamp`), and design tokens shared with any server-side SVG.

Not carried over: the key-informant → community grouping, the review queue and the fixed 0–4 severity ramp. Those are specific to that assessment. A generic "group by" field covers the simple case; an ordinal scale gets its own colour ramp sized to its choices.

### Custom HTML

- A `custom` widget, or a whole page, holds owner- or agent-written HTML/CSS/JS.
- It is rendered in an `<iframe sandbox="allow-scripts">` from `dash.kobolabs.dev/frame/{dashboard}/{widget}`. No second domain is needed, given these rules:
  - **The response itself carries `Content-Security-Policy: sandbox allow-scripts; connect-src 'none'; frame-ancestors 'self'`.** The header sandbox applies even if the URL is opened directly, so the page always has an opaque origin. It can't read our cookies, and its requests go out as cross-site, without our SameSite=Lax cookies.
  - **`/frame/` answers only when `Sec-Fetch-Dest: iframe`** and returns 404 otherwise. Nobody can send a link that shows owner-written HTML as a full page under our domain (phishing).
  - **No `allow-same-origin`, `allow-forms`, `allow-popups` or `allow-top-navigation`.** Without `allow-forms`, a fake login form can't submit.
  - **Cookies are host-only** (no `Domain=`), so other `kobolabs.dev` subdomains never receive them.
  - A thin "custom content" border marks the frame in the viewer page.
  - ⚠ Check in step 6 that Safari, Firefox and Chrome all send `Sec-Fetch-Dest` and apply the CSP `sandbox` directive to a top-level load.
  - A separate registrable domain would add defence in depth against browser bugs. If one is ever needed, it changes only the `/frame/` origin.
- It gets data only through `postMessage`: the parent sends the payloads of the datasets the widget declares (`"uses": ["w2", {"rows": ["region","sport_now"]}]`), the same way the form preview gets its data (`form-preview-plan.md`).
- That way the call's freeform style still works, and its data always comes from the poller.

## Computation

- kobo-dash computes every widget on the server from the submission cache. The browser gets payloads, never the cache.
- **v1 engine (built in step 3):** plain Python over the cached rows (`engine.py`), not Polars as first planned. At the 100k cap that is fast enough. It is also easy to keep identical to kobo-mcp's `summarize_submissions`, and it adds no dependency.
  - Rows are cached per `(project, data_version)` and forms per version and language. Payloads are cached per `(data_version, spec revision, widget, filters, language, table args)` (`views.py`).
  - Every poll that changes data bumps `data_version`, so stale entries are never read again.
- Revisit Polars, DuckDB or SQL over JSONB if profiling or a higher cap calls for it.
- `GET /api/d/{slug}/widgets?filters=…` returns every widget on a page in one response, and `GET /api/d/{slug}/widgets/{id}/rows?page=…` pages a table. Both come in step 4, for viewers.
  - The owner already has the same thing in step 3: `GET /api/dashboards/{slug}/widgets?page=&filters=&language=` and `…/widgets/{id}/rows?page=&q=&sort=&desc=`.
  - The spec is saved with `PUT /api/dashboards/{slug}/spec` and read with `GET` on the same path.
- **Exposure:** the API serves only the fields a widget references. The owner's admin page lists, per dashboard, the fields that leave the server as **raw values** (table columns, points, custom-widget rows). Tool results repeat that list whenever a public dashboard exposes raw text, geopoints or `_submitted_by`, so the agent can tell the user.

## Live updates in open browsers

Asked for (2026-10-18): a dashboard that is open in a browser updates by itself when the poller brings in new data, with no refresh button and no page reload.

- **Push channel:** Server-Sent Events, `GET /api/d/{slug}/events`. SSE is one-way server → browser, which is all this needs. It is plain HTTP, so it passes proxies and DO's load balancer, and `EventSource` reconnects by itself. WebSockets would add nothing here.
- **Events:**
  - `data {data_version, at}`: new, edited or deleted submissions;
  - `layout {spec_revision}`: the spec changed, e.g. an agent edited it through MCP, so the owner can watch it change while they chat;
  - `status {state}`: offline, data access removed, form drift;
  - `auth`: the password was changed, so the stream closes and the page shows the password prompt;
  - `: ping` every 25 s, so idle timeouts don't drop the connection.
- **Event contents:** no data, only versions. On `data` the page refetches the widgets on screen with the filters the viewer has set. The fetch goes through the normal access checks and the widget cache, so 500 open tabs cost one computation per widget and filter set, not 500.
- **Fan-out:**
  1. The poller commits, bumps `projects.data_version` and runs `NOTIFY dash_updates, '<project_id>:<data_version>'`.
  2. Each web instance holds one `LISTEN` connection and forwards the event to the streams of every dashboard on that project.
  3. No Redis is needed, and it works with more than one web instance.
- **Viewer experience:**
  - Numbers and bars animate to their new values, and the "data as of" stamp updates ("Updated 2 min ago").
  - Changed figures get a brief highlight.
  - Open tables keep their page and sort, and show a "12 new rows" pill instead of jumping.
  - A filter the viewer has chosen is kept.
  - A `layout` change re-renders the page but keeps filters and scroll position where the widgets still exist.
- **Background tabs:** while a tab is hidden (Page Visibility API) the page stops refetching and only notes the newest version. When the viewer comes back it does one refetch. A tab left open for a week doesn't pull data all week.
- **Fallback:** if `EventSource` keeps failing (e.g. a strict corporate proxy), the page polls `GET /api/d/{slug}/version` every 60 s. That is one cheap row read.
- **Access:**
  - The stream checks access when it opens, and the password cookie is checked again at every reconnect.
  - `offline` closes all of a dashboard's streams.
- **Limits:**
  - Streams are capped per IP (20) and per instance (`MAX_STREAMS`, default 5,000). Over the cap the page uses the fallback.
  - Streams are held by async workers, so they cost a socket, not a thread.
- **Custom HTML widgets** get the refreshed payloads by `postMessage` too, as a `dash:data` message, so freeform designs also update live.
- **Owner setting:** "live updates" (on by default). Off means viewers see the data as of page load, plus a "new data available" notice they can click.
- ⚠ To verify in step 4: that DO App Platform's ingress doesn't buffer `text/event-stream` responses (send `Cache-Control: no-cache` and `X-Accel-Buffering: no`), and its idle timeout for streaming responses.

## Viewer access

- **`public`:** anyone with the link. `noindex` by default; the owner can allow indexing.
- **`password`:**
  - The owner sets it **in the admin page only**. Passwords never pass through the agent, so they never land in a chat transcript.
  - It is stored as an argon2id hash with a `password_version`.
  - A correct entry sets a signed cookie `{dashboard_id, password_version, exp: 7 days}`. Changing or resetting the password bumps the version, which signs every viewer out.
  - "Reset" means the owner sets a new one. Since the owner is signed in, there is no email flow.
  - Attempts are rate-limited per IP and dashboard (10 per 10 min). `noindex` always.
- A dashboard switched to `password` with no password set is **offline** until one is set; the tool says so and returns the admin link.
- **`offline`:** the owner can take a dashboard down without deleting it.
- **Embedding** in an iframe elsewhere is off by default (`frame-ancestors 'none'`); the owner can allow listed origins.

## Owner admin (`dash.kobolabs.dev/admin`)

v1 settings:
- **Access:** public / password / offline; set, change or reset the password; allow indexing; embed origins.
- **Refresh:** interval; refresh now; poll status and the last error.
- **Data:** base query (e.g. approved only); `min_n`; the list of raw fields exposed.
- **Presentation:** title, slug, default language, theme preset, accent colour, logo upload.
- **History:** spec revisions with restore.
- **Kobo access:** add, replace or remove the dashboard account per server (username, last used, last error). The token field is write-only.
- **Danger zone:** delete the dashboard. Two-step confirmation. It deletes our cache only, never Kobo data, and reminds the owner they can unshare the project from `bob_dash`, or delete that account, in Kobo.

The settings page edits settings; the layout is edited through MCP or in the layout editor (see "Built after the steps").

## Data model (Postgres)

- `owners(id, server, username, created_at, last_login_at)`, unique `(server, username)`. Built in step 1.
- `used_assertions(jti, expires_at)`: each owner assertion works once. Built in step 1.
- `kobo_credentials(id, owner_id, server, username, token_ciphertext, key_id, created_at, last_used_at, last_error)`, unique `(owner_id, server)`
- `projects(id, owner_id, server, asset_uid, name, deployed_version_id, cursor, data_version, last_poll_at, last_ok_at, last_error, status, not_manager_since)`. One row per Kobo project and dashboard owner, unique `(server, asset_uid, owner_id)`, shared by that owner's dashboards.
- `dashboard_sources(id, dashboard_id, alias, project_id, position)`: the projects a dashboard reads, the first being `main` (`plans/datasets-plan.md`).
- `form_versions(project_id, version_id, content jsonb, fetched_at)`
- `submissions(project_id, kobo_id, instance_id, submission_time, validation_status, data jsonb)`, unique `(project_id, kobo_id)`
- `dashboards(id, slug, owner_id, spec_revision_id, access, password_hash, password_version, refresh_seconds, settings jsonb, created_at, deleted_at)`
- `spec_revisions(id, dashboard_id, spec jsonb, author: "mcp"|"admin", note, created_at)`
- `poll_runs(project_id, started_at, duration_ms, fetched, updated, deleted, error)`, kept for 30 days

## MCP tools (in kobo-mcp)

All tools are registered only when `DASH_URL` and `DASH_SIGNING_KEY` are set, as email notifications are gated (`email-notifications-plan.md`).

| Tool | What it does |
|---|---|
| `create_dashboard(project, title?, dashboard_account?, layout="auto", dry_run=True)` | Checks that the caller owns the project. Previews sharing the project view-only with the owner's dashboard account (e.g. `bob_dash`; asked for if kobo-dash has none on record), then shares, creates the dashboard and returns its admin and view URLs. If no token is stored for that account yet, the result says so and links to Kobo access in the admin page. `layout="auto"` runs the generator; `"blank"` starts empty. The default is offline until the owner chooses access. |
| `generate_dashboard_layout(dashboard, questions?)` | One widget per question, by the table above. Skips meta and notes, groups by form group, and marks select_ones whose choices look ordered as ordinal candidates for the user to confirm. |
| `get_dashboard(dashboard)` | Spec, settings (never the password hash), status, exposed raw fields, and form drift (spec fields missing from the deployed form). |
| `list_dashboards(project?)` | The caller's dashboards. |
| `update_dashboard(dashboard, ops, note?)` | A list of ops: `add_widget`, `update_widget`, `remove_widget`, `move_widget`, `add_page`, `set_filters`, `set_theme`, `set_title`, `set_base_query`. Validated against the form; returns the diff, warnings and the new revision. |
| `set_dashboard_settings(dashboard, access?, refresh?, min_n?, …)` | Every setting except the password. Switching to `password` returns the admin link to set one. |
| `refresh_dashboard(dashboard)` | Polls now and returns the run's result. |
| `revert_dashboard(dashboard, revision)` | Restores a spec revision. |
| `preview_dashboard(dashboard)` (later) | An MCP App that shows the dashboard in the chat, reusing the form preview's host plumbing (§11.5). |
| `delete_dashboard(dashboard, confirm?)` | Behind `tools/confirm.py`, like the other deletes. The preview reports what goes (dashboard, revisions, cache) and that Kobo data is untouched. |

The server instructions and homepage get a "Dashboards" section, and `test_homepage_lists_every_tool` keeps them in step.

## Security

- **Tokens:**
  - The owner's own Kobo token never leaves kobo-mcp.
  - Dashboard-account tokens are entered only in the admin page, stored encrypted, and decrypted only by the poller.
  - No token is logged, returned or shown in an error (CLAUDE.md rules carry over to kobo-dash).
- **Breach blast radius:** a stolen database without `CRED_KEYS` reveals no tokens. With the keys, an attacker gets each owner's dashboard account. That is read access to the projects each owner chose to share with it, not the owners' own accounts. Rotating `CRED_KEYS` re-encrypts in place; it doesn't log owners out.
- **Owner assertions** are signed by kobo-mcp, expire in 60 s, and are bound to `aud: "kobo-dash"`. Their ids are kept in a replay set, as for OAuth codes.
- **Custom HTML** is isolated as described above, so it can't read cookies or call our API. The viewer pages have a strict CSP and load no third-party scripts.
- **Passwords:** argon2id, rate-limited, never in tool arguments or results, never logged.
- **Personal data:** every public dashboard shows a footer "Built from KoboToolbox data by {owner}". The exposed-fields list and the tool warnings make raw exposure explicit. Deleting a dashboard purges its cache once no other dashboard uses the project.

## Build order

Each step ends when its acceptance criteria pass. Steps 1–6 are in `kobo-dash`; 7 is here.

0. **Spike** (`scripts/verify_dash.py` here, on kf, throwaway projects). **Done 2026-10-18**; the results are in KB §5.1 and §10. The plus-address sign-up is left for a manual check.
   - Share with a second account and read as it (asset detail, `data/`, projection scan). Try a plus-address email when creating that account.
   - `$gt` on `_submission_time` with full timestamps.
   - Whether an edit changes `_submission_time` and `meta/instanceID`.
   - Projection-scan timing at 10k and 50k rows.
   - Results go into the KB (§5.1, §10).
   - *Done when* every ⚠ above has an answer.
1. **Skeleton:** repo, `uv`, Starlette, Postgres + migrations, `/healthz`, the owner assertion check, sign-in via kobo-mcp, Dockerfile, DO app with web + worker components.
   - *Done when* an owner can sign in on staging and a signed assertion from kobo-mcp creates an empty dashboard. **Done 2026-10-18:** the assertion locally, the sign-in on staging (see Progress).
2. **Poller:** project jobs, incremental pull, reconcile, form versions, status, limits.
   - *Done when* a live test sees an added, an edited and a deleted submission reflected within one interval, and the access-removed path shows its message. **Done 2026-10-18** (see Progress).
3. **Spec + engine:** the pydantic spec, measures, filters, base query, payloads with `n`, and the first widgets (KPI, bar, stacked bar, donut, histogram, time line, table, text).
   - *Done when* unit tests match hand-computed numbers and `get_submission_stats` on the same data. **Done 2026-10-18,** against `summarize_submissions` (see Progress).
4. **Viewer frontend:** React + Vite, widgets ported from ven-eq-rna, Chart/Table/Details, Copy-as-TSV, language switch, filters, public and password access with sessions, and live updates over SSE with the polling fallback.
   - *Done when* the sports-survey dashboard from the call can be rebuilt as a spec, renders public, and works behind a password, and a password change signs viewers out.
   - *And when* a submission added in Kobo appears in an already-open tab within one poll interval, with no reload, and keeps the viewer's filters and table page. A hidden tab catches up when it is shown again. **Done 2026-10-19** (see Progress).
5. **Admin page:** the v1 settings above, with revisions and delete. (Kobo access and "Refresh now" came early, in step 2.) **Done 2026-10-19** (see Progress).
6. **More widgets:** ordinal and Likert matrix, Borda ranking, point map, choropleth with uploaded boundaries, top text values, custom HTML sandbox. **Done 2026-10-19** (see Progress).
7. **MCP tools** in kobo-mcp, including the generator and the confirm-gated delete. **Done 2026-10-19** (see Progress).
   - *Done when* a fresh project goes from "make me a dashboard of this project" to a live, auto-refreshing public dashboard in one chat, with no manual step except setting access.

## Built after the steps

- **Basemap under maps** (2026-10-19, user's choice of tiles: **OpenStreetMap**). Branch `basemap`.
  - Point maps get OSM raster tiles underneath by default (`map.options.basemap`, true). Choropleths can have them (`choropleth.basemap`, false by default, since shaded areas read best on a plain ground; the fills turn translucent over tiles).
  - **Projection:** maps now use Web Mercator, as the tiles do, instead of the earlier equirectangular projection, so points, boundary layers and tiles line up. A view fits the data at the deepest whole zoom, up to `TILE_MAX_ZOOM` (17), and has + and − buttons.
  - **OSM's tile policy** (operations.osmfoundation.org/policies/tiles):
    - Tiles are plain `<img>` elements with `referrerpolicy="strict-origin"`, so the policy's required Referer is sent, but only as our origin, never the dashboard's link (the page itself is `no-referrer`).
    - The credit line "© OpenStreetMap contributors" links to their copyright page and is always visible.
    - Tiles are lazy-loaded and cached by the browser.
  - **Dark mode:** OSM has no dark style, so its tiles are inverted with a CSS filter.
  - **Settings:** `TILE_URL` (an XYZ template; empty turns basemaps off), `TILE_ATTRIBUTION`, `TILE_ATTRIBUTION_URL` and `TILE_MAX_ZOOM`. The viewer's CSP `img-src` allows exactly the tile host. The URL must be https, or http when `PUBLIC_URL` is http too (an offline box serving its own tiles; an https page would block http tiles as mixed content).
  - **Privacy:** viewers' browsers fetch tiles from the tile host, which sees their IP address and the area each map shows (not the answers, nor the dashboard's link). Point precision still decides how exact the dots are.
  - **Before production:** OSM's policy discourages heavy app traffic. A busy production deployment should move to a provider meant for it, or to self-hosted tiles, by changing `TILE_URL` and the credit line.
  - **Tests:** 157 unit tests; the CSP and payload, and no basemap without a `TILE_URL`. The browser test serves stand-in tiles, so the suite sends nothing to OSM. It checks the tiles, the Referer (our origin only), the credit line, that zooming in loads the next zoom's tiles, and that the choropleth has no tiles by default. `REAL_TILES=1` fetches real tiles for a look. That was checked by eye in both themes, with `tests/sample2.py`'s points moved to Nairobi so the tiles show a city.

- **Layout editor and admin restyle** (2026-10-19, user's request). Branch `admin-editor`.
  - **Admin look:** an app bar (who is signed in, sign out); dashboards as cards with an access badge, a status dot and Edit layout / Settings / Open / Refresh; the settings page as cards beside a section index, with a Layout summary card and a danger zone. Still server-rendered with no scripts (`site.css`). The viewer's password and not-found pages share the look.
  - **The editor** (`/admin/d/{slug}/layout`; `editor.py`, `frontend/src/editor/`) is the one admin page that runs scripts: a second Vite entry with the viewer's CSP (`script-src 'self'`, `frame-ancestors 'none'`).
    - The draft lives in the browser. The canvas renders it with the viewer's own widgets, from `POST /admin/api/d/{slug}/preview`, which computes an unsaved spec (`views.page(draft=…)`, payloads cached by the widget's content rather than a revision). It works on offline dashboards: tables page through `POST …/rows` and map layers load from `GET …/boundaries/{key}`, both owner-only (`api.ts` `sources`).
    - Edits: drag a widget by its handle beside another or between rows (a row of its own); left/right/up/down/own-row buttons; add (a type picker, with fields chosen to fit), duplicate, delete, change type (keeping what fits); per-type settings in a side panel, and the widget's JSON under "Advanced" for conditions and translated texts; rows up/down; pages (add, rename, reorder, delete); filters (add, reorder, remove). Undo/redo in the browser.
    - Problems against the form show on the widget and in the panel; an invalid draft stops the preview with pydantic's messages.
    - **Save** (`PUT /admin/api/d/{slug}/layout`) stores one revision by "admin", note "Layout edited", so History restores it like any other. It sends the revision the draft started from and gets **409** if the layout changed since (e.g. an agent edited it through MCP); the row is locked for the check. The page offers to load the latest.
    - Writes need the session's CSRF token in `X-CSRF-Token` (from `GET …/layout`); signed out is 401, not your dashboard 404.
    - Custom HTML isn't previewed in the editor: a draft's HTML has no saved frame URL, and an inline frame would run under the editor's CSP. A placeholder says to open the dashboard after saving.
  - **Tests:** 165 unit tests (`tests/test_editor.py`: load, draft preview and problems, draft table paging, save and its 409, CSRF, signed out). `tests/browser/test_editor_browser.py` signs in with a session cookie signed as Starlette signs it, then drags, undoes and redoes, adds and edits a bar chart, deletes a widget, adds a page, saves, and checks the revision; it screenshots the admin pages and the editor.

- **Calculated fields, tiles and targets** (2026-10-19, user's request). Branch `calculated` here, `dash-calculated` in kobo-mcp.
  - **`spec.calculated`**: values derived per submission, typed (never formulas), used anywhere a question is as `calc:<id>` (widgets, `by`, filters, conditions). Kinds: `cases` (the first case whose conditions hold, else `otherwise`: e.g. approved / on hold / not validated, or regions from districts), `bands` (number ranges), `sum`, `difference`, `ratio` (`percent`), `count_selected`, `duration` (start → end in minutes, hours or days; date-times without a zone are UTC). Each may use the ones before it.
  - **How** (`calc.py`): they become questions of the form (cases and bands as select_ones whose choices are their categories, in order; the rest numbers) and values of the rows, so the engine needs no other change. Rows with them are cached per (project, data_version, definitions); the shared row cache is never changed. `spec.check` reports bad sources (missing, in a repeat, the wrong type, a calculated field not defined before).
  - **`tiles`** widget: one KPI-style tile per answer (a bar's numbers, big). **`missing_label`** on bar, donut and tiles counts no answer as a last category (e.g. "Not validated" for `_validation_status`). **KPI `target`** shows progress towards it; **`ratio` measure**: sum of `field` over sum of `denominator`, on submissions with both.
  - **MCP:** `update_dashboard`'s `set` takes `calculated`, and SPEC_HELP explains all of this, plus the metadata fields (`_validation_status` and its values) and the condition ops, which it didn't before.
  - **Editor:** tiles, target, ratio and missing label in the panel; "Calculated fields" in the page panel, added from templates (validation status, bands, choices counted, interview length, a ratio) and edited as JSON; calculated fields appear in the pickers under "Calculated" as soon as they're added.
  - **Tests:** `tests/test_calc.py` (values, tiles, bands with a filter, missing label, ratio and target, problems, refusals), an editor API test, a browser test that builds validation tiles and a target in the editor; kobo-mcp `test_set_calculated_fields_and_tiles`.

- **Offline geocoding, cross-filtering, disaggregation** (2026-10-19, user's choice of offline over Google reverse geocoding: no respondent location leaves the server, no cost, no storage limits, codes that join choropleths). Branch `geo-crossfilter` here, `dash-calculated` in kobo-mcp.
  - **`area` calculated field** `{field (geopoint, default _geolocation), boundary}`: the area of a boundary layer a location lies in, as a category named by the area's code and labelled by its name, so bars, tiles, filters and a choropleth on the same layer all work. `geo.py` is point-in-polygon (ray casting, holes and multipolygons) over a grid of the areas' bounding boxes, built once per layer version and cached (`views.areas`); a layer saved again is a new row, so its id names the version. About 0.2 s per 20k points on Kenya's counties, once per data version.
  - **Boundaries from geoBoundaries** (open licences): the settings page's "Get a country's administrative areas" (countries as ISO alpha-3, ADM0–ADM4, a key), `POST /api/dashboards/{slug}/boundaries`, and kobo-mcp's `fetch_dashboard_boundaries`. It downloads the simplified GeoJSON (Kenya ADM1: 860 KB, 47 areas); only the country codes and level are sent. Every request, redirects included, must be https to geoBoundaries or its GitHub hosts; downloads stop at 25 MB; the 5000-area cap holds. Codes are `shapeISO` when every area has a distinct one, else `shapeID`; names from `shapeName`. **Offline:** with `BOUNDARIES_DIR` set, the same request reads pre-fetched layers (`<ISO>_<LEVEL>.geojson` plus a `.json` credit line, written online by `scripts/fetch_boundaries.py`) and never calls geoBoundaries; a country or level that wasn't pre-loaded says so.
  - Not done: nearest city (would need a bundled GeoNames extract). Per-country ADM levels cover regions and districts.
  - **World countries layer** (2026-11-03, for HILA's 28-country map; branch `world-map` here and in kobo-mcp). Bundled rather than fetched: `src/kobo_dash/world.json`, Natural Earth 1:50m admin-0 v5.1.2 (public domain), built by `scripts/build_world.py`. Douglas-Peucker at 0.05° and 3 decimals make it 0.53 MB (189 KB gzipped), smaller than Kenya's ADM1. One area per ISO code: Somaliland is folded into Somalia and N. Cyprus into Cyprus, Siachen Glacier is dropped, Kosovo is `XK`/`XKX`, and Australia's parts are merged. Antarctica is left out, because it would stretch a Web Mercator world map to the pole. Requested as countries `["WORLD"]` at ADM0, with `codes` `iso3` (default) or `iso2`, through the same API, settings page (Map layers → "Or the countries of the world") and `fetch_dashboard_boundaries`. Nothing is fetched, so it works on an offline box too. `codes` is refused for geoBoundaries layers, and WORLD alongside other countries or at another level is refused. Tests: `tests/test_geo.py` (both codings, the folds, refusals, the owner API) and `tests/browser/test_world_browser.py` (ISO2 answers shaded on 236 drawn countries).
  - **Cross-filtering:** viewers click a bar, donut slice (or its legend), tile or choropleth area; every other widget (KPIs, tables, maps, custom frames' data) is computed again filtered by it, and the widgets of that same field stay whole with the pick marked and the rest dimmed. One pick per field, ANDed across fields, up to 5; chips under the filters clear them. The page and table requests carry `cross=[{field, value}]`; the server accepts only fields a bar, donut, tiles or choropleth charts (so a request can't filter by a question the dashboard doesn't show), and no-answer as `__missing__`. Payloads carry `cross` (the field), cached per selection. On by default; `spec.cross_filter: false` (also in the editor's page panel, and kobo-mcp's `set`) turns it off. Not in the editor's preview.
  - **Disaggregation** was already there: bar `{field, by}` gives grouped bars (or stacked), with percentages within each group, and now works on calculated fields (e.g. age bands by sex). kobo-mcp's help says so.
  - Found on the way: the table's "N new rows" pill read its total ref inside a state updater; once React deferred the updater it counted 0. Fixed.
  - **Tests:** `tests/test_geo.py` (index, holes, multipolygons, area fields and a choropleth join, problems, geoBoundaries mocked, host allowlist, the owner API), `tests/test_cross.py` (filtering and refusals, off switch), bands-by-region in `tests/test_calc.py`, and `tests/browser/test_cross_browser.py` (two picks in Chromium, the table under them, clearing); kobo-mcp `test_fetch_boundaries_sends_the_codes`.

- **Homepage** (2026-10-19, user's request: "in the same fashion as mcp.kobolabs.dev"). Branch `home-page`.
  - `/` serves `templates/home.html`: user docs for owners (getting started with the connector and a dashboard account, making a dashboard, prompts with their tools, widgets, calculated fields, areas from locations, filters and cross-filtering, the editor, sharing, live updates, what viewers see, the MCP tools, limits, security, help). It replaces the one-card landing page.
  - **Same look as kobo-mcp's homepage:** its fonts (Inter, Lora; OFL), logos, icon and homepage CSS are copied into `static/` (`home.css`, without the sign-in page styles; our additions at the end). Changes to either site's homepage style should be copied across. The admin keeps `site.css`.
  - `$url` and `$mcp_url` are filled in from settings. Its CSP adds `font-src 'self'`; nothing loads from elsewhere; no scripts; cached 5 minutes.
  - Screenshots (`static/home/*.jpg`: a dashboard, the editor and, since house styles, the style picker) come from the sample survey: `HOME_SHOTS=1 uv run pytest -m browser tests/browser/test_home_browser.py` retakes them. Retake them when the dashboards' look changes.
  - **Tests:** `test_homepage` (placeholders filled, every local asset and font served, every in-page link has a target) and a browser test (no requests elsewhere, fonts loaded, no failed requests).

- **House styles** (2026-10-19, user's request: "like the house styles in hum-comms"). Branch `house-styles` here, `dash-house-styles` in kobo-mcp. **The design and what was built are in `plans/themes-plan.md`.**
  - The owner picks a style in the Presentation card: `standard` (the old look, unchanged), `classic` (navy), `daylight` (pale blue), `ocean` (Kobo blue) or `lagoon` (dark teal). Mode (`auto | light | dark`) is a separate setting, and any axis (`palette`, `header`, `type`, `pills`, `series`) can be overridden.
  - The old `theme.preset` is read as the mode.
  - Colours are kobo.ngo tokens, from `house.json`. Every mix passes WCAG AA and the dataviz validator in both modes (`tests/test_house.py`).
  - The homepage has a Styles section (`#styles`), and kobo-mcp's homepage mentions them.

- **Custom tooltips** (2026-10-19, user's request). Branch `tooltips` here, `dash-tooltips` in kobo-mcp. **The design and what was built are in `plans/tooltips-plan.md`.**
  - Charts take `tooltip {show, labels, extra, caption, off}`: which built-in rows, in what order and under what names; up to 4 extra values per mark, which are KPI measures over that mark's own submissions (hidden under `min_n`, and also table-view columns); a caption; or no tooltip.
  - Without a `tooltip`, nothing changes.
  - `update_dashboard`'s `update_widget` merges it, and SPEC_HELP explains it. The editor has a Tooltip section in the widget panel.
  - Map extras and free-text modes join "Answers shown as written".
  - Found on the way: the viewer's tooltip had a transparent background since house styles. Fixed.

- **Dragging maps to pan** (2026-11-03). Branch `map-pan`.
  - Point maps and choropleths move under a mouse drag (`MapFrame.tsx`), at whatever zoom the buttons set. A press that moves under 4 px is still a click, so cross-filtering an area works; a drag swallows its click.
  - The pan is kept in pixels at zoom 0 (`fit`'s `pan`), so zooming after a drag keeps the dragged-to centre. It stops at the world's edge. A story step's focus resets it, as it does the zoom.
  - **Touch:** `touch-action: pan-y pinch-zoom`, so a sideways drag pans and an upright one scrolls the page; a tall map, or a story's sticky one, never traps a phone's scrolling.
  - Not done: keyboard panning (the zoom buttons are keyboard-reachable).
  - **Tests:** the viewer browser test drags, checks a near-still click pans nothing, and that a zoom after the drag doubles each point's offset from the centre.

## Later

- `preview_dashboard` as an MCP App.
- A webhook accelerator for near-instant updates.
- PDF and PNG export (ven-eq-rna's Typst report and server-side SVG charts).
- Shading by a measure, for ven-eq-rna's severity map and cross-sectoral matrix: a choropleth shaded by a KPI measure per area, and a `heatmap` widget (questions × groups). Built on branch `shading` (2026-10-22): `plans/shading-plan.md`.
- LLM figure captions grounded on the payload numbers, shown only after the owner reviews them (ven-eq-rna `FigureCaption`).
- Desk research, triangulation and cited narrative written by the owner's own agent: `plans/secondary-evidence-plan.md`, built (steps 1–6) and merged into `main` (2026-10-21), with narratives per dataset.
- A story format (one scrolling page with chapters, sticky graphics with steps and map tours, with narrative and evidence woven in): `plans/story-plan.md`; steps 1–6 built on branches `story-1` to `story-7` and `story-5` (which merges `main`). Step 7's acceptance chat in Claude Desktop is the user's.
- Scheduled email digests through the relay.
- Private Kobo instances (out of scope for now, per the decision table).
- Weights. (Calculated fields: done, see "Built after the steps"; more kinds as needed.)
- Full repeat support: comes with datasets, see the next item.
- **Several sources per dashboard** (joins on a shared id, appended rounds, cleaning steps, uploaded CSV tables): built in `plans/datasets-plan.md` (2026-10-19 to 2026-10-21), including managers as well as owners; "Who owns a dashboard", "Polling" and "Data model" above say what changed.
- A photo gallery from attachments.

## Open questions

Resolved 2026-10-18: private instances (kf and eu only), polling load (assumed fine), whose account polls (each owner's own dashboard account), domain (`dash.kobolabs.dev`), owners (one per project, always), limits per owner (none for now; revisit only if usage calls for it).

1. **Kobo's terms on second accounts:** confirm that a dedicated second account per owner is acceptable on kf and eu.
