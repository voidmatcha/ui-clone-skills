"""Regression coverage for scroll-range drift during trajectory capture."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "transition-trajectory-compare.sh"
POINTS_JS = ROOT / "skills" / "visual-debug" / "scripts" / "lib" / "discover-trajectory-points.js"


def test_trajectory_realigns_fraction_after_layout_settles() -> None:
    """Lazy layout and scroll anchoring can move the achieved sample point.

    Each side must be scrolled once to activate layout, then have its live
    range re-read and the requested fraction re-applied after the activation
    paint before capture.
    """
    source = SCRIPT.read_text(encoding="utf-8")

    assert "read_scroll_range()" in source
    assert "set_scroll_position()" in source
    assert "Number(lenis.limit)" in source
    assert "lenis.scrollTo(y, {immediate: true, force: true})" in source
    assert "settle_scroll_fraction()" in source
    helper = source.split("settle_scroll_fraction()", 1)[1].split("\n}", 1)[0]
    assert "for _pass in 1 2 3" in helper
    assert helper.count("read_scroll_range") == 2
    assert helper.count("set_scroll_position") == 2
    assert source.count('settle_scroll_fraction "$pct"') == 4  # three modes and the second visit to the reference


def test_trajectory_keeps_slides_visible_when_only_clone_names_the_wrapper() -> None:
    """A local carousel class must not blank the entire implementation viewport."""
    source = SCRIPT.read_text(encoding="utf-8")
    default = next(line for line in source.splitlines() if line.startswith("DYN_SELECTORS="))
    assert "carousel" not in default and "slideshow" not in default
    assert "video" in default and "canvas" in default
    assert 't.get("dynamic") is True' in source
    assert 'DYN_SELECTORS="$DYN_SELECTORS, $EXTRA_DYN"' in source


def test_trajectory_warms_raster_before_authoritative_screenshot() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    capture = source.split("Chromium can defer rasterizing", 1)[1]

    assert capture.count('screenshot "$OUT_DIR/ref/.warmup.png"') == 1
    assert capture.count('screenshot "$OUT_DIR/impl/.warmup.png"') == 1
    assert capture.index('screenshot "$OUT_DIR/ref/.warmup.png"') < capture.index(
        'screenshot "$REF_PNG"'
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_trajectory_adds_fractional_pin_and_sticky_interval_samples() -> None:
    """A short interval on a tall page must not collapse to a whole percent.

    The old midpoint-only probe rounded 10.225% to 10%, landing outside a
    225px active interval. Execute the browser asset against equivalent pin
    and sticky geometry and require entry/interior/exit coverage.
    """
    source = POINTS_JS.read_text(encoding="utf-8").replace(
        "globalThis.__UI_CLONE_SCROLL_LIMIT__", "100000"
    )
    harness = f"""
const pin = {{ getBoundingClientRect: () => ({{ top: 10000, height: 1125 }}) }};
const container = {{
  parentElement: null,
  getBoundingClientRect: () => ({{ top: 20000, height: 1125 }}),
}};
const sticky = {{
  parentElement: container,
  getBoundingClientRect: () => ({{ top: 20000, height: 900 }}),
}};
global.window = {{ innerHeight: 900, scrollY: 0 }};
global.document = {{
  querySelectorAll: (selector) => selector === '.pin-spacer' ? [pin] : [sticky],
}};
global.getComputedStyle = () => ({{ position: 'sticky', top: '0px' }});
console.log(JSON.stringify(eval({json.dumps(source)})));
"""
    proc = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=True
    )
    points = [float(value) for value in json.loads(proc.stdout).split()]
    assert points == [10.06, 10.11, 10.17, 20.06, 20.11, 20.17]

    source = SCRIPT.read_text(encoding="utf-8")
    assert 'eval --stdin' in source
    assert "discover-trajectory-points.js" in source
    assert "[0-9]+([.][0-9]+)?" in source


@pytest.mark.parametrize(("positions", "last", "warned"), [
    ("9040 9040 9200 9400 9490 9490 9490", 9490, False),  # a snap that starts after a pause
    ("5000", 5000, False),
    (" ".join(str(n) for n in range(40)), None, True),  # a page that scrolls by itself
])
def test_trajectory_waits_until_a_snap_has_carried_the_page_to_its_stop(
    tmp_path: Path, positions: str, last: int | None, warned: bool,
) -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    helper = "wait_scroll_rest() {" + source.split("wait_scroll_rest() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
    assert "wait_scroll_rest" in source.split("settle_scroll_fraction() {", 1)[1].split("\n}", 1)[0]
    script = f"""
set -euo pipefail
SESSION_REF=ref SESSION_IMPL=impl
at=({positions})
echo 0 > "$1/step"
sleep() {{ echo $(($(cat "$DIR/step") + 1)) > "$DIR/step"; }}
DIR="$1"
read_scroll_position() {{
  if [ "$1" = impl ]; then echo 9490; return; fi
  local n; n=$(cat "$DIR/step"); [ "$n" -lt "${{#at[@]}}" ] || n=$((${{#at[@]}} - 1))
  echo "${{at[$n]}}"
}}
{helper}
wait_scroll_rest
read_scroll_position ref
"""
    proc = subprocess.run(["bash", "-c", script, "bash", str(tmp_path)],
                          capture_output=True, text=True, timeout=30, check=True)
    assert last is None or int(proc.stdout) == last
    assert ("still moving" in proc.stderr) is warned
