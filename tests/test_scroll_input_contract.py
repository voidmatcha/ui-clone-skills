"""Real-input state attestations and independent pixel evidence are both required."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import motion_receipts as mr
from ui_clone.fast import scroll_input as si

ROOT = Path(__file__).resolve().parents[1]


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def contract(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    script = tmp_path / "action.sh"
    script.write_text("true\n")
    dependency = tmp_path / "action.py"
    dependency.write_text("# read-only checkpoint observer\n")
    row: dict[str, Any] = {
        "id": "whole-experience",
        "trigger": "scroll-input",
        "observed": True,
        "actionScript": str(script),
        "dependencies": [str(dependency)],
        "affectedArea": "viewport",
        "durationSeconds": 2,
        "timeoutSeconds": 1,
        "inputs": [{"type": "wheel", "deltaY": 1000}, {"type": "wheel", "deltaY": -1000}],
        "requiredCheckpoints": [
            {"id": "footer", "direction": "forward", "afterInput": 1},
            {"id": "initial", "direction": "reverse", "afterInput": 2},
        ],
    }
    spec = tmp_path / "transition-spec.json"
    write(spec, {"transitions": [row]})
    return spec, si.resolve(spec, row["id"], 1440, 900)


def state(plan: dict[str, Any], session: str = "s-ref") -> dict[str, Any]:
    return {
        "session": session,
        "inputs": [
            {
                **event,
                "startedMonotonicSeconds": 10.1 + i * 0.3,
                "finishedMonotonicSeconds": 10.2 + i * 0.3,
                "exitCode": 0,
            }
            for i, event in enumerate(plan["contract"]["inputs"])
        ],
        "checkpoints": [
            {
                **event,
                "observedMonotonicSeconds": 10.25 + i * 0.3,
                "matched": True,
                "hidden": False,
                "viewport": plan["viewport"],
                "state": {"mask": 1 if i == 0 else 0},
            }
            for i, event in enumerate(plan["contract"]["requiredCheckpoints"])
        ],
    }


def evidence(tmp_path: Path, verdict: str = "PASS") -> tuple[Path, Path, dict[str, Any]]:
    spec, plan = contract(tmp_path)
    directory = tmp_path / "transitions/video-motion/scroll-input/whole-experience"
    write(directory / "scroll-input-plan.json", plan)
    for side in ("ref", "impl", "refcal"):
        folder = directory / f"{side}-video"
        raw = state(plan, f"s-{side}")
        epoch = {
            "parseStatus": "valid",
            "cliExitCode": 0,
            "value": {"performanceMs": 3, "wallMs": 1000},
        }
        onset = {"parseStatus": "valid", "cliExitCode": 0, "value": 1}
        write(folder / "record-epoch.receipt.json", epoch)
        write(folder / "action-onset.receipt.json", onset)
        write(folder / "scroll-input-state.json", raw)
        write(
            folder / "scroll-input-action.json",
            {
                "status": "pass",
                "side": side,
                "session": f"s-{side}",
                "contractHash": plan["contractHash"],
                "exitCode": 0,
                "recordEpoch": epoch,
                "actionOnset": onset,
                "startedMonotonicSeconds": 10,
                "finishedMonotonicSeconds": 10.8,
                "stateSha256": si.digest(folder / "scroll-input-state.json"),
            },
        )
        (folder / "raw.mp4").write_bytes(b"retained raw fixture")
        (folder / "working.mkv").write_bytes(b"retained working fixture")
        write(
            folder / "working-video.json",
            {
                "workingDurationSeconds": 2,
                "trimStartSeconds": 1,
                "rawMd5": si.digest(folder / "raw.mp4", "md5"),
                "workingMd5": si.digest(folder / "working.mkv", "md5"),
            },
        )
        write(
            folder / "source-metadata.json",
            {
                "rawWebmSha256": si.digest(folder / "raw.mp4"),
                "cfr": True,
                "nativeCaptureCadenceMatches": True,
                "extractedFps": 60,
            },
        )
    write(
        directory / "recording-geometry.json",
        {
            "status": "compatible",
            "recordings": [
                {"path": str(directory / f"{side}-video/raw.mp4"), "width": 1440, "height": 900}
                for side in ("ref", "impl", "refcal")
            ],
        },
    )
    write(
        directory / "scroll-input-comparison.json",
        {
            "contractHash": plan["contractHash"],
            "area": "viewport",
            "masked": False,
            "selfCalibrationActive": True,
            "comparedFrames": 120,
            "fps": 60,
            "verdict": verdict,
            "passFrames": 120 if verdict == "PASS" else 119,
            "failFrames": 0 if verdict == "PASS" else 1,
            "threshold": 0.9,
        },
    )
    (directory / "result.txt").write_text(f"Verdict: {verdict}\nThreshold: 0.9\n")
    series = directory / "diff-frames/self-calibration-ssim.txt"
    series.parent.mkdir()
    series.write_text("0.99\n" * 120)
    (directory / "diff-frames/scroll-input-ssim.txt").write_text(
        "0.99\n" * (120 if verdict == "PASS" else 119) + ("0.2\n" if verdict != "PASS" else "")
    )
    return spec, directory, plan


def test_bound_measurement_and_completion_family(tmp_path: Path) -> None:
    spec, directory, _ = evidence(tmp_path)
    result = si.finalize(directory / "scroll-input-plan.json", directory, 0)
    assert result["status"] == "pass"
    assert si.coverage(spec, tmp_path / "transitions/video-motion") == ("pass", [])
    assert "scroll" in mr.applicable_families(tmp_path)
    text = "## Scroll-driven motion (scroll-input/whole-experience)\n✅ Scroll-driven motion clean\n# video-motion-compare: COMPLETE\n"
    assert mr._scroll_status(tmp_path, text)[0]["status"] == "pass"


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("matching", "pass"),
        ("stuck", "fail"),
        ("wrong-return", "fail"),
        ("wrong-type", "fail"),
        ("unstable-reference", "incomplete"),
        ("constant-reference", "incomplete"),
        ("missing", "incomplete"),
        ("blank", "incomplete"),
    ],
)
def test_discrete_wheel_response_survives_pixel_pass(
    tmp_path: Path, mutation: str, expected: str
) -> None:
    spec, directory, original = evidence(tmp_path)
    row = original["contract"]
    row["responseStateKeys"] = ["active"]
    write(spec, {"transitions": [row]})
    plan = si.resolve(spec, row["id"], 1440, 900)
    path = directory / "scroll-input-plan.json"
    write(path, plan)
    comparison = directory / "scroll-input-comparison.json"
    write(comparison, {**si.read(comparison), "contractHash": plan["contractHash"]})
    for side in ("ref", "impl", "refcal"):
        folder = directory / f"{side}-video"
        raw = state(plan, f"s-{side}")
        forward, reverse = raw["checkpoints"]
        forward["state"] = {"active": 1, "scrollY": 0, "clock": side}
        reverse["state"] = {"active": 0, "scrollY": 0}
        if side == "impl":
            if mutation == "stuck":
                forward["state"]["active"] = 0
            elif mutation == "wrong-return":
                reverse["state"]["active"] = 2
            elif mutation == "wrong-type":
                forward["state"]["active"] = True
            elif mutation == "missing":
                del forward["state"]["active"]
            elif mutation == "blank":
                forward["state"]["active"] = " "
        elif mutation == "constant-reference" or (
            side == "refcal" and mutation == "unstable-reference"
        ):
            forward["state"]["active"] = 0
        raw_path = folder / "scroll-input-state.json"
        write(raw_path, raw)
        action = folder / "scroll-input-action.json"
        write(
            action,
            {
                **si.read(action),
                "contractHash": plan["contractHash"],
                "stateSha256": si.digest(raw_path),
            },
        )
    assert si.finalize(path, directory, 0)["status"] == expected
    assert si.coverage(spec, tmp_path / "transitions/video-motion")[0] == expected


@pytest.mark.parametrize("keys", [None, [], [" "], "active", ["active", "active"], [1]])
def test_invalid_response_state_keys(tmp_path: Path, keys: Any) -> None:
    spec, plan = contract(tmp_path)
    row = plan["contract"]
    write(spec, {"transitions": [{**row, "responseStateKeys": keys}]})
    with pytest.raises(ValueError, match="responseStateKeys"):
        si.resolve(spec, row["id"], 1440, 900)


@pytest.mark.parametrize(
    "mutation",
    [
        "missing-reverse",
        "dependency",
        "script",
        "checkpoint",
        "order",
        "hidden",
        "viewport",
        "timestamp",
        "epoch",
        "side",
        "session",
        "pixel-result",
        "raw-video",
        "truncated",
        "missing-refcal",
        "missing-series",
        "missing-hash",
    ],
)
def test_unresolved_or_mutated_evidence_cannot_pass(tmp_path: Path, mutation: str) -> None:
    spec, directory, plan = evidence(tmp_path)
    si.finalize(directory / "scroll-input-plan.json", directory, 0)
    side = directory / "refcal-video"
    if mutation == "missing-reverse":
        data = json.loads(spec.read_text())
        data["transitions"][0]["requiredCheckpoints"].pop()
        write(spec, data)
    elif mutation in ("dependency", "script"):
        Path(plan["files"][1 if mutation == "dependency" else 0]["path"]).write_text("changed\n")
    elif mutation in ("checkpoint", "order", "hidden", "viewport", "timestamp", "session"):
        data = si.read(side / "scroll-input-state.json")
        if mutation == "checkpoint":
            data["checkpoints"].pop()
        elif mutation == "order":
            data["inputs"].reverse()
        elif mutation == "hidden":
            data["checkpoints"][0]["hidden"] = True
        elif mutation == "viewport":
            data["checkpoints"][0]["viewport"]["height"] = 712
        elif mutation == "timestamp":
            data["inputs"][1]["startedMonotonicSeconds"] = 9
        else:
            data["session"] = "wrong-session"
        write(side / "scroll-input-state.json", data)
        action = si.read(side / "scroll-input-action.json")
        action["stateSha256"] = si.digest(side / "scroll-input-state.json")
        write(side / "scroll-input-action.json", action)
    elif mutation == "epoch":
        write(side / "action-onset.receipt.json", {"parseStatus": "invalid"})
    elif mutation == "side":
        data = si.read(side / "scroll-input-action.json")
        data["side"] = "impl"
        write(side / "scroll-input-action.json", data)
    elif mutation == "pixel-result":
        (directory / "result.txt").write_text("Verdict: FAIL\n")
    elif mutation == "raw-video":
        (side / "raw.mp4").write_bytes(b"changed")
    elif mutation == "truncated":
        data = si.read(side / "working-video.json")
        data["workingDurationSeconds"] = 0.2
        write(side / "working-video.json", data)
    elif mutation == "missing-refcal":
        (side / "scroll-input-action.json").unlink()
    elif mutation == "missing-series":
        (directory / "diff-frames/self-calibration-ssim.txt").unlink()
    else:
        data = si.read(directory / "scroll-input-result.json")
        data["evidence"].pop("result.txt")
        write(directory / "scroll-input-result.json", data)
    assert si.coverage(spec, tmp_path / "transitions/video-motion")[0] == "incomplete"


def test_strict_pixel_divergence_remains_failure(tmp_path: Path) -> None:
    spec, directory, _ = evidence(tmp_path, "FAIL")
    assert si.finalize(directory / "scroll-input-plan.json", directory, 1)["status"] == "fail"
    assert si.coverage(spec, tmp_path / "transitions/video-motion")[0] == "fail"


def test_manual_scroll_pass_without_measurement_is_incomplete(tmp_path: Path) -> None:
    contract(tmp_path)
    text = (
        "## Scroll-driven motion (scroll-input/whole-experience)\n✅ Scroll-driven motion clean\n"
    )
    assert mr._scroll_status(tmp_path, text)[0]["status"] == "incomplete"


def test_action_validator_checks_receipt_even_with_recomputed_hash() -> None:
    plan = {"contract": {"inputs": [{"type": "wheel", "deltaY": 1}], "requiredCheckpoints": []}}
    with pytest.raises(ValueError, match="input timing"):
        si.validate_action(
            plan,
            {
                "session": "s",
                "inputs": [
                    {
                        "type": "wheel",
                        "deltaY": 1,
                        "startedMonotonicSeconds": 1,
                        "finishedMonotonicSeconds": 3,
                        "exitCode": 0,
                    }
                ],
            },
            "s",
            2,
            4,
        )


def test_worker_actual_contract_resolves_without_execution(tmp_path: Path) -> None:
    source = (
        ROOT / "scratch/awwwards-new-20261029-unbelievably-crap/evidence/scroll-input-spec-f.json"
    )
    if not source.exists():
        pytest.skip("retained local run evidence not present")
    row = json.loads(source.read_text())
    spec = tmp_path / "transition-spec.json"
    write(spec, {"transitions": [row]})
    plan = si.resolve(spec, row["id"], 1440, 900)
    assert len(plan["contract"]["inputs"]) == 25
    assert len(plan["files"]) == 2


@pytest.mark.parametrize("failure", ["", "exit", "timeout", "missing-state"])
def test_bounded_action_subprocess_and_epoch_binding(tmp_path: Path, failure: str) -> None:
    import shlex
    import sys

    spec, plan = contract(tmp_path)
    script = Path(plan["files"][0]["path"])
    if failure == "exit":
        script.write_text("exit 7\n")
    elif failure == "timeout":
        script.write_text("sleep 30 & wait\n")
    elif failure == "missing-state":
        script.write_text("true\n")
    else:
        script.write_text(
            f"exec {shlex.quote(sys.executable)} - \"$@\" <<'PY_ACTION'\n"
            + """
import sys,json,time
from pathlib import Path
inputs=[];checks=[]
for index,delta in enumerate((1000,-1000)):
    begin=time.monotonic();finish=time.monotonic()
    inputs.append(dict(type='wheel',deltaY=delta,startedMonotonicSeconds=begin,finishedMonotonicSeconds=finish,exitCode=0))
    checks.append(dict(id='footer' if index==0 else 'initial',direction='forward' if index==0 else 'reverse',afterInput=index+1,
        observedMonotonicSeconds=time.monotonic(),matched=True,hidden=False,viewport=dict(width=1440,height=900),state=dict(mask=1-index)))
Path(sys.argv[2]).write_text(json.dumps(dict(session=sys.argv[1],inputs=inputs,checkpoints=checks)))
PY_ACTION
"""
        )
    data = si.read(spec)
    data["transitions"][0].update(durationSeconds=0.4, timeoutSeconds=0.2)
    write(spec, data)
    plan = si.resolve(spec, "whole-experience", 1440, 900)
    plan_path = tmp_path / "scroll-input-plan.json"
    write(plan_path, plan)
    folder = tmp_path / "ref-video"
    write(
        folder / "record-epoch.receipt.json",
        {"parseStatus": "valid", "cliExitCode": 0, "value": {"performanceMs": 1, "wallMs": 1000}},
    )
    write(
        folder / "action-onset.receipt.json", {"parseStatus": "valid", "cliExitCode": 0, "value": 1}
    )
    if failure:
        with pytest.raises(ValueError):
            si.execute(plan_path, "s-orig", "ref", folder)
    else:
        si.execute(plan_path, "s-orig", "ref", folder)
    receipt = si.read(folder / "scroll-input-action.json")
    assert receipt["status"] == ("incomplete" if failure else "pass")
    assert receipt["side"] == "ref"
    assert receipt["session"] == "s-orig"
    assert receipt["contractHash"] == plan["contractHash"]


@pytest.mark.parametrize(
    "verdict,code,expected", [("PASS", 0, "pass"), ("FAIL", 1, "fail"), ("PASS", 2, "incomplete")]
)
def test_actual_wrapper_dispatches_contract_and_consumer_requires_measurement(
    tmp_path: Path,
    verdict: str,
    code: int,
    expected: str,
) -> None:
    import os
    import shlex
    import sys

    _, directory, _ = evidence(tmp_path, verdict)
    write(tmp_path / "motion.json", {})
    stub = tmp_path / "compare.sh"
    stub.write_text(
        'printf "%s\\n" "$5" "$VIDEO_COMPARE_SCROLL_SPEC" > "$4/dispatch.txt"\n'
        f'echo "Pass: 120"\nexit {code}\n'
    )
    bindir = tmp_path / "bin"
    bindir.mkdir()
    python = bindir / "python3"
    python.write_text(f'#!/bin/bash\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    env = {
        **os.environ,
        "PLUGIN_ROOT": str(ROOT),
        "UI_CLONE_VMC_COMPARE_SCRIPT": str(stub),
        "PATH": str(bindir) + ":" + os.environ["PATH"],
    }
    result = subprocess.run(
        [
            "bash",
            str(ROOT / "skills/visual-debug/scripts/video-motion-compare.sh"),
            "https://ref.test",
            "https://impl.test",
            "s",
            str(tmp_path),
        ],
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == ({"pass": 0, "fail": 1, "incomplete": 2}[expected]), result.stderr
    assert (directory / "dispatch.txt").read_text().splitlines() == [
        "scroll-input:whole-experience",
        str(tmp_path / "transition-spec.json"),
    ]
    assert mr.motion_coverage(tmp_path)["families"]["scroll"]["status"] == expected


def test_actual_vmc_custom_action_uses_helper_after_onset_for_each_side(tmp_path: Path) -> None:
    import os

    source = (ROOT / "scripts/verify/video-transition-compare.sh").read_text()
    start = source.index("perform_action() {")
    function = source[start : source.index("parse_record_timing_eval() {", start)]
    helper = tmp_path / "helper.py"
    helper.write_text(
        "import os,sys\nfrom pathlib import Path\nwith Path(os.environ['EVENTS']).open('a') as f:f.write('helper '+ ' '.join(sys.argv[1:])+'\\n')\n"
    )
    body = (
        function
        + """
capture_action_onset() { echo "onset $1" >> "$EVENTS"; }
for side in ref impl refcal; do
  perform_action "s-$side" scroll-input:whole-experience '' '' "$OUT_DIR/$side-video/action-onset-seconds.txt" || exit 2
done
"""
    )
    env = {
        **os.environ,
        "OUT_DIR": str(tmp_path),
        "EVENTS": str(tmp_path / "events"),
        "SCROLL_INPUT_HELPER": str(helper),
    }
    result = subprocess.run(
        ["bash", "-c", body], env=env, text=True, capture_output=True, timeout=10
    )
    assert result.returncode == 0, result.stderr
    lines = (tmp_path / "events").read_text().splitlines()
    assert len(lines) == 6
    for index, side in enumerate(("ref", "impl", "refcal")):
        assert lines[index * 2] == f"onset s-{side}"
        assert f" s-{side} {side} {tmp_path}/{side}-video" in lines[index * 2 + 1]


@pytest.mark.parametrize(
    "mutation",
    [
        "pixel-series",
        "duplicate-geometry",
        "malformed-geometry",
        "viewport-geometry",
        "cadence",
        "noise-bound",
    ],
)
def test_summary_cannot_replace_independent_measurement(tmp_path: Path, mutation: str) -> None:
    _, directory, _ = evidence(tmp_path)
    if mutation == "pixel-series":
        (directory / "diff-frames/scroll-input-ssim.txt").write_text("0.2\n" * 120)
    elif mutation == "noise-bound":
        (directory / "diff-frames/self-calibration-ssim.txt").write_text("0.2\n" * 120)
    elif mutation == "cadence":
        path = directory / "refcal-video/source-metadata.json"
        value = si.read(path)
        value["nativeCaptureCadenceMatches"] = False
        write(path, value)
    else:
        path = directory / "recording-geometry.json"
        value = si.read(path)
        if mutation == "duplicate-geometry":
            value["recordings"].append(value["recordings"][0])
        elif mutation == "malformed-geometry":
            value["recordings"][0] = None
        else:
            value["recordings"][2]["height"] = 712
        write(path, value)
    result = si.finalize(directory / "scroll-input-plan.json", directory, 0)
    assert result["status"] == "incomplete"
    assert result["error"]
