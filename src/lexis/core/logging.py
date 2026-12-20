"""Structured logging with structlog: one pipeline for our logs and the stdlib's (ADR 0014).

- Our code: `structlog.get_logger(__name__).info("event", key=value)`.
- Libraries (uvicorn, asyncpg, ...) use stdlib `logging`; their records are rendered by the
  same processors, so production output is one stream of JSON lines.
- `request_id` (and anything else bound with `structlog.contextvars`) is merged into every line.

Configuration is process-wide (structlog and the root logger are global): the last call wins.
"""

import logging
import sys
from typing import TextIO

import structlog
from structlog.typing import EventDict, Processor, WrappedLogger

from lexis.core.settings import Environment, Settings

REDACTED = "[REDACTED]"
# Exact keys, or keys ending in one of the suffixes. Suffix matching (not substring) matters in
# an NLP project: `token_count` or `max_tokens` must stay visible; `api_token` must not.
_SENSITIVE_KEYS = frozenset({"password", "secret", "token", "authorization", "cookie", "api_key"})
_SENSITIVE_SUFFIXES = ("_password", "_secret", "_token", "_key")
# Libraries that log full request URLs at INFO/DEBUG (bug 0002).
_URL_LOGGING_LIBRARIES = ("httpx", "httpcore")


def redact_sensitive_keys(
    logger: WrappedLogger, method_name: str, event_dict: EventDict
) -> EventDict:
    """Safety net: mask values whose key looks like a credential."""
    for key in list(event_dict):
        lowered = key.lower()
        if lowered in _SENSITIVE_KEYS or lowered.endswith(_SENSITIVE_SUFFIXES):
            event_dict[key] = REDACTED
    return event_dict


def drop_duplicate_asgi_tracebacks(record: logging.LogRecord) -> bool:
    """Filter for `uvicorn.error`: drop its crash traceback.

    Starlette re-raises unhandled exceptions after the 500 is sent, and uvicorn logs them
    outside the request context (so without `request_id`). Our access-log middleware has
    already logged the same exception *with* the request ID. Returns False to drop.
    """
    return not (
        record.name == "uvicorn.error"
        and record.exc_info is not None
        and str(record.msg).startswith("Exception in ASGI application")
    )


def _shared_processors() -> list[Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_sensitive_keys,
    ]


def _use_json(settings: Settings) -> bool:
    if settings.log_format is not None:
        return settings.log_format == "json"
    return settings.env is not Environment.DEVELOPMENT


def configure_logging(settings: Settings, stream: TextIO | None = None) -> None:
    """Configure structlog and stdlib logging. `stream` defaults to stderr (tests pass a buffer)."""
    shared = _shared_processors()
    renderer: list[Processor] = (
        [structlog.processors.format_exc_info, structlog.processors.JSONRenderer()]
        if _use_json(settings)
        else [structlog.dev.ConsoleRenderer()]
    )

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        # Tests reconfigure logging; cached loggers would keep the old pipeline.
        cache_logger_on_first_use=False,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,  # records from stdlib loggers (uvicorn, asyncpg, ...)
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *renderer],
    )
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    # uvicorn installs its own handlers and plain-text format; route its records to ours.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    logging.getLogger("uvicorn.error").addFilter(drop_duplicate_asgi_tracebacks)
    # Replaced by lexis.api.access_log (route template, no query string, request_id).
    logging.getLogger("uvicorn.access").disabled = True
    # httpx/httpcore log every request's full URL (incl. query strings) at INFO/DEBUG.
    # Keep only their warnings and errors (bug 0002).
    for name in _URL_LOGGING_LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)
