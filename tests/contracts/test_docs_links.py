"""Contract test ensuring all relative Markdown links and images resolve."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def _markdown_files() -> list[Path]:
    files = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "CONTRIBUTING.md",
        REPO_ROOT / "inference" / "README.md",
        REPO_ROOT / "contracts" / "README.md",
        REPO_ROOT / "seeds" / "README.md",
        REPO_ROOT / "sql" / "README.md",
    ]
    files.extend(sorted((REPO_ROOT / "docs").rglob("*.md")))
    return files


def test_all_relative_markdown_links_and_images_resolve() -> None:
    broken: list[str] = []

    for md_file in _markdown_files():
        assert md_file.exists(), f"Expected documentation file missing: {md_file}"
        text = md_file.read_text(encoding="utf-8")
        for raw_target in MARKDOWN_LINK_RE.findall(text):
            target = raw_target.strip().split()[0]
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_part = target.split("#", 1)[0]
            if not path_part:
                continue
            resolved = (md_file.parent / path_part).resolve()
            if not resolved.exists():
                rel_md = md_file.relative_to(REPO_ROOT)
                broken.append(f"{rel_md} -> {target}")

    assert not broken, "Broken relative Markdown links/images:\n" + "\n".join(broken)
