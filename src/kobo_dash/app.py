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

from kobo_dash import admin, api, db, login
from kobo_dash.assertions import check_public_key
from kobo_dash.config import get_settings
from kobo_dash.crypto import keyring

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
        yield
        await db.dispose()

    routes = [
        Route("/healthz", healthz),
        Route("/", admin.landing),
        Route("/admin", admin.home),
        Route("/auth/login", login.login),
        Route(login.CALLBACK_PATH, login.callback),
        Route("/auth/logout", login.logout, methods=["POST"]),
        Route("/api/dashboards", api.create_dashboard, methods=["POST"]),
        Route("/api/dashboards", api.list_dashboards, methods=["GET"]),
        Route("/api/dashboards/{slug}", api.get_dashboard, methods=["GET"]),
        Route("/api/dashboards/{slug}/refresh", api.refresh_dashboard, methods=["POST"]),
        Route("/api/dashboards/{slug}/spec", api.get_spec, methods=["GET"]),
        Route("/api/dashboards/{slug}/spec", api.put_spec, methods=["PUT"]),
        Route("/api/dashboards/{slug}/widgets", api.get_widgets, methods=["GET"]),
        Route("/api/dashboards/{slug}/widgets/{widget}/rows", api.get_table_rows, methods=["GET"]),
        Route("/admin/kobo-access", admin.kobo_access, methods=["POST"]),
        Route("/admin/d/{slug}/refresh", admin.refresh, methods=["POST"]),
        Mount("/static", StaticFiles(directory=str(files("kobo_dash").joinpath("static")))),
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
