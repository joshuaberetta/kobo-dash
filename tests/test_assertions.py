"""Owner assertions (assertions.py): what is accepted, and everything that isn't."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from kobo_dash import assertions, db
from tests.conftest import KF, sign


async def accept(token: str, purpose: str = assertions.API) -> assertions.Caller:
    async with db.session() as s:
        return await assertions.accept(s, token, purpose)


async def test_a_good_assertion_names_the_owner():
    caller = await accept(sign())
    assert (caller.server, caller.username) == (KF, "alice")


async def test_each_assertion_works_once():
    token = sign()
    await accept(token)
    with pytest.raises(assertions.InvalidAssertion, match="already been used"):
        await accept(token)


async def test_a_refused_one_is_not_spent():
    token = sign()
    with pytest.raises(assertions.InvalidAssertion):
        await accept(token, assertions.LOGIN)
    await accept(token)


@pytest.mark.parametrize(
    "overrides",
    [
        {"pur": "login"},
        {"aud": "https://elsewhere.example"},
        {"iss": "https://elsewhere.example"},
        {"exp": int(time.time()) - 60},
        {"iat": int(time.time()), "exp": int(time.time()) + 3600},
        {"srv": "https://kobo.example.org"},
        {"srv": None},
        {"usr": None},
        {"usr": ""},
        {"jti": None},
    ],
)
async def test_bad_claims_are_refused(overrides):
    with pytest.raises(assertions.InvalidAssertion):
        await accept(sign(**overrides))


async def test_eu_is_served_and_trailing_slashes_are_ignored():
    caller = await accept(sign(srv="https://eu.kobotoolbox.org/"))
    assert caller.server == "https://eu.kobotoolbox.org"


async def test_another_key_or_algorithm_is_refused():
    with pytest.raises(assertions.InvalidAssertion):
        await accept(sign(key=Ed25519PrivateKey.generate()))
    forged = jwt.encode(
        {"pur": "api", "srv": KF, "usr": "alice", "jti": "x", "sub": "s", "iat": 1, "exp": 2},
        "s" * 32,
        algorithm="HS256",
    )
    with pytest.raises(assertions.InvalidAssertion):
        await accept(forged)
    with pytest.raises(assertions.InvalidAssertion):
        await accept("not-a-jwt")
