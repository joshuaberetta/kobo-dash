"""Owners' dashboard accounts ("bob_dash"): checking, storing and using their tokens
(plan, "The owner's dashboard account").

A token arrives only from the admin page. It is checked against its server's /me/,
refused if it is the owner's own account, encrypted (crypto.py), and decrypted only by
the poller. It is never logged, returned or shown.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash import crypto, kobo
from kobo_dash.models import NEEDS_ACCOUNT, TOKEN_REFUSED, KoboCredential, Owner, Project

MAX_TOKEN = 200


class CredentialProblem(Exception):
    """The token can't be used; the message is safe to show."""


@dataclass(frozen=True, slots=True)
class Usable:
    credential: KoboCredential
    token: str

    def __repr__(self) -> str:  # never the token
        return f"Usable({self.credential.username!r}@{self.credential.server!r})"


def _clean(token: str) -> str:
    token = token.strip()
    if token[:6].lower() == "token ":
        token = token[6:].strip()
    if not token or len(token) > MAX_TOKEN or any(c.isspace() for c in token):
        raise CredentialProblem("Paste the dashboard account's API token.")
    return token


async def check(server: str, token: str) -> str:
    """The token's username on `server`, or CredentialProblem."""
    try:
        async with kobo.Kobo(server, token) as k:
            me = await k.me()
    except kobo.TokenRefused:
        raise CredentialProblem("KoboToolbox didn't accept that token.") from None
    except kobo.KoboError:
        raise CredentialProblem(
            "Couldn't reach KoboToolbox to check the token. Try again."
        ) from None
    username = me.get("username")
    if not isinstance(username, str) or not username:
        raise CredentialProblem("KoboToolbox didn't say whose token that is.")
    return username


async def save(db: AsyncSession, owner: Owner, raw_token: str) -> KoboCredential:
    """Check and store (or replace) the owner's dashboard account on their server."""
    token = _clean(raw_token)
    username = await check(owner.server, token)
    if username == owner.username:
        raise CredentialProblem(
            f"That is the token of your own account ({owner.username}). Make a separate "
            "account for dashboards, share your project with it as view-only, and use its "
            "token here."
        )
    kid, blob = crypto.keyring().encrypt(token, crypto.context(owner.id, owner.server, username))
    cred = await db.scalar(
        select(KoboCredential).where(
            KoboCredential.owner_id == owner.id, KoboCredential.server == owner.server
        )
    )
    if cred is None:
        cred = KoboCredential(owner_id=owner.id, server=owner.server)
        db.add(cred)
    cred.username, cred.key_id, cred.token_ciphertext = username, kid, blob
    cred.last_error = None
    # Projects waiting for an account, or whose token was refused, poll again now.
    await db.execute(
        update(Project)
        .where(
            Project.owner_id == owner.id,
            Project.server == owner.server,
            Project.status.in_((NEEDS_ACCOUNT, TOKEN_REFUSED)),
        )
        .values(next_poll_at=datetime.now(UTC))
    )
    await db.flush()
    return cred


async def remove(db: AsyncSession, owner: Owner) -> bool:
    cred = await for_owner(db, owner.id, owner.server)
    if cred is None:
        return False
    await db.delete(cred)
    return True


async def for_owner(db: AsyncSession, owner_id: int, server: str) -> KoboCredential | None:
    return await db.scalar(
        select(KoboCredential).where(
            KoboCredential.owner_id == owner_id, KoboCredential.server == server
        )
    )


async def usable(db: AsyncSession, owner_id: int, server: str) -> Usable | None:
    cred = await for_owner(db, owner_id, server)
    if cred is None:
        return None
    try:
        token = crypto.keyring().decrypt(
            cred.key_id, cred.token_ciphertext, crypto.context(owner_id, server, cred.username)
        )
    except crypto.CannotDecrypt:
        cred.last_error = "The stored token can't be read any more; add it again."
        return None
    return Usable(cred, token)
