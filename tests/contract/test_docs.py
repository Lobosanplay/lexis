"""Knowledge-base rules from AGENTS.md §8, enforced as tests (issue #9).

- every doc is listed in docs/README.md, and every relative link resolves
- ADRs and bug records are numbered 0001, 0002, ... with no gaps or duplicates
- bug records contain the sections that make them useful (root cause, regression test, ...)
- ADRs state their status
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
INDEX = DOCS / "README.md"

_FENCED_CODE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_NUMBERED = re.compile(r"^(\d{4})-[a-z0-9-]+\.md$")

BUG_REQUIRED_SECTIONS = (
    "## Symptom",
    "## How to reproduce",
    "## Root cause",
    "## Fix",
    "## Regression test",
    "## Prevention",
)


def _is_template(path: Path) -> bool:
    return path.name.startswith("0000-")


def _knowledge_docs() -> list[Path]:
    return sorted(p for p in DOCS.rglob("*.md") if p != INDEX and not _is_template(p))


def _links(markdown_file: Path) -> list[str]:
    """Link targets outside code (code examples may contain link-like text)."""
    text = markdown_file.read_text(encoding="utf-8")
    text = _INLINE_CODE.sub("", _FENCED_CODE.sub("", text))
    return _LINK.findall(text)


def _relative_targets(markdown_file: Path) -> list[tuple[str, Path]]:
    targets: list[tuple[str, Path]] = []
    for link in _links(markdown_file):
        if link.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path_part = link.split("#", 1)[0]
        targets.append((link, (markdown_file.parent / path_part).resolve()))
    return targets


def _numbered_files(folder: str) -> list[tuple[int, Path]]:
    numbered: list[tuple[int, Path]] = []
    for path in sorted((DOCS / folder).glob("*.md")):
        if _is_template(path):
            continue
        match = _NUMBERED.match(path.name)
        assert match, f"{path.relative_to(ROOT)} must be named NNNN-lowercase-slug.md"
        numbered.append((int(match.group(1)), path))
    return numbered


def test_every_doc_is_listed_in_the_index() -> None:
    indexed = {target for _, target in _relative_targets(INDEX)}

    missing = [str(p.relative_to(ROOT)) for p in _knowledge_docs() if p.resolve() not in indexed]

    assert missing == [], "add these to docs/README.md"


_LINKED_FILES = sorted([*ROOT.glob("*.md"), INDEX, *_knowledge_docs()])


@pytest.mark.parametrize("markdown_file", _LINKED_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(markdown_file: Path) -> None:
    broken = [link for link, target in _relative_targets(markdown_file) if not target.exists()]

    assert broken == []


@pytest.mark.parametrize("folder", ["adr", "bugs"])
def test_numbering_is_sequential_without_gaps_or_duplicates(folder: str) -> None:
    numbers = [number for number, _ in _numbered_files(folder)]

    assert numbers == list(range(1, len(numbers) + 1)), f"docs/{folder}: {numbers}"


@pytest.mark.parametrize(
    "bug_record", [p for _, p in _numbered_files("bugs")], ids=lambda p: p.name
)
def test_bug_records_have_the_required_sections(bug_record: Path) -> None:
    text = bug_record.read_text(encoding="utf-8")

    missing = [section for section in BUG_REQUIRED_SECTIONS if section not in text]

    assert missing == []


@pytest.mark.parametrize("adr", [p for _, p in _numbered_files("adr")], ids=lambda p: p.name)
def test_adrs_state_their_status(adr: Path) -> None:
    status = re.search(r"^- \*\*Status:\*\* (\w+)", adr.read_text(encoding="utf-8"), re.MULTILINE)

    assert status is not None, "missing '- **Status:** ...' line"
    assert status.group(1) in {"proposed", "accepted", "superseded", "deprecated"}
