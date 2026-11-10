"""feeds.py: EspoCRM records kept as library tables (plans/espo-source-plan.md, step 3),
read through a connection's API user from a fake EspoCRM (tests/fake_espo.py)."""

from datetime import UTC, datetime, timedelta

import pytest
import respx
from sqlalchemy import select, update

from kobo_dash import db, espo, feeds, poller, tables, views, worker
from kobo_dash.models import EspoFeed, Table
from tests import helpers, sample2
from tests.conftest import sign
from tests.fake_espo import KEY, URL, FakeEspo, site
from tests.fake_kobo import FakeKobo
from tests.test_api import bearer
from tests.test_tables import BOB

FIELDS = [
    "name",
    "siteCode",
    "status",
    "needs",
    "people",
    "latitude",
    "longitude",
    "lastVisit",
    "project",
]


@pytest.fixture
def fakes(monkeypatch):
    async def addresses(host):
        return ["93.184.216.34"]

    monkeypatch.setattr(espo, "_addresses", addresses)
    e, k = FakeEspo(), FakeKobo()
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        e.mount(router)
        k.mount(router)
        yield e, k


async def _feed(**kw):
    o = await helpers.owner()
    async with db.session() as s:
        await espo.save(s, o, "ETC", URL, KEY)
        f = await feeds.create(s, o, "ETC", "etc_sites", "CSite", kw.pop("fields", FIELDS), **kw)
        return o, f.id


async def _table(key="etc_sites"):
    async with db.session() as s:
        t = await s.scalar(select(Table).where(Table.key == key))
        return t, [r for _, r in await tables.rows(s, t)]


async def test_a_feed_is_a_table_of_the_records(fakes):
    await _feed()
    t, rows = await _table()
    assert (t.source, t.version, t.row_count, t.name) == ("espo", 1, 3, "ETC: CSite")
    kinds = {c["id"]: c["kind"] for c in t.columns}
    assert kinds == {
        "id": "text",
        "name": "text",
        "site_code": "text",
        "status": "select_one",
        "needs": "select_multiple",
        "people": "number",
        "latitude": "number",
        "longitude": "number",
        "last_visit": "date",
        "project": "text",
        "project_id": "text",
        "location": "geo",
        "modified_at": "date",
    }
    labels = {c["id"]: c["label"] for c in t.columns}
    # EspoCRM's labels where it has them (its I18n), the field's name where it hasn't
    assert (labels["site_code"], labels["last_visit"], labels["people"]) == ("Site code", "Last visit", "people")
    status = next(c for c in t.columns if c["id"] == "status")
    assert status["choices"] == {
        "planned": "Planned",
        "operational": "Operational",
        "needs_repair": "Needs repair",
    }
    assert rows[0] == {
        "id": "site0001",
        "name": "Site 1",
        "site_code": "S-1",
        "status": "operational",
        "needs": "water",
        "people": "10",
        "latitude": "18.01",
        "longitude": "-76.8",
        "last_visit": "2026-11-01",
        "project": "ETC",
        "project_id": "prj1",
        "location": "18.01 -76.8",
        "modified_at": "2026-11-01T10:01:00",
    }
    typed = tables.typed(t, list(enumerate(rows, 1)))
    assert typed[0]["people"] == 10 and typed[0]["location"] == "18.01 -76.8"


async def test_what_a_feed_cant_carry_or_read(fakes):
    e, _ = fakes
    with pytest.raises(espo.EspoProblem, match="photos is a attachmentMultiple"):
        await _feed(fields=["name", "photos"])
    with pytest.raises(espo.EspoProblem, match="no field 'secret'"):
        await _feed(fields=["name", "secret"])
    o = await helpers.owner("ann")  # (the failed feeds above rolled back their connection)
    async with db.session() as s:
        await espo.save(s, o, "ETC", URL, KEY)
        with pytest.raises(espo.EspoProblem, match="can't read CActivity"):
            await feeds.create(s, o, "ETC", "acts", "CActivity", ["name"])
        with pytest.raises(espo.EspoProblem, match="where is a list|type is one of"):
            await feeds.create(
                s, o, "ETC", "x", "CSite", ["name"], where=[{"type": "drop", "attribute": "x"}]
            )


async def test_polls_read_again_only_when_espocrm_changed(fakes):
    e, _ = fakes
    _, fid = await _feed()
    before = len(e.requests)
    assert await feeds.poll(fid) == feeds.OK
    assert len(e.requests) - before == 1  # the count and newest change only
    t, _ = await _table()
    assert t.version == 1
    e.rows["CSite"][0].update(status="needs_repair", modifiedAt="2026-11-02 09:00:00")  # an edit
    await feeds.poll(fid)
    t, rows = await _table()
    assert (t.version, rows[0]["status"]) == (2, "needs_repair")
    e.rows["CSite"].append(site(4))  # an addition
    await feeds.poll(fid)
    e.rows["CSite"] = [r for r in e.rows["CSite"] if r["id"] != "site0002"]  # a deletion
    await feeds.poll(fid)
    t, rows = await _table()
    assert (t.version, [r["id"] for r in rows]) == (4, ["site0001", "site0003", "site0004"])


async def test_a_filter_and_many_pages(fakes):
    e, _ = fakes
    e.rows["CSite"] = [site(n, status="planned" if n % 3 else "operational") for n in range(1, 451)]
    await _feed(where=[{"type": "equals", "attribute": "status", "value": "planned"}])
    t, rows = await _table()
    assert t.row_count == 300 and {r["status"] for r in rows} == {"planned"}
    pages = [r for r in e.requests if r.url.params.get("maxSize") == "200"]
    assert len(pages) == 2  # 300 rows: 200 + 100, never more than EspoCRM's 200 a page


async def test_a_revoked_key_or_espocrm_down_keeps_the_data(fakes):
    e, _ = fakes
    _, fid = await _feed()
    e.down = True
    assert await feeds.poll(fid) == feeds.FAILING
    e.down = False
    e.users.pop(KEY)
    assert await feeds.poll(fid) == feeds.KEY_REFUSED
    async with db.session() as s:
        f = await s.get(EspoFeed, fid)
        assert f.connection.status == espo.KEY_REFUSED and f.failures == 1
        assert f.next_poll_at > datetime.now(UTC) + timedelta(minutes=50)
    t, rows = await _table()
    assert len(rows) == 3


async def test_access_taken_away_in_espocrm(fakes):
    e, _ = fakes
    _, fid = await _feed()
    e.reads[KEY] = set()
    e.rows["CSite"][0]["modifiedAt"] = "2026-11-03 00:00:00"
    assert await feeds.poll(fid) == feeds.NO_ACCESS
    async with db.session() as s:
        assert "may not read CSite" in (await s.get(EspoFeed, fid)).last_error


async def test_a_feeds_table_is_its_feeds_only(fakes):
    o, _ = await _feed()
    async with db.session() as s:
        with pytest.raises(tables.TableProblem, match="EspoCRM feed's table"):
            await tables.put(s, o, "etc_sites", "Mine", [{"id": "a", "kind": "text"}], [{"a": "1"}])
        with pytest.raises(espo.EspoProblem, match="table etc_sites already"):
            await feeds.create(s, o, "ETC", "etc_sites", "CSite", ["name"])
        f = await feeds.update(s, o, "etc_sites", fields=["name", "status"])
        # Read again now, with only those fields (a column the owner had keeps its settings)
        rows = [r for _, r in await tables.rows(s, f.table)]
        assert f.table.version == 2 and set(rows[0]) == {"id", "name", "status", "modified_at"}
        await feeds.remove(s, o, "etc_sites")
        assert await s.scalar(select(EspoFeed)) is None and await s.scalar(select(Table)) is None


async def test_the_worker_polls_due_feeds(fakes):
    e, _ = fakes
    _, fid = await _feed()
    async with db.session() as s:
        await s.execute(
            update(EspoFeed).values(next_poll_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    e.rows["CSite"][1].update(people=999, modifiedAt="2026-11-05 00:00:00")
    assert await worker.run_once() >= 1
    t, rows = await _table()
    assert t.version == 2 and rows[1]["people"] == "999"


async def test_a_feed_on_a_dashboard_map(client, fakes):
    _, k = fakes
    views.clear_caches()
    k.load(sample2.CONTENT, sample2.rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        await espo.save(s, o, "ETC", URL, KEY)
        await feeds.create(s, o, "ETC", "etc_sites", "CSite", FIELDS)
    added = await client.post(
        f"/api/dashboards/{d.slug}/sources",
        json={"table": "etc_sites", "alias": "etc_sites"},
        headers=bearer(sign(**BOB)),
    )
    assert added.status_code == 201, added.text
    spec = {
        "datasets": [{"id": "s", "from": [{"source": "etc_sites"}]}],
        "pages": [
            {
                "id": "p",
                "rows": [
                    {
                        "widgets": [
                            {"id": "m", "type": "map", "dataset": "s", "field": "location"},
                            {"id": "b", "type": "bar", "dataset": "s", "field": "status"},
                        ]
                    }
                ],
            }
        ],
    }
    saved = await client.put(
        f"/api/dashboards/{d.slug}/spec", json={"spec": spec}, headers=bearer(sign(**BOB))
    )
    assert saved.status_code == 200 and saved.json()["problems"] == [], saved.text
    page = (
        await client.get(f"/api/dashboards/{d.slug}/widgets", headers=bearer(sign(**BOB)))
    ).json()
    [[shown, bars]] = page["rows"]
    assert len(shown["points"]) == 3
    assert {c["label"]: c["count"] for c in bars["categories"]}["Operational"] == 3


# -- through the API, as kobo-mcp's EspoCRM tools ----------------------------------------


async def test_the_api_lists_makes_changes_and_removes_feeds(client, fakes):
    o = await helpers.owner("bob")
    async with db.session() as s:
        await espo.save(s, o, "ETC", URL, KEY)

    async def call(method, path, **kw):
        return await client.request(method, path, headers=bearer(sign(**BOB)), **kw)

    listed = await call("GET", "/api/espo")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert [c["name"] for c in body["connections"]] == ["ETC"] and body["feeds"] == []
    assert KEY not in listed.text and body["add_connections_at"].endswith("/admin#espo")
    made = await call(
        "POST",
        "/api/espo/feeds",
        json={
            "connection": "ETC",
            "key": "etc_sites",
            "entity": "CSite",
            "fields": FIELDS,
            "name": "ETC sites",
        },
    )
    assert made.status_code == 201, made.text
    got = made.json()
    assert (got["rows"], got["entity"], got["status"], len(got["sample"])) == (3, "CSite", "ok", 3)
    bad = await call(
        "POST",
        "/api/espo/feeds",
        json={"connection": "ETC", "key": "x", "entity": "CSite", "fields": ["photos"]},
    )
    assert bad.status_code == 400 and "can't carry" in bad.json()["error"]
    nope = await call(
        "POST",
        "/api/espo/feeds",
        json={"connection": "Nope", "key": "y", "entity": "CSite", "fields": ["name"]},
    )
    assert nope.status_code == 400 and "No EspoCRM connection" in nope.json()["error"]
    changed = await call(
        "PATCH",
        "/api/espo/feeds/etc_sites",
        json={"where": [{"type": "equals", "attribute": "siteCode", "value": "S-2"}]},
    )
    assert changed.status_code == 200 and changed.json()["rows"] == 1, changed.text
    gone = await call("DELETE", "/api/espo/feeds/etc_sites")
    assert gone.status_code == 200 and (await call("GET", "/api/espo")).json()["feeds"] == []
    anon = await client.get("/api/espo")
    assert anon.status_code == 401
