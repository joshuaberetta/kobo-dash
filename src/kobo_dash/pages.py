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
</head><body>
<header class="appbar"><div class="appbar-in">
<a class="brand" href="/admin"><span class="mark" aria-hidden="true"></span>KoboToolbox
<span>Dashboards</span></a>
$account
</div></header>
<main class="$width">
$heading
$body
</main></body></html>""")


def esc(value: object) -> str:
    return html.escape(str(value))


def page(
    title: str,
    body: str,
    status: int = 200,
    *,
    account: str = "",
    wide: bool = False,
    heading: str | None = None,
) -> HTMLResponse:
    """A page under the app bar. `account` is the bar's right-hand side (who is signed
    in); `heading` replaces the plain <h1> with richer markup."""
    return HTMLResponse(
        _PAGE.substitute(
            title=esc(title),
            account=account,
            width="wide" if wide else "narrow",
            heading=heading if heading is not None else f"<h1>{esc(title)}</h1>",
            body=body,
        ),
        status_code=status,
        headers=PAGE_HEADERS,
    )


def message(title: str, text: str, status: int) -> HTMLResponse:
    return page(
        title,
        f'<div class="card"><p class="error">{esc(text)}</p>'
        '<p><a class="btn" href="/admin">Back to your dashboards</a></p></div>',
        status,
    )
