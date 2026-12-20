"""Every ErrorCode is documented in docs/features/errors.md (drift guard, ADR 0013).

The `type` URI of each problem points at `errors.md#<code in lowercase>`, so each code needs a
`### CODE` heading there (GitHub turns it into that anchor).
"""

import re
from pathlib import Path

from lexis.api.errors import ErrorCode

ERRORS_DOC = Path(__file__).resolve().parents[2] / "docs" / "features" / "errors.md"


def test_every_error_code_has_a_heading_in_the_feature_doc() -> None:
    headings = set(re.findall(r"^### ([A-Z_]+)$", ERRORS_DOC.read_text(encoding="utf-8"), re.M))

    assert sorted({code.value for code in ErrorCode} - headings) == [], "document these codes"
    assert sorted(headings - {code.value for code in ErrorCode}) == [], "remove stale codes"
