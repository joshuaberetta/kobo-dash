"""Publishing narratives (publishing.py, secondary-evidence-plan.md step 3): the owner
API kobo-mcp's publish_narrative and withdraw_narrative call, what viewers then see,
the admin page's forms, and evidence that published texts cite."""

import re

import pytest
from sqlalchemy import func, select

from kobo_dash import access, db, poller, views
from kobo_dash.models import Dashboard, NarrativeCitation, NarrativePublication
from tests import helpers
from tests.conftest import sign
from tests.sample import CONTENT, rows
from tests.test_api import bearer
from tests.test_evidence import HNO, PIN

BOB = {"usr": "bob", "sub": "kf.kobotoolbox.org/bob"}
STORY = {
    "id": "n1",
    "type": "narrative",
    "title": "Sport and water",
    "body": "{{sport.pct:swim}} of the {{sport.n}} who answered swim. Nationally, 4.1 million "
    "people need WASH assistance [[hno_wash_pin]].",
}
SPEC = {
    "title": "Sports",
    "pages": [
        {
            "id": "p1",
            "rows": [
                {"widgets": [{"id": "sport", "type": "bar", "field": "g/sport"}]},
                {"widgets": [STORY, {"id": "refs", "type": "references"}]},
            ],
        }
    ],
}


def h(**claims):
    return bearer(sign(**BOB, **claims))


@pytest.fixture
async def dash(kobo, client):
    views.clear_caches()
    kobo.load(CONTENT, rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    await client.put("/api/evidence", json={"sources": [HNO], "findings": [PIN]}, headers=h())
    rev = await save(client, d.slug, SPEC)
    async with db.session() as s:
        await access.set_access(s, await s.get(Dashboard, d.id), "public")
    return d.slug, rev


async def save(client, slug, spec):
    resp = await client.put(f"/api/dashboards/{slug}/spec", json={"spec": spec}, headers=h())
    assert resp.status_code == 200, resp.text
    return resp.json()["revision"]


async def publish(client, slug, revision, widgets=None, **claims):
    claims.setdefault("publish", slug)
    body = {"revision": revision} | ({"widgets": widgets} if widgets is not None else {})
    return await client.post(
        f"/api/dashboards/{slug}/narratives/publish", json=body, headers=h(**claims)
    )


async def public_page(client, slug):
    return (await client.get(f"/api/d/{slug}/page")).json()


def story(page):
    return next((w for r in page["rows"] for w in r if w["type"] == "narrative"), None)


async def test_listing_shows_how_it_reads(client, dash):
    slug, rev = dash
    body = (await client.get(f"/api/dashboards/{slug}/narratives", headers=h())).json()
    assert body["revision"] == rev
    (n,) = body["narratives"]
    assert n["state"] == "draft" and n["problems"] == [] and n["title"] == "Sport and water"
    assert n["preview"] == (
        "55.6% of the 9 who answered swim. Nationally, 4.1 million people need WASH "
        "assistance [1].\n"
        "[1] OCHA, Venezuela Humanitarian Needs Overview 2026 (2026-03), p. 34. "
        "https://reliefweb.int/report/venezuela/hno-2026 (read 2026-10-19)"
    )


async def test_publish_needs_its_claim_and_the_previewed_layout(client, dash):
    slug, rev = dash
    assert story(await public_page(client, slug)) is None  # a draft
    assert (await publish(client, slug, rev, publish=None)).status_code == 403
    assert (await publish(client, slug, rev, publish="otherslug")).status_code == 403
    stale = await publish(client, slug, rev - 1)
    assert stale.status_code == 409 and "changed since that preview" in stale.json()["error"]
    unknown = await publish(client, slug, rev, ["nope"])
    assert unknown.status_code == 400 and "No narratives nope" in unknown.json()["error"]


async def test_publish_is_refused_with_problems(client, dash):
    slug, _ = dash
    bad = {**STORY, "body": "55.6% swim [[hno_wash_pin]]. {{sport.pct:cricket}}"}
    rev = await save(client, slug, {**SPEC, "pages": [{"id": "p1", "rows": [{"widgets": [bad]}]}]})
    resp = await publish(client, slug, rev)
    assert resp.status_code == 400 and resp.json()["error"].startswith("Nothing was published")
    problems = resp.json()["problems"]
    assert any("'55.6'" in p for p in problems)
    assert any("{{sport.pct:cricket}}" in p for p in problems)
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(NarrativePublication)) == 0


async def test_published_text_for_viewers(client, dash):
    slug, rev = dash
    before = (await client.get(f"/api/d/{slug}/version")).json()["narrative_version"]
    resp = await publish(client, slug, rev)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"published": ["n1"], "revision": rev}
    assert (await client.get(f"/api/d/{slug}/version")).json()["narrative_version"] == before + 1

    page = await public_page(client, slug)
    n = story(page)
    assert n["draft"] is False and n["published_at"]
    assert n["values"]["sport.pct:swim"]["value"] == 55.6
    assert n["citations"][0]["n"] == 1 and n["citations"][0]["source"]["org"] == "OCHA"
    assert n["sources_below"] is False  # the page has a references block
    refs = next(w for r in page["rows"] for w in r if w["type"] == "references")
    (src,) = refs["sources"]
    assert src["source"]["key"] == HNO["key"]
    assert [f["n"] for f in src["findings"]] == [1]
    assert src["findings"][0]["quote"] == PIN["quote"]

    # Its citations are recorded, and the owner's view says it's published.
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(NarrativeCitation)) == 1
    owner = (await client.get(f"/api/dashboards/{slug}/widgets", headers=h())).json()
    assert story(owner)["publication"]["state"] == "published"


async def test_an_edited_draft_leaves_the_published_text(client, dash):
    slug, rev = dash
    await publish(client, slug, rev)
    # The draft changes, and so does the widget it names: viewers keep the text as
    # published, computed with the widgets as they were.
    edited = {**STORY, "body": "{{sport.n}} answered, and that's all."}
    changed = {
        **SPEC,
        "pages": [
            {
                "id": "p1",
                "rows": [
                    {"widgets": [{"id": "sport", "type": "bar", "field": "region"}]},
                    {"widgets": [edited]},
                ],
            }
        ],
    }
    rev2 = await save(client, slug, changed)
    n = story(await public_page(client, slug))
    assert n["body"] == STORY["body"]
    assert n["values"]["sport.pct:swim"]["value"] == 55.6
    owner = (await client.get(f"/api/dashboards/{slug}/narratives", headers=h())).json()
    assert owner["narratives"][0]["state"] == "changed"
    assert owner["narratives"][0]["preview"] == "10 answered, and that's all."

    # Publishing again shows the new text; the old publication is kept, withdrawn.
    assert (await publish(client, slug, rev2)).status_code == 200
    assert story(await public_page(client, slug))["body"] == edited["body"]
    async with db.session() as s:
        pubs = list(await s.scalars(select(NarrativePublication).order_by(NarrativePublication.id)))
    assert [p.withdrawn_at is not None for p in pubs] == [True, False]


async def test_removing_the_widget_removes_the_text(client, dash):
    slug, rev = dash
    await publish(client, slug, rev)
    only_bar = {**SPEC, "pages": [{"id": "p1", "rows": [SPEC["pages"][0]["rows"][0]]}]}
    await save(client, slug, only_bar)
    assert story(await public_page(client, slug)) is None


async def test_withdraw(client, dash):
    slug, rev = dash
    await publish(client, slug, rev)
    resp = await client.post(
        f"/api/dashboards/{slug}/narratives/withdraw", json={"widgets": ["n1"]}, headers=h()
    )
    assert resp.json() == {"withdrawn": ["n1"]}
    assert story(await public_page(client, slug)) is None
    again = await client.post(
        f"/api/dashboards/{slug}/narratives/withdraw", json={"widgets": ["n1"]}, headers=h()
    )
    assert again.status_code == 400 and "Not published: n1" in again.json()["error"]


async def test_cited_evidence_is_kept(client, dash):
    slug, rev = dash
    await publish(client, slug, rev)
    archive = await client.post(
        "/api/evidence/archive", json={"sources": [HNO["key"]]}, headers=h()
    )
    assert archive.status_code == 400
    assert archive.json()["problems"] == [f"hno_wash_pin is cited by {slug} (n1)"]
    from kobo_dash import evidence

    async with db.session() as s:
        o = await helpers.owner("bob")
        with pytest.raises(evidence.EvidenceProblem, match="published texts cite"):
            await evidence.delete_finding(s, o.id, "hno_wash_pin")
    # Once withdrawn, it can go (its old citation with it).
    await client.post(
        f"/api/dashboards/{slug}/narratives/withdraw", json={"widgets": ["n1"]}, headers=h()
    )
    async with db.session() as s:
        assert await evidence.delete_source(s, o.id, HNO["key"]) == 1


async def test_deleting_the_dashboard_deletes_its_publications(client, dash):
    from kobo_dash import settings

    slug, rev = dash
    await publish(client, slug, rev)
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        await settings.delete_dashboard(s, d)
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(NarrativePublication)) == 0


async def test_admin_publishes_and_withdraws(client, kobo, dash):
    from tests.test_admin import signed_in

    slug, rev = dash
    csrf = await signed_in(client, kobo)
    page = await client.get(f"/admin/d/{slug}")
    assert "Sport and water" in page.text and "55.6% of the 9 who answered" in page.text
    assert re.search(r"name='revision' value='(\d+)'", page.text).group(1) == str(rev)
    resp = await client.post(
        f"/admin/d/{slug}/narratives/publish",
        data={"csrf": csrf, "widget": "n1", "revision": str(rev)},
    )
    assert resp.status_code == 303
    page = await client.get(resp.headers["location"])
    assert "Published n1" in page.text and "Withdraw" in page.text
    assert story(await public_page(client, slug))["draft"] is False
    async with db.session() as s:
        pub = await s.scalar(select(NarrativePublication))
        assert pub.published_by == "admin"
    resp = await client.post(
        f"/admin/d/{slug}/narratives/withdraw", data={"csrf": csrf, "widget": "n1"}
    )
    assert "Withdrew n1" in (await client.get(resp.headers["location"])).text
    stale = await client.post(
        f"/admin/d/{slug}/narratives/publish",
        data={"csrf": csrf, "widget": "n1", "revision": str(rev - 1)},
    )
    assert stale.status_code == 400 and "changed since that preview" in stale.text


async def test_context_says_what_is_published(client, dash):
    slug, rev = dash
    ctx = await client.get(f"/api/dashboards/{slug}/narrative-context", headers=h())
    assert ctx.json()["narratives"][0]["state"] == "draft"
    await publish(client, slug, rev)
    ctx = await client.get(f"/api/dashboards/{slug}/narrative-context", headers=h())
    assert ctx.json()["narratives"][0]["state"] == "published"
