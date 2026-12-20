# Concept: input validation and defensive limits

- **First used in:** issue #25 · `src/lexis/api/body_limit.py`, `src/lexis/api/limits.py`, ADR 0015

## In one sentence

Every input an attacker controls needs an upper bound, checked as early and cheaply as possible,
so one request can never cost more than you decided it may.

## The problem it solves

An inference API is a cost amplifier: a few bytes from the client turn into a lot of CPU and memory on
the server. Without limits, one request with thousands of huge texts can exhaust memory or tie up a
worker for minutes. That is a **denial of service** that needs no botnet, just one big payload
(OWASP API Security Top 10, API4: Unrestricted Resource Consumption).

## How it works

**Check in order of cost**, cheapest first, so expensive work only happens for acceptable input:

| Layer | Cost | Lexis |
| --- | --- | --- |
| Header (`Content-Length`) | free, nothing read | 413 immediately |
| Bytes as they arrive | bounded memory | 413 once the counter passes the limit |
| Parsing + shape | bounded by the body limit | 422: types, blank, unknown fields |
| Business limits | trivial on parsed data | 422: texts per request, characters per text |
| Inference | expensive | only valid, bounded input reaches it |

**Never trust `Content-Length` alone.** It's optional: chunked uploads (`Transfer-Encoding: chunked`)
don't send it. The server must also count what it actually receives.

**Make limits consistent with each other.** If the body limit were smaller than the largest valid batch,
valid requests would get a confusing 413. Lexis computes the worst case (6 bytes per character, since
`json.dumps` escapes `ñ` as `ñ`) and refuses to start with contradictory settings: **fail fast at
startup instead of at request time**.

**Boundary testing.** Off-by-one bugs (`>` vs `>=`) live at the edges, so test just below, at and just
above every limit. Two of the breaks caught in #25 were exactly that.

## How Lexis uses it

Real server, default limits: a valid batch → 200; a 10,001-character text → 422 at
`["body","texts",1]`; 33 texts → 422; a 3 MB body → 413 both with `Content-Length` and chunked.

## Pitfalls

- **FastAPI turns exceptions raised while reading the body into a 400** "There was an error parsing the
  body", except `HTTPException`. A body-limit wrapper that raises anything else gives clients a
  misleading 400 (confirmed in #25: the test saw `400 == 413`).
- Exception handlers don't cover middleware that runs outside `ExceptionMiddleware`; a middleware that
  rejects early must build its own response.
- **Bytes vs characters**: limit what you mean. A character limit measured in bytes rejects Spanish
  text earlier than English.
- Trim before measuring, or `"   "` counts as a valid text and padding gets around length limits.
- `extra="ignore"` hides client typos; `extra="forbid"` makes them visible.
- Reporting one error per bad item can itself be large; report a too-big batch once, not per item.

## Interview check

- *How do you protect an API from large payloads?* Body size limit enforced while streaming (not only
  via `Content-Length`), then schema limits, then rate limits and quotas per client.
- *Why validate twice (shape, then limits)?* Structure belongs to the schema; configurable limits come
  from per-environment settings.
- *What is boundary testing?* Testing at, just below and just above each limit to catch off-by-one errors.

## Further reading

- OWASP API4:2023 Unrestricted Resource Consumption: https://owasp.org/API-Security/editions/2023/en/0xa4-unrestricted-resource-consumption/
- RFC 9110 §15.5.14, 413 Content Too Large: https://www.rfc-editor.org/rfc/rfc9110#section-15.5.14
- Pydantic constrained types: https://docs.pydantic.dev/latest/concepts/types/#constrained-types
