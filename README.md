# kobo-dash

Live dashboards from KoboToolbox projects, at `dash.kobolabs.dev`. Owners design them
through the [kobo-mcp](../kobo-mcp) connector; the poller keeps them up to date from Kobo,
and open browsers update by themselves. The design and build order are in
[`plans/dashboards-plan.md`](plans/dashboards-plan.md).

Built so far (step 1): owner sign-in through kobo-mcp, the owner API that kobo-mcp's
tools will call, and a minimal admin page.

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
docstring) to drive the sign-in with a test token.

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

## Deploy (staging)

`.do/staging.yaml` creates the DO app with a dev Postgres and a pre-deploy migration job.
Before the first deploy:

1. Create the GitHub repo `joshuaberetta/kobo-dash` and push `main`.
2. `doctl apps create --spec .do/staging.yaml`, then set `SECRET_KEY` and `DASH_PUBLIC_KEY`
   in the console.
3. On kobo-mcp staging, set `DASH_URL=https://staging.dash.kobolabs.dev` and the matching
   `DASH_SIGNING_KEY` (SECRET), and deploy the `dashboards-step-1` branch there.
