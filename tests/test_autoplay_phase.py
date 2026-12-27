"""Paired natural autoplay measurements must not turn timing errors into static passes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import autoplay

PLAN = {"region": ".track", "label": "p:last-child", "sequence": ["A", "B", "C"],
        "periodMs": 3000, "settleMs": 1200}


def state() -> dict[str, Any]:
    return {"label": "B", "moving": False, "shown": True, "y": 1000, "now": 4200,
            "state": {"events": [{"label": "A", "t": 0}, {"label": "B", "t": 3000}]}}


@pytest.mark.parametrize("change", [
    {"sequence": ["A", "A"]}, {"sequence": ["A"]}, {"sequence": ["A", " "]},
    {"settleMs": 3000}, {"periodMs": False}, {"periodMs": 100000}, {"label": None},
])
def test_invalid_declarations_do_not_change_browser_state(tmp_path: Path, change: dict[str, Any]) -> None:
    f = tmp_path / "plan.json"
    f.write_text(json.dumps({**PLAN, **change}))
    with pytest.raises(autoplay.ObservationError):
        autoplay._plan(f)


@pytest.mark.parametrize("change", [
    {"label": "C"}, {"moving": True}, {"shown": False}, {"now": 6000},
    {"now": 4199}, {"y": 1001}, {"label": None, "offscreen": True},
])
def test_capture_must_end_in_same_settled_phase(change: dict[str, Any]) -> None:
    with pytest.raises(autoplay.ObservationError):
        autoplay._verify(state(), {**state(), **change}, PLAN, "B")


@pytest.mark.parametrize("events", [
    [{"label": "B", "t": 3000}],
    [{"label": "C", "t": 0}, {"label": "B", "t": 3000}],
    [{"label": name, "t": i} for i, name in enumerate("BCABCAB")],
])
def test_static_clone_reordered_or_repeated_cycles_fail(events: list[dict[str, Any]]) -> None:
    with pytest.raises(autoplay.ObservationError):
        autoplay._verify({**state(), "state": {"events": events}}, state(), PLAN, "B")


def test_opt_in_pairs_first_natural_label_and_fails_visibility_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = tmp_path / "plan.json"
    config.write_text(json.dumps(PLAN))
    monkeypatch.setenv(autoplay.ENV, str(config))
    observations: list[tuple[str, str | None, bool]] = []

    def observe(session: str, params: dict[str, Any]) -> dict[str, Any]:
        observations.append((session, params["target"], params["check"]))
        return {"offscreen": True} if session == "missing" else state()

    monkeypatch.setattr(autoplay, "_read", observe)
    for side in ["ref", "impl"]:
        with autoplay.bracket(side, side, tmp_path / f"12.5.{side}.json"):
            assert len(observations) % 2 == 1
    assert observations == [("ref", None, False), ("ref", None, True), ("impl", "B", False), ("impl", "B", True)]
    impl = tmp_path / "12.5.impl.json"
    assert json.loads(impl.read_text())["status"] == "settled"
    with pytest.raises(autoplay.ObservationError), autoplay.bracket("missing", "impl", impl):
        pytest.fail("an invisible implementation must not be paired")
    assert json.loads(impl.read_text())["status"] == "unmeasurable"


def test_default_flow_has_no_additional_browser_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(autoplay.ENV, raising=False)
    monkeypatch.setattr(autoplay, "_read", lambda *args: pytest.fail("browser used"))
    with autoplay.bracket("page", "ref", tmp_path / "unused"):
        assert not list(tmp_path.iterdir())


def test_timeout_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    times = iter([100, 100, 200])
    monkeypatch.setattr(autoplay.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(autoplay, "_read", lambda *args: {"pending": True, "state": {}})
    with pytest.raises(autoplay.ObservationError, match="timed out"):
        autoplay._observe("page", PLAN, "B", check=False)


@pytest.mark.parametrize("wrong", [False, True])
def test_reflow_is_remeasured_and_never_hides_a_stuck_scroll(
    wrong: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ui_clone.fast import qa

    attempts = {"ref": 0, "impl": 0}
    monkeypatch.setattr(qa, "_open_at_width", lambda *_: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda *_: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: True)
    monkeypatch.setattr(qa, "_doc_height", lambda s: 20074 if not attempts[s] else 20236)
    monkeypatch.setattr(qa, "_scroll_driver", lambda *_: {"kind": "native"})
    monkeypatch.setattr(qa.scroll_driver, "driver_mismatch", lambda *a: None)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *a: False)
    monkeypatch.setattr(qa, "_scroll_to", lambda s, y: attempts.__setitem__(s, attempts[s] + 1))
    monkeypatch.setattr(qa, "_scroll_position",
                        lambda s: 19062 if attempts[s] == 1 or (wrong and s == "impl") else 18900)
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.1)
    monkeypatch.setattr(qa.time, "sleep", lambda *a: None)
    monkeypatch.setattr(qa, "run_independent_calibration", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_rendered_reload_calibration", lambda *a, **k: None)
    monkeypatch.setattr(qa, "capture_and_compare_slice",
                        lambda *a, **k: {"pass": True, "diffFraction": 0.0, "ssim": 1.0})
    result = qa.run_width("ref", "impl", 1440, ref_url="https://reference.test", impl_url="http://impl.test",
                          ref_root=tmp_path, recon=None, intro_settle_ms=None, slice_threshold=.03,
                          ssim_threshold=.90, offsets_override=[18900])
    assert attempts == {"ref": 2, "impl": 2}
    assert result["pass"] is not wrong
    if wrong:
        assert "requested offset" in result["scrollIssue"] and not result["slices"]
    else:
        assert result["slices"][0]["beforeReflowCorrection"] == {"ref": 19062, "impl": 19062}
        assert result["slices"][0]["actualOffsets"] == {"ref": 18900, "impl": 18900}


@pytest.mark.parametrize("change", [{"items": ""}, {"items": 1}, {"sequence": ["2", "1"]}, {"sequence": ["1","3"]}])
def test_image_sequence_requires_literal_order(tmp_path: Path, change: dict[str, Any]) -> None:
    plan = {**PLAN, "label": "img.active", "items": "img", "sequence": ["1", "2"], **change}
    f = tmp_path / "image.json"
    f.write_text(json.dumps(plan))
    with pytest.raises(autoplay.ObservationError):
        autoplay._plan(f)


@pytest.mark.parametrize("defect", [None, "no-active", "two-active", "missing", "unloaded", "not-image", "wrong-active"])
def test_natural_image_phase(tmp_path: Path, defect: str | None) -> None:
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("Node required for autoplay browser fixture")
    plan = {**PLAN, "label": "img.active", "items": "img", "sequence": ["1", "2"]}
    f = tmp_path / "image.json"
    f.write_text(json.dumps(plan))
    assert autoplay._plan(f) == plan
    script = autoplay._SCRIPT.replace("PARAMS", json.dumps({"plan":plan,"state":{"events":[]},"check":True}))
    setup = """
    const defect=DEFECT, a={tagName:'IMG',complete:true,naturalWidth:60,checkVisibility:()=>true},
      b={...a,tagName:defect==='not-image'?'DIV':'IMG',complete:defect!=='unloaded'};
    const active=defect==='wrong-active'?[{...b}]:defect==='two-active'?[a,b]:defect==='no-active'?[]:[b];
    const root={checkVisibility:()=>true,getAnimations:()=>[],
      querySelectorAll:s=>s==='img.active'?active:defect==='missing'?[b]:[a,b],
      getBoundingClientRect:()=>({width:720,height:400,top:0,bottom:400})};
    globalThis.innerHeight=900;globalThis.innerWidth=1440;globalThis.scrollY=0;
    globalThis.document={querySelectorAll:()=>[root]};
    """.replace("DEFECT",json.dumps(defect))
    run=subprocess.run(["node"],input="(async()=>{"+setup+"console.log(JSON.stringify(await "+script+"));})()",
                       text=True,capture_output=True,timeout=10,check=True)
    receipt=json.loads(run.stdout)
    if defect:
        assert receipt.get("error") or receipt.get("shown") is False
    else:
        assert receipt["label"] == "2" and receipt["shown"] is True
