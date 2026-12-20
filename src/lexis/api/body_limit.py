"""Request body size limit (ADR 0015): reject oversized bodies before they are parsed.

Two layers, because `Content-Length` is optional (chunked uploads don't send it):

1. A declared `Content-Length` over the limit gets a 413 immediately; no byte is read.
2. Otherwise the bytes are counted as the app reads them, and reading stops with a 413 as
   soon as the limit is passed. Memory use stays bounded by the limit.

Layer 2 raises `HTTPException`, not any other exception, on purpose: FastAPI turns every
other exception raised while reading the body into a misleading 400 "There was an error
parsing the body" (fastapi/routing.py); `HTTPException` passes through to our handler.
"""

from fastapi import HTTPException, Request, status
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from lexis.api.errors import ErrorCode, problem_response


def _too_large_detail(max_bytes: int) -> str:
    return f"The request body exceeds the limit of {max_bytes} bytes."


def _declared_length(scope: Scope) -> int | None:
    for name, value in scope["headers"]:
        if name == b"content-length":
            # Uvicorn already rejects malformed values; be defensive anyway.
            return int(value) if value.isdigit() else None
    return None


class BodySizeLimitMiddleware:
    """Pure ASGI middleware. Runs inside RequestIDMiddleware and AccessLogMiddleware, so the
    413 carries a request ID and appears in the access log."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = _declared_length(scope)
        if declared is not None and declared > self.max_bytes:
            # Outside FastAPI's exception handlers, so the response is built here.
            response = problem_response(
                Request(scope),
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                code=ErrorCode.PAYLOAD_TOO_LARGE,
                detail=_too_large_detail(self.max_bytes),
            )
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=_too_large_detail(self.max_bytes),
                    )
            return message

        await self.app(scope, limited_receive, send)
