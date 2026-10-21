"""Stories (plans/story-plan.md, step 1): the format, chapters, row widths, subtitles,
text styles and in-page links in the spec; views.story; the viewer's /story and the
shell's title, format and share-card tags."""

import copy
import json
import random
import time
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from kobo_dash import access, db, poller, views
from kobo_dash import spec as specs
from kobo_dash.models import Dashboard
from tests import helpers
from tests.sample import CONTENT, rows

ROOT = Path(__file__).parent.parent
DASHBOARD = json.loads((ROOT / "examples/sports-survey.json").read_text())
STORY = json.loads((ROOT / "examples/sports-story.json").read_text())


async def _dashboard(kobo, spec, mode="public", content=CONTENT, data=None) -> Dashboard:
    views.clear_caches()
    kobo.load(content, data if data is not None else rows())
    o = await helpers.owner("bob")
    await helpers.account(o)
    d, pid = await helpers.dashboard(o)
    await poller.poll(pid)
    async with db.session() as s:
        d = await s.get(Dashboard, d.id)
        _, problems = await views.save_spec(s, d, spec, "mcp")
        assert problems == []
        await access.set_access(s, d, mode)
    return d


async def _save(slug: str, spec) -> list[str]:
    async with db.session() as s:
        d = await s.scalar(select(Dashboard).where(Dashboard.slug == slug))
        _, problems = await views.save_spec(s, d, spec, "mcp")
    return problems


# -- the spec -----------------------------------------------------------------------


def test_the_example_story_parses_and_round_trips():
    spec = specs.parse(STORY)
    assert spec.format == "story"
    assert spec.story.dek["English (en)"].startswith("Who plays")
    assert spec.pages[0].kicker == {"English (en)": "Chapter one", "Español (es)": "Capítulo uno"}
    assert spec.pages[3].explore and not spec.pages[0].explore
    assert [r.width for r in spec.pages[2].rows] == [None, "column", "full"]
    assert spec.widget("played").subtitle.startswith("Swimming")
    assert spec.widget("finding").style == "callout"
    assert specs.parse(spec.dump()).dump() == spec.dump()


def test_no_format_is_a_dashboard_and_dumps_stay_lean():
    spec = specs.parse(DASHBOARD)
    assert spec.format == "dashboard" and spec.story is None
    dumped = spec.dump()
    assert "story" not in dumped
    page = dumped["pages"][0]
    assert set(page) == {"id", "title", "explore", "rows"}
    assert all(set(r) == {"widgets"} for r in page["rows"])
    assert "style" not in spec.widget("about").model_dump(exclude_none=True)


def test_switching_format_loses_nothing():
    there = copy.deepcopy(STORY) | {"format": "dashboard"}
    back = specs.parse(specs.parse(there).dump() | {"format": "story"}).dump()
    assert back == specs.parse(STORY).dump()


@pytest.mark.parametrize(
    "change, message",
    [
        ({"format": "slides"}, "format"),
        ({"story": {"date": "October 2026"}}, "date"),
        ({"story": {"cover": "x"}}, "cover"),
    ],
)
def test_refusals(change, message):
    with pytest.raises(ValidationError, match=message):
        specs.parse(STORY | change)


def test_row_ids_are_unique_and_differ_from_pages():
    spec = copy.deepcopy(STORY)
    spec["pages"][1]["rows"][0]["id"] = "regions"
    with pytest.raises(ValidationError, match="row ids must be unique"):
        specs.parse(spec)
    spec["pages"][1]["rows"][0]["id"] = "who"
    with pytest.raises(ValidationError, match="row ids must be unique"):
        specs.parse(spec)
    spec["pages"][1]["rows"][0]["width"] = "huge"
    with pytest.raises(ValidationError):
        specs.parse(spec)


def test_story_problems():
    assert specs.story_problems(specs.parse(STORY)) == []
    spec = copy.deepcopy(STORY) | {"format": "dashboard"}
    assert specs.story_problems(specs.parse(spec)) == [
        "page explore: `explore` works in a story only; a dashboard ignores it."
    ]
    spec = copy.deepcopy(STORY)
    lede = spec["pages"][0]["rows"][0]["widgets"][0]
    lede["markdown"]["Español (es)"] = "Vea [la región](#regions) y [nada](#nowhere)."
    assert specs.story_problems(specs.parse(spec)) == [
        "widget lede: the link #nowhere goes to no page, row or step."
    ]


# -- payloads -----------------------------------------------------------------------


async def test_a_dashboard_page_is_unchanged_but_for_the_new_keys(kobo):
    d = await _dashboard(kobo, DASHBOARD)
    async with db.session() as s:
        page = await views.page(s, d)
    old = {"title", "language", "languages", "pages", "page", "filters", "rows", "theme"}
    old |= {"cross_filter", "owner", "data_version", "spec_revision", "as_of", "status"}
    old |= {"narrative_version"}  # (secondary-evidence-plan.md, before stories)
    assert set(page) == old | {"format", "row_options"}
    assert page["format"] == "dashboard"
    assert page["pages"] == [{"id": "overview", "title": "Overview"}]
    assert page["row_options"] == [{}] * len(page["rows"])
    text = page["rows"][-1][1]
    assert text == {"id": "about", "type": "text", "markdown": text["markdown"]}
    assert "subtitle" not in page["rows"][2][0]


async def test_the_story_has_every_chapter_unfiltered(kobo):
    d = await _dashboard(kobo, STORY)
    async with db.session() as s:
        story = await views.story(s, d)
        explore = await views.page(s, d, "explore", {"region": ["north"]})
    assert story["format"] == "story"
    assert [c["id"] for c in story["chapters"]] == ["who", "play", "time", "explore", "about"]
    who, play, time_, ex, _ = story["chapters"]
    assert who["kicker"] == "Chapter one" and who["title"] == "Who we heard from"
    assert play["intro"].startswith("Most members") and ex["explore"] is True
    assert "explore" not in who
    assert who["rows"][1][0]["value"] == 10  # every response: no filter reaches a story
    assert who["row_options"] == [{"width": "column"}, {}, {}]
    assert play["row_options"][2] == {"id": "regions"}
    assert time_["row_options"][2] == {"width": "full"}
    assert play["rows"][0][0]["graphic"][0]["subtitle"].startswith("Swimming")
    assert play["rows"][1][0]["style"] == "callout"
    assert story["story"] == {
        "cover": None,
        "dek": "Who plays what, how often, and where: the answers so far, updated as they arrive.",
        "byline": "Sports club survey team",
        "date": "2026-10",
        "toc": True,
        "progress": True,
    }
    assert story["filters"][0]["id"] == "region"
    # The explore chapter refetches through page(), filtered: 5 of the 10 are northern.
    assert explore["row_options"] == [{}, {}]
    x_region = explore["rows"][0][1]
    assert [c["count"] for c in x_region["categories"] if c["name"] == "north"] == [5]
    assert sum(c["count"] for c in x_region["categories"]) == 5


async def test_the_story_in_another_language(kobo):
    d = await _dashboard(kobo, STORY)
    async with db.session() as s:
        story = await views.story(s, d, "es")
    assert story["title"] == "Lo que encontró la encuesta deportiva"
    assert story["story"]["dek"].startswith("Quién practica")
    assert story["chapters"][0]["kicker"] == "Capítulo uno"
    assert "explorar los datos" in story["chapters"][0]["rows"][0][0]["markdown"]


async def test_a_dashboard_reads_as_a_story_too(kobo):
    """/story works on any format (the client asks only for a story), with the
    story options at their defaults."""
    d = await _dashboard(kobo, DASHBOARD)
    async with db.session() as s:
        story = await views.story(s, d)
        page = await views.page(s, d)
    assert story["chapters"][0]["rows"] == page["rows"]
    assert story["story"]["toc"] is True and story["story"]["dek"] is None


# -- the viewer ---------------------------------------------------------------------


async def test_the_story_endpoint_follows_access(client, kobo):
    d = await _dashboard(kobo, STORY, mode="offline")
    assert (await client.get(f"/api/d/{d.slug}/story")).status_code == 404
    async with db.session() as s:
        dd = await s.get(Dashboard, d.id)
        await access.set_access(s, dd, "password")
        await access.set_password(s, dd, "correct horse", "correct horse")
    assert (await client.get(f"/api/d/{d.slug}/story")).status_code == 401
    async with db.session() as s:
        await access.set_access(s, await s.get(Dashboard, d.id), "public")
    resp = await client.get(f"/api/d/{d.slug}/story", params={"language": "es"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["chapters"][0]["title"] == "A quién escuchamos"
    assert "basemap" in body and "logo" in body
    assert resp.headers["cache-control"] == "no-store"


async def test_the_shell_carries_the_format_and_share_cards(client, kobo):
    d = await _dashboard(kobo, STORY)
    shell = await client.get(f"/d/{d.slug}")
    if shell.status_code == 503:
        pytest.skip("build the viewer first: cd frontend && npm run build")
    html = shell.text
    assert "<title>What the sports survey found</title>" in html
    assert '<meta name="kd-format" content="story">' in html
    assert '<meta property="og:title" content="What the sports survey found">' in html
    assert '<meta property="og:type" content="article">' in html
    assert f'<meta property="og:url" content="http://testserver/d/{d.slug}">' in html or (
        f'/d/{d.slug}">' in html
    )
    assert '<meta property="og:description" content="Who plays what' in html
    assert '<meta name="twitter:card" content="summary">' in html


async def test_share_cards_are_for_public_dashboards_only(client, kobo):
    hostile = copy.deepcopy(STORY)
    hostile["title"] = 'Hi"><script>alert(1)</script>'
    d = await _dashboard(kobo, hostile)
    html = (await client.get(f"/d/{d.slug}")).text
    if "kd-format" not in html:
        pytest.skip("build the viewer first: cd frontend && npm run build")
    assert "<script>alert(1)" not in html
    assert "Hi&quot;&gt;&lt;script&gt;" in html
    async with db.session() as s:
        dd = await s.get(Dashboard, d.id)
        await access.set_access(s, dd, "password")
        await access.set_password(s, dd, "correct horse", "correct horse")
    ok = await client.post(f"/d/{d.slug}/password", data={"password": "correct horse"})
    assert ok.status_code == 303
    html = (await client.get(f"/d/{d.slug}")).text
    assert '<meta name="kd-format" content="story">' in html
    assert "og:" not in html and "twitter:" not in html and 'name="description"' not in html


async def test_a_dashboard_shell_has_no_story(client, kobo):
    d = await _dashboard(kobo, DASHBOARD)
    html = (await client.get(f"/d/{d.slug}")).text
    if "kd-format" not in html:
        pytest.skip("build the viewer first: cd frontend && npm run build")
    assert '<meta name="kd-format" content="dashboard">' in html
    assert '<meta property="og:type" content="website">' in html
    assert "og:description" not in html
    assert "<title>Sports Survey Results</title>" in html


# -- how long one request for every chapter takes (Decisions, "Loading") -------------

BIG_CHAPTERS = 15
BIG_ROWS = 5000


def _big_rows() -> list[dict]:
    rnd = random.Random(7)
    out = []
    for i in range(1, BIG_ROWS + 1):
        out.append(
            {
                "_id": i,
                "g/sport": rnd.choice(["swim", "golf", "tennis"]),
                "g/played": " ".join(rnd.sample(["swim", "golf", "tennis"], rnd.randint(1, 3))),
                "hours": str(rnd.randint(0, 20)),
                "region": rnd.choice(["north", "south"]),
                "joined": f"2026-{rnd.randint(1, 10):02d}-{rnd.randint(1, 28):02d}",
                "comment": rnd.choice(["great", "ok", "fine", None]) or "",
                "_geolocation": [rnd.uniform(-4, 4), rnd.uniform(34, 41)],
                "_submission_time": "2026-10-20T09:00:00",
            }
        )
    return out


def _big_story() -> dict:
    """15 chapters, 60 widgets, two of them point maps."""
    kinds = [
        {"type": "bar", "field": "g/played"},
        {"type": "bar", "field": "g/sport", "by": "region"},
        {"type": "histogram", "field": "hours"},
        {"type": "timeline", "field": "joined"},
    ]
    pages = []
    for c in range(BIG_CHAPTERS):
        widgets = [{"id": f"c{c}w{i}", "title": f"Chart {i}", **k} for i, k in enumerate(kinds)]
        if c in (4, 10):
            widgets[3] = {"id": f"c{c}map", "type": "map", "options": {"precision": 3}}
        pages.append(
            {
                "id": f"c{c}",
                "title": f"Chapter {c}",
                "rows": [{"widgets": widgets[:2]}, {"widgets": widgets[2:]}],
            }
        )
    return {"schema": 1, "format": "story", "pages": pages}


async def test_one_request_for_every_chapter_is_fast_enough(client, kobo):
    spec = _big_story()
    assert len(specs.parse(spec).widgets()) == 60
    d = await _dashboard(kobo, spec, data=_big_rows())
    views.clear_caches()
    start = time.perf_counter()
    resp = await client.get(f"/api/d/{d.slug}/story")
    cold = time.perf_counter() - start
    assert resp.status_code == 200
    start = time.perf_counter()
    await client.get(f"/api/d/{d.slug}/story")
    warm = time.perf_counter() - start
    size = len(resp.content)
    print(
        f"\nstory: {BIG_CHAPTERS} chapters, 60 widgets, {BIG_ROWS} rows: "
        f"cold {cold:.2f} s, warm {warm:.3f} s, {size / 1e6:.2f} MB"
    )
    # The plan's threshold for switching to lazy chapters.
    assert cold < 2 and size < 3e6
