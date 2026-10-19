"""Cross-filtering (engine.cross_conditions): a viewer's clicks on a bar, slice, tile or
area filter every other widget; the widgets charting that field stay whole."""

import json

from kobo_dash import db, views
from kobo_dash.models import Dashboard
from tests.test_viewer import dash, set_mode  # noqa: F401  (fixture)

# GOOD's base keeps odd _ids (1 3 5 7 9): sports swim swim swim golf tennis.


async def page(client, slug, cross, **params):
    q = {"cross": json.dumps(cross), **params}
    return await client.get(f"/api/d/{slug}/page", params=q)


def by_id(body):
    return {w["id"]: w for row in body["rows"] for w in row}


async def test_a_click_filters_the_others_but_not_its_own_charts(client, dash):  # noqa: F811
    await set_mode(dash, "public")
    plain = by_id((await page(client, dash, [])).json())
    assert plain["n"]["value"] == 5 and plain["s"]["cross"] == "g/sport"
    resp = await page(client, dash, [{"field": "g/sport", "value": "swim"}])
    assert resp.status_code == 200, resp.text
    got = by_id(resp.json())
    assert got["n"]["value"] == 3
    # The bar and the donut of g/sport keep every answer.
    assert sum(c["count"] for c in got["d"]["categories"]) == 5
    # Two selections AND; the table pages under them too.
    both = [{"field": "g/sport", "value": "swim"}, {"field": "region", "value": "north"}]
    resp = await page(client, dash, both)
    assert resp.status_code == 400  # region isn't charted by a clickable widget
    rows = await client.get(
        f"/api/d/{dash}/widgets/tbl/rows",
        params={"cross": json.dumps([{"field": "g/sport", "value": "golf"}])},
    )
    assert rows.status_code == 200 and rows.json()["total"] == 1


async def test_refusals_and_switching_it_off(client, dash):  # noqa: F811
    await set_mode(dash, "public")
    for bad in ('[{"field": "comment", "value": "x"}]', "[1]", "{nope", json.dumps([{}] * 9)):
        resp = await client.get(f"/api/d/{dash}/page", params={"cross": bad})
        assert resp.status_code == 400, bad
    async with db.session() as s:
        from sqlalchemy import select

        d = await s.scalar(select(Dashboard).where(Dashboard.slug == dash))
        spec, _ = await views.current_spec(s, d)
        raw = spec.dump()
        raw["cross_filter"] = False
        await views.save_spec(s, d, raw, "mcp")
    body = (await page(client, dash, [])).json()
    assert body["cross_filter"] is False and "cross" not in by_id(body)["s"]
    resp = await page(client, dash, [{"field": "g/sport", "value": "swim"}])
    assert resp.status_code == 400
