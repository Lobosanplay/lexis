"""Readiness framework: pluggable dependency checks run concurrently (ADR 0010).

A check is anything with a `name` and an async `check()` that returns on success and raises on
failure. Later milestones add checks (e.g. "models loaded") without touching the endpoint.
"""

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


class ReadinessCheck(Protocol):
    @property
    def name(self) -> str: ...

    async def check(self) -> None:
        """Return if the dependency is usable; raise any exception otherwise."""
        ...


@dataclass(frozen=True)
class CheckResult:
    status: Literal["ok", "error"]
    latency_ms: float
    # Only the exception *type*: messages can contain hosts, users or passwords.
    error: str | None = None


async def _run_one(check: ReadinessCheck, timeout_s: float) -> CheckResult:
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_s):
            await check.check()
    # Any failure means "not ready"; it's reported by exception type only.
    except Exception as exc:
        return CheckResult("error", _elapsed_ms(started), type(exc).__name__)
    return CheckResult("ok", _elapsed_ms(started))


async def run_checks(checks: Sequence[ReadinessCheck], timeout_s: float) -> dict[str, CheckResult]:
    """Run every check concurrently, each with its own timeout. Never raises."""
    results = await asyncio.gather(*(_run_one(check, timeout_s) for check in checks))
    return {check.name: result for check, result in zip(checks, results, strict=True)}


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)
