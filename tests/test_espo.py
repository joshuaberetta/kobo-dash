"""espo.py and the admin page's EspoCRM card: connections (plans/espo-source-plan.md,
step 2), with a fake EspoCRM (tests/fake_espo.py)."""

import pytest
import respx
from sqlalchemy import select

from kobo_dash import db, espo
from kobo_dash.models import EspoConnection
from tests import helpers
from tests.fake_espo import ADMIN_KEY, HOST, KEY, PERSON_KEY, URL, FakeEspo
from tests.fake_kobo import FakeKobo
from tests.test_admin import signed_in

PUBLIC, PRIVATE = "93.184.216.34", "10.0.0.5"


@pytest.fixture
def fake(monkeypatch):
    """A fake EspoCRM on espo.example.org (public) and a fake Kobo, one router."""
    hosts = {
        HOST: [PUBLIC],
        "internal.example.org": [PRIVATE],
        "mixed.example.org": [PUBLIC, PRIVATE],
    }

    async def addresses(host):
        if host not in hosts:
            raise OSError("no such host")
        return hosts[host]

    monkeypatch.setattr(espo, "_addresses", addresses)
    e, k = FakeEspo(), FakeKobo()
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        e.mount(router)
        k.mount(router)
        yield e


async def test_saves_encrypted_and_decrypts(fake):
    o = await helpers.owner()
    async with db.session() as s:
        conn = await espo.save(s, o, "Sites", URL + "/", KEY)
        assert (conn.base_url, conn.api_user, conn.status) == (URL, "dash-etc-sites", espo.OK)
    async with db.session() as s:
        row = await s.scalar(select(EspoConnection))
        assert KEY not in row.key_ciphertext
        use = espo.usable(row)
        assert use is not None and use.key == KEY and KEY not in repr(use)
        assert KEY not in str(espo.summary(row))
    assert all(r.headers["X-Api-Key"] == KEY for r in fake.requests)
    assert all(r.url.host == HOST for r in fake.requests)


async def test_a_ciphertext_moved_to_another_url_doesnt_decrypt(fake):
    o = await helpers.owner()
    async with db.session() as s:
        conn = await espo.save(s, o, "Sites", URL, KEY)
        conn.base_url = "https://elsewhere.example.org"
        assert espo.usable(conn) is None and "add it again" in conn.last_error


@pytest.mark.parametrize(
    ("url", "key", "message"),
    [
        (URL, ADMIN_KEY, "administrator's key"),
        (URL, PERSON_KEY, "API user's key"),
        (URL, "wrong-key-0123456789", "didn't accept"),
        (URL, "two words", "Paste"),
        (f"http://{HOST}", KEY, "must be https"),
        ("https://internal.example.org", KEY, "private network"),
        ("https://mixed.example.org", KEY, "private network"),
        ("https://nowhere.example.org", KEY, "Couldn't find"),
        (f"https://user:pw@{HOST}", KEY, "Give the EspoCRM address"),
    ],
)
async def test_refused(fake, url, key, message):
    o = await helpers.owner()
    async with db.session() as s:
        with pytest.raises(espo.EspoProblem, match=message):
            await espo.save(s, o, "Sites", url, key)
        assert await s.scalar(select(EspoConnection)) is None


async def test_unreachable(fake):
    fake.down = True
    o = await helpers.owner()
    async with db.session() as s:
        with pytest.raises(espo.EspoProblem, match="Couldn't reach"):
            await espo.save(s, o, "Sites", URL, KEY)


async def test_an_offline_boxs_espocrm_when_listed(fake, monkeypatch):
    from kobo_dash.config import get_settings

    monkeypatch.setattr(get_settings(), "local_espo_origins", "http://espo.local")
    assert await espo.checked_url("http://espo.local/") == "http://espo.local"
    with pytest.raises(espo.EspoProblem, match="must be https"):
        await espo.checked_url("http://other.local")


async def test_saving_again_by_name_replaces_it(fake):
    o = await helpers.owner()
    async with db.session() as s:
        await espo.save(s, o, "Sites", URL, KEY)
        await espo.save(s, o, "Sites", URL, KEY)
        await espo.save(s, o, "Activities", URL, KEY)
        assert [c.name for c in await espo.for_owner(s, o.id)] == ["Activities", "Sites"]


async def test_the_admin_card_adds_checks_and_removes(client, fake):
    csrf = await signed_in(client, FakeKobo())
    page = (await client.get("/admin")).text
    assert "EspoCRM" in page and "None yet" in page
    form = {"csrf": csrf, "action": "save", "name": "ETC sites", "url": URL, "key": KEY}
    resp = await client.post("/admin/espo", data=form)
    assert resp.status_code == 200 and "Saved ETC sites" in resp.text, resp.text
    assert KEY not in resp.text and "dash-etc-sites" in resp.text
    resp = await client.post("/admin/espo", data={**form, "key": ADMIN_KEY})
    assert resp.status_code == 400 and "administrator" in resp.text
    resp = await client.post(
        "/admin/espo", data={"csrf": csrf, "action": "check", "name": "ETC sites"}
    )
    assert "ETC sites works" in resp.text
    fake.users.pop(KEY)  # the key revoked in EspoCRM
    resp = await client.post(
        "/admin/espo", data={"csrf": csrf, "action": "check", "name": "ETC sites"}
    )
    assert resp.status_code == 400 and "accept the key" in resp.text and "Key refused" in resp.text
    resp = await client.post(
        "/admin/espo", data={"csrf": csrf, "action": "remove", "name": "ETC sites"}
    )
    assert "Removed ETC sites" in resp.text
    async with db.session() as s:
        assert await s.scalar(select(EspoConnection)) is None


async def test_the_card_needs_the_csrf_token(client, fake):
    await signed_in(client, FakeKobo())
    resp = await client.post(
        "/admin/espo", data={"csrf": "x", "action": "save", "name": "a", "url": URL, "key": KEY}
    )
    assert resp.status_code == 400
    async with db.session() as s:
        assert await s.scalar(select(EspoConnection)) is None
