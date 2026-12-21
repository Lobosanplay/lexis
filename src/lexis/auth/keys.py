"""API key format, checksum, hashing and verification (issue #39, ADR 0020).

    lx_3hQ8kZp1VbT9wXcR_<43-char secret><6-char checksum>
    │  └ public_id (16)   └ 256 bits from `secrets`  └ CRC32 of everything before it

- `public_id` identifies the key (database lookup, logs). It isn't secret.
- The secret is shown once, at creation, and never stored: the database keeps
  HMAC-SHA256(pepper, "<public_id>:<secret>").
- The checksum rejects typos and truncated or made-up keys without a database call, and lets
  scanners confirm a match. It is not a security control: anyone can compute a CRC.
"""

import hashlib
import hmac
import re
import secrets
import string
import zlib
from dataclasses import dataclass, field

from pydantic import SecretStr

PREFIX = "lx_"
# base62: no separators or symbols inside a part, so `_` splits the key unambiguously and a
# double-click selects all of it.
ALPHABET = string.digits + string.ascii_uppercase + string.ascii_lowercase
PUBLIC_ID_LENGTH = 16  # 62**16 ≈ 2**95: collisions are practically impossible
SECRET_LENGTH = 43  # 62**43 ≈ 2**256
CHECKSUM_LENGTH = 6  # 62**6 > 2**32, enough for any CRC32 value

_KEY = re.compile(
    rf"{PREFIX}(?P<public_id>[0-9A-Za-z]{{{PUBLIC_ID_LENGTH}}})"
    rf"_(?P<secret>[0-9A-Za-z]{{{SECRET_LENGTH}}})"
    rf"(?P<checksum>[0-9A-Za-z]{{{CHECKSUM_LENGTH}}})"
)


@dataclass(frozen=True)
class NewKey:
    """A freshly generated key. `plaintext` goes to the client once; store only its hash."""

    public_id: str
    secret: SecretStr = field(repr=False)
    plaintext: SecretStr = field(repr=False)


@dataclass(frozen=True)
class ParsedKey:
    """A well-formed key with a valid checksum. Not yet authenticated: call `verify`."""

    public_id: str
    secret: SecretStr = field(repr=False)


def _random(length: int) -> str:
    # secrets.choice draws from the OS CSPRNG (`random` is predictable from its outputs).
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def _checksum(body: str) -> str:
    value = zlib.crc32(body.encode())
    digits: list[str] = []
    for _ in range(CHECKSUM_LENGTH):
        value, remainder = divmod(value, len(ALPHABET))
        digits.append(ALPHABET[remainder])
    return "".join(reversed(digits))


def generate_key() -> NewKey:
    public_id = _random(PUBLIC_ID_LENGTH)
    secret = _random(SECRET_LENGTH)
    body = f"{PREFIX}{public_id}_{secret}"
    return NewKey(
        public_id=public_id,
        secret=SecretStr(secret),
        plaintext=SecretStr(body + _checksum(body)),
    )


def parse_key(text: str) -> ParsedKey | None:
    """Split a key into its parts; `None` if it's malformed or its checksum is wrong."""
    match = _KEY.fullmatch(text)
    if match is None:
        return None
    body = text[:-CHECKSUM_LENGTH]
    if _checksum(body) != match["checksum"]:  # public data: no need for a constant-time compare
        return None
    return ParsedKey(public_id=match["public_id"], secret=SecretStr(match["secret"]))


def hash_secret(pepper: SecretStr, public_id: str, secret: SecretStr) -> bytes:
    """HMAC-SHA256 (32 bytes) of the secret, bound to its public id, keyed by the pepper.

    A fast hash is right here: the secret is 256 random bits, so guessing is hopeless however
    fast each guess is. Slow password hashes (argon2) exist for low-entropy human passwords.
    """
    message = f"{public_id}:{secret.get_secret_value()}".encode()
    return hmac.new(pepper.get_secret_value().encode(), message, hashlib.sha256).digest()


def verify(pepper: SecretStr, key: ParsedKey, stored_hash: bytes) -> bool:
    expected = hash_secret(pepper, key.public_id, key.secret)
    # Constant time: `==` stops at the first differing byte, and that timing leaks how much of
    # a forged hash was right.
    return hmac.compare_digest(expected, stored_hash)
