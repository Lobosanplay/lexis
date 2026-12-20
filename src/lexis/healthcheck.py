"""Container healthcheck: `python -m lexis.healthcheck [URL]` exits 0 if GET /health returns 200.

Used by the image's HEALTHCHECK and by compose (ADR 0017). The runtime image has no curl or wget,
and this needs nothing beyond the standard library. It checks liveness only (`/health`, ADR 0010):
a dependency outage must not mark the container unhealthy and get it restarted.
"""

import sys
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8000/health"
TIMEOUT_S = 3.0


def main(argv: list[str]) -> int:
    url = argv[0] if argv else DEFAULT_URL
    try:
        # The URL is a fixed loopback address or an operator-supplied argument, never user input.
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:  # noqa: S310
            status: int = response.status
    except Exception as exc:  # any failure means unhealthy; only the type is reported
        print(f"unhealthy: {type(exc).__name__}", file=sys.stderr)
        return 1
    if status != 200:  # the one healthy status
        print(f"unhealthy: status {status}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised by the container smoke test
    raise SystemExit(main(sys.argv[1:]))
