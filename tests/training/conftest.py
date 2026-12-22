"""Training tests need the training group (torch etc.); without it they're not collected.

The default suite, pre-push and the `test` CI job run without it. The `training` CI job installs
it with CPU torch (ADR 0025).
"""

import importlib.util

collect_ignore_glob = [] if importlib.util.find_spec("torch") else ["test_*.py"]
