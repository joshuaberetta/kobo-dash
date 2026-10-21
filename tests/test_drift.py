"""Drift (secondary-evidence-plan.md step 4): a published narrative needs review when
its numbers move past the thresholds, or a finding it cites is edited; the owner sees
why, viewers see when it was written, and the owner can hide such texts instead."""

from sqlalchemy import select

from kobo_dash import narrative, poller, views
from kobo_dash.models import Dashboard
from tests.test_evidence import HNO, PIN
from tests.test_publishing import (  # noqa: F401  (the dash fixture)
    dash,
    h,
    public_page,
    publish,
    story,
)


def moved(then, now, kind):
    return narrative.drift({"x": {"value": then, "kind": kind}}, {"x": {"value": now}}, 5.0, 0.2)


def test_the_rules():
    assert moved(55.6, 60.5, "pct") == []  # 4.9 points
    assert moved(55.6, 60.6, "pct") == ["{{x}} was 55.6% when published, now 60.6%."]
    assert moved(10, 11, "count") == []  # 10%
    assert moved(10, 12, "count") == ["{{x}} was 10 when published, now 12."]
    assert moved(0, 1, "count") != []
    assert moved(3.75, 3.0, "number") != [] and moved(3.75, 3.5, "number") == []
    assert moved("Swimming", "Golf", "label") == ["{{x}} was Swimming when published, now Golf."]
    assert moved(55.6, None, "pct") == ["{{x}} was 55.6% when published, now no value."]
    assert moved(None, None, "pct") == []


async def poll_more(kobo, slug, *sports):
    from kobo_dash import db

    for sport in sports:
        kobo.add(**{"g/sport": sport, "region": "north"})
    from kobo_dash import dashboards

    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        _, project = await dashboards.owned(s, d.owner_id, slug)
    await poller.poll(project.id)
    views.clear_caches()


async def test_numbers_that_move_need_review(client, kobo, dash):  # noqa: F811
    slug, rev = dash
    await publish(client, slug, rev)
    # One more swimmer: 6 of 10 is 60.0%, 4.4 points from 55.6%; 10 answered is +11%.
    await poll_more(kobo, slug, "swim")
    got = (await client.get(f"/api/dashboards/{slug}", headers=h())).json()
    assert got["narratives_needing_review"] == []
    assert "review" not in story(await public_page(client, slug))

    # Three golfers: swim is 6 of 13, 46.2%, 9.4 points from when it was published.
    await poll_more(kobo, slug, "golf", "golf", "golf")
    (n,) = (await client.get(f"/api/dashboards/{slug}", headers=h())).json()[
        "narratives_needing_review"
    ]
    assert n["id"] == "n1" and n["needs_review"]
    assert n["reasons"] == [
        "{{sport.pct:swim}} was 55.6% when published, now 46.2%.",
        "{{sport.n}} was 9 when published, now 13.",
    ]
    assert (n["responses_then"], n["responses_now"]) == (10, 14)

    # Viewers see the text, live, with when it was written; not the reasons.
    viewer = story(await public_page(client, slug))
    assert viewer["values"]["sport.pct:swim"]["value"] == 46.2
    assert viewer["review"]["responses_then"] == 10 and viewer["review"]["responses_now"] == 14
    assert "reasons" not in viewer["review"]

    # The owner's views say why.
    listing = (await client.get(f"/api/dashboards/{slug}/narratives", headers=h())).json()
    assert listing["narratives"][0]["review"]["needs_review"] is True
    ctx = (await client.get(f"/api/dashboards/{slug}/narrative-context", headers=h())).json()
    assert ctx["narratives"][0]["review"]["reasons"] == n["reasons"]

    # Publishing again takes today's numbers as the reference.
    assert (await publish(client, slug, rev)).status_code == 200
    got = (await client.get(f"/api/dashboards/{slug}", headers=h())).json()
    assert got["narratives_needing_review"] == []
    assert "review" not in story(await public_page(client, slug))


async def test_an_edited_finding_needs_review(client, dash):  # noqa: F811
    slug, rev = dash
    await publish(client, slug, rev)
    # Saving it unchanged is not an edit.
    same = await client.put("/api/evidence", json={"findings": [PIN]}, headers=h())
    assert same.json()["findings"] == {"created": [], "updated": [], "unchanged": [PIN["key"]]}
    assert (await client.get(f"/api/dashboards/{slug}", headers=h())).json()[
        "narratives_needing_review"
    ] == []
    await client.put("/api/evidence", json={"findings": [{**PIN, "locator": "p. 35"}]}, headers=h())
    (n,) = (await client.get(f"/api/dashboards/{slug}", headers=h())).json()[
        "narratives_needing_review"
    ]
    assert n["reasons"] == ["[[hno_wash_pin]] was edited after this was published."]
    # Its source edited alone is not the finding: no new reason.
    await client.put("/api/evidence", json={"sources": [{**HNO, "notes": "x"}]}, headers=h())
    (n,) = (await client.get(f"/api/dashboards/{slug}", headers=h())).json()[
        "narratives_needing_review"
    ]
    assert len(n["reasons"]) == 1


async def test_hiding_texts_that_need_review(client, kobo, dash):  # noqa: F811
    slug, rev = dash
    await publish(client, slug, rev)
    await poll_more(kobo, slug, "golf", "golf", "golf")
    before = (await client.get(f"/api/d/{slug}/version")).json()["narrative_version"]
    resp = await client.patch(
        f"/api/dashboards/{slug}/settings", json={"hide_stale_narratives": True}, headers=h()
    )
    assert resp.status_code == 200, resp.text
    assert (await client.get(f"/api/d/{slug}/version")).json()["narrative_version"] == before + 1
    assert story(await public_page(client, slug)) is None
    # The owner still sees it, flagged.
    owner = (await client.get(f"/api/dashboards/{slug}/widgets", headers=h())).json()
    assert story(owner)["publication"]["review"]["needs_review"] is True
    bad = await client.patch(
        f"/api/dashboards/{slug}/settings", json={"hide_stale_narratives": "yes"}, headers=h()
    )
    assert bad.status_code == 400


async def test_admin_pages_flag_it(client, kobo, dash):  # noqa: F811
    from tests.test_admin import signed_in

    slug, rev = dash
    csrf = await signed_in(client, kobo)
    await publish(client, slug, rev)
    await poll_more(kobo, slug, "golf", "golf", "golf")
    home = await client.get("/admin")
    assert "1 published text needs review" in home.text
    page = await client.get(f"/admin/d/{slug}")
    # Swim is 5 of 12 now, 41.7%.
    assert "Needs review" in page.text and "now 41.7%" in page.text
    assert "Publish again" in page.text
    resp = await client.post(
        f"/admin/d/{slug}/narratives/hide-stale", data={"csrf": csrf, "hide": "1"}
    )
    assert resp.status_code == 303
    page = await client.get(resp.headers["location"])
    assert "are hidden from viewers" in page.text
    assert story(await public_page(client, slug)) is None
