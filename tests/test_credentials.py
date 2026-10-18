"""credentials.py: checking and storing the dashboard account."""

import pytest
from sqlalchemy import select

from kobo_dash import credentials, db
from kobo_dash.models import KoboCredential
from tests import helpers
from tests.fake_kobo import GOOD, OWNER_TOKEN


async def test_saves_encrypted_and_decrypts(kobo):
    o = await helpers.owner()
    await helpers.account(o)
    async with db.session() as s:
        row = await s.scalar(select(KoboCredential))
        assert row.username == "bob_dash"
        assert GOOD not in row.token_ciphertext
        usable = await credentials.usable(s, o.id, o.server)
        assert usable is not None and usable.token == GOOD
        assert GOOD not in repr(usable)


async def test_refuses_the_owners_own_account(kobo):
    o = await helpers.owner("bob")
    with pytest.raises(credentials.CredentialProblem, match="your own account"):
        await helpers.account(o, OWNER_TOKEN)


async def test_refuses_a_bad_token(kobo):
    o = await helpers.owner()
    with pytest.raises(credentials.CredentialProblem, match="didn't accept"):
        await helpers.account(o, "x" * 40)
    with pytest.raises(credentials.CredentialProblem):
        await helpers.account(o, "two words")


async def test_replacing_keeps_one_row_and_accepts_the_token_prefix(kobo):
    o = await helpers.owner()
    await helpers.account(o)
    await helpers.account(o, f"Token {GOOD}")
    async with db.session() as s:
        assert len((await s.scalars(select(KoboCredential))).all()) == 1
        assert await credentials.remove(s, o)
        assert await credentials.usable(s, o.id, o.server) is None
