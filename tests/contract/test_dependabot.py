"""Supply-chain policy in .github/dependabot.yml (ADR 0005, ADR 0017, issue #36)."""

from pathlib import Path
from typing import Any

import yaml

CONFIG = Path(__file__).resolve().parents[2] / ".github" / "dependabot.yml"


def _updates() -> list[dict[str, Any]]:  # YAML is untyped
    config: dict[str, Any] = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    updates: list[dict[str, Any]] = config["updates"]
    return updates


def test_every_ecosystem_waits_seven_days_before_proposing_a_release() -> None:
    for update in _updates():
        assert update["cooldown"]["default-days"] >= 7, update["package-ecosystem"]


def test_uv_minor_upgrades_are_deliberate_not_automatic() -> None:
    # uv's image lives on ghcr.io, which publishes no release dates, so the cooldown can't apply
    # (Dependabot said so on PR #35); and uv 0.x minor releases are breaking.
    [docker] = [u for u in _updates() if u["package-ecosystem"] == "docker"]

    ignored = {
        (rule["dependency-name"], tuple(rule.get("update-types", [])))
        for rule in docker.get("ignore", [])
    }
    assert ("astral-sh/uv", ("version-update:semver-minor",)) in ignored
