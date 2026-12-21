"""API key format, checksum and hashing, without a database (issue #39, ADR 0020)."""

import hmac
import logging
import re
import secrets
from typing import Any

import pytest
from pydantic import SecretStr

from lexis.auth.keys import generate_key, hash_secret, parse_key, verify

PEPPER = SecretStr("unit-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")
KEY_SHAPE = re.compile(r"lx_[0-9A-Za-z]{16}_[0-9A-Za-z]{49}")


# --- format ----------------------------------------------------------------------------


def test_generated_keys_have_the_documented_shape() -> None:
    key = generate_key()
    plaintext = key.plaintext.get_secret_value()

    assert KEY_SHAPE.fullmatch(plaintext)
    assert plaintext.startswith(f"lx_{key.public_id}_")
    assert len(key.public_id) == 16  # fits api_keys.public_id (varchar 16)


def test_generated_keys_are_unique() -> None:
    plaintexts = {generate_key().plaintext.get_secret_value() for _ in range(1_000)}

    assert len(plaintexts) == 1_000


def test_keys_come_from_the_os_csprng(monkeypatch: pytest.MonkeyPatch) -> None:
    # `random` is predictable from its outputs; only `secrets` is fit for credentials.
    calls: list[int] = []
    real_choice = secrets.choice

    def spy(sequence: Any) -> Any:
        calls.append(1)
        return real_choice(sequence)

    # Patch the real `secrets` module: patching `keys.secrets` would follow an
    # `import random as secrets` and still count calls.
    monkeypatch.setattr(secrets, "choice", spy)
    generate_key()

    assert len(calls) == 16 + 43  # every public-id and secret character


def test_a_generated_key_parses_back_to_its_parts() -> None:
    key = generate_key()

    parsed = parse_key(key.plaintext.get_secret_value())

    assert parsed is not None
    assert parsed.public_id == key.public_id
    assert parsed.secret.get_secret_value() == key.secret.get_secret_value()


# --- checksum: malformed keys rejected without a database call ---------------------------


def _flip(text: str, index: int) -> str:
    replacement = "B" if text[index] == "A" else "A"
    return text[:index] + replacement + text[index + 1 :]


@pytest.mark.parametrize(
    "position",
    [3, 18, 20, 50, -1],  # public id, its last char, secret start, secret middle, checksum
)
def test_a_single_changed_character_fails_the_checksum(position: int) -> None:
    plaintext = generate_key().plaintext.get_secret_value()

    assert parse_key(_flip(plaintext, position % len(plaintext))) is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "lx_",
        "Bearer lx_abc",
        "xx_0123456789abcdef",  # another vendor-style prefix
        "lx_short_secret",
        "LX_0123456789abcdef_" + "a" * 49,  # prefix is case-sensitive
        "lx_0123456789abcdef-" + "a" * 49,  # wrong separator
        "lx_0123456789abcde!_" + "a" * 49,  # outside the alphabet
    ],
)
def test_malformed_keys_are_rejected(text: str) -> None:
    assert parse_key(text) is None


def test_truncated_and_padded_keys_are_rejected() -> None:
    plaintext = generate_key().plaintext.get_secret_value()

    assert parse_key(plaintext[:-1]) is None
    assert parse_key(plaintext + "x") is None
    assert parse_key(f" {plaintext}") is None


# --- hashing and verification ----------------------------------------------------------


def test_the_stored_hash_is_hmac_sha256_of_the_public_id_and_secret() -> None:
    key = generate_key()
    message = f"{key.public_id}:{key.secret.get_secret_value()}".encode()
    expected = hmac.new(PEPPER.get_secret_value().encode(), message, "sha256").digest()

    assert hash_secret(PEPPER, key.public_id, key.secret) == expected
    assert len(expected) == 32  # fits api_keys.secret_hash (bytea, 32)


def test_the_pepper_changes_the_hash() -> None:
    key = generate_key()
    other = SecretStr("other-pepper-yyyyyyyyyyyyyyyyyyyyyyyy")

    assert hash_secret(PEPPER, key.public_id, key.secret) != hash_secret(
        other, key.public_id, key.secret
    )


def test_a_hash_is_bound_to_its_public_id() -> None:
    # A stored hash copied to another row (another public id) must not verify.
    key = generate_key()
    other_id = generate_key().public_id

    assert hash_secret(PEPPER, key.public_id, key.secret) != hash_secret(
        PEPPER, other_id, key.secret
    )


def test_verify_accepts_the_right_key_and_rejects_others() -> None:
    key = generate_key()
    stored = hash_secret(PEPPER, key.public_id, key.secret)
    parsed = parse_key(key.plaintext.get_secret_value())
    stranger = parse_key(generate_key().plaintext.get_secret_value())
    assert parsed is not None
    assert stranger is not None

    assert verify(PEPPER, parsed, stored)
    assert not verify(PEPPER, stranger, stored)
    assert not verify(SecretStr("wrong-pepper-zzzzzzzzzzzzzzzzzzzzzzzz"), parsed, stored)


def test_verify_compares_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    # `==` on bytes stops at the first difference, so its timing leaks how much matched.
    compared: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        compared.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    key = generate_key()
    stored = hash_secret(PEPPER, key.public_id, key.secret)
    parsed = parse_key(key.plaintext.get_secret_value())
    assert parsed is not None

    assert verify(PEPPER, parsed, stored)
    assert len(compared) == 1


# --- the secret never leaks ------------------------------------------------------------


def test_secrets_are_hidden_from_repr_str_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    key = generate_key()
    secret = key.secret.get_secret_value()
    parsed = parse_key(key.plaintext.get_secret_value())

    with caplog.at_level(logging.DEBUG):
        logging.getLogger("lexis.test").info("issued %s / %r / %s", key, key, parsed)

    for rendered in (repr(key), str(key), repr(parsed), caplog.text):
        assert secret not in rendered
    assert key.public_id in repr(key)  # the public part stays useful for debugging
