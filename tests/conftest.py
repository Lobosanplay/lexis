"""Shared pytest configuration.

Tests are marked by folder, so `pytest -m unit` works without decorating every test:
tests/unit/** -> unit, tests/integration/** -> integration, tests/contract/** -> contract.
"""

from pathlib import Path

import pytest

_TESTS_ROOT = Path(__file__).parent
_FOLDER_MARKERS = {"unit", "integration", "contract"}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        folder = item.path.relative_to(_TESTS_ROOT).parts[0]
        if folder in _FOLDER_MARKERS:
            item.add_marker(folder)
