"""Small server-rendered pages and the security headers every response gets."""

import html
from string import Template

from starlette.responses import HTMLResponse

PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

_PAGE = Template("""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>$title · KoboToolbox Dashboards</title>
<link rel="stylesheet" href="/static/site.css">
</head><body><main>
<h1>$title</h1>
$body
</main></body></html>""")


def esc(value: object) -> str:
    return html.escape(str(value))


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        _PAGE.substitute(title=esc(title), body=body), status_code=status, headers=PAGE_HEADERS
    )


def message(title: str, text: str, status: int) -> HTMLResponse:
    return page(title, f'<p class="error">{esc(text)}</p><p><a href="/admin">Back</a></p>', status)
