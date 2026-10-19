"""The layout editor's API (editor.py): load, preview a draft, page a draft's table, save
with a conflict check, all behind the admin session and its CSRF header."""

import copy

import pytest
from sqlalchemy import select

from kobo_dash import db, views
from kobo_dash.models import Dashboard, SpecRevision
from tests.test_settings import dash  # noqa: F401  (fixture)
from tests.test_spec import GOOD


@pytest.fixture
async def editor(client, kobo, dash):  # noqa: F811
    from tests.test_admin import signed_in

    await signed_in(client, kobo)
    loaded = (await client.get(f"/admin/api/d/{dash}/layout")).json()
    headers = {"X-CSRF-Token": loaded["csrf"]}

    async def call(method, path, json=None, **kw):
        return await client.request(
            method, f"/admin/api/d/{dash}{path}", json=json, headers=headers, **kw
        )

    call.loaded = loaded
    return call


async def test_load_gives_the_layout_and_the_fields(editor):
    body = editor.loaded
    assert body["spec"]["pages"][0]["id"] == "p1"
    assert isinstance(body["revision"], int)
    by_xpath = {f["xpath"]: f for f in body["fields"]}
    assert by_xpath["g/sport"]["kind"] == "select_one"
    assert {c["name"] for c in by_xpath["g/sport"]["choices"]} >= {"swim", "golf"}
    assert by_xpath["_submission_time"]["meta"] is True
    assert body["dashboard"]["settings_url"].startswith("/admin/d/")


async def test_preview_computes_an_unsaved_draft(editor, dash):  # noqa: F811
    draft = copy.deepcopy(GOOD)
    draft["pages"][0]["rows"].insert(
        0, {"widgets": [{"id": "new", "type": "bar", "field": "region", "title": "Regions"}]}
    )
    resp = await editor("POST", "/preview", {"spec": draft, "page": "p1"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    first = body["rows"][0][0]
    assert first["id"] == "new" and first["title"] == "Regions"
    # GOOD's base (a validation status exists) keeps 5 of the 10 rows.
    assert sum(c["count"] for c in first["categories"]) == 5
    assert body["problems"] == [] and body["spec_revision"] is None
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        spec, _ = await views.current_spec(s, d)
    assert spec.widget("new") is None  # nothing was saved


async def test_preview_reports_problems_and_invalid_drafts(editor):
    draft = copy.deepcopy(GOOD)
    draft["pages"][0]["rows"][0]["widgets"][2]["field"] = "nope"
    resp = await editor("POST", "/preview", {"spec": draft})
    assert resp.status_code == 200
    assert any("nope" in p for p in resp.json()["problems"])
    draft["pages"][0]["rows"][0]["widgets"][0]["type"] = "pie"
    resp = await editor("POST", "/preview", {"spec": draft})
    assert resp.status_code == 400 and resp.json()["problems"]


async def test_a_draft_table_pages(editor):
    draft = copy.deepcopy(GOOD)
    draft["pages"][0]["rows"][2]["widgets"][0]["options"] = {"page_size": 3}
    resp = await editor("POST", "/rows", {"spec": draft, "widget": "tbl", "page": 2})
    assert resp.status_code == 200, resp.text
    # 5 rows pass GOOD's base: page 2 of 3 per page holds 2.
    assert resp.json()["page"] == 2 and len(resp.json()["rows"]) == 2


async def test_save_makes_an_admin_revision_and_checks_the_base(editor, dash):  # noqa: F811
    base = editor.loaded["revision"]
    draft = copy.deepcopy(GOOD)
    draft["pages"][0]["rows"].reverse()
    resp = await editor("PUT", "/layout", {"spec": draft, "revision": base})
    assert resp.status_code == 200, resp.text
    new = resp.json()["revision"]
    async with db.session() as s:
        rev = await s.get(SpecRevision, new)
        assert rev.author == "admin" and rev.note == "Layout edited"
        assert rev.spec["pages"][0]["rows"][0]["widgets"][0]["id"] == "tbl"
    # The same base again: someone (here, us) saved since.
    stale = await editor("PUT", "/layout", {"spec": draft, "revision": base})
    assert stale.status_code == 409 and stale.json()["revision"] == new


async def test_writes_need_the_csrf_header(client, editor, dash):  # noqa: F811
    resp = await client.put(
        f"/admin/api/d/{dash}/layout", json={"spec": GOOD, "revision": editor.loaded["revision"]}
    )
    assert resp.status_code == 403
    resp = await client.post(f"/admin/api/d/{dash}/preview", json={"spec": GOOD})
    assert resp.status_code == 403


async def test_signed_out_and_strangers_get_nothing(client, dash):  # noqa: F811
    resp = await client.get(f"/admin/api/d/{dash}/layout")
    assert resp.status_code == 401
    resp = await client.get(f"/admin/d/{dash}/layout")
    assert resp.status_code == 303 and resp.headers["location"] == "/auth/login"


async def test_the_shell_has_a_strict_csp(client, editor, dash):  # noqa: F811
    resp = await client.get(f"/admin/d/{dash}/layout")
    assert resp.status_code in (200, 503)  # 503 where the frontend isn't built
    if resp.status_code == 200:
        csp = resp.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp


async def test_preview_and_fields_with_calculated_fields(editor):
    from tests.test_calc import STATUS

    draft = copy.deepcopy(GOOD)
    draft["base"] = []
    draft["calculated"] = [STATUS]
    draft["filters"] = [{"id": "v", "field": "calc:status", "kind": "select"}]
    draft["pages"][0]["rows"].insert(
        0, {"widgets": [{"id": "st", "type": "tiles", "field": "calc:status"}]}
    )
    resp = await editor("POST", "/preview", {"spec": draft, "filters": {"v": ["none"]}})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["problems"] == []
    tiles = body["rows"][0][0]
    # Like bars, tiles keep the categories the filter leaves empty.
    assert [(c["label"], c["count"]) for c in tiles["categories"]] == [
        ("Approved", 0),
        ("Not validated", 5),
    ]
    assert {c["name"] for c in body["filters"][0]["choices"]} == {"approved", "none"}
    saved = await editor("PUT", "/layout", {"spec": draft, "revision": editor.loaded["revision"]})
    assert saved.status_code == 200
    fields = (await editor("GET", "/layout")).json()["fields"]
    status = next(f for f in fields if f["xpath"] == "calc:status")
    assert status["calculated"] and status["kind"] == "select_one"


async def test_load_gives_the_saved_style(client, editor, dash):  # noqa: F811
    assert editor.loaded["theme"]["style"] == "standard" and "vars" not in editor.loaded["theme"]
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        await views.save_spec(s, d, {**GOOD, "theme": {"style": "lagoon"}}, "mcp")
    loaded = (await client.get(f"/admin/api/d/{dash}/layout")).json()
    assert loaded["theme"]["type"] == "light"
    assert loaded["theme"]["vars"]["light"]["--header-bg"] == "#14545a"
