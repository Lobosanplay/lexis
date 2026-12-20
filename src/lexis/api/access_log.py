"""One structured access-log line per request, and crash logging with context (ADR 0014).

Logged: method, route *template*, status, duration, request_id (from contextvars).
Never logged: bodies, query strings, headers, client IPs, raw paths.
"""

import time

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = structlog.get_logger("lexis.access")

UNMATCHED_ROUTE = "<unmatched>"
# Orchestrators poll these every few seconds; successful polls are DEBUG (hidden at INFO).
PROBE_ROUTES = frozenset({"/health", "/ready"})


class AccessLogMiddleware:
    """Pure ASGI middleware. Runs inside RequestIDMiddleware, so `request_id` is already bound."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status_code = 500  # if the app raises before responding, the client gets a 500

        async def send_and_record(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_record)
        except Exception:
            # Logged here, inside the request context, so the traceback carries request_id.
            log.exception("unhandled_exception")
            status_code = 500
            raise
        finally:
            _log_request(scope, status_code, started)


def _log_request(scope: Scope, status_code: int, started: float) -> None:
    # The router stores the matched route in the scope; its `.path` is the template.
    route = scope.get("route")
    route_path: str = getattr(route, "path", UNMATCHED_ROUTE)
    fields = {
        "method": scope["method"],
        "route": route_path,
        "status": status_code,
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
    }
    if status_code >= 500:
        log.warning("request", **fields)
    elif route_path in PROBE_ROUTES:
        log.debug("request", **fields)
    else:
        log.info("request", **fields)
