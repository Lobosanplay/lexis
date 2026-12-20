"""Container healthcheck command: `python -m lexis.healthcheck` (issue #27, ADR 0017)."""

import urllib.error
from email.message import Message
from typing import Any

import pytest

from lexis import healthcheck


class _Response:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _fake_urlopen(outcome: int | Exception, seen: dict[str, Any]) -> Any:
    def urlopen(url: str, timeout: float) -> _Response:
        seen.update(url=url, timeout=timeout)
        if isinstance(outcome, Exception):
            raise outcome
        return _Response(outcome)

    return urlopen


def test_healthy_when_health_returns_200(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(healthcheck.urllib.request, "urlopen", _fake_urlopen(200, seen))

    assert healthcheck.main([]) == 0
    assert seen == {"url": "http://127.0.0.1:8000/health", "timeout": 3.0}


@pytest.mark.parametrize(
    "outcome",
    [
        urllib.error.URLError("connection refused"),
        urllib.error.HTTPError("http://x/health", 500, "boom", Message(), None),
        TimeoutError("timed out"),
        204,
    ],
    ids=["refused", "http-500", "timeout", "unexpected-2xx"],
)
def test_unhealthy_on_any_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], outcome: int | Exception
) -> None:
    monkeypatch.setattr(healthcheck.urllib.request, "urlopen", _fake_urlopen(outcome, {}))

    assert healthcheck.main([]) == 1
    assert "unhealthy" in capsys.readouterr().err


def test_url_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(healthcheck.urllib.request, "urlopen", _fake_urlopen(200, seen))

    assert healthcheck.main(["http://127.0.0.1:9000/health"]) == 0
    assert seen["url"] == "http://127.0.0.1:9000/health"
