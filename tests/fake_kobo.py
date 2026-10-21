"""An in-memory Kobo for poller tests, mounted with respx: the asset detail and `/data/`
with the `query` subset the poller uses ($gt/$in on _id), `fields`, `sort`, `limit` and
`start` paging with `next` URLs, as Kobo does them."""

import json
import uuid
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import respx

KF = "https://kf.kobotoolbox.org"
UID = "aSdC4SCvbJDZArVRktLDU"
GOOD, OWNER_TOKEN = "dash-token-0123456789abcdef0123456789abcd", "owner-token-0123456789abcdef"


class FakeKobo:
    def __init__(self, uid: str = UID) -> None:
        self.uid = uid
        self.rows: dict[int, dict[str, Any]] = {}
        self.next_id = 100
        self.version = "v1"
        self.status = 200  # forced status for every call, e.g. 401, 404, 503
        self.calls: list[str] = []
        self.users = {GOOD: "bob_dash", OWNER_TOKEN: "bob"}
        self.content: dict[str, Any] = {"survey": [{"type": "text", "name": "sport"}]}
        self.owner = "bob"
        # username -> permission codenames, as permission rows on the asset (KB §10)
        self.perms: dict[str, list[str]] = {"bob_dash": ["view_asset", "view_submissions"]}
        # Other projects on the same server (`another`), each served by its own fake.
        self.others: dict[str, FakeKobo] = {}

    def load(self, content: dict[str, Any], rows: list[dict[str, Any]]) -> None:
        """Serve this form and these submissions (each with its `_id`)."""
        self.content = content
        for row in rows:
            self.rows[row["_id"]] = {"meta/instanceID": f"uuid:{row['_id']}", **row}
        self.next_id = max([self.next_id, *self.rows])

    # -- changing the project ----------------------------------------------

    def add(self, **answers: Any) -> int:
        self.next_id += 1
        i = self.next_id
        self.rows[i] = {
            "_id": i,
            "_uuid": str(uuid.uuid4()),
            "meta/instanceID": f"uuid:{uuid.uuid4()}",
            "_submission_time": f"2026-10-18T20:{i % 60:02d}:00",
            "_validation_status": {},
            **answers,
        }
        return i

    def edit(self, i: int, **answers: Any) -> None:
        row = self.rows[i]
        row.update(answers)
        row["meta/deprecatedID"] = row["meta/instanceID"]
        row["meta/instanceID"] = f"uuid:{uuid.uuid4()}"
        row["_uuid"] = str(uuid.uuid4())

    def validate(self, i: int, uid: str = "validation_status_approved") -> None:
        self.rows[i]["_validation_status"] = {"uid": uid, "label": "Approved"}

    def delete(self, i: int) -> None:
        del self.rows[i]

    # -- serving -------------------------------------------------------------

    def asset(self) -> dict[str, Any]:
        times = [r["_submission_time"] for r in self.rows.values() if r.get("_submission_time")]
        return {
            "uid": self.uid,
            "name": "Sports survey",
            "deployed_version_id": self.version,
            "deployment__submission_count": len(self.rows),
            "deployment__last_submission_time": max(times) if times else None,
            "content": self.content,
            "owner__username": self.owner,
            "permissions": [
                {
                    "user": f"{KF}/api/v2/users/{user}/?format=json",
                    "permission": f"{KF}/api/v2/permissions/{codename}/?format=json",
                }
                for user, codenames in self.perms.items()
                for codename in codenames
            ],
        }

    def another(self, uid: str) -> "FakeKobo":
        """A second project on this server, sharing its users and tokens."""
        other = self.others[uid] = FakeKobo(uid)
        other.users = self.users
        return other

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        for uid, other in self.others.items():
            if url.path.startswith(f"/api/v2/assets/{uid}/"):
                return other.handle(request)
        self.calls.append(url.path)
        if self.status != 200:
            return httpx.Response(self.status, json={"detail": "nope"})
        token = request.headers.get("authorization", "").removeprefix("Token ")
        if token not in self.users:
            return httpx.Response(401, json={"detail": "Invalid token."})
        if url.path == "/me/":
            return httpx.Response(200, json={"username": self.users[token]})
        if url.path == f"/api/v2/assets/{self.uid}/":
            return httpx.Response(200, json=self.asset())
        if url.path == f"/api/v2/assets/{self.uid}/data/":
            return httpx.Response(200, json=self.data(parse_qs(url.query)))
        return httpx.Response(404, json={"detail": "Not found."})

    def data(self, q: dict[str, list[str]]) -> dict[str, Any]:
        rows = list(self.rows.values())
        query = json.loads(q.get("query", ["{}"])[0])
        cond = query.get("_id", {})
        if "$gt" in cond:
            rows = [r for r in rows if r["_id"] > cond["$gt"]]
        if "$in" in cond:
            rows = [r for r in rows if r["_id"] in cond["$in"]]
        rows.sort(key=lambda r: r["_id"])
        if "fields" in q:
            # Kobo also returns _id, _uuid and meta/rootUuid unasked (KB §5.1).
            keep = set(json.loads(q["fields"][0])) | {"_id", "_uuid"}
            rows = [{k: v for k, v in r.items() if k in keep} for r in rows]
        limit, start = int(q.get("limit", ["100"])[0]), int(q.get("start", ["0"])[0])
        page = rows[start : start + limit]
        nxt = None
        if start + limit < len(rows):
            params = {k: v[0] for k, v in q.items()} | {"start": str(start + limit)}
            nxt = f"{KF}/api/v2/assets/{self.uid}/data/?{urlencode(params)}"
        return {"count": len(rows), "next": nxt, "previous": None, "results": page}

    def mount(self, router: respx.Router) -> None:
        router.route(host="kf.kobotoolbox.org").mock(side_effect=self.handle)
