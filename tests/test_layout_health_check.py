from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAYOUT_HEALTH_CHECK = ROOT / "skills" / "visual-debug" / "scripts" / "layout-health-check.sh"


def test_layout_health_check_detects_desktop_horizontal_overflow() -> None:
    script = LAYOUT_HEALTH_CHECK.read_text(encoding="utf-8")

    assert "scrollWidth" in script
    assert "overflowPx" in script
    assert "HORIZONTAL OVERFLOW" in script


def test_layout_health_check_compares_overflow_against_reference_tolerance() -> None:
    script = LAYOUT_HEALTH_CHECK.read_text(encoding="utf-8")

    assert "origOverflow" in script
    assert "implOverflow" in script
    assert "origOverflow + 4" in script


def _run_check(tmp_path: Path, mode: str) -> subprocess.CompletedProcess[str]:
    if not shutil.which("node"):
        pytest.skip("node not available")
    # Run the actual extraction and comparison. The zero boxes simulate
    # hidden ancestors, which do not change the child's own display.
    stub = tmp_path / "agent-browser"
    stub.write_text(r"""#!/usr/bin/env bash
test "$1" = --session || exit 2
test "$3" = eval || exit 0
node - "$2" "$4" <<'JS'
const [session, script] = process.argv.slice(2);
const impl = session.endsWith('-impl');
const mode = process.env.LAYOUT_MODE;
const width = mode === 'mobile' || (mode === 'width' && impl) ? 390 : 1440;
const el = {
  tagName: 'DIV',
  className: (impl ? 'lg:flex hidden hidden' : 'hidden lg:flex') + ' test\\token["attr"]',
  getBoundingClientRect: () => ({width: 0, height: 0, left: 0, right: 0}),
  display: width < 1024 || (impl && mode !== 'same') ? 'none' : 'flex',
};
el.classList = el.className.split(' ');
const group = mode === 'count' && impl ? [el, el] : [el];
if (mode.startsWith('first')) {
  const box = h => () => ({width: 1200, height: h, left: 0, right: 1200});
  const target = {tagName: 'DIV', classList: ['story'], display: 'block',
    flex: impl ? '1 1 0%' : '0 1 auto', getBoundingClientRect: box(impl && mode !== 'first-flex' ? 900 : 2700)};
  const previous = {tagName: impl ? 'TEMPLATE' : 'SCRIPT', display:'none', getClientRects: () => [], nextElementSibling: target};
  const parent = {tagName: 'MAIN', classList: ['content'], display: 'flex', getBoundingClientRect: box(4000),
    firstElementChild: impl && mode !== 'first-marker' ? target : previous};
  group.push(parent);
  if (mode === 'first-duplicate') group.push({...parent});
}
global.window = {innerWidth: width, innerHeight: 900};
global.document = {
  documentElement: {scrollHeight: 900, scrollWidth: width},
  body: {children: [], scrollWidth: width, querySelectorAll: () => group},
  querySelector: () => null,
  querySelectorAll: () => group,
};
global.getComputedStyle = node => node;
const raw = eval(script);
console.log(mode === 'malformed' ? 'invalid' : impl ? raw : JSON.stringify(raw));
JS
""", encoding="utf-8")
    stub.chmod(0o755)
    return subprocess.run(
        ["bash", str(LAYOUT_HEALTH_CHECK), "layout", "https://ref.test", "https://impl.test", str(tmp_path)],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "LAYOUT_MODE": mode},
        text=True, capture_output=True, timeout=20,
    )


def test_responsive_utility_display_difference_is_advisory(tmp_path: Path) -> None:
    result = _run_check(tmp_path, "changed")
    assert result.returncode == 0, result.stderr
    assert "RESPONSIVE DISPLAY" in result.stdout
    assert "0/1 → 1/1" in result.stdout
    for side in ("orig", "impl"):
        groups = json.loads((tmp_path / f"{side}-layout.json").read_text())["displayGroups"]
        assert groups[0]["classes"] == ["hidden", "lg:flex", r'test\token["attr"]']
        assert groups[0]["none"] == int(side == "impl")


@pytest.mark.parametrize("mode", ["mobile", "same", "width", "count"])
def test_same_or_unmatched_groups_do_not_raise_advisory(tmp_path: Path, mode: str) -> None:
    result = _run_check(tmp_path, mode)
    assert result.returncode == 0, result.stderr
    assert "RESPONSIVE DISPLAY" not in result.stdout


def test_malformed_layout_capture_is_unavailable(tmp_path: Path) -> None:
    result = _run_check(tmp_path, "malformed")
    assert result.returncode == 2
    assert "Layout check passed" not in result.stdout


@pytest.mark.parametrize("mode", ["first", "first-flex", "first-duplicate", "first-marker"])
def test_removing_leading_nonvisual_elements_can_change_flex_sizing(tmp_path: Path, mode: str) -> None:
    result = _run_check(tmp_path, mode)
    assert result.returncode == 0, result.stderr
    assert ("FIRST-CHILD SHIFT" in result.stdout) == (mode in {"first", "first-flex"})
    if mode == "first":
        assert "2700px → 900px" in result.stdout
        for side, expected in (("orig", 1), ("impl", 0)):
            capture = json.loads((tmp_path / f"{side}-layout.json").read_text())
            assert capture["flexStarts"][0]["hiddenBefore"] == expected
    if mode == "first-flex":
        assert "2700px → 2700px, flex 0 1 auto → 1 1 0%" in result.stdout
