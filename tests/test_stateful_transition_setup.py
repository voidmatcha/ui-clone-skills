"""Declared setup replay preserves selector measurements and fails closed."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMPARE = ROOT / "scripts/verify/video-transition-compare.sh"
CLICK = ROOT / "skills/visual-debug/scripts/click-state-compare.sh"
HOVER = ROOT / "skills/visual-debug/scripts/hover-state-compare.sh"


def _functions() -> str:
    source = COMPARE.read_text()
    return source[source.index("resolve_selector_setup() {"):source.index("resolve_selector_setup || exit 2")]


def _fixture(tmp_path: Path, script: str = 'echo "setup $1" >> "$EVENTS"\n') -> dict[str, str]:
    setup = tmp_path / "setup.sh"
    setup.write_text(script)
    spec = tmp_path / "transition-spec.json"
    spec.write_text(json.dumps({"transitions": [{"id": "footer", "trigger": "click",
        "selector": ".footer", "setupScript": "setup.sh", "affectedSelector": "body"}]}))
    return {**os.environ, "OUT_DIR": str(tmp_path), "EVENTS": str(tmp_path / "events"),
        "VIDEO_COMPARE_TRANSITION_SPEC": str(spec), "VIDEO_COMPARE_TARGET_ID": "footer",
        "TARGET_ROI_SELECTOR": ".footer", "TARGET_ACTION_KIND": "click"}


def _run(env: dict[str, str], body: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", "-c", "set -euo pipefail\n" + _functions() + body],
                          env=env, text=True, capture_output=True, timeout=15)


def test_resolution_and_same_setup_on_three_sides(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    result = _run(env, 'resolve_selector_setup\nfor side in ref impl refcal; do run_selector_setup "s-$side" "$side"; done')
    assert result.returncode == 0, result.stderr
    plan = json.loads((tmp_path / "selector-setup.json").read_text())
    assert plan["affectedSelector"] == "body"
    assert len(plan["scriptSha256"]) == 64
    assert (tmp_path / "events").read_text().splitlines() == ["setup s-ref", "setup s-impl", "setup s-refcal"]
    for side in ("ref", "impl", "refcal"):
        receipt = json.loads((tmp_path / f"{side}-video/setup.json").read_text())
        assert receipt["status"] == "pass"
        assert receipt["scriptSha256"] == plan["scriptSha256"]
        assert receipt["phase"] == "after-record-before-roi"


@pytest.mark.parametrize("failure", ["missing", "changed", "self-change", "exit", "timeout"])
def test_setup_failures_are_unmeasurable(tmp_path: Path, failure: str) -> None:
    script = {"self-change": 'echo changed >> "$0"\n', "exit": "exit 7\n",
              "timeout": "sleep 30 & wait\n"}.get(failure, "true\n")
    env = _fixture(tmp_path, script)
    env["VIDEO_COMPARE_SETUP_TIMEOUT_SECONDS"] = "0.05" if failure == "timeout" else "2"
    if failure == "missing":
        (tmp_path / "setup.sh").unlink()
    mutation = '\necho changed >> "$OUT_DIR/setup.sh"\n' if failure == "changed" else "\n"
    result = _run(env, "resolve_selector_setup" + mutation + 'run_selector_setup s-refcal refcal')
    assert result.returncode == 2
    assert "UNMEASURABLE" in result.stderr
    evidence = "selector-setup.json" if failure == "missing" else "refcal-video/setup.json"
    assert json.loads((tmp_path / evidence).read_text())["status"] == "unmeasurable"


@pytest.mark.parametrize("timeout", ["0", "121", "nan", "inf"])
def test_setup_timeout_is_bounded(tmp_path: Path, timeout: str) -> None:
    env = _fixture(tmp_path)
    env["VIDEO_COMPARE_SETUP_TIMEOUT_SECONDS"] = timeout
    assert _run(env, "resolve_selector_setup").returncode == 2


def _recording_phases() -> str:
    source = COMPARE.read_text()
    stop = source[source.index("stop_record_with_receipt() {"):source.index("bind_capture_retry_source_metadata() {")]
    return stop + source[source.index("# ── Phase 1: Record original"):source.index("fi  # UI_CLONE_VMC_SKIP_RECORD")]


@pytest.mark.parametrize("failure", ["", "orig", "impl", "refcal", "refcal-navigation"])
def test_actual_recording_phases_run_setup_before_roi_and_action(tmp_path: Path, failure: str) -> None:
    env = _fixture(tmp_path, 'echo "setup $1" >> "$EVENTS"\n[ "$1" != "s-${FAILURE}" ]\n')
    env["FAILURE"] = failure
    stubs = '''
SESSION=s; ORIG_URL=ref; IMPL_URL=impl; ACTION=click:.footer
PRE_ACTION_WAIT=0; VIEW_W=1440; VIEW_H=900; BOLD=; YELLOW=; RED=; NC=
SELF_CAL_ELIGIBLE=1; SELECTOR_SETUP_ENABLED=1
TARGET_MEASURE_SELECTOR=body; TARGET_ROI_REF_RAW=x; TARGET_ROI_IMPL_RAW=y
TARGET_ROI_FORCED_MATCH_INDEX=; TARGET_ROI_FORCED_SCROLL_Y=
sleep() { :; }
agent-browser() { echo "browser $*" >> "$EVENTS"; }
open_session_or_unmeasurable() { :; }
ab_open_recover() { [ "$FAILURE" != refcal-navigation ]; }
preflight_capture_space() { :; }
start_record_epoch() { :; }
wait_post_record_settle() { echo "settle $1" >> "$EVENTS"; }
freeze_videos() { :; }
mask_dynamic_selectors() { :; }
_hide_canvas_for_action() { :; }
capture_target_roi() { echo "roi $1 $3" >> "$EVENTS"; }
target_match_index_from_rect() { echo 0; }
target_scroll_y_from_rect() { echo 0; }
perform_action() { echo "action $1" >> "$EVENTS"; }
write_video_source_metadata() { :; }
require_recorder_fps() { :; }
resolve_selector_setup
if true; then
'''
    result = _run(env, stubs + _recording_phases() + "fi\n")
    assert result.returncode == (2 if failure else 0), result.stderr
    events = (tmp_path / "events").read_text().splitlines()
    for side in ("orig", "impl", "refcal"):
        setup = f"setup s-{side}"
        if setup not in events:
            continue
        assert events.index(f"settle s-{side}") < events.index(setup)
        start = next(i for i, event in enumerate(events) if event.startswith(f"browser --session s-{side} record start"))
        assert start < events.index(setup)
        if failure == side:
            assert f"roi s-{side} body" not in events
            assert f"action s-{side}" not in events
            break
        assert events.index(setup) < events.index(f"roi s-{side} body") < events.index(f"action s-{side}")
    if not failure:
        assert all(f"action s-{side}" in events for side in ("orig", "impl", "refcal"))
        for side in ("orig", "impl", "refcal"):
            assert events.index(f"action s-{side}") < events.index(f"browser --session s-{side} --json record stop")


def test_hover_idle_prefilter_preserves_setup_obligations(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env.update(TARGETS_FILE=str(tmp_path / "targets"), REF_PRESENT=json.dumps({".footer": False, ".other": False}),
               IMPL_PRESENT=json.dumps({".footer": False, ".other": False}), RESULT=str(tmp_path / "result"),
               VP_LABEL="1440x900", DECLARED_HOVER_FILE=str(tmp_path / "declared"),
               HOVER_INVENTORY_FILE=str(tmp_path / "inventory"), REF_DIR=str(tmp_path),
               VP_TARGETS=str(tmp_path / "kept"))
    (tmp_path / "targets").write_text("footer\thover\t.footer\nother\thover\t.other\n")
    (tmp_path / "declared").write_text('[["footer", "hover", ".footer"]]')
    source = HOVER.read_text()
    start = source.index('  python3 - "$TARGETS_FILE" "$REF_PRESENT"')
    block = source[start:source.index("\nPY", start) + 3]
    result = subprocess.run(["bash", "-c", block], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "kept").read_text().strip() == "footer\thover\t.footer"
    assert ".footer" not in (tmp_path / "result").read_text()


def test_click_wrapper_passes_spec_and_keeps_setup_divergence(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    root = tmp_path / "plugin"
    verify = root / "scripts/verify"
    verify.mkdir(parents=True)
    (verify / "video-transition-compare.sh").write_text('''
mkdir -p "$4"
printf '%s\\n' "$VIDEO_COMPARE_TRANSITION_SPEC" "$VIDEO_COMPARE_TARGET_ID" "$5" > "$4/dispatch.txt"
printf '{"enabled":true}\\n' > "$4/selector-setup.json"
exit 1
''')
    bindir = tmp_path / "bin"
    bindir.mkdir()
    shim = bindir / "python3"
    shim.write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >> "$EVENTS"\nexec {shlex.quote(sys.executable)} "$@"\n')
    shim.chmod(0o755)
    env.update(PLUGIN_ROOT=str(root), MAX_CLICK_TARGETS="0", PATH=f"{bindir}:{os.environ['PATH']}", CLICK_TARGET_IDS="footer",
               VIEWPORTS="1440x900")
    result = subprocess.run(["bash", str(CLICK), "https://ref.test", "https://impl.test", "s", str(tmp_path)],
                            env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode == 1, result.stderr
    dispatch = list((tmp_path / "transitions").rglob("dispatch.txt"))
    assert len(dispatch) == 1
    assert dispatch[0].read_text().splitlines() == [str(tmp_path / "transition-spec.json"), "footer", "click:.footer"]
    assert "ui_clone.fast.click_probe" not in (tmp_path / "events").read_text()
    report = (tmp_path / "transitions/click-state-result.txt").read_text()
    assert "footer divergence" in report
    assert "all 1 click" not in report


@pytest.mark.parametrize("affected", ["", "body"])
def test_hover_dispatch_preserves_setup_and_selector_contract(tmp_path: Path, affected: str) -> None:
    env = _fixture(tmp_path)
    spec = tmp_path / "transition-spec.json"
    data = json.loads(spec.read_text())
    data["transitions"][0]["trigger"] = "hover"
    spec.write_text(json.dumps(data))
    stub = tmp_path / "compare.sh"
    stub.write_text(_functions() + '''
OUT_DIR="$4"; TARGET_ROI_SELECTOR="${5#hover-and-out:}"; TARGET_ACTION_KIND=hover
resolve_selector_setup
''')
    source = HOVER.read_text()
    start = source.index('    VIDEO_COMPARE_TRANSITION_SPEC=""', source.index('VP_TARGETS="$(mktemp)"'))
    block = source[start:source.index('    MEASURE_CLEANUP_STATUS=0', start)]
    env.update(REF_DIR=str(tmp_path), SESSION="s", VP_SESSION_SUFFIX="", RUN_COUNT="1",
               AFFECTED_SELECTOR=affected, COMPARE=str(stub), ORIG_URL="ref", IMPL_URL="impl",
               TARGET_DIR=str(tmp_path), SELECTOR=".footer", HOVER_MODE_PREFIX="hover-and-out",
               RESULT=str(tmp_path / "result"))
    result = subprocess.run(["bash", "-c", 'set -eu\nregister_hover_session() { :; }\n' + block],
                            env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    plan = json.loads((tmp_path / "selector-setup.json").read_text())
    assert plan["enabled"] is True
    assert plan["selector"] == ".footer"
    assert plan["affectedSelector"] == "body"


def test_setup_obligation_cannot_be_documented_as_mount_skip(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    (tmp_path / "asset-substitution.json").write_text(json.dumps({"skips": [{"id": "footer", "reason": "not mounted"}]}))
    env.update(REF_DIR=str(tmp_path), SKIP_SELECTORS_FILE=str(tmp_path / "skips"))
    source = HOVER.read_text()
    start = source.index('python3 - "$REF_DIR/transition-spec.json" "$REF_DIR/asset-substitution.json"')
    block = source[start:source.index("\nPY", start) + 3]
    result = subprocess.run(["bash", "-c", block], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0
    assert (tmp_path / "skips").read_text() == ""


def test_legacy_selector_without_setup_is_unchanged(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env["VIDEO_COMPARE_TRANSITION_SPEC"] = ""
    result = _run(env, 'resolve_selector_setup\nrun_selector_setup s-ref ref')
    assert result.returncode == 0
    assert json.loads((tmp_path / "selector-setup.json").read_text())["enabled"] is False
    assert not (tmp_path / "events").exists()
    assert not (tmp_path / "ref-video/setup.json").exists()


def test_ambiguous_setup_for_same_selector_fails_closed(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    spec = tmp_path / "transition-spec.json"
    data = json.loads(spec.read_text())
    data["transitions"].append({"trigger": "click", "selector": ".footer", "setupScript": "other.sh"})
    spec.write_text(json.dumps(data))
    env["VIDEO_COMPARE_TARGET_ID"] = ""
    result = _run(env, "resolve_selector_setup")
    assert result.returncode == 2
    assert "ambiguous" in result.stderr


def test_stale_explicit_target_id_cannot_fall_back_to_same_selector(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env["VIDEO_COMPARE_TARGET_ID"] = "footer-typo"
    result = _run(env, "resolve_selector_setup")
    assert result.returncode == 2
    assert "target id does not match" in result.stderr


def test_comma_selector_remains_unchanged(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    selector = '.footer:is(.a,.b), .header'
    env["TARGET_ROI_SELECTOR"] = selector
    spec = tmp_path / "transition-spec.json"
    data = json.loads(spec.read_text())
    data["transitions"][0]["selector"] = selector
    spec.write_text(json.dumps(data))
    result = _run(env, "resolve_selector_setup")
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "selector-setup.json").read_text())["selector"] == selector


@pytest.mark.parametrize("duplicate_id", [False, True])
def test_click_preserves_distinct_declared_states_on_same_selector(tmp_path: Path, duplicate_id: bool) -> None:
    env = _fixture(tmp_path)
    spec = tmp_path / "transition-spec.json"
    data = json.loads(spec.read_text())
    second_id = "footer" if duplicate_id else "footer-third"
    data["transitions"].append({"id": second_id, "trigger": "click", "selector": ".footer",
                                "setupScript": "setup-third.sh"})
    spec.write_text(json.dumps(data))
    (tmp_path / "setup-third.sh").write_text("true\n")
    root = tmp_path / "plugin"
    verify = root / "scripts/verify"
    verify.mkdir(parents=True)
    (verify / "video-transition-compare.sh").write_text(_functions() + '''
OUT_DIR="$4"; TARGET_ROI_SELECTOR="${5#click:}"; TARGET_ACTION_KIND=click
resolve_selector_setup || exit 2
printf '%s\\n' "$VIDEO_COMPARE_TARGET_ID" >> "$EVENTS"
''')
    env.update(PLUGIN_ROOT=str(root), MAX_CLICK_TARGETS="0", CLICK_TARGET_IDS=f"footer,{second_id}", VIEWPORTS="1440x900")
    result = subprocess.run(["bash", str(CLICK), "https://ref.test", "https://impl.test", "s", str(tmp_path)],
                            env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode == (2 if duplicate_id else 0), result.stderr
    if duplicate_id:
        assert not (tmp_path / "events").exists()
        return
    assert (tmp_path / "events").read_text().splitlines() == ["footer", "footer-third"]
    plans = [json.loads(path.read_text()) for path in (tmp_path / "transitions").rglob("selector-setup.json")]
    assert {Path(plan["script"]).name for plan in plans} == {"setup.sh", "setup-third.sh"}
