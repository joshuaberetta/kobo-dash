# EspoCRM as a source: dashboards of a response's sites, tasks and 5W — Plan

Status: **a plan** (2026-11-08); nothing built here. Its first piece, the geopoint as
numbers, is done in kobo-espo-bridge (`latitude`/`longitude` on a geopoint `[[field]]`,
2026-11-08). Comes from kobo-espo (`~/code/kobo-espo`, `plans/workflow-e-5w-plan.md`,
"Outputs: a dashboard, not EspoCRM").

## Goal

kobo-espo runs a response in EspoCRM: sites registered and visited through Kobo, cluster
projects with their own teams, tasks, and soon a 5W (organisations, activities, people
reached). EspoCRM's own screens are for follow-up, not analysis; core EspoCRM has no
charts, and its reports are the paid Advanced Pack, which we don't use.

An information manager says to their agent: *"A dashboard for the Hurricane Melissa ETC
project: its sites on a map by status, open tasks by site, and visits over time."* The
agent sets up a feed of that project's records in EspoCRM (the EspoCRM MCP), adds it to a
dashboard and lays the dashboard out (kobo-mcp), and the dashboard stays live as EspoCRM
changes. Nobody types a key into the chat.

## What already exists

- **Here:** dashboards over several sources (`dashboard_sources`: Kobo projects and
  library tables), datasets with joins (`lookup`, `rollup`), tables with versions that
  open pages follow (`dash_updates` `table:<id>:<version>`), point maps and choropleths,
  the poller worker, encrypted credentials (`crypto.py`, `CRED_KEYS`), the admin page.
- **kobo-mcp:** the dashboard tools (`tools/dashboards.py`): `create_dashboard`,
  `update_dashboard`, `generate_dashboard_layout`, `add_dashboard_table`,
  `describe_dashboard_sources`, `preview_dataset`...
- **kobo-espo-bridge's EspoCRM MCP** (`espo_mcp/`, admins only, every change confirmed):
  connections, `create_entity`, `grant_access`, and since 2026-11-08 responses, cluster
  projects and people.
- **EspoCRM** gives everything a poller needs: `GET /api/v1/{Entity}` with `select`,
  `where` (`modifiedAt` after), `orderBy`, `offset` and `maxSize` (200); field types and
  enum labels in `Metadata` (`entityDefs.{Entity}.fields`) and `I18n`; API users with an
  `X-Api-Key`, limited by their role (teams, and field by field).

## Decisions

1. **An EspoCRM feed is a table.** A feed (one entity, its chosen fields, a filter) is
   stored as a library table whose rows the poller replaces, not by an upload. So
   versions, live updates, datasets, joins, the editor's Data panel and kobo-mcp's
   `add_dashboard_table` work unchanged. A `tables.source` column says where the rows come
   from: `upload`, `agent` or `espo`.
2. **The key never passes through a chat.** The EspoCRM MCP makes the API user and its
   role, and says where the key is: on that user's page in EspoCRM, which only admins
   open. The owner pastes it into this admin page (an **EspoCRM connection**), as with
   dashboard accounts. It is checked, encrypted and decrypted only by the poller.
3. **What a dashboard can show is decided in EspoCRM.** The feed's API user has a role
   that reads one team's records (a response's, or a project's) and only the fields the
   feed lists (EspoCRM's field-level access), read-only. A viewer link to the dashboard
   never reaches more than that user can read. Dashboards of EspoCRM data carry counts and
   statuses, never personal data: the EspoCRM MCP refuses Contact and User feeds.
4. **kobo-mcp designs the dashboard; the EspoCRM MCP provisions the data.** The same
   split as connecting a form, two servers in one conversation. kobo-dash trusts only
   kobo-mcp's assertions, and the dashboard tools stay in one place.
5. **Polling, not webhooks** (for now). EspoCRM has webhooks in core, but they need
   EspoCRM to reach kobo-dash, a subscription per event and a way to catch up after a
   missed one; polling needs none of that and is what the poller does for Kobo. Every
   `refresh` seconds: what changed since the last `modifiedAt`, and once an hour all ids
   (deletions). Webhooks could later trigger an early poll.

## Design

### Connections (here)

`espo_connections`: owner, name, `base_url` (https, or http on an offline box as with
`TILE_URL`), the key encrypted, `api_user` (from `/api/v1/App/user` when checked),
`status` (`ok`, `key_refused`, `unreachable`), `checked_at`. Admin page
`/admin/espo`: add (URL and key), check again, replace the key, remove (only if no feed
uses it). The check refuses an EspoCRM admin's key (`type` admin), as dashboard accounts
refuse the owner's own account: a feed's user is an API user with a narrow role.

The URL must not be a private address (it's fetched from the server: no SSRF), except
on an offline box where `PUBLIC_URL` is itself private.

### Feeds (here)

`espo_feeds`: table id, connection id, `entity`, `fields` (ids), `where` (EspoCRM's
`where` items, kept to equals / in / isTrue / after), `refresh` seconds (default 300),
`cursor` (the last `modifiedAt`), `status`, `last_success`.

Columns from EspoCRM's metadata, made again when it changes:

| EspoCRM type | Column |
|---|---|
| varchar, text, email, url, phone | text |
| enum | select_one, choices from `translatedOptions` / I18n |
| multiEnum, array | select_multiple (new table kind) |
| int, float, currency | number |
| date, datetime (UTC) | date |
| bool | select_one (yes / no) |
| link | its name as text, and `<link>_id` |
| latitude + longitude floats | one geo column, `location` (new table kind) |
| attachments, passwords, json | refused |

Plus `id`, `createdAt` and `modifiedAt`, always. Up to `MAX_ROWS` (50,000) rows; past
that the feed is `too_large` and keeps its last rows.

### The poller

A feed is a job beside a project's: fetch changed records (200 a page, `modifiedAt`
then `id`), upsert them by `id`, bump the table's version once per run with changes;
hourly, fetch all ids and drop rows no longer there. 401/403 → `key_refused` (data kept,
note shown); unreachable → `failing`, backing off as for Kobo. Never logs the key or any
row.

### Table kinds

`geo` (a "lat lon" value, read by `engine`'s geopoint reader) and `select_multiple`
(space-separated, as Kobo's). Useful for uploads too.

### API for kobo-mcp

`GET /api/espo` (the owner's connections: name, URL, status; never keys),
`POST /api/espo/feeds` (`{connection, entity, fields, where?, key?, name?}`: fields
checked against what the key can read, then the first poll; returns the table summary),
`PATCH`/`DELETE /api/espo/feeds/{key}`.

### kobo-mcp

`list_espo_connections`, `create_espo_feed`, `update_espo_feed`, `remove_espo_feed`;
the feed then goes on a dashboard with `add_dashboard_table`, and into datasets like
any table. A prompt, `dashboard_from_espocrm`, has the steps across both servers.

### The EspoCRM MCP (kobo-espo-bridge)

`create_dashboard_feed(scope, entity, fields)`: scope is a response or a cluster
project (its team). Two calls, as every change. Makes an API user
`dash-<scope>-<entity>` and a role reading that team's records of the entity and only
those fields, everything else `no`. Answers with the fields, the user's EspoCRM page (its
key is there) and "paste it in the dashboards admin page, EspoCRM connections".
`list_dashboard_feeds`, `remove_dashboard_feed` (deletes the user and role). Refuses
Contact, User, Account's people fields, and attachment fields.

## Build order

1. **Table kinds** `geo` and `select_multiple` (tables, engine, editor). Acceptance: an
   uploaded CSV with both maps and charts as a Kobo form's would.
   *2026-11-08: code and tests written on branch `espo-source` (`tables.py`: the kinds,
   geo inferred from values, select_multiple only when declared, choices from split
   values; `tables_admin.py` labels; `tests/test_tables.py` two new tests). Not run yet:
   the tests need the compose database. Still to do: kobo-mcp's kind descriptions
   (`tools/dashboards.py`), and the editor's kind picker if it lists kinds.*
2. **EspoCRM connections**: model, migration, admin page, the check. Acceptance: tests
   with a fake EspoCRM (refused key, admin key, unreachable, private URL); live against
   the kobo-espo test droplet with a read-only API user.
   *2026-11-08: done (branch `espo-source`): `espo.py` (client, URL check, connections),
   `espo_admin.py` (the admin card), migration `0013`, `LOCAL_ESPO_ORIGINS`,
   `tests/fake_espo.py`, `tests/test_espo.py` 16 (refused: an admin's or a person's key, a
   wrong key, http, a private or mixed address, an unknown host, credentials in the URL;
   unreachable; a ciphertext moved to another URL; the card's save, check, revoked key and
   remove). 861 passed. The live check comes with step 5's API user.*
3. **Feeds and the poller**: model, columns from metadata, incremental and hourly
   reconcile, versions, status in the admin page. Acceptance: hand-computed fixtures (a
   fake EspoCRM with sites, a status change, a deletion); live: a site edited in EspoCRM
   shows on an open dashboard within a refresh.
   *2026-11-08: done (branch `espo-source`): `feeds.py`, `EspoFeed` and `tables.source`
   (migration `0014`), the worker polls due feeds, the EspoCRM card lists each
   connection's feeds. **Changed from the design:** no incremental upsert and hourly
   reconcile; each poll asks for the records' count and newest change, and only when they
   moved reads them all (200 a page) and replaces the table's rows, a new version. Edits,
   additions and deletions all show, an unchanged feed is one small request, and there's
   one code path. A feed's table can't be replaced by an upload or an agent's table.
   `tests/test_feeds.py` 9 (the columns and rows; refused fields and entities; a poll that
   reads again only after an edit, an addition, a deletion; a filter over 450 records, 200
   a page; EspoCRM down, a revoked key, access taken away, the data kept; the worker; a
   feed on a dashboard's map and bar). 870 passed. Live: with step 5.*
4. **API and kobo-mcp tools**, the prompt. Acceptance: a feed made and put on a
   dashboard through the tools against local kobo-dash and the test droplet.
   *2026-11-08: done. kobo-dash: `/api/espo` (connections, never keys, and feeds), `POST
   /api/espo/feeds`, `PATCH`/`DELETE /api/espo/feeds/{key}`. kobo-mcp (branch
   `dash-espo-source`): `list_espo_connections`, `create_espo_feed`, `update_espo_feed`
   and the `dashboard_from_espocrm` prompt; no remove tool (the owner deletes a feed's
   table in the admin page, as kobo-mcp gates anything that deletes). Unit tests in both
   (kobo-mcp 965). The chat through kobo-mcp's tools comes with step 6.*
5. **The EspoCRM MCP's `create_dashboard_feed`** (kobo-espo-bridge, tests in kobo-espo
   against the droplet: the user reads only its team and fields).
   *2026-11-08: done (kobo-espo-bridge e9497f4): `create_dashboard_feed`,
   `list_dashboard_feeds`, `remove_dashboard_feed`. kobo-espo `tests/cases/dash_feeds.py`
   18/18 against the droplet, with each user's own key: only its team's records of its
   entity, only its fields (EspoCRM's field-level access hides the rest), nothing else,
   no writes. **Live, kobo-dash against the droplet** (a local kobo-dash, its code as
   committed): a connection with such a user's key, a feed of the ETC project's activity
   locations (3 rows; community and parish names, people reached, the Melissa form's
   labels for location types and groups), an edit in EspoCRM on the next poll (version
   2), and an unchanged poll leaving it.*
6. **Acceptance chat** in Claude Desktop with both MCPs: the ETC project's sites map by
   status, tasks by site, visits over time, from one conversation.
7. Later, with kobo-espo's 5W: activities joined to organisations and admin areas, a
   choropleth of people reached by P-code.

## Open questions

- **Owners need a Kobo account.** Fine for Kobo's own deployments; an EspoCRM-only
  partner would need one to own a dashboard.
- **One feed per team**, so a response with five projects has five feeds if each project
  gets its own dashboard; a coordinators' dashboard reads the response's team in one.
- **Refresh**: 5 minutes is enough for a response dashboard; EspoCRM's API load at 200
  rows a page is small, but check with 50,000 rows.
- Where kobo-espo's real instance runs decides whether dash.kobolabs.dev can reach it, or
  kobo-dash runs beside it (the offline box).
