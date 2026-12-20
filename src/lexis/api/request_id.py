"""Request IDs: one per request, returned in `X-Request-ID` (ADR 0013).

A client may send its own ID to correlate its logs with ours. It's accepted only if it's short
and made of safe characters, because it will be echoed in headers and written to logs (#24):
anything else (spaces, newlines, markup) could forge log lines or inject content.
"""

import re
import uuid

import structlog
from fastapi import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")


def _incoming_id(scope: Scope) -> str | None:
    for name, value in scope["headers"]:
        if name == b"x-request-id":
            candidate = value.decode("latin-1")
            return candidate if _SAFE_ID.fullmatch(candidate) else None
    return None


class RequestIDMiddleware:
    """Pure ASGI middleware (no BaseHTTPMiddleware: it buffers bodies and breaks contextvars)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _incoming_id(scope) or uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        # Every log call during this request (any depth) gets request_id (ADR 0014).
        # Each request runs in its own asyncio task, so contexts never mix.
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_id)


def get_request_id(request: Request) -> str:
    """The current request's ID (set by RequestIDMiddleware)."""
    request_id: object = getattr(request.state, "request_id", None)
    # Only reachable if the middleware isn't installed (e.g. a bare FastAPI app).
    if not isinstance(request_id, str):  # pragma: no cover
        raise RuntimeError("RequestIDMiddleware is not installed: build the app with create_app")
    return request_id
