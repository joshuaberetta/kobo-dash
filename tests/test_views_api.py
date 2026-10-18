"""Saving specs and computing widgets through the owner API, on a polled project."""

import asyncpg
import pytest

from kobo_dash import poller, views
from tests import helpers
from tests.conftest import TEST_URL, sign
from tests.sample import CONTENT, rows
from tests.test_api import bearer
from tests.test_spec import GOOD

BOB = {"usr": "bob", "sub": "kf.kobotoolbox.org/bob"}


@pytest.fixture
async def dash(kobo):
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    return kobo, d.slug, pid


async def put(client, slug, spec, **extra):
    return await client.put(
        f"/api/dashboards/{slug}/spec", json={"spec": spec, **extra}, headers=bearer(sign(**BOB))
    )


async def get(client, path, **params):
    return await client.get(path, params=params, headers=bearer(sign(**BOB)))


async def test_save_then_compute(client, dash):
    _, slug, _ = dash
    assert (await get(client, f"/api/dashboards/{slug}/widgets")).status_code == 409
    resp = await put(client, slug, GOOD, note="first")
    assert resp.status_code == 200, resp.text
    assert resp.json()["problems"] == []
    page = (await get(client, f"/api/dashboards/{slug}/widgets")).json()
    assert page["title"] == "Sports"
    assert [p["id"] for p in page["pages"]] == ["p1"]
    first_row = page["rows"][0]
    # GOOD's base keeps only submissions with a validation status: the odd _ids, 5 of them.
    assert first_row[0]["value"] == 5
    assert page["filters"][0]["choices"] == [
        {"name": "north", "label": "North"},
        {"name": "south", "label": "South"},
    ]
    assert page["data_version"] == 1 and page["status"] == "ok"
    spec = (await get(client, f"/api/dashboards/{slug}/spec")).json()
    assert spec["spec"]["pages"][0]["id"] == "p1"


async def test_filters_language_and_bad_filters(client, dash):
    _, slug, _ = dash
    await put(client, slug, GOOD)
    north = await get(client, f"/api/dashboards/{slug}/widgets", filters='{"f1": ["north"]}')
    # Odd _ids in the north: 1, 3, 5, 7, 9 -> all five.
    assert north.json()["rows"][0][0]["value"] == 5
    south = await get(client, f"/api/dashboards/{slug}/widgets", filters='{"f1": "south"}')
    assert south.json()["rows"][0][0]["value"] == 0
    es = await get(client, f"/api/dashboards/{slug}/widgets", language="es")
    assert es.json()["title"] == "Deportes"
    assert es.json()["language"] == "Español (es)"
    assert (
        await get(client, f"/api/dashboards/{slug}/widgets", filters='{"zz": 1}')
    ).status_code == 400
    assert (
        await get(client, f"/api/dashboards/{slug}/widgets", filters="not json")
    ).status_code == 400


async def test_invalid_and_ill_fitting_specs(client, dash):
    _, slug, _ = dash
    bad = await put(
        client, slug, {"pages": [{"id": "p", "rows": [{"widgets": [{"id": "x", "type": "pie"}]}]}]}
    )
    assert bad.status_code == 400
    assert bad.json()["problems"]
    odd = await put(
        client,
        slug,
        {
            "pages": [
                {"id": "p", "rows": [{"widgets": [{"id": "x", "type": "bar", "field": "gone"}]}]}
            ]
        },
    )
    assert odd.status_code == 200
    assert odd.json()["problems"] == ["widget x: 'gone' isn't in the deployed form."]


async def test_table_rows(client, dash):
    _, slug, _ = dash
    await put(client, slug, GOOD)
    resp = await get(client, f"/api/dashboards/{slug}/widgets/tbl/rows", q="great", page="1")
    body = resp.json()
    # Base: odd _ids. "great" among 1, 3, 5, 7, 9: only row 1.
    assert body["total"] == 1 and body["rows"] == [["Swimming", "great"]]
    assert (await get(client, f"/api/dashboards/{slug}/widgets/n/rows")).status_code == 409
    assert (
        await get(client, f"/api/dashboards/{slug}/widgets/tbl/rows", page="x")
    ).status_code == 400


async def test_new_data_gives_new_numbers(client, dash):
    fake, slug, pid = dash
    await put(client, slug, GOOD)
    before = (await get(client, f"/api/dashboards/{slug}/widgets")).json()
    fake.add(hours="1", region="north", _validation_status={"uid": "validation_status_approved"})
    await poller.poll(pid)
    after = (await get(client, f"/api/dashboards/{slug}/widgets")).json()
    assert after["data_version"] == before["data_version"] + 1
    assert after["rows"][0][0]["value"] == before["rows"][0][0]["value"] + 1


async def test_saving_a_spec_announces_the_layout(client, dash):
    _, slug, _ = dash
    conn = await asyncpg.connect(TEST_URL.replace("+asyncpg", ""))
    heard: list[str] = []
    await conn.add_listener(views.LAYOUT_CHANNEL, lambda *a: heard.append(a[3]))
    try:
        rev = (await put(client, slug, GOOD)).json()["revision"]
        import asyncio

        await asyncio.sleep(0.2)
    finally:
        await conn.close()
    assert heard and heard[0].endswith(f":{rev}")


async def test_other_owners_cannot_see_it(client, dash):
    _, slug, _ = dash
    await put(client, slug, GOOD)
    eve = {"usr": "eve", "sub": "kf.kobotoolbox.org/eve"}
    resp = await client.get(f"/api/dashboards/{slug}/widgets", headers=bearer(sign(**eve)))
    assert resp.status_code == 404
