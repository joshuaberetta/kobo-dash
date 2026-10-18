"""The owner API (api.py), as kobo-mcp's tools will call it."""

from tests.conftest import DASH, sign

UID = "aSdC4SCvbJDZArVRktLDU"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def create(client, title="Sports survey", uid=UID, **claims):
    claims.setdefault("asset", uid)
    return await client.post(
        "/api/dashboards", json={"asset_uid": uid, "title": title}, headers=bearer(sign(**claims))
    )


async def test_create_makes_an_offline_dashboard(client):
    resp = await create(client)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["access"] == "offline"
    assert body["asset_uid"] == UID
    assert body["title"] == "Sports survey"
    assert body["view_url"] == f"{DASH}/d/{body['slug']}"
    assert body["admin_url"] == f"{DASH}/admin/d/{body['slug']}"
    assert resp.headers["cache-control"] == "no-store"


async def test_create_needs_the_asset_claim_for_that_project(client):
    assert (await create(client, asset=None)).status_code == 403
    assert (await create(client, asset="aOtherProject123")).status_code == 403


async def test_create_checks_its_arguments(client):
    assert (await create(client, title="  ")).status_code == 400
    assert (await create(client, uid="../etc", asset="../etc")).status_code == 400
    resp = await client.post("/api/dashboards", content=b"{nope", headers=bearer(sign(asset=UID)))
    assert resp.status_code == 400


async def test_without_a_valid_assertion_nothing_happens(client):
    assert (await client.post("/api/dashboards", json={"asset_uid": UID})).status_code == 401
    resp = await client.post(
        "/api/dashboards", json={"asset_uid": UID, "title": "x"}, headers=bearer(sign("login"))
    )
    assert resp.status_code == 401
    listed = await client.get("/api/dashboards", headers=bearer(sign()))
    assert listed.json() == {"dashboards": []}


async def test_list_shows_only_the_callers_dashboards(client):
    await create(client, title="Alice's")
    await create(client, title="Bob's", usr="bob", sub="kf.kobotoolbox.org/bob")
    await create(client, title="Alice on eu", srv="https://eu.kobotoolbox.org")
    resp = await client.get("/api/dashboards", headers=bearer(sign()))
    assert [d["title"] for d in resp.json()["dashboards"]] == ["Alice's"]


async def test_get_and_refresh(client):
    created = (await create(client)).json()
    slug = created["slug"]
    got = await client.get(f"/api/dashboards/{slug}", headers=bearer(sign()))
    assert got.status_code == 200
    assert got.json()["data"]["status"] == "waiting"
    first = await client.post(f"/api/dashboards/{slug}/refresh", headers=bearer(sign()))
    assert first.status_code == 202
    again = await client.post(f"/api/dashboards/{slug}/refresh", headers=bearer(sign()))
    assert again.status_code == 429
    other = await client.get(
        f"/api/dashboards/{slug}", headers=bearer(sign(usr="eve", sub="kf.kobotoolbox.org/eve"))
    )
    assert other.status_code == 404


async def test_me_details_revisions_and_delete(client, kobo):
    from tests.sample import CONTENT, rows
    from tests.test_spec import GOOD

    kobo.load(CONTENT, rows())
    created = (await create(client)).json()
    slug = created["slug"]
    me = (await client.get("/api/me", headers=bearer(sign()))).json()
    assert me["username"] == "alice" and me["dashboard_account"] is None
    put = await client.put(
        f"/api/dashboards/{slug}/spec", json={"spec": GOOD}, headers=bearer(sign())
    )
    assert put.status_code == 200
    details = (await client.get(f"/api/dashboards/{slug}", headers=bearer(sign()))).json()
    assert details["spec_revision"] == put.json()["revision"]
    assert details["effective_access"] == "offline" and details["boundaries"] == []
    revs = (await client.get(f"/api/dashboards/{slug}/revisions", headers=bearer(sign()))).json()
    assert [r["author"] for r in revs["revisions"]] == ["mcp"]
    again = await client.post(
        f"/api/dashboards/{slug}/revisions/{revs['current']}/restore", headers=bearer(sign())
    )
    assert again.status_code == 200 and again.json()["restored"] == revs["current"]
    # Delete needs an assertion that names this dashboard.
    assert (
        await client.delete(f"/api/dashboards/{slug}", headers=bearer(sign()))
    ).status_code == 403
    assert (
        await client.delete(f"/api/dashboards/{slug}", headers=bearer(sign(delete="other")))
    ).status_code == 403
    gone = await client.delete(f"/api/dashboards/{slug}", headers=bearer(sign(delete=slug)))
    assert gone.status_code == 200 and gone.json()["deleted"] == slug
    assert (await client.get(f"/api/dashboards/{slug}", headers=bearer(sign()))).status_code == 404
