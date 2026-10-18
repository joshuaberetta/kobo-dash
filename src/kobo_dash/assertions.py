"""Owner assertions from kobo-mcp (its auth/sso.py): short-lived Ed25519-signed JWTs that
say which Kobo user is calling. kobo-dash never sees a Kobo token for the owner's own
account; this is how it knows who the owner is.

Claims: iss (kobo-mcp), aud (this service), sub, srv (Kobo base URL), usr (username),
pur ("login" or "api"), iat, exp (60 s), jti, and extras such as `asset`.
"""

import base64
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash.config import get_settings
from kobo_dash.models import UsedAssertion

LOGIN, API = "login", "api"
MAX_TTL = 120
LEEWAY = 10


class InvalidAssertion(Exception):
    """Not from kobo-mcp, expired, for another purpose, replayed or for a server we don't
    serve. The message is safe to show."""


@dataclass(frozen=True, slots=True)
class Caller:
    server: str
    username: str
    claims: dict[str, Any]


@lru_cache
def _public_key(spec: str) -> Ed25519PublicKey:
    raw = base64.urlsafe_b64decode(spec + "=" * (-len(spec) % 4))
    if len(raw) != 32:
        raise ValueError("DASH_PUBLIC_KEY must be base64url of 32 bytes.")
    return Ed25519PublicKey.from_public_bytes(raw)


def check_public_key() -> None:
    _public_key(get_settings().dash_public_key)


def decode(token: str, purpose: str) -> Caller:
    """Check signature, issuer, audience, lifetime, purpose and server. Not replay."""
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            _public_key(settings.dash_public_key),
            algorithms=["EdDSA"],
            audience=settings.public_url.rstrip("/"),
            issuer=settings.mcp_url.rstrip("/"),
            leeway=LEEWAY,
            options={"require": ["exp", "iat", "jti", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError:
        raise InvalidAssertion("The sign-in proof isn't valid or has expired.") from None
    if claims.get("pur") != purpose:
        raise InvalidAssertion("The sign-in proof is for something else.")
    if int(claims["exp"]) - int(claims["iat"]) > MAX_TTL:
        raise InvalidAssertion("The sign-in proof lives too long.")
    server, username = claims.get("srv"), claims.get("usr")
    if not isinstance(server, str) or not isinstance(username, str) or not username:
        raise InvalidAssertion("The sign-in proof doesn't name a Kobo account.")
    server = server.rstrip("/")
    if server not in settings.servers:
        raise InvalidAssertion(
            "Dashboards work only with projects on kf.kobotoolbox.org and eu.kobotoolbox.org."
        )
    return Caller(server=server, username=username, claims=claims)


async def accept(db: AsyncSession, token: str, purpose: str) -> Caller:
    """decode(), then spend the assertion's jti: each assertion works once."""
    caller = decode(token, purpose)
    now = datetime.now(UTC)
    await db.execute(delete(UsedAssertion).where(UsedAssertion.expires_at < now))
    expires = datetime.fromtimestamp(int(caller.claims["exp"]) + LEEWAY, UTC)
    inserted = await db.execute(
        insert(UsedAssertion)
        .values(jti=str(caller.claims["jti"])[:64], expires_at=expires)
        .on_conflict_do_nothing()
        .returning(UsedAssertion.jti)
    )
    if inserted.first() is None:
        raise InvalidAssertion("This sign-in proof has already been used.")
    return caller
