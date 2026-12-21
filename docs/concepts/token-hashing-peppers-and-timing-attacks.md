# Concept: hashing passwords vs tokens, peppers, checksums and timing attacks

- **First used in:** issue #39 · `src/lexis/auth/keys.py`, ADR 0020

## In one sentence

Store only a keyed hash of each API key. Pick the hash by how guessable the secret is, keep the key (the
pepper) outside the database, and compare hashes in constant time.

## The problem it solves

If the `api_keys` table leaks (a backup, an SQL injection, a misconfigured replica), stored secrets must
not work as keys. The check also runs on every request, so it must be fast, and it must not leak
information through its timing.

## How it works

**Passwords vs random tokens.** A human password has maybe 30–40 bits of entropy, so an attacker with the
hash can try likely passwords offline. Slow hashes (argon2, bcrypt, scrypt) make each guess expensive, and
that's their only purpose. A Lexis secret is 256 random bits: even 10¹² guesses per second would take far
longer than the age of the universe. A fast hash is enough, and a slow one would just burn CPU on every
request.

| Secret | Entropy | Right hash |
| --- | --- | --- |
| Human password | low | argon2id / bcrypt (slow, salted) |
| Random API key | 256 bits | HMAC-SHA256 (fast, keyed) |

**Pepper.** A salt is stored next to each hash, so it doesn't help if the whole database leaks. A pepper is
a secret key kept *outside* the database (an env var / Fly secret). With `HMAC(pepper, secret)`, a database
dump alone can't even be used to check a guess. HMAC is the standard keyed-hash construction; don't
concatenate `sha256(pepper + secret)` by hand.

**Binding.** Lexis hashes `"<public_id>:<secret>"`, so a hash copied to another row doesn't verify there.

**Checksum ≠ security.** The CRC32 at the end of a key lets the server reject typos and truncated keys
without a database query, and lets scanners (gitleaks, GitHub secret scanning) avoid false positives.
Anyone can compute a CRC, so it proves nothing about authenticity.

**Timing attacks.** `a == b` on bytes returns at the first differing byte. By measuring response times over
many requests, an attacker can learn how many leading bytes matched and build a match byte by byte.
`hmac.compare_digest(a, b)` takes the same time whatever the contents. Comparing HMAC outputs already makes
this hard (the attacker doesn't control the digest's bytes directly); constant time removes the question.

```text
parse_key(text)        → format + checksum, no DB        (malformed → reject)
by_public_id(id)       → one indexed lookup               (unknown → reject)
compare_digest(HMAC(pepper, id:secret), stored_hash)      (mismatch → reject)
```

## How Lexis uses it

- `generate_key()` → `lx_<16>_<43><6>`; the plaintext is a `SecretStr`, shown to the client once.
- `api_keys.secret_hash` = 32-byte HMAC; tests check that no column contains the secret.
- `.gitleaks.toml` adds a `lexis-api-key` rule; CI proves gitleaks reports a generated key with it.

## Pitfalls

- Using `random` instead of `secrets` (predictable from its outputs).
- `==` for comparing secrets or digests.
- Logging the `Authorization` header, or a whole key "just for debugging".
- Treating the checksum as authentication.
- Storing the pepper in the same database (or in git) as the hashes.
- Testing error paths only with fake values: a validation error quoted the raw secrets
  ([bug 0004](../bugs/0004-settings-errors-print-secret-values.md)).

## Interview check

- *Why not bcrypt for API keys?* High-entropy random secrets can't be brute-forced; slow hashes only add
  latency.
- *Salt vs pepper?* A salt is per-hash and public (stops precomputed tables); a pepper is a secret kept outside
  the database.
- *What's a timing attack, and how do you prevent it?* Inferring secret data from how long an operation
  takes; use constant-time comparison.

## Further reading

- OWASP Password Storage Cheat Sheet (peppering): https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
- GitHub's token format and checksums: https://github.blog/engineering/platform-security/behind-githubs-new-authentication-token-formats/
- Python `hmac.compare_digest`: https://docs.python.org/3/library/hmac.html#hmac.compare_digest
