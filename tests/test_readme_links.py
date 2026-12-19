from __future__ import annotations

import re
import shutil
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
READMES = (
    "README.md", "README.ko.md", "README.ja.md", "README.zh-cn.md",
    "README_detail/faq.md", "README_detail/install.md",
    "docs/compare-website-animations.md", "docs/motion.md", "docs/referral-measurement.md",
    *(str(p.relative_to(ROOT)) for p in sorted((ROOT / "docs").glob("motion-*.md"))),
)


def _prose(text: str) -> str:
    return re.sub(r"^```[^\n]*\n.*?^```\s*$", "", text, flags=re.MULTILINE | re.DOTALL)


def _anchors(text: str) -> set[str]:
    text = _prose(text)
    anchors = set(re.findall(r'\b(?:id|name)=["\']([^"\']+)["\']', text))
    counts: dict[str, int] = {}
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", text, re.MULTILINE):
        slug = re.sub(r"[^\w\- ]", "", unescape(heading).lower()).replace(" ", "-")
        count = counts.get(slug, 0)
        counts[slug] = count + 1
        anchors.add(f"{slug}-{count}" if count else slug)
    return anchors


def _broken_links(source: Path) -> list[str]:
    text = _prose(source.read_text(encoding="utf-8"))
    destinations = re.findall(r"\]\(([^\s)]+)(?:\s+\"[^\"]*\")?\)", text)
    destinations += re.findall(r'\b(?:href|src)=["\']([^"\']+)["\']', text)
    errors = []
    for destination in sorted(set(destinations)):
        url = urlsplit(unescape(destination))
        if url.scheme or url.netloc:
            continue
        target = source.parent / unquote(url.path) if url.path else source
        try:
            if target.is_dir() and not url.fragment:
                continue
            contents = target.read_bytes()
            anchors = _anchors(contents.decode("utf-8")) if url.fragment else set()
        except (OSError, UnicodeError) as exc:
            errors.append(f"{destination} is unreadable ({type(exc).__name__})")
            continue
        if url.fragment and unquote(url.fragment) not in anchors:
            errors.append(f"{destination} has no matching anchor")
    return errors


@pytest.mark.parametrize("name", READMES)
def test_readme_local_links_are_readable_and_anchors_exist(name: str) -> None:
    assert _broken_links(ROOT / name) == []


@pytest.mark.parametrize("name", ["ui-capture", "ui-reverse-engineering", "visual-debug"])
def test_single_skill_copy_has_complete_local_guidance(tmp_path: Path, name: str) -> None:
    """A skills-only installation has neither sibling skills nor the repository."""
    isolated = tmp_path / ".agents" / "skills" / name
    shutil.copytree(
        ROOT / "skills" / name, isolated, symlinks=True,
        ignore=shutil.ignore_patterns("__pycache__", "node_modules"),
    )
    for path in isolated.rglob("*.md"):
        assert path.resolve().is_relative_to(isolated.resolve())
        assert _broken_links(path) == [], path.relative_to(isolated)
    # The offline guide must still identify real resources for the full plugin.
    guide = (isolated / "references/field-guide.md").read_text()
    resources = re.findall(r"`((?:docs|skills|scripts)/[\w./-]+\.(?:md|mjs))`", guide)
    assert resources
    for resource in resources:
        assert (ROOT / resource).is_file(), resource


def test_link_check_detects_missing_files_and_fragments(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(
        '<a id="install"></a>\n'
        '<a href="#install">Install</a>\n'
        "[Guide](guide%20page.md#setup)\n"
        "[Repeated heading](guide%20page.md#setup-1)\n"
        "[![Local image](pixel.png)](#install)\n"
        "[Missing anchor](guide%20page.md#absent)\n"
        "[Missing file](missing.md)\n"
        "[Remote](https://example.com/missing#absent)\n"
        "```markdown\n[Example](example-only.md)\n```\n",
        encoding="utf-8",
    )
    (tmp_path / "guide page.md").write_text("## Setup\n\n## Setup\n", encoding="utf-8")
    (tmp_path / "pixel.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    assert _broken_links(readme) == [
        "guide%20page.md#absent has no matching anchor",
        "missing.md is unreadable (FileNotFoundError)",
    ]
