"""Encryption of dashboard-account tokens at rest (plan, "The owner's dashboard account").

AES-256-GCM under CRED_KEYS (`kid:base64key,...`, current key first; any listed key
decrypts, so keys rotate like kobo-mcp's OAUTH_KEYS). The associated data binds a
ciphertext to its owner, server and username, so it can't be moved to another row.
Wire format: b64url(nonce || ciphertext); the kid is stored next to it.
"""

import base64
import binascii
import os
import re
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from kobo_dash.config import get_settings

_NONCE = 12
_KID = re.compile(r"^[A-Za-z0-9_-]{1,16}$")


class CannotDecrypt(Exception):
    """Wrong key, rotated out, tampered with or moved; callers treat all alike."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Keyring:
    def __init__(self, spec: str) -> None:
        keys: dict[str, bytes] = {}
        for item in (p.strip() for p in spec.split(",")):
            if not item:
                continue
            kid, sep, b64 = item.partition(":")
            if not sep or not _KID.match(kid):
                raise ValueError("CRED_KEYS entries must look like `kid:base64key`.")
            try:
                key = _unb64(b64.strip().rstrip("=").replace("+", "-").replace("/", "_"))
            except (binascii.Error, ValueError):
                raise ValueError(f"CRED_KEYS key {kid!r} is not valid base64.") from None
            if len(key) != 32 or kid in keys:
                raise ValueError(f"CRED_KEYS key {kid!r} must be 32 bytes and listed once.")
            keys[kid] = key
        if not keys:
            raise ValueError("CRED_KEYS has no keys.")
        self._keys = keys
        self.current = next(iter(keys))

    def encrypt(self, plaintext: str, context: str) -> tuple[str, str]:
        """(kid, ciphertext)."""
        nonce = os.urandom(_NONCE)
        ct = AESGCM(self._keys[self.current]).encrypt(nonce, plaintext.encode(), context.encode())
        return self.current, _b64(nonce + ct)

    def decrypt(self, kid: str, blob: str, context: str) -> str:
        try:
            raw = _unb64(blob)
            plain = AESGCM(self._keys[kid]).decrypt(raw[:_NONCE], raw[_NONCE:], context.encode())
            return plain.decode()
        except (KeyError, ValueError, binascii.Error, InvalidTag, UnicodeDecodeError):
            raise CannotDecrypt from None


@lru_cache
def _keyring(spec: str) -> Keyring:
    return Keyring(spec)


def keyring() -> Keyring:
    spec = get_settings().cred_keys
    if not spec:
        raise RuntimeError("CRED_KEYS must be set to store dashboard-account tokens.")
    return _keyring(spec)


def new_key_spec(kid: str = "c1") -> str:
    """A fresh CRED_KEYS entry. From a shell, in this repo:
    PYTHONPATH=src uv run python -c "from kobo_dash.crypto import new_key_spec as k; print(k())"
    """
    return f"{kid}:{_b64(os.urandom(32))}"


def context(owner_id: int, server: str, username: str) -> str:
    return f"kobo-dash credential\0{owner_id}\0{server}\0{username}"
