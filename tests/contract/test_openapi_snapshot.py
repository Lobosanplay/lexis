"""The committed OpenAPI snapshot is the public contract (issue #26, ADR 0016).

Any change to the schema fails here until the snapshot is regenerated on purpose:

    uv run python scripts/export_openapi.py

so every API change shows up as a reviewed diff of docs/api/openapi.json in its PR.
"""

import difflib
from pathlib import Path

import pytest

from lexis.api.contract import contract_schema, contract_settings, render

SNAPSHOT = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
REGENERATE = "uv run python scripts/export_openapi.py"


def test_schema_matches_the_committed_snapshot() -> None:
    expected = SNAPSHOT.read_text(encoding="utf-8")
    actual = render(contract_schema())

    if actual != expected:
        diff = difflib.unified_diff(
            expected.splitlines(), actual.splitlines(), "snapshot", "app", lineterm="", n=1
        )
        shown = "\n".join(list(diff)[:40])
        pytest.fail(f"OpenAPI schema changed. If intended, run: {REGENERATE}\n{shown}")


def test_contract_settings_ignore_the_environment_and_dotenv(
    monkeypatch: pytest.MonkeyPatch, isolated_env: Path
) -> None:
    # Limits are part of the schema (#25): a developer's override must not leak into it.
    monkeypatch.setenv("LEXIS_MAX_TEXT_CHARS", "5")
    (isolated_env / ".env").write_text("LEXIS_MAX_TEXTS_PER_REQUEST=2\n", encoding="utf-8")

    settings = contract_settings()

    assert (settings.max_text_chars, settings.max_texts_per_request) == (10_000, 32)


def test_render_is_stable_and_ends_with_a_newline() -> None:
    first = render(contract_schema())

    assert first == render(contract_schema())
    assert first.endswith("}\n")
    assert '\n  "openapi": ' in first  # 2-space indent: readable diffs
