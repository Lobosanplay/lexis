# Runbook: investigate a request from its request_id

## When to use this

Someone reports an error and gives you a `request_id` (from the Problem Details body or the
`X-Request-ID` response header).

## Before you start

- Logs are JSON lines on stderr in non-development environments (`LEXIS_LOG_FORMAT=json` forces it locally).
- `jq` installed (`sudo dnf install jq`).

## Steps

1. Get the logs for the right time window.

   ```bash
   # local, server started with: LEXIS_LOG_FORMAT=json uv run uvicorn --factory lexis.main:create_app 2> lexis.log
   # Fly.io (M11): fly logs -a lexis-api > lexis.log
   ```

2. Show every line of that request:

   ```bash
   jq -c 'select(.request_id == "0146febc01b04d34b984eabad8df2810")' lexis.log
   ```

3. Read the `request` line (route, status, duration). If `status` is 500, read the
   `unhandled_exception` line's `exception` field for the traceback:

   ```bash
   jq -r 'select(.request_id == "0146febc…" and .event == "unhandled_exception") | .exception' lexis.log
   ```

## Verify

You found the line whose `request_id` matches, and its `route`/`status` match what the user saw.

## Roll back

Not applicable (read-only).

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| No lines for the ID | Wrong time window, or a different instance's logs | Widen the window; check all instances |
| Lines aren't JSON | Development mode (console format) | Set `LEXIS_LOG_FORMAT=json` |
| No traceback for a 500 | The 500 came from `/ready` (a probe answer, not a crash) | Check the `route` field |
| Only Uvicorn lines, no `request` lines | Logging not configured (app not built by `create_app`) | Start with `uvicorn --factory lexis.main:create_app` |

## Related

- [Logging feature doc](../features/logging.md) · [Errors feature doc](../features/errors.md) · ADR 0014
