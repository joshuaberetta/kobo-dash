"""Entry point: `python -m kobo_dash` runs the web server."""

import uvicorn

from kobo_dash.app import build_app
from kobo_dash.config import get_settings


def main() -> None:
    settings = get_settings()
    # Access logs are off: callback URLs carry sign-in codes.
    uvicorn.run(build_app(), host=settings.host, port=settings.port, access_log=False)


if __name__ == "__main__":
    main()
