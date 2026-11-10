"""An in-memory EspoCRM for the EspoCRM source's tests (plans/espo-source-plan.md),
mounted with respx: /api/v1/App/user by key, Metadata (fields), I18n (option labels),
and record lists with select, where (equals, in, greaterThanOrEquals), orderBy, offset
and maxSize, at most 200 a page as EspoCRM. An API user reads only its entities."""

import json
from typing import Any
from urllib.parse import parse_qsl

import httpx
import respx

HOST = "espo.example.org"
URL = f"https://{HOST}"
KEY, ADMIN_KEY, PERSON_KEY = (
    "dash-key-0123456789abcdef",
    "admin-key-0123456789",
    "person-key-012345",
)

SITE_FIELDS = {
    "name": {"type": "varchar"},
    "siteCode": {"type": "varchar"},
    "status": {"type": "enum", "options": ["planned", "operational", "needs_repair"]},
    "needs": {"type": "multiEnum", "options": ["water", "food", "shelter"]},
    "people": {"type": "int"},
    "latitude": {"type": "float"},
    "longitude": {"type": "float"},
    "lastVisit": {"type": "date"},
    "project": {"type": "link"},
    "photos": {"type": "attachmentMultiple"},
    "createdAt": {"type": "datetime"},
    "modifiedAt": {"type": "datetime"},
}
# The fields' labels, as EspoCRM's I18n gives them (entityDefs have none)
SITE_FIELD_LABELS = {"siteCode": "Site code", "lastVisit": "Last visit"}
SITE_LABELS = {
    "status": {"planned": "Planned", "operational": "Operational", "needs_repair": "Needs repair"},
    "needs": {"water": "Water", "food": "Food", "shelter": "Shelter"},
}


def site(n: int, **kw: Any) -> dict[str, Any]:
    return {
        "id": f"site{n:04d}",
        "name": f"Site {n}",
        "siteCode": f"S-{n}",
        "status": "operational",
        "needs": ["water"],
        "people": 10 * n,
        "latitude": 18.0 + n / 100,
        "longitude": -76.8,
        "lastVisit": "2026-11-01",
        "projectId": "prj1",
        "projectName": "ETC",
        "createdAt": "2026-11-01 10:00:00",
        "modifiedAt": f"2026-11-01 10:{n % 60:02d}:00",
        **kw,
    }


class FakeEspo:
    def __init__(self) -> None:
        self.users = {
            KEY: {"userName": "dash-etc-sites", "type": "api"},
            ADMIN_KEY: {"userName": "admin", "type": "admin", "isAdmin": True},
            PERSON_KEY: {"userName": "amina", "type": "regular"},
        }
        self.reads = {KEY: {"CSite"}}  # what each key's role may read
        self.fields = {"CSite": SITE_FIELDS}
        self.labels = {"CSite": SITE_LABELS}
        self.field_labels = {"CSite": SITE_FIELD_LABELS}
        self.rows: dict[str, list[dict[str, Any]]] = {"CSite": [site(n) for n in range(1, 4)]}
        self.requests: list[httpx.Request] = []
        self.down = False

    def mount(self, router: respx.Router) -> None:
        router.route(host=HOST).mock(side_effect=self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down")
        key = request.headers.get("X-Api-Key", "")
        user = self.users.get(key)
        path = request.url.path.removeprefix("/api/v1/")
        if user is None:
            return httpx.Response(401)
        params = dict(parse_qsl(request.url.query.decode()))
        if path == "App/user":
            return httpx.Response(200, json={"user": {"id": "u1", **user}})
        if path == "Metadata":
            entity = params.get("key", "").split(".")[1]
            if entity not in self.reads.get(key, ()):
                return httpx.Response(
                    200, content=b"null", headers={"Content-Type": "application/json"}
                )
            return httpx.Response(200, json=self.fields[entity])
        if path == "I18n":
            return httpx.Response(
                200,
                json={
                    e: {"options": o, "fields": self.field_labels.get(e, {})}
                    for e, o in self.labels.items()
                    if e in self.reads.get(key, ())
                },
            )
        entity = path.split("/")[0]
        if entity not in self.rows:
            return httpx.Response(404)
        if entity not in self.reads.get(key, ()):
            return httpx.Response(403)
        size = int(params.get("maxSize", 20))
        if size > 200:
            return httpx.Response(
                403, headers={"X-Status-Reason": "Max size should not exceed 200."}
            )
        rows = self.rows[entity]
        i = 0
        while f"where[{i}][type]" in params:
            kind, attr = params[f"where[{i}][type]"], params[f"where[{i}][attribute]"]
            value = params.get(f"where[{i}][value]")
            values = [v for k, v in params.items() if k.startswith(f"where[{i}][value][")]
            if kind == "equals":
                rows = [r for r in rows if str(r.get(attr)) == value]
            elif kind == "in":
                rows = [r for r in rows if str(r.get(attr)) in values]
            elif kind == "greaterThanOrEquals":
                rows = [r for r in rows if str(r.get(attr) or "") >= str(value)]
            i += 1
        if params.get("orderBy"):
            rows = sorted(
                rows,
                key=lambda r: (str(r.get(params["orderBy"]) or ""), r["id"]),
                reverse=params.get("order") == "desc",
            )
        total = len(rows)
        off = int(params.get("offset", 0))
        page = rows[off : off + size]
        if params.get("select"):
            keep = set(params["select"].split(",")) | {"id"}
            page = [{k: v for k, v in r.items() if k in keep} for r in page]
        return httpx.Response(
            200,
            content=json.dumps({"total": total, "list": page}),
            headers={"Content-Type": "application/json"},
        )
