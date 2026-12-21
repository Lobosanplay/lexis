"""Storing and finding API keys in Postgres (issue #39, ADR 0020)."""

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lexis.auth.keys import generate_key, hash_secret, parse_key, verify
from lexis.auth.models import ApiKey
from lexis.auth.repository import ApiKeyRepository

PEPPER = SecretStr("integration-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")


async def test_a_stored_key_is_found_by_public_id_and_verifies(db_session: AsyncSession) -> None:
    key = generate_key()
    repository = ApiKeyRepository(db_session)
    await repository.add(
        public_id=key.public_id,
        name="playground",
        secret_hash=hash_secret(PEPPER, key.public_id, key.secret),
    )

    parsed = parse_key(key.plaintext.get_secret_value())
    assert parsed is not None
    found = await repository.by_public_id(parsed.public_id)

    assert found is not None
    assert found.name == "playground"
    assert verify(PEPPER, parsed, found.secret_hash)


async def test_lookup_returns_the_key_with_that_public_id(db_session: AsyncSession) -> None:
    repository = ApiKeyRepository(db_session)
    first, second = generate_key(), generate_key()
    for key, name in ((first, "first"), (second, "second")):
        await repository.add(public_id=key.public_id, name=name, secret_hash=b"\x00" * 32)

    found = await repository.by_public_id(second.public_id)

    assert found is not None
    assert found.name == "second"
    assert await repository.by_public_id(generate_key().public_id) is None  # unknown id


async def test_neither_the_secret_nor_the_full_key_is_stored(db_session: AsyncSession) -> None:
    key = generate_key()
    await ApiKeyRepository(db_session).add(
        public_id=key.public_id,
        name="t",
        secret_hash=hash_secret(PEPPER, key.public_id, key.secret),
    )

    # Every column of the row, as text: the secret must appear in none of them.
    row = (await db_session.execute(text("SELECT api_keys::text FROM api_keys"))).scalar_one()
    assert key.public_id in row
    assert key.secret.get_secret_value() not in row


async def test_adding_flushes_but_does_not_commit(db_session: AsyncSession) -> None:
    key = generate_key()
    stored = await ApiKeyRepository(db_session).add(
        public_id=key.public_id, name="t", secret_hash=b"\x00" * 32
    )

    assert stored.id is not None  # flushed: the database assigned the id
    assert db_session.in_transaction()  # the caller still owns the commit (ADR 0018)


async def test_a_public_id_collision_raises(db_session: AsyncSession) -> None:
    # 62**16 ids make this practically impossible; the unique constraint still guarantees it.
    repository = ApiKeyRepository(db_session)
    await repository.add(public_id="0123456789abcdef", name="a", secret_hash=b"\x00" * 32)

    with pytest.raises(IntegrityError):
        await repository.add(public_id="0123456789abcdef", name="b", secret_hash=b"\x01" * 32)


async def test_revoked_keys_are_still_found(db_session: AsyncSession) -> None:
    # Lookup returns the row; deciding that a revoked key is unauthorised is #40's job.
    key = generate_key()
    stored = await ApiKeyRepository(db_session).add(
        public_id=key.public_id, name="t", secret_hash=b"\x00" * 32
    )
    stored.revoked_at = await db_session.scalar(select(text("now()")))
    await db_session.flush()

    found = await ApiKeyRepository(db_session).by_public_id(key.public_id)
    assert isinstance(found, ApiKey)
    assert found.revoked_at is not None
