"""`.env.example` is the documented catalogue of settings (ADR 0007).

Drift guard: adding a field to `Settings` without documenting it (or leaving a stale
variable in the example) fails this test.
"""

import re
from pathlib import Path

from lexis.core.settings import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"
# Active (`LEXIS_X=…`) and documented-but-optional (`# LEXIS_X=…`) entries.
_VARIABLE = re.compile(r"^#?\s*(LEXIS_[A-Z0-9_]+)=", re.MULTILINE)


def _documented_variables() -> set[str]:
    return set(_VARIABLE.findall(ENV_EXAMPLE.read_text(encoding="utf-8")))


def _settings_variables() -> set[str]:
    prefix = Settings.model_config.get("env_prefix", "")
    return {f"{prefix}{name}".upper() for name in Settings.model_fields}


def test_env_example_documents_exactly_the_settings_fields() -> None:
    documented = _documented_variables()
    expected = _settings_variables()

    assert sorted(expected - documented) == [], "add these to .env.example"
    assert sorted(documented - expected) == [], "remove these from .env.example or add a field"


def test_every_documented_variable_has_a_comment_above_it() -> None:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    undocumented = [
        line.split("=", 1)[0]
        for index, line in enumerate(lines)
        if line.startswith("LEXIS_") and (index == 0 or not lines[index - 1].startswith("#"))
    ]

    assert undocumented == []
