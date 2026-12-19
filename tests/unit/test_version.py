from importlib.metadata import version

import lexis


def test_version_matches_installed_package_metadata() -> None:
    assert lexis.__version__ == version("lexis")
