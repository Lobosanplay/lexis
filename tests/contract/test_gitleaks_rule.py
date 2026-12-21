"""The gitleaks rule for Lexis API keys matches what `generate_key` produces (issue #39, ADR 0020).

gitleaks itself runs on a freshly generated key in CI (`scripts/check-gitleaks-rule.sh`); this
test keeps the rule's regex and the key format from drifting apart, with no binary needed.
"""

import re
import tomllib
from pathlib import Path

import pytest

from lexis.auth.keys import generate_key

CONFIG = Path(__file__).resolve().parents[2] / ".gitleaks.toml"


def _rule() -> dict[str, object]:
    config = tomllib.loads(CONFIG.read_text())
    [rule] = [r for r in config["rules"] if r["id"] == "lexis-api-key"]
    return rule


def _regex() -> re.Pattern[str]:
    # gitleaks uses Go's RE2; this pattern only uses syntax both engines read the same way.
    pattern = _rule()["regex"]
    assert isinstance(pattern, str)
    return re.compile(pattern)


def test_the_default_rules_are_kept() -> None:
    # Our rule is added to gitleaks' built-in ones, not instead of them.
    assert tomllib.loads(CONFIG.read_text())["extend"] == {"useDefault": True}


def test_the_rule_has_a_cheap_keyword_prefilter() -> None:
    assert _rule()["keywords"] == ["lx_"]


@pytest.mark.parametrize(
    "template",
    ["{key}", "LEXIS_KEY={key}", "Authorization: Bearer {key}", '{{"api_key": "{key}"}}'],
)
def test_the_rule_finds_generated_keys_in_context(template: str) -> None:
    key = generate_key().plaintext.get_secret_value()

    match = _regex().search(template.format(key=key))

    assert match is not None
    assert key in match.group(0)


@pytest.mark.parametrize(
    "text",
    [
        "lx_0123456789abcdef_tooshort",
        "flx_0123456789abcdef_" + "a" * 49,  # part of a longer word
        "lx_0123456789abcdef_" + "a" * 50,  # too long: not our format
        "path/lx_module_name.py",
    ],
)
def test_the_rule_ignores_lookalikes(text: str) -> None:
    assert _regex().search(text) is None
