"""Bounded source lookup cannot flood stdout with a minified bundle."""

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/extract/bundle-grep.sh"


def search(root: Path, pattern: str, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), str(root), pattern, *options],
        capture_output=True,
        text=True,
        check=False,
    )


def source(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_large_minified_line_has_bounded_output_and_exact_location(tmp_path: Path) -> None:
    path = source(tmp_path, "bundles/a.js", "x" * 100_000 + "needle" + "y" * 100_000)
    before = path.read_bytes()
    result = search(tmp_path, "needle")
    assert result.returncode == 0
    assert f"{path}:1:100001:" in result.stdout
    assert len(result.stdout) < 500
    assert "matches=1 shown=1 omitted=0 truncated=no" in result.stderr
    assert path.read_bytes() == before


def test_literal_metacharacters_and_multiple_files(tmp_path: Path) -> None:
    source(tmp_path, "bundles/a.mjs", "first\nfoo[.*](bar) foo[.*](bar)")
    source(tmp_path, "html/page.html", "foo[.*](bar)")
    source(tmp_path, "css/page.css", "foo[.*](bar)")
    source(tmp_path, "css/ignored.txt", "foo[.*](bar)")
    result = search(tmp_path, "foo[.*](bar)", "--context", "0")
    assert result.returncode == 0
    assert len(result.stdout.splitlines()) == 4
    assert "/a.mjs:2:1:" in result.stdout
    assert "matches=4" in result.stderr


def test_limit_counts_all_matches_without_printing_them(tmp_path: Path) -> None:
    source(tmp_path, "bundles/a.cjs", "needle " * 1000)
    result = search(tmp_path, "needle", "--limit", "2", "--context", "3")
    assert result.returncode == 0
    assert len(result.stdout.splitlines()) == 2
    assert "matches=1000 shown=2 omitted=998 truncated=yes" in result.stderr


def test_long_pattern_cannot_defeat_excerpt_bound(tmp_path: Path) -> None:
    pattern = "x" * 10_000
    source(tmp_path, "bundles/a.js", pattern)
    result = search(tmp_path, pattern)
    assert result.returncode == 0
    assert len(result.stdout) < 500
    assert "…" in result.stdout


def test_no_matches_is_success_with_empty_stdout(tmp_path: Path) -> None:
    source(tmp_path, "bundles/a.json", '{"value": "nothing"}')
    result = search(tmp_path, "absent")
    assert result.returncode == 0
    assert result.stdout == ""
    assert "matches=0" in result.stderr


def test_dash_literal_and_unicode_separator_keep_source_locations(tmp_path: Path) -> None:
    source(tmp_path, "bundles/a.js", "x\u2028--flag\n--flag")
    result = search(tmp_path, "--flag")
    assert result.returncode == 0
    assert "/a.js:1:3:" in result.stdout
    assert "/a.js:2:1:" in result.stdout


def test_binary_and_symlink_are_not_searched(tmp_path: Path) -> None:
    source(tmp_path, "bundles/binary.js", "needle\0")
    outside = source(tmp_path, "outside.js", "needle")
    (tmp_path / "bundles/link.js").symlink_to(outside)
    result = search(tmp_path, "needle")
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("pattern", "options"),
    [
        ("", ()),
        ("a\nb", ()),
        ("needle", ("--limit", "0")),
        ("needle", ("--limit", "101")),
        ("needle", ("--context", "501")),
        ("needle", ("--context", "-1")),
        ("needle", ("--limit", "bad")),
        ("needle", ("--unknown",)),
    ],
)
def test_cli_errors(tmp_path: Path, pattern: str, options: tuple[str, ...]) -> None:
    result = search(tmp_path, pattern, *options)
    assert result.returncode == 2
    assert result.stdout == ""


def test_missing_directory_and_missing_positionals(tmp_path: Path) -> None:
    assert search(tmp_path / "missing", "needle").returncode == 2
    result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, check=False)
    assert result.returncode == 2
