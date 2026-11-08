"""The Starlette app: routes, the session cookie and startup checks."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from kobo_dash import admin, api, db, editor, espo_admin, login, pages, tables_admin, viewer
from kobo_dash.assertions import check_public_key
from kobo_dash.config import get_settings
from kobo_dash.crypto import keyring
from kobo_dash.live import broker

SESSION_COOKIE = "kd_session"


async def healthz(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok", headers={"Cache-Control": "no-store"})


def build_app() -> Starlette:
    settings = get_settings()
    if len(settings.secret_key) < 32:
        raise RuntimeError("SECRET_KEY must be set, at least 32 characters.")
    check_public_key()
    keyring()  # fail at startup if CRED_KEYS is missing or malformed

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        broker.start()
        try:
            yield
        finally:
            await broker.stop()
            await db.dispose()

    routes = [
        Route("/healthz", healthz),
        Route("/", pages.home),
        Route("/admin", admin.home),
        Route("/house.css", admin.house_css),
        Route("/auth/login", login.login),
        Route(login.CALLBACK_PATH, login.callback),
        Route("/auth/logout", login.logout, methods=["POST"]),
        Route("/api/dashboards", api.create_dashboard, methods=["POST"]),
        Route("/api/dashboards", api.list_dashboards, methods=["GET"]),
        Route("/api/dashboards/{slug}", api.get_dashboard, methods=["GET"]),
        Route("/api/dashboards/{slug}", api.delete_dashboard, methods=["DELETE"]),
        Route("/api/me", api.me, methods=["GET"]),
        Route("/api/evidence", api.get_evidence, methods=["GET"]),
        Route("/api/evidence", api.put_evidence, methods=["PUT"]),
        Route("/api/evidence/archive", api.archive_evidence, methods=["POST"]),
        Route("/api/tables", api.list_tables, methods=["GET"]),
        Route("/api/tables/{key}", api.get_table, methods=["GET"]),
        Route("/api/tables/{key}", api.put_table, methods=["PUT"]),
        Route("/api/tables/{key}/columns", api.patch_table_columns, methods=["PATCH"]),
        Route("/api/espo", api.list_espo, methods=["GET"]),
        Route("/api/espo/feeds", api.create_espo_feed, methods=["POST"]),
        Route("/api/espo/feeds/{key}", api.update_espo_feed, methods=["PATCH"]),
        Route("/api/espo/feeds/{key}", api.delete_espo_feed, methods=["DELETE"]),
        Route("/api/dashboards/{slug}/revisions", api.list_revisions, methods=["GET"]),
        Route(
            "/api/dashboards/{slug}/revisions/{revision}/restore",
            api.restore_revision,
            methods=["POST"],
        ),
        Route("/api/dashboards/{slug}/refresh", api.refresh_dashboard, methods=["POST"]),
        Route("/api/dashboards/{slug}/roles", api.confirm_roles, methods=["POST"]),
        Route("/api/dashboards/{slug}/spec", api.get_spec, methods=["GET"]),
        Route("/api/dashboards/{slug}/spec", api.put_spec, methods=["PUT"]),
        Route("/api/dashboards/{slug}/widgets", api.get_widgets, methods=["GET"]),
        Route("/api/dashboards/{slug}/narrative-context", api.narrative_context, methods=["GET"]),
        Route("/api/dashboards/{slug}/narratives", api.list_narratives, methods=["GET"]),
        Route(
            "/api/dashboards/{slug}/narratives/publish", api.publish_narratives, methods=["POST"]
        ),
        Route(
            "/api/dashboards/{slug}/narratives/withdraw",
            api.withdraw_narratives,
            methods=["POST"],
        ),
        Route("/api/dashboards/{slug}/widgets/{widget}/rows", api.get_table_rows, methods=["GET"]),
        Route("/admin/kobo-access", admin.kobo_access, methods=["POST"]),
        Route("/admin/espo", espo_admin.action, methods=["POST"]),
        Route("/admin/evidence", admin.evidence_page, methods=["GET"]),
        Route("/admin/evidence/archive", admin.evidence_archive, methods=["POST"]),
        Route("/admin/evidence/delete", admin.evidence_delete, methods=["POST"]),
        Route("/admin/d/{slug}/refresh", admin.refresh, methods=["POST"]),
        Route("/admin/d/{slug}", admin.dashboard_page, methods=["GET"]),
        Route("/admin/d/{slug}/access", admin.set_access, methods=["POST"]),
        Route("/admin/d/{slug}/password", admin.set_password, methods=["POST"]),
        Route("/admin/d/{slug}/link", admin.set_link, methods=["POST"]),
        Route("/admin/d/{slug}/new-link", admin.new_link, methods=["POST"]),
        Route("/admin/d/{slug}/refresh-interval", admin.set_refresh_interval, methods=["POST"]),
        Route("/admin/d/{slug}/presentation", admin.set_presentation, methods=["POST"]),
        Route("/admin/d/{slug}/logo", admin.upload_logo, methods=["POST"]),
        Route("/admin/d/{slug}/logo/remove", admin.remove_logo, methods=["POST"]),
        Route("/admin/d/{slug}/restore", admin.restore, methods=["POST"]),
        Route("/admin/d/{slug}/narratives/publish", admin.publish_narrative, methods=["POST"]),
        Route("/admin/d/{slug}/narratives/withdraw", admin.withdraw_narrative, methods=["POST"]),
        Route(
            "/admin/d/{slug}/narratives/hide-stale", admin.hide_stale_narratives, methods=["POST"]
        ),
        Route("/admin/d/{slug}/sources/remove", admin.remove_source, methods=["POST"]),
        Route("/admin/d/{slug}/sources/table", tables_admin.add_to_dashboard, methods=["POST"]),
        Route("/admin/tables", tables_admin.upload, methods=["POST"]),
        Route("/admin/tables/{key}", tables_admin.show, methods=["GET"]),
        Route("/admin/tables/{key}/columns", tables_admin.set_columns, methods=["POST"]),
        Route("/admin/tables/{key}/delete", tables_admin.delete, methods=["POST"]),
        Route("/admin/d/{slug}/layout", editor.shell, methods=["GET"]),
        Route("/admin/api/d/{slug}/layout", editor.load, methods=["GET"]),
        Route("/admin/api/d/{slug}/layout", editor.save, methods=["PUT"]),
        Route("/admin/api/d/{slug}/preview", editor.preview, methods=["POST"]),
        Route("/admin/api/d/{slug}/rows", editor.rows, methods=["POST"]),
        Route("/admin/api/d/{slug}/boundaries/{key}", editor.boundary, methods=["GET"]),
        Route("/admin/d/{slug}/delete", admin.delete, methods=["POST"]),
        Route("/logo/{slug}/{digest}", viewer.logo, methods=["GET"]),
        Route("/frame/{slug}/{widget}", viewer.frame, methods=["GET"]),
        Route("/api/d/{slug}/boundaries/{key}", viewer.boundary, methods=["GET"]),
        Route("/admin/d/{slug}/boundaries", admin.upload_boundary, methods=["POST"]),
        Route("/admin/d/{slug}/boundaries/remove", admin.remove_boundary, methods=["POST"]),
        Route("/admin/d/{slug}/boundaries/fetch", admin.fetch_boundary, methods=["POST"]),
        Route("/api/dashboards/{slug}/boundaries", api.fetch_boundaries, methods=["POST"]),
        Route("/api/dashboards/{slug}/settings", api.patch_settings, methods=["PATCH"]),
        Route("/api/dashboards/{slug}/sources", api.describe_sources, methods=["GET"]),
        Route("/api/dashboards/{slug}/sources", api.add_source, methods=["POST"]),
        Route("/api/dashboards/{slug}/datasets/preview", api.preview_dataset, methods=["POST"]),
        Route("/api/dashboards/{slug}/sources/{alias}", api.remove_source, methods=["DELETE"]),
        Route("/d/{slug}", viewer.show, methods=["GET"]),
        Route("/d/{slug}/password", viewer.password, methods=["POST"]),
        Route("/api/d/{slug}/page", viewer.page, methods=["GET"]),
        Route("/api/d/{slug}/story", viewer.story, methods=["GET"]),
        Route("/api/d/{slug}/images/{key}", viewer.image, methods=["GET"]),
        Route("/admin/api/d/{slug}/images/{key}", editor.image, methods=["GET"]),
        Route("/admin/d/{slug}/images", admin.upload_image, methods=["POST"]),
        Route("/admin/d/{slug}/images/remove", admin.remove_image, methods=["POST"]),
        Route("/api/d/{slug}/widgets/{widget}/rows", viewer.table_rows, methods=["GET"]),
        Route("/api/d/{slug}/version", viewer.version, methods=["GET"]),
        Route("/api/d/{slug}/events", viewer.events, methods=["GET"]),
        Mount("/static", StaticFiles(directory=str(files("kobo_dash").joinpath("static")))),
        # The built viewer app (frontend/, `npm run build`); check_dir=False so the API
        # still runs where it hasn't been built.
        Mount(
            "/viewer",
            StaticFiles(directory=str(files("kobo_dash").joinpath("viewer")), check_dir=False),
        ),
    ]
    middleware = [
        Middleware(
            SessionMiddleware,
            secret_key=settings.secret_key,
            session_cookie=SESSION_COOKIE,
            max_age=settings.session_ttl,
            same_site="lax",
            https_only=settings.secure_cookies,
        )
    ]
    return Starlette(routes=routes, middleware=middleware, lifespan=lifespan)
