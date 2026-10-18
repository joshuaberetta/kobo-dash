"""End-to-end sign-in against a running kobo-mcp and kobo-dash (plan, step 1).

    KOBO_TOKEN=... MCP_URL=http://127.0.0.1:8100 DASH_URL=http://127.0.0.1:8101 \
        uv run python scripts/smoke_signin.py

Drives the browser flow with httpx: kobo-dash /auth/login -> kobo-mcp /sso/authorize ->
/login (pastes KOBO_TOKEN for the global server) -> kobo-dash /auth/callback -> /admin.
Prints each hop's status and path, never the token or a query string.
"""

import os
import re
import sys
from urllib.parse import urljoin, urlsplit

import httpx

MCP, DASH = os.environ["MCP_URL"].rstrip("/"), os.environ["DASH_URL"].rstrip("/")


def hop(resp: httpx.Response) -> str:
    print(resp.status_code, urlsplit(str(resp.url)).netloc, urlsplit(str(resp.url)).path)
    return urljoin(str(resp.url), resp.headers.get("location", ""))


def main() -> None:
    with httpx.Client(timeout=30) as http:
        nxt = hop(http.get(f"{DASH}/auth/login"))
        nxt = hop(http.get(nxt))  # /sso/authorize -> /login
        page = http.get(nxt)
        hop(page)
        p = re.search(r'name="p" value="([^"]+)"', page.text).group(1)
        csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
        resp = http.post(
            f"{MCP}/login/callback",
            data={"p": p, "csrf": csrf, "server": "global", "token": os.environ["KOBO_TOKEN"]},
        )
        nxt = hop(resp)
        if not nxt.startswith(f"{DASH}/auth/callback"):
            sys.exit("kobo-mcp didn't send the browser back to kobo-dash")
        nxt = hop(http.get(nxt))  # /auth/callback -> /admin
        admin = http.get(nxt)
        hop(admin)
        signed_in = re.search(r"Signed in as <b>[^<]+</b> on ([^.<]+)", admin.text)
        print("signed in:", bool(signed_in), "server:", signed_in.group(1) if signed_in else None)


if __name__ == "__main__":
    main()
