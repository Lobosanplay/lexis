# Concept: authentication, bearer tokens and secure-by-default routing

- **First used in:** issue #40 · `src/lexis/auth/dependencies.py`, ADR 0021

## In one sentence

Authentication answers "who is calling?". A bearer token is a credential whose possession alone proves it,
so it must be checked on every request, rejected uniformly, and never logged.

## The problem it solves

An API that serves models costs money per request and needs per-client quotas (#42, #43). Without
identifying each caller, there's nobody to bill, limit or cut off.

## How it works

**Authentication vs authorisation.** Authentication establishes identity (this request is key
`3hQ8…`). Authorisation decides what that identity may do (this key may call `/v1/classify`, an admin
token may create keys). Lexis has one level of client access, so after authentication every valid key
may call every `/v1` route; admin endpoints (#41) use a separate token.

**Bearer tokens (RFC 6750).** `Authorization: Bearer <token>`: whoever *bears* the token is authenticated.
There's no signature or client certificate, so the token must only travel over TLS and must never
appear in URLs or logs. A 401 must include `WWW-Authenticate: Bearer` (RFC 9110) to say which scheme the
server expects.

**401 vs 403.** 401: "I don't know who you are" (missing or invalid credentials). 403: "I know who you are,
and you may not do this". Lexis returns 401 for every key problem, including revoked keys.

**Uniform rejection.** If "unknown key" and "revoked key" give different responses, an attacker can learn
which keys exist. Lexis sends one response, and records the real reason in its own logs:

```text
client sees:   401 UNAUTHORIZED "A valid API key is required..."     (always the same)
server logs:   authentication_failed reason=revoked request_id=...
```

**Secure by default.** Putting the check on the router, not on each endpoint, means a new endpoint is
protected unless someone deliberately puts it elsewhere. A test on the generated OpenAPI schema turns that
convention into a rule.

**Order of checks.** Cheap, database-free checks come first (header present, format, checksum). Then one
indexed lookup and one HMAC. Unauthenticated requests are rejected before the body is validated, so they
can't map the API's schemas from 422 messages.

## How Lexis uses it

- `get_principal` on the `/v1` router; `PrincipalDep` in endpoints that need the caller.
- `GET /v1/me` as the "does my key work?" endpoint.
- `api_key_id` on every log line of an authenticated request, the key itself nowhere.

## Pitfalls

- Per-endpoint auth that someone forgets.
- Logging headers "for debugging": the bearer token is in them.
- Distinct error messages for unknown and revoked keys.
- Returning 403 for a missing key (clients then don't know to authenticate).
- Writing to the database on every authenticated request (throttle "last used" updates).

## Interview check

- *Authentication vs authorisation?* Who you are vs what you may do.
- *401 vs 403?* Unauthenticated vs authenticated but forbidden.
- *Why the same error for every bad key?* So responses can't be used to enumerate keys.
- *How do you make sure no endpoint is unprotected?* Router-level dependency plus a schema test.

## Further reading

- RFC 6750, Bearer token usage: https://www.rfc-editor.org/rfc/rfc6750
- RFC 9110 §11.6.1, `WWW-Authenticate`: https://www.rfc-editor.org/rfc/rfc9110#section-11.6.1
- OWASP Authentication Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html
- FastAPI security: https://fastapi.tiangolo.com/tutorial/security/
