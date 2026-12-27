"""Wiring locks for click-state canvas hiding (fast-QA noise-source fix).

Self-calibration (tests/test_click_self_calibration_wiring.py) measured
ref-vs-ref SSIM as low as 0.42 on one click target — genuine noise a 0.03
margin cannot absorb, traced to a live GPU/WebGL <canvas> (position:fixed,
covering unrelated page regions per surface-map.json) bleeding into that
target's small ROI crop. video-transition-compare.sh now supports an opt-in
canvas-hide mode, the same technique ui_clone/fast/qa_browser.py's
install_gpu_toggle uses for its DOM layer: inject visibility:hidden on every
<canvas> before the action, on ref, refcal, and impl alike. GPU surfaces are
verified separately (fast QA's live-context and motion checks), so this
never removes coverage — it only removes a confound from an unrelated
selector's comparison.

Structural wiring locks in the same style as
tests/test_click_self_calibration_wiring.py.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "verify" / "video-transition-compare.sh"
CLICK_STATE = REPO / "skills" / "visual-debug" / "scripts" / "click-state-compare.sh"


def test_hide_canvas_flag_defaults_off() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'UI_CLONE_VMC_HIDE_CANVAS="${UI_CLONE_VMC_HIDE_CANVAS:-0}"' in body


def test_hide_canvas_helper_only_targets_canvas_by_default() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'CANVAS_MASK_SELECTORS="${UI_CLONE_VMC_HIDE_CANVAS_SELECTORS:-canvas}"' in body
    helper = body.split("_hide_canvas_for_action() {", 1)[1].split("\n}\n", 1)[0]
    assert '[[ "$UI_CLONE_VMC_HIDE_CANVAS" == "1" ]] || return 0' in helper
    assert "visibility: hidden !important" in helper


def test_canvas_hidden_right_after_dynamic_mask_on_all_three_sides() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    for session_var in ('"${SESSION}-orig"', '"${SESSION}-impl"', '"${SESSION}-refcal"'):
        hide_marker = f"_hide_canvas_for_action {session_var}"
        assert hide_marker in body, f"canvas hide must run for {session_var}"
        # Every call site sits on the line immediately after that side's
        # mask_dynamic_selectors call (freeze -> dynamic mask -> canvas hide
        # -> ROI capture), so the action is never recorded with a canvas
        # still visible.
        mask_call = next(
            line for line in body.splitlines() if line.strip().startswith("mask_dynamic_selectors")
            and session_var in line
        )
        lines = body.splitlines()
        mask_line_no = lines.index(mask_call)
        assert lines[mask_line_no + 1].strip() == hide_marker


def test_result_file_records_when_canvas_was_hidden() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'if [[ "$UI_CLONE_VMC_HIDE_CANVAS" == "1" ]]; then' in body
    note_block = body.split('if [[ "$UI_CLONE_VMC_HIDE_CANVAS" == "1" ]]; then', 1)[1].split(
        "\nfi\n", 1
    )[0]
    assert "Canvas: hidden during recording" in note_block
    assert "GPU surfaces verified separately" in note_block


def test_click_state_compare_opts_in_by_default() -> None:
    body = CLICK_STATE.read_text(encoding="utf-8")
    assert 'UI_CLONE_VMC_HIDE_CANVAS="${UI_CLONE_VMC_HIDE_CANVAS:-1}"' in body
    assert "export UI_CLONE_VMC_HIDE_CANVAS" in body


def test_other_callers_do_not_opt_in() -> None:
    hover = (REPO / "skills" / "visual-debug" / "scripts" / "hover-state-compare.sh").read_text(
        encoding="utf-8"
    )
    transition = (
        REPO / "skills" / "visual-debug" / "scripts" / "transition-compare.sh"
    ).read_text(encoding="utf-8")
    assert 'UI_CLONE_VMC_HIDE_CANVAS="${UI_CLONE_VMC_HIDE_CANVAS:-beside}"' in hover
    assert "UI_CLONE_VMC_HIDE_CANVAS" not in transition


@pytest.mark.skipif(shutil.which("node") is None, reason="node unavailable")
def test_only_canvases_beside_the_hover_target_are_hidden(tmp_path: Path) -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    helper = source[source.index("hide_canvas_beside_target() {"):]
    helper = helper[:helper.index("\n}\n") + 3]
    rect = tmp_path / "rect.json"
    rect.write_text(json.dumps(json.dumps({"rect": {"x": 1240, "y": 0, "width": 200, "height": 60}, "actionRect": None})), encoding="utf-8")
    browser = tmp_path / "agent-browser"
    browser.write_text("#!/usr/bin/env node\nconst box=(id,left,top,right,bottom)=>({id,style:{setProperty:(k,v)=>console.error(id+' '+k+' '+v)},"
                       "getBoundingClientRect:()=>({left,top,right,bottom})});\n"
                       "global.document={querySelectorAll:()=>[box('below',0,60,1440,900),box('under',0,0,1440,900),box('inside',1250,10,1300,40)]};\n"
                       "console.log(eval(process.argv.at(-1)));\n", encoding="utf-8")
    browser.chmod(0o755)
    # The helper discards the browser's messages, so keep them in a file.
    script = helper.replace("2>/dev/null", f"2>'{tmp_path}/log'") + f"\nhide_canvas_beside_target s '{rect}'"
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=20, env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert done.stdout.strip() == "canvases hidden beside the target: 1", done.stderr
    assert (tmp_path / "log").read_text(encoding="utf-8").split() == ["below", "visibility", "hidden"]
