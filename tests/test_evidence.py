"""The evidence library (evidence.py, secondary-evidence-plan.md step 1): the figure
checks, and the owner API kobo-mcp's save_evidence, list_evidence and archive_evidence
call."""

from datetime import UTC, datetime, timedelta

import pytest

from kobo_dash import evidence
from tests.conftest import sign
from tests.test_api import bearer

HNO = {
    "key": "ocha_hno_ven_2026",
    "kind": "report",
    "title": "Venezuela Humanitarian Needs Overview 2026",
    "org": "OCHA",
    "published": "2026-03",
    "url": "https://reliefweb.int/report/venezuela/hno-2026",
    "accessed": "2026-10-19",
    "lang": "es",
}
PIN = {
    "key": "hno_wash_pin",
    "source": "ocha_hno_ven_2026",
    "claim": {
        "en": "4.1 million people need WASH assistance in 2026.",
        "es": "4,1 millones de personas necesitan asistencia en WASH.",
    },
    "quote": "Se estima que 4,1 millones de personas necesitan asistencia en agua, "
    "saneamiento e higiene.",
    "locator": "p. 34",
    "value": 4100000,
    "unit": "people",
    "area": {"code": "VE", "name": "Venezuela"},
    "period": "2026",
    "themes": ["wash"],
}


def finding(**changes):
    out = {**PIN, **changes}
    return {k: v for k, v in out.items() if v is not None}


def check(**changes) -> list[str]:
    _, _, problems = evidence.parse([HNO], [finding(**changes)])
    return problems


# -- reading figures ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("4,1 millones", 4_100_000),
        ("4.1 million", 4_100_000),
        ("2,5 mil millones", 2_500_000_000),
        ("12,400 IDPs", 12_400),
        ("12,400 IDPs", 12.4),  # a Spanish decimal comma, as far as the text can tell
        ("12 400 PDI", 12_400),
        ("1.234.567 personas", 1_234_567),
        ("68% of households", 68),
        ("3,5 %", 3.5),
        ("12k people", 12_000),
        ("1,234.5", 1234.5),
        ("1.234,5", 1234.5),
    ],
)
def test_figures_read_separators_and_scale_words(text, value):
    assert evidence._in(value, evidence.figures(text))


def test_figures_skip_dates_and_codes_and_mark_years():
    figs = evidence.figures("On 2026-03-04 and 4/3/2026, in VE14 and ADM1, during 2026")
    assert [(f.text, f.year) for f in figs] == [("2026", True)]
    assert not evidence._in(4.1, evidence.figures("4,1234"))


# -- checking findings ----------------------------------------------------------------


def test_a_faithful_finding_passes():
    assert check() == []
    assert check(claim="4.1 million people need WASH assistance.") == []


def test_a_rounded_or_invented_figure_is_refused():
    problems = check(claim={"en": "About 4 million people need WASH assistance."})
    assert any("'4 million' isn't a figure in the quote" in p for p in problems)
    problems = check(claim={"en": "4.1 million people, 60% of them children."})
    assert any("'60'" in p for p in problems)
    assert all(p.startswith("findings[0] hno_wash_pin claim (en)") for p in problems)


def test_years_in_a_claim_need_no_quote():
    assert check(claim="In 2026, 4.1 million people need WASH assistance.") == []


def test_the_value_must_be_in_the_claim_and_the_quote():
    problems = check(value=4_200_000)
    assert "findings[0] hno_wash_pin value: 4200000 isn't a figure in the quote." in problems
    assert any("claim (es): the value 4200000 isn't in the claim" in p for p in problems)
    assert any("give its unit" in p for p in check(unit=None))


def test_units():
    pct = finding(
        claim="68% of households lack safe water.",
        quote="El 68% de los hogares no tiene acceso a agua segura.",
        value=68,
        unit="pct",
    )
    assert evidence.parse([HNO], [pct])[2] == []
    bad = {**pct, "value": 680, "claim": "680", "quote": "680"}
    assert any("between 0 and 100" in p for p in evidence.parse([HNO], [bad])[2])
    assert any("unit" in p for p in check(unit="litres"))
    assert check(unit="currency:USD", value=None) == []


def test_shapes_and_lengths():
    assert any("quote" in p for p in check(quote=""))
    assert any("key" in p for p in check(key="Has Spaces"))
    assert any("themes" in p for p in check(themes=["Not A Theme"]))
    assert any("claim" in p for p in check(claim="x" * 1001))
    assert any("extra" in p.lower() for p in check(confidence="high"))


@pytest.mark.parametrize(
    ("field", "value", "says"),
    [
        ("url", "http://reliefweb.int/x", "https"),
        ("url", "https://user:pw@reliefweb.int/x", "password"),
        ("url", "https://reliefweb.int/a b", "spaces"),
        ("url", "javascript:alert(1)", "https"),
        ("published", "March 2026", "YYYY"),
        ("published", "2026-13", "real date"),
        ("accessed", "2026-10", "YYYY-MM-DD"),
        ("accessed", (datetime.now(UTC) + timedelta(days=3)).date().isoformat(), "future"),
        ("kind", "blog", "kind"),
        ("org", "", "org"),
    ],
)
def test_source_checks(field, value, says):
    _, _, problems = evidence.parse([{**HNO, field: value}], [])
    assert any(says in p for p in problems), problems
    assert all(p.startswith("sources[0] ocha_hno_ven_2026") for p in problems)


def test_local_evidence_origins(monkeypatch):
    """An offline box's own document library counts as a source; nothing else on http."""
    from kobo_dash.config import get_settings

    monkeypatch.setenv("LOCAL_EVIDENCE_ORIGINS", "http://kobo.local/, http://docs.box")
    get_settings.cache_clear()
    try:
        for url in (
            "http://kobo.local/docs/hno-2026.pdf",
            "HTTP://KOBO.LOCAL/x",
            "http://docs.box/a",
        ):
            _, _, problems = evidence.parse([{**HNO, "url": url}], [])
            assert problems == [], (url, problems)
        for url in (
            "http://kobo.local:8080/x",  # another origin
            "http://evil.example/x",
            "http://user:pw@kobo.local/x",
        ):
            _, _, problems = evidence.parse([{**HNO, "url": url}], [])
            assert problems, url
    finally:
        get_settings.cache_clear()


def test_keys_given_twice():
    _, _, problems = evidence.parse([HNO, HNO], [PIN, PIN])
    assert "sources: the key ocha_hno_ven_2026 is given twice." in problems
    assert "findings: the key hno_wash_pin is given twice." in problems


# -- the API ----------------------------------------------------------------------------


async def put(client, body, **claims):
    return await client.put("/api/evidence", json=body, headers=bearer(sign(**claims)))


async def get(client, query="", **claims):
    return await client.get(f"/api/evidence{query}", headers=bearer(sign(**claims)))


async def test_save_list_and_replace(client):
    resp = await put(client, {"sources": [HNO], "findings": [PIN]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "sources": {"created": ["ocha_hno_ven_2026"], "updated": []},
        "findings": {"created": ["hno_wash_pin"], "updated": []},
        "archived": [],
    }
    body = (await get(client)).json()
    assert body["sources"][0]["title"] == HNO["title"]
    f = body["findings"][0]
    assert f["source"] == "ocha_hno_ven_2026" and f["claim"] == PIN["claim"]
    assert f["area"] == {"code": "VE", "name": "Venezuela"} and f["citable"] is True

    # A finding alone, citing the source saved before; and the same key replaced.
    other = finding(
        key="hno_wash_pct",
        claim="68% of households lack safe water.",
        quote="El 68% de los hogares no tiene acceso a agua segura.",
        value=68,
        unit="pct",
        area=None,
    )
    resp = await put(client, {"findings": [other, finding(locator="p. 35")]})
    assert resp.json()["findings"] == {"created": ["hno_wash_pct"], "updated": ["hno_wash_pin"]}
    body = (await get(client)).json()
    assert [f["key"] for f in body["findings"]] == ["hno_wash_pin", "hno_wash_pct"]
    assert body["findings"][0]["locator"] == "p. 35"


async def test_a_bad_record_saves_nothing(client):
    bad = finding(key="hno_bad", claim="About 4 million people.")
    resp = await put(client, {"sources": [HNO], "findings": [PIN, bad]})
    assert resp.status_code == 400
    body = resp.json()
    assert body["error"] == "Nothing was saved."
    assert any(p.startswith("findings[1] hno_bad claim") for p in body["problems"])
    assert (await get(client)).json() == {"sources": [], "findings": []}


async def test_a_finding_needs_a_known_source(client):
    resp = await put(client, {"findings": [PIN]})
    assert resp.status_code == 400
    assert "no source ocha_hno_ven_2026" in resp.json()["problems"][0]


async def test_libraries_are_per_owner(client):
    await put(client, {"sources": [HNO], "findings": [PIN]})
    bob = {"usr": "bob", "sub": "kf.kobotoolbox.org/bob"}
    assert (await get(client, **bob)).json() == {"sources": [], "findings": []}
    # Bob can't cite Alice's source, and can reuse her keys in his own library.
    assert (await put(client, {"findings": [PIN]}, **bob)).status_code == 400
    assert (await put(client, {"sources": [HNO], "findings": [PIN]}, **bob)).status_code == 200
    on_eu = {"srv": "https://eu.kobotoolbox.org", "sub": "eu.kobotoolbox.org/alice"}
    assert (await get(client, **on_eu)).json()["findings"] == []


async def test_filters(client):
    dtm = {**HNO, "key": "dtm_ven_r14", "org": "IOM DTM", "kind": "dataset"}
    idps = finding(
        key="dtm_idps",
        source="dtm_ven_r14",
        claim="DTM round 14 records 12,400 IDPs in Táchira.",
        quote="Ronda 14: 12.400 personas desplazadas internas en Táchira",
        value=12400,
        unit="people",
        area={"code": "VE-S"},
        themes=["displacement"],
    )
    assert (await put(client, {"sources": [HNO, dtm], "findings": [PIN, idps]})).status_code == 200
    body = (await get(client, "?theme=wash")).json()
    assert [f["key"] for f in body["findings"]] == ["hno_wash_pin"]
    assert [s["key"] for s in body["sources"]] == ["ocha_hno_ven_2026"]
    body = (await get(client, "?source=dtm_ven_r14")).json()
    assert [f["key"] for f in body["findings"]] == ["dtm_idps"]


async def test_archive_and_restore(client):
    await put(client, {"sources": [HNO], "findings": [PIN]})
    archive = {"findings": ["hno_wash_pin"], "archived": True}
    resp = await client.post("/api/evidence/archive", json=archive, headers=bearer(sign()))
    assert resp.json() == {"archived": {"sources": [], "findings": ["hno_wash_pin"]}}
    assert (await get(client)).json()["findings"] == []
    hidden = (await get(client, "?archived=1")).json()["findings"]
    assert hidden[0]["archived"] is True and hidden[0]["citable"] is False

    # Saving again keeps it archived (the owner's choice), and says so.
    resp = await put(client, {"findings": [PIN]})
    assert resp.json()["archived"] == ["hno_wash_pin"]

    # An archived source makes its findings uncitable.
    restore = {"findings": ["hno_wash_pin"], "archived": False}
    await client.post("/api/evidence/archive", json=restore, headers=bearer(sign()))
    src = {"sources": ["ocha_hno_ven_2026"]}
    await client.post("/api/evidence/archive", json=src, headers=bearer(sign()))
    assert (await get(client)).json() == {"sources": [], "findings": []}
    assert (await get(client, "?archived=1")).json()["findings"][0]["citable"] is False

    resp = await client.post(
        "/api/evidence/archive", json={"findings": ["nope"]}, headers=bearer(sign())
    )
    assert resp.status_code == 400 and resp.json()["problems"] == ["no finding nope"]


async def test_limits(client, monkeypatch):
    monkeypatch.setattr(evidence, "MAX_FINDINGS", 1)
    second = finding(key="hno_wash_pin_2")
    resp = await put(client, {"sources": [HNO], "findings": [PIN, second]})
    assert resp.status_code == 400 and "at most 1 findings" in resp.json()["problems"][0]
    monkeypatch.setattr(evidence, "MAX_PER_SAVE", 1)
    resp = await put(client, {"sources": [HNO], "findings": [PIN]})
    assert resp.status_code == 400 and "At most 1 records" in resp.json()["error"]
    resp = await client.put("/api/evidence", content=b"{nope", headers=bearer(sign()))
    assert resp.status_code == 400


async def test_needs_an_assertion(client):
    assert (await client.get("/api/evidence")).status_code == 401
    resp = await client.put("/api/evidence", json={"sources": [HNO]})
    assert resp.status_code == 401
    resp = await client.put("/api/evidence", json={}, headers=bearer(sign("login")))
    assert resp.status_code == 401


# -- the admin page ---------------------------------------------------------------------

BOB = {"usr": "bob", "sub": "kf.kobotoolbox.org/bob"}


async def test_admin_page_lists_archives_and_deletes(client, kobo):
    from tests.test_admin import signed_in

    csrf = await signed_in(client, kobo)
    home = await client.get("/admin")
    assert "Evidence" in home.text and "None yet" in home.text
    hostile = finding(
        key="hno_hostile",
        claim="<script>alert()</script> 4.1 million people.",
        themes=["wash", "health"],
    )
    resp = await put(client, {"sources": [HNO], "findings": [PIN, hostile]}, **BOB)
    assert resp.status_code == 200, resp.text
    assert "1 source and 2 findings" in (await client.get("/admin")).text

    page = await client.get("/admin/evidence")
    assert page.status_code == 200
    assert HNO["title"] in page.text and "4,1 millones de personas" in page.text
    assert "<script>alert" not in page.text and "&lt;script&gt;" in page.text
    assert 'rel="noopener noreferrer"' in page.text
    assert "?theme=health" in page.text
    assert "Delete with its 2 findings" in page.text
    assert "hno_wash_pin" not in (await client.get("/admin/evidence?theme=health")).text

    resp = await client.post(
        "/admin/evidence/archive",
        data={"csrf": csrf, "kind": "finding", "key": "hno_wash_pin", "archived": "1"},
    )
    assert resp.status_code == 303
    page = await client.get(resp.headers["location"])
    assert "Archived hno_wash_pin" in page.text
    assert "hno_wash_pin" in page.text and "Restore" in page.text  # the archived view
    assert (await get(client, **BOB)).json()["findings"][0]["key"] == "hno_hostile"

    resp = await client.post(
        "/admin/evidence/delete",
        data={"csrf": csrf, "kind": "source", "key": "ocha_hno_ven_2026"},
    )
    assert resp.status_code == 303
    page = await client.get("/admin/evidence")
    assert "Deleted ocha_hno_ven_2026 and its 2 findings." in page.text
    assert (await get(client, "?archived=1", **BOB)).json() == {"sources": [], "findings": []}


async def test_admin_forms_need_csrf_and_the_owners_records(client, kobo):
    from tests.test_admin import signed_in

    csrf = await signed_in(client, kobo)
    await put(client, {"sources": [HNO], "findings": [PIN]})  # alice's, not bob's
    resp = await client.post(
        "/admin/evidence/delete", data={"csrf": "x", "kind": "source", "key": HNO["key"]}
    )
    assert resp.status_code == 400 and "expired" in resp.text
    resp = await client.post(
        "/admin/evidence/delete", data={"csrf": csrf, "kind": "source", "key": HNO["key"]}
    )
    assert resp.status_code == 400 and "No such source" in resp.text
    assert len((await get(client)).json()["findings"]) == 1


async def test_admin_page_needs_sign_in(client):
    resp = await client.get("/admin/evidence")
    assert resp.status_code == 303 and resp.headers["location"] == "/auth/login"
