# 0020: API key format (prefix, public id, secret, checksum) and HMAC-SHA256 hashing with a pepper

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #39

## Context

M2 authenticates every request with an API key. Keys must be safe to store (a database leak must not leak
usable keys), cheap to verify on every request, recognisable if pasted somewhere public, and rejectable
without a database call when malformed. The `api_keys` table (ADR 0019) has `public_id varchar(16)` and
`secret_hash bytea(32)`.

## Decision

- **Format:** `lx_<public_id>_<secret><checksum>`. Every part is base62, so `_` splits it unambiguously.
  - `public_id`: 16 characters (≈ 95 bits), unique. Used for lookup and logs; not secret.
  - `secret`: 43 characters (≈ 256 bits), from `secrets.choice` (the OS CSPRNG).
  - `checksum`: CRC32 of everything before it, 6 base62 characters. It catches typos and truncation, and
    lets scanners confirm a match. It's **not** a security control.
- **Storage:** `HMAC-SHA256(pepper, "<public_id>:<secret>")`, 32 bytes. The secret is shown once and never
  stored or logged (`SecretStr` everywhere). Including the public id binds a hash to its row.
- **Verification:** parse the key (format and checksum, no database), look the row up by `public_id`,
  recompute the HMAC, and compare with `hmac.compare_digest`.
- **Pepper:** `LEXIS_API_KEY_PEPPER`, required, at least 32 characters, rejected in production if it's a
  placeholder. Typed `SecretStr | None` like the passwords, so `Settings()` type-checks; read it with
  `Settings.api_key_pepper_secret()`.
- **Pepper rotation:** not supported yet. Changing the pepper invalidates every key, so rotating means
  issuing new keys. Adding a `pepper_version` column later would allow gradual rotation.
- **Leak detection:** `.gitleaks.toml` keeps gitleaks' default rules and adds `lexis-api-key`. A contract
  test checks the regex against generated keys; CI runs gitleaks on a freshly generated key
  (`scripts/check-gitleaks-rule.sh`) and requires that exact rule. No key-shaped string is committed.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| argon2/bcrypt (slow password hashes) | They slow down guessing low-entropy *passwords*. A 256-bit random secret can't be guessed at any speed, so they would only add tens of ms of CPU to every request |
| Plain SHA-256, no pepper | A stolen database dump would let an attacker check candidate keys offline; the pepper lives outside the database |
| Store the secret encrypted | Reversible: whoever has the encryption key has every client's key. Verification only needs a hash |
| A UUID as the key | 122 bits, no prefix to recognise or scan for, no checksum |
| Look up by the hash instead of a public id | Works, but logs and admin screens need a non-secret handle anyway |
| Hex or base64url encoding | Hex is longer; base64url contains `-` and `_`, which break double-click selection and the separator |
| `pepper_version` column now | A migration and code paths with no use yet |
| A committed fake key plus a gitleaks allowlist | A key-shaped string in git and a standing exception to the scanner |

## Consequences

- Losing or changing the pepper invalidates every issued key: back it up with the other secrets (M11 runbook).
- `/v1` auth (#40) costs one indexed lookup plus one HMAC per request.
- Pasting a Lexis key into a commit is caught by the pre-commit hook and by CI, even when it isn't part of
  an assignment (the default rules only catch `key = ...`-style lines).
- Revealing whether a `public_id` exists isn't a concern: the public id isn't secret, and the secret
  still has to match.
