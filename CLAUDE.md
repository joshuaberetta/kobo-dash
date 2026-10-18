# kobo-dash

Live dashboards from KoboToolbox projects (`dash.kobolabs.dev`). The MCP tools that design
them live in `../kobo-mcp`; this service hosts, polls and serves them.

## Read before working

- `plans/dashboards-plan.md`: decisions, architecture and build order. **Follow it.**
- `../kobo-mcp/docs/kobo-api-knowledge-base.md`: Kobo endpoints and pitfalls; §-numbers in
  the plan refer to it. Items marked ⚠ are unverified, so test them live first.

## Rules

- **Tokens are secrets.** Never log, print, commit, return or put in an error any Kobo
  token: the owners' dashboard-account tokens (encrypted at rest, decrypted only by the
  poller) or test tokens. Send a token only to the Kobo server it belongs to.
- **The owner's own Kobo token never comes here.** Owner identity comes only from kobo-mcp
  assertions (`assertions.py`); never add a route that accepts an owner's Kobo token.
- **Passwords and dashboard-account tokens are entered only in the admin page,** never
  through MCP tool arguments, so they never land in a chat transcript.
- **Kobo API:** `/api/v2/` with trailing slashes; follow `next` verbatim; JSON query params
  JSON-encoded then URL-encoded; cursor on `_id`, not `_submission_time`.
- **Scope:** one plan step per session unless told otherwise. Stop when its acceptance
  criteria pass, and update the plan in the same commit when it turns out wrong.

## Workflow

- Branch per step (e.g. `step-2`), commit in logical steps, don't push unless asked.
- `uv sync`; `docker compose up -d db`; `uv run pytest`; `uv run ruff check`.
- Live: `set -a; source ../kobo-mcp/.dev.vars; set +a; uv run pytest -m live` (makes and
  deletes a throwaway kf project through kobo-mcp's `scripts/dash_fixture.py`).
