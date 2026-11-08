"""Uploaded tables (tables.py, tables_admin.py; plans/datasets-plan.md step 4): reading
files, kinds, the library in the admin page and through the API, tables as sources
joined to a project, live updates, and the exposure flags."""

import json

import pytest
from sqlalchemy import select

from kobo_dash import boundaries, dashboards, db, poller, tables, views
from kobo_dash.live import Broker
from kobo_dash.models import Dashboard, Table
from tests import helpers, sample2, test_sources
from tests.conftest import sign
from tests.test_api import bearer

BOB = test_sources.BOB

# Kobo's own CSV export (KB §7.1): `;`, CRLF, every cell quoted, labels as headers.
KOBO_EXPORT = (
    b'"_id";"Household ID";"District";"Household size";"_submission_time"\r\n'
    b'"101";"HH-01";"North";"4";"2026-03-01T09:00:00"\r\n'
    b'"102";"HH-02";"South";"6";"2026-03-02T09:30:00"\r\n'
    b'"103";"HH-03";"North";"";"2026-03-03T10:00:00"\r\n'
)

# Excel's "CSV UTF-8": a BOM, commas, accents; ids with leading zeros; dates as dd/mm/yyyy.
BOM_FILE = (
    "﻿Code,Name,Target,Visit date,Region\n"
    "007,Kibera Est,120,01/03/2026,Nairobi\n"
    "012,Mathare,80,15/03/2026,Nairobi\n"
    "031,Kisumu Ndogo,45,02/04/2026,Kisumu\n"
    "040,Ñgong,60,10/04/2026,Nairobi\n"
).encode()


def test_a_kobo_export():
    columns, rows = tables.parse(KOBO_EXPORT)
    assert [(c["id"], c["label"], c["kind"]) for c in columns] == [
        ("id", "_id", "number"),
        ("household_id", "Household ID", "text"),
        ("district", "District", "select_one"),
        ("household_size", "Household size", "number"),
        ("submission_time", "_submission_time", "date"),
    ]
    assert columns[2]["choices"] == {"North": "North", "South": "South"}
    assert rows[2] == {
        "id": "103",
        "household_id": "HH-03",
        "district": "North",
        "submission_time": "2026-03-03T10:00:00",
    }


def test_a_bom_utf8_file():
    columns, rows = tables.parse(BOM_FILE)
    kinds = {c["id"]: (c["kind"], c.get("format")) for c in columns}
    assert kinds == {
        "code": ("text", None),  # leading zeros: an id, not a number
        "name": ("text", None),
        "target": ("number", None),
        "visit_date": ("date", "dd/mm/yyyy"),
        "region": ("select_one", None),
    }
    assert rows[3]["name"] == "Ñgong"
    t = type("T", (), {"columns": columns})()
    typed = tables.typed(t, list(enumerate(rows, 1)))
    assert typed[0] == {
        "_id": 1,
        "code": "007",
        "name": "Kibera Est",
        "target": 120,
        "visit_date": "2026-03-01",
        "region": "Nairobi",
    }


@pytest.mark.parametrize(
    "raw,message",
    [
        ("Code;Nom\n1;Élodie\n".encode("cp1252"), "isn't UTF-8"),
        (b"PK\x03\x04rest", "Excel files aren't supported"),
        (b"", "empty"),
        (b"a,b,A\n1,2,3\n", "the same column name"),
        (b"a,,c\n1,2,3\n", "Column 2 has no header"),
        (b"a,b\n1,2,3\n", "Row 2 has more values"),
        (b"a\n" + b"x" * 11_000_000, "under 10 MB"),
    ],
)
def test_refused(raw, message):
    with pytest.raises(tables.TableProblem, match=message):
        tables.parse(raw)


def test_merge_keeps_what_the_owner_set():
    before = [
        {"id": "code", "label": "Site code", "kind": "select_one", "choices": {"007": "Kibera"}},
        {"id": "target", "label": "Target", "kind": "text"},
    ]
    now, _ = tables.parse(BOM_FILE)
    merged = {c["id"]: c for c in tables.merge(before, now)}
    assert merged["code"]["label"] == "Site code" and merged["code"]["kind"] == "select_one"
    assert merged["code"]["choices"]["007"] == "Kibera"
    assert merged["target"]["kind"] == "text"  # the owner said so
    assert merged["visit_date"]["kind"] == "date"  # new to the table: inferred


# -- the admin page -----------------------------------------------------------------


@pytest.fixture
async def signed(client, kobo):
    from tests.test_admin import signed_in

    views.clear_caches()
    kobo.load(sample2.CONTENT, sample2.rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    return await signed_in(client, kobo), d.slug


async def test_upload_confirm_kinds_add_and_delete(client, signed):
    csrf, slug = signed
    files = {"file": ("sites.csv", BOM_FILE, "text/csv")}
    resp = await client.post(
        "/admin/tables",
        data={"csrf": csrf, "key": "sites", "name": "Sites"},
        files=files,
        follow_redirects=True,
    )
    assert resp.status_code == 200 and "Saved Sites: 4 rows, version 1" in resp.text
    assert "Kibera Est" in resp.text and "dd/mm/yyyy" in resp.text
    # The owner corrects a kind: region is free text after all.
    data = {"csrf": csrf, "count": "5"}
    for n, (cid, kind) in enumerate(
        [
            ("code", "text"),
            ("name", "text"),
            ("target", "number"),
            ("visit_date", "date"),
            ("region", "text"),
        ]
    ):
        data |= {f"id_{n}": cid, f"label_{n}": cid.title(), f"kind_{n}": kind}
    data["format_3"] = "dd/mm/yyyy"
    resp = await client.post("/admin/tables/sites/columns", data=data, follow_redirects=True)
    assert "Saved the columns" in resp.text
    async with db.session() as s:
        t = await tables.get(s, (await helpers.owner("bob")).id, "sites")
        assert t.version == 2 and t.columns[4]["kind"] == "text" and t.columns[0]["label"] == "Code"

    home = (await client.get("/admin")).text
    assert 'id="tables"' in home and "/admin/tables/sites" in home
    page = (await client.get(f"/admin/d/{slug}")).text
    assert "Add a table" in page
    resp = await client.post(
        f"/admin/d/{slug}/sources/table",
        data={"csrf": csrf, "table": "sites", "alias": "sites"},
        follow_redirects=True,
    )
    assert "reads the table as sites" in resp.text
    resp = await client.post(
        "/admin/tables/sites/delete", data={"csrf": csrf}, follow_redirects=True
    )
    assert "Dashboards read this table: Sports" in resp.text
    await client.post(
        f"/admin/d/{slug}/sources/remove",
        data={"csrf": csrf, "alias": "sites"},
        follow_redirects=True,
    )
    resp = await client.post(
        "/admin/tables/sites/delete", data={"csrf": csrf}, follow_redirects=True
    )
    assert "Deleted the table Sites" in resp.text


async def test_a_cp1252_upload_is_refused_in_the_page(client, signed):
    csrf, _ = signed
    files = {"file": ("x.csv", "Code;Nom\n1;Élodie\n".encode("cp1252"), "text/csv")}
    resp = await client.post(
        "/admin/tables", data={"csrf": csrf, "key": "x"}, files=files, follow_redirects=True
    )
    assert resp.status_code == 400 and "CSV UTF-8" in resp.text


# -- through the API, as the agent: a targets table joined to a choropleth ---------------


async def _call(client, method, path, **kw):
    return await client.request(method, path, headers=bearer(sign(**BOB)), **kw)


async def test_an_agents_targets_table_joins_a_choropleth(client, signed):
    _, slug = signed
    put = await _call(
        client,
        "PUT",
        "/api/tables/targets",
        json={
            "name": "Interview targets",
            "columns": [{"id": "area", "label": "Area code"}, {"id": "target", "kind": "number"}],
            "rows": [["N1", 10], ["S1", 4]],
        },
    )
    assert put.status_code == 200, put.text
    assert [c["kind"] for c in put.json()["columns"]] == ["text", "number"]
    added = await _call(
        client,
        "POST",
        f"/api/dashboards/{slug}/sources",
        json={"table": "targets", "alias": "targets"},
    )
    assert added.status_code == 201, added.text
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        raw = json.dumps(sample2.GEOJSON).encode()
        await boundaries.save(s, d, "areas", raw, "pcode")
    choropleth = {
        "id": "map",
        "type": "choropleth",
        "dataset": "survey",
        "field": "area",
        "boundary": "areas",
        "tooltip": {
            "extra": [
                {"id": "target", "label": "Target", "measure": {"op": "max", "field": "t:target"}}
            ]
        },
    }
    spec = {
        "datasets": [
            {
                "id": "survey",
                "from": [{"source": "main"}],
                "steps": [
                    {
                        "op": "lookup",
                        "dataset": "targets_ds",
                        "as": "t",
                        "on": [{"field": "area", "other": "area"}],
                        "fields": ["target"],
                    }
                ],
            }
        ],
        "pages": [{"id": "p", "rows": [{"widgets": [choropleth]}]}],
    }
    spec["datasets"].insert(0, {"id": "targets_ds", "from": [{"source": "targets"}]})
    saved = await _call(client, "PUT", f"/api/dashboards/{slug}/spec", json={"spec": spec})
    assert saved.status_code == 200 and saved.json()["problems"] == [], saved.text
    page = (await _call(client, "GET", f"/api/dashboards/{slug}/widgets")).json()
    [[shaded]] = page["rows"]
    areas = {a["code"]: (a["count"], a.get("tip", {}).get("target")) for a in shaded["areas"]}
    # XX isn't in the layer (the Details tab lists it), nor in the targets.
    assert areas == {"N1": (3, 10), "S1": (2, 4), "XX": (1, None)}
    details = (await _call(client, "GET", f"/api/dashboards/{slug}")).json()
    lookup = details["datasets"][1]["report"]["steps"][0]
    # Row 6's area (XX) isn't in the targets: one of six unmatched.
    assert (lookup["matched"], lookup["unmatched"], lookup["unmatched_samples"]) == (5, 1, ["XX"])

    got = (await _call(client, "GET", "/api/tables/targets")).json()
    assert got["sample"] == [{"area": "N1", "target": "10"}, {"area": "S1", "target": "4"}]
    assert got["read_by"] == ["Sports"]
    patch = await _call(
        client,
        "PATCH",
        "/api/tables/targets/columns",
        json={"columns": [{"id": "area", "kind": "select_one", "choices": {"N1": "North"}}]},
    )
    assert patch.status_code == 200 and patch.json()["version"] == 2
    assert patch.json()["columns"][0]["choices"] == {"N1": "North", "S1": "S1"}
    too_many = await _call(
        client,
        "PUT",
        "/api/tables/big",
        json={"columns": ["a"], "rows": [[i] for i in range(tables.MAX_AGENT_ROWS + 1)]},
    )
    assert too_many.status_code == 400 and "admin page" in too_many.json()["error"]


def test_geo_inferred_select_multiple_declared():
    columns, rows = tables.parse(
        b"site,where,needs\nS1,18.01 -76.80 12 5,water food\nS2,18.40 -77.10,water\n"
        b"S3,17.99 -76.79,shelter\n"
    )
    assert [c["kind"] for c in columns] == ["text", "geo", "text"]  # needs: never guessed
    cols, out = tables.declared(
        [{"id": "needs", "kind": "select_multiple"}, "where"],
        [["water  food", "18 -76"], ["shelter", "0 0"]],
    )
    # An unset 0 0 fix isn't a place: that column stays text
    assert [(c["id"], c["kind"]) for c in cols] == [("needs", "select_multiple"), ("where", "text")]
    assert cols[0]["choices"] == {"food": "food", "shelter": "shelter", "water": "water"}
    t = Table(columns=[{"id": "where", "kind": "geo"}, {"id": "needs", "kind": "select_multiple"}])
    raw = [(1, {"where": "18 -76", "needs": "water  food"}), (2, {"where": "0 0"})]
    typed = tables.typed(t, raw)
    assert typed == [{"_id": 1, "where": "18 -76", "needs": "water food"}, {"_id": 2}]
    q = tables.form(Table(columns=cols)).questions["needs"]
    assert (q.kind, q.choices["water"]) == ("select_multiple", "water")


async def test_sites_on_a_map_and_needs_counted_once_each(client, signed):
    """A table of sites, as an EspoCRM feed gives it (plans/espo-source-plan.md): a point
    map of their locations, and a bar of needs where a site counts once per need."""
    _, slug = signed
    put = await _call(
        client,
        "PUT",
        "/api/tables/sites",
        json={
            "name": "Sites",
            "columns": [
                "code",
                {"id": "location", "kind": "geo"},
                {"id": "needs", "kind": "select_multiple", "choices": {"water": "Water"}},
            ],
            "rows": [
                ["S1", "18.0179 -76.8099", "water food"],
                ["S2", "18.4762 -77.8939", "water"],
                ["S3", "18.0179 -76.8099", "shelter"],
            ],
        },
    )
    assert put.status_code == 200, put.text
    assert [c["kind"] for c in put.json()["columns"]] == ["text", "geo", "select_multiple"]
    added = await _call(
        client, "POST", f"/api/dashboards/{slug}/sources", json={"table": "sites", "alias": "sites"}
    )
    assert added.status_code == 201, added.text
    spec = {
        "datasets": [{"id": "s", "from": [{"source": "sites"}]}],
        "pages": [
            {
                "id": "p",
                "rows": [
                    {
                        "widgets": [
                            {"id": "m", "type": "map", "dataset": "s", "field": "location"},
                            {"id": "b", "type": "bar", "dataset": "s", "field": "needs"},
                        ]
                    }
                ],
            }
        ],
    }
    saved = await _call(client, "PUT", f"/api/dashboards/{slug}/spec", json={"spec": spec})
    assert saved.status_code == 200 and saved.json()["problems"] == [], saved.text
    page = (await _call(client, "GET", f"/api/dashboards/{slug}/widgets")).json()
    [[shown, bars]] = page["rows"]
    points = {(round(x["lat"], 2), round(x["lon"], 2)): x["count"] for x in shown["points"]}
    assert points == {(18.02, -76.81): 2, (18.48, -77.89): 1}
    counts = {c["label"]: c["count"] for c in bars["categories"]}
    assert counts == {"Water": 2, "food": 1, "shelter": 1}


async def test_a_new_version_changes_the_page_and_reaches_streams(client, signed):
    _, slug = signed
    await _call(
        client,
        "PUT",
        "/api/tables/targets",
        json={"columns": ["area", "target"], "rows": [["N1", 1]]},
    )
    await _call(
        client,
        "POST",
        f"/api/dashboards/{slug}/sources",
        json={"table": "targets", "alias": "targets"},
    )
    widgets = [{"id": "n", "type": "kpi", "dataset": "t"}]
    spec = {
        "datasets": [{"id": "t", "from": [{"source": "targets"}]}],
        "pages": [{"id": "p", "rows": [{"widgets": widgets}]}],
    }
    await _call(client, "PUT", f"/api/dashboards/{slug}/spec", json={"spec": spec})
    before = (await _call(client, "GET", f"/api/dashboards/{slug}/widgets")).json()
    assert before["rows"][0][0]["value"] == 1
    await _call(
        client,
        "PUT",
        "/api/tables/targets",
        json={"columns": ["area", "target"], "rows": [["N1", 1], ["S1", 2]]},
    )
    after = (await _call(client, "GET", f"/api/dashboards/{slug}/widgets")).json()
    assert after["rows"][0][0]["value"] == 2
    assert after["data_version"] == before["data_version"] + 1

    b = Broker()
    stream = b.open(1, {10: (3, "ok")}, "a", {7: 1})
    b.dispatch("dash_updates", "table:7:2")
    b.dispatch("dash_updates", "table:8:5")  # another table: not this stream's
    assert stream.queue.get_nowait() == {"event": "data", "data_version": 5, "status": "ok"}
    assert stream.queue.empty()
    b.close(stream)
    assert not b.by_table[7]


async def test_table_fields_and_join_keys_are_flagged(client, signed):
    _, slug = signed
    await _call(
        client,
        "PUT",
        "/api/tables/people",
        json={"columns": ["area", "phone"], "rows": [["N1", "0700"]]},
    )
    await _call(
        client,
        "POST",
        f"/api/dashboards/{slug}/sources",
        json={"table": "people", "alias": "people"},
    )
    spec = {
        "datasets": [
            {"id": "people_ds", "from": [{"source": "people"}]},
            {
                "id": "survey",
                "from": [{"source": "main"}],
                "steps": [
                    {"op": "lookup", "dataset": "people_ds", "as": "p",
                     "on": [{"field": "area", "other": "area"}], "fields": ["phone"]}
                ],
            },
        ],
        "pages": [{"id": "p", "rows": [{"widgets": [
            {"id": "t", "type": "table", "dataset": "survey", "columns": ["area", "p:phone"]}
        ]}]}],
    }  # fmt: skip
    await _call(client, "PUT", f"/api/dashboards/{slug}/spec", json={"spec": spec})
    shown = (await _call(client, "GET", f"/api/dashboards/{slug}")).json()["shown_as_written"]
    flags = {x["field"]: x["sensitive"] for x in shown}
    # A select_one in the form, but the join key; the phone came from the table.
    assert flags == {"survey.area": True, "survey.p:phone": True}


async def test_main_stays_a_project(client, signed):
    _, slug = signed
    await _call(client, "PUT", "/api/tables/x", json={"columns": ["a"], "rows": [["1"]]})
    await _call(
        client, "POST", f"/api/dashboards/{slug}/sources", json={"table": "x", "alias": "x"}
    )
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        assert [x.alias for x in d.sources] == ["main", "x"]
        assert dashboards.main(d) is not None and dashboards.main_alias(d) == "main"
        with pytest.raises(dashboards.InvalidRequest, match="at least one project"):
            await dashboards.remove_source(s, d, "main")
