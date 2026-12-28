"""A reviewed target stays bound to one protocol throughout a diagnostic loop."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import motion_inventory

REF = "https://ref.test/"
WHEEL: dict[str, Any] = dict(
    id="wheel",
    trigger="scroll-input",
    options=dict(
        selector="article",
        width=1440,
        height=900,
        durationMs=2220,
        setupMs=9000,
        stepMs=16,
        inputs=[dict(deltaY=280, deltaX=0, atMs=0)],
    ),
)
PHYSICAL: dict[str, Any] = dict(
    id="hero",
    trigger="scroll-input",
    options=dict(
        selector=".intro_logo",
        width=1440,
        height=900,
        startPx=0,
        endPx=900,
        readyWaitMs=12000,
        durationMs=1200,
        setupMs=1200,
        stepMs=16,
        controlCss=False,
    ),
)
NATIVE = ["--axis", "left", "--pointer", "5,50", "--active-ms", "220", "--ready-ms", "9000"]


def write(root: Path, *targets: Any) -> Path:
    path = root / "motion-targets.json"
    path.write_text(json.dumps(dict(reference=REF, targets=targets)))
    return path


def test_real_plan_shapes_keep_denominator_and_distinguish_drivers(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        WHEEL,
        PHYSICAL,
        dict(id="film", trigger="autoplay"),
        dict(id="cta", trigger="hover", selector=".btn"),
    )
    result = motion_inventory.review(tmp_path, {"refUrl": REF})
    assert result["declared"] == result["unresolved"] == 4
    assert result["planSha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    rows = result["rows"]
    assert [r["driver"] for r in rows] == [
        "native-wheel",
        "input-audit",
        "separate",
        "native-hover",
    ]
    assert "native" in rows[0]["reason"]
    assert "missing" in rows[1]["reason"]
    assert not result["acceptanceEligible"]


def run(path: Path, *urls: str, extra: tuple[str, ...] = ()) -> int:
    from ui_clone.fast import motion_loop

    return motion_loop.main(
        [
            str(path),
            "--target",
            "wheel",
            "--plan-sha256",
            hashlib.sha256(path.read_bytes()).hexdigest(),
            *NATIVE,
            *extra,
            "--out",
            str(path.parent / "run"),
            *(arg for url in urls for arg in ("--against", f"https://{url}.test/")),
        ]
    )


def test_changed_plan_and_unsupported_inputs_never_launch(tmp_path: Path) -> None:
    from ui_clone.fast import motion_loop

    path = write(tmp_path, WHEEL)
    assert (
        motion_loop.main(
            [
                str(path),
                "--target",
                "wheel",
                "--plan-sha256",
                "0" * 64,
                *NATIVE,
                "--out",
                str(tmp_path / "run"),
            ]
        )
        == 2
    )
    for bad in ({"deltaX": 3}, {"atMs": 10}, {"deltaY": True}):
        options = dict(WHEEL["options"])
        options["inputs"] = [dict(options["inputs"][0], **bad)]
        assert run(write(tmp_path, dict(WHEEL, options=options))) == 2
    assert run(write(tmp_path, WHEEL, WHEEL)) == 2
    assert run(write(tmp_path, WHEEL), "ref") == 2
    assert run(path, "base", "one", "two", "three", "four") == 2
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize(
    "control,attempts,expected,selected",
    [
        ([0, 0, 0], ["base"], "reference-inactive", None),
        ([100, 0, 100], ["base"], "reference-inactive", None),
        ([100, -100, 100], ["base"], "reference-varies", None),
        ([100] * 3, ["base", "removed", "worse", "better"], "plateau", 1),
        ([100] * 3, ["base", "better", "badmiddle"], "review", 2),
    ],
)
def test_bounded_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    control: list[int],
    attempts: list[str],
    expected: str,
    selected: int | None,
) -> None:
    from ui_clone.fast import motion_loop

    calls = []

    def capture(plan: dict[str, Any]) -> Any:
        calls.append(plan["candidate"])
        assert plan["targetProbe"] is True
        assert plan["wheel"] == [280] and plan["pointer"] == [5, 50] and plan["durationMs"] == 2220
        name = plan["candidate"].split("//")[1].split(".")[0]
        end = {"base": 60, "removed": 0, "worse": 50, "better": 90, "badmiddle": 100}
        values = control if name == "ref" else [100, 100, end[name]]
        return [
            [
                [0, 1 if name == "badmiddle" and i == 2 else val / 2, val]
                for i, val in enumerate(values)
            ]
        ]

    monkeypatch.setattr(
        motion_loop, "native_curves", lambda plan, control: (None, capture(plan), {})
    )
    assert run(write(tmp_path, WHEEL), *attempts) == (2 if selected is None else 0)
    report = json.loads((tmp_path / "run/loop.json").read_text())
    assert report["status"] == expected and report["selected"] == selected
    assert report["acceptanceEligible"] is False and report["targetId"] == "wheel"
    protocol = json.loads((tmp_path / "run/protocol.json").read_text())
    assert protocol["planSha256"] == report["planSha256"]
    assert protocol["targetId"] == "wheel" and protocol["settings"]["axis"] == "left"
    if selected == 2:
        last = report["attempts"][-1]
        assert last["decision"] == "regressed" and "0/sample/1" in last["regressed"]
        assert last["comparedTo"] == 2 and last["improved"] == 1
    if expected == "plateau":
        assert report["attempts"][2]["decision"] == "candidate-inactive"
    assert calls[0] == REF and len(calls) == (1 if selected is None else 4)
    assert run(tmp_path / "motion-targets.json", *attempts) == 2


def test_preflight_and_physical_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from ui_clone.fast import motion_loop

    target = dict(PHYSICAL, inputs=[dict(ms=0, deltaY=300), dict(ms=200, deltaY=-100)])
    plan = write(tmp_path, target)
    assert motion_loop.main([str(plan)]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["rows"][0]["driver"] == "input-audit"
    visits = []

    def measure(spec: dict[str, Any], out: Path, record: Any) -> Any:
        assert spec["inputs"] == target["inputs"] and spec["options"] == target["options"]
        visits.append(spec["candidate"])
        error = [0, 10, 2][len(visits) - 1]
        comparison = dict(
            rgbSha256=dict(a="source"), pairs=dict(ac=dict(ae=error, ssim=1 - error / 100))
        )
        clock = dict(
            status="different" if error else "observed",
            measured=1,
            requested=1,
            referenceExact=1,
            rows=[dict(comparison=comparison, ms=40)],
            active=dict(measured=1),
            timing=dict(motionObserved=dict(a=True, b=True, c=True), peaks={}),
        )
        wheel = dict(status="observed", legs=[dict(status="observed", deltaMs=0)], peaks={})
        return dict(status=clock["status"], clock=clock, wheel=wheel)

    monkeypatch.setattr(motion_loop.input_audit, "measure", measure)
    assert (
        motion_loop.main(
            [
                str(plan),
                "--target",
                "hero",
                "--plan-sha256",
                info["planSha256"],
                "--out",
                str(tmp_path / "results"),
                "--against",
                "https://base.test/",
                "--against",
                "https://better.test/",
            ]
        )
        == 0
    )
    assert visits == [REF, "https://base.test/", "https://better.test/"]
    assert json.loads((tmp_path / "results/loop.json").read_text())["selected"] == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"wheelBoundaryPx": 900},
        {"controlCss": 1},
        {"stepMs": 2},
        {"endPx": 0},
        {"startPx": True},
        {"inputs": [{"atMs": 0, "deltaY": 250}]},
    ],
)
def test_never_drop_bad_physical_fields(changes: dict[str, Any]) -> None:
    from ui_clone.fast.motion_targets import route

    assert (
        route(dict(PHYSICAL, options=dict(PHYSICAL["options"], **changes)))["driver"] == "blocked"
    )


def test_hover_return_and_capture_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import motion_loop

    path = write(
        tmp_path,
        dict(
            id="wheel",
            trigger="hover",
            options=dict(selector=".item", durationMs=1200, width=600, height=300),
        ),
    )
    calls = []

    def capture(plan: dict[str, Any]) -> Any:
        assert plan["hover"] == ".item" and plan["wheel"] is None
        calls.append(plan)
        return {"status": "recorded", "warnings": ["renderer mismatch"]}, {}

    monkeypatch.setattr(motion_loop.native_trace, "capture", capture)
    assert run(path, "base") == 2
    assert len(calls) == 1
    assert json.loads((tmp_path / "run/loop.json").read_text())["status"] == "incomplete"


@pytest.mark.parametrize("explicit", [False, True])
def test_hover_loop_reuses_first_control_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool
) -> None:
    from ui_clone.fast import motion_loop

    path = write(tmp_path, dict(
        id="wheel", trigger="hover",
        options=dict(selector=".item", durationMs=1200, width=600, height=300),
    ))
    points = []

    def capture(plan: dict[str, Any]) -> Any:
        points.append(plan.get("hoverPoint"))
        rows = {s: dict(destination=plan["candidate" if s == "c" else "reference"],
                        initial=dict(point=[102, 31])) for s in "abc"}
        return {"status": "recorded", "warnings": []}, rows

    monkeypatch.setattr(motion_loop.native_trace, "capture", capture)
    monkeypatch.setattr(motion_loop, "inspect_steps", lambda *_: (None, [], {"loss": 1}))
    extra = ("--hover-at", "102,31") if explicit else ()
    assert run(path, "base", "proposal", extra=extra) == 0
    assert points == [[102, 31] if explicit else None, [102, 31], [102, 31]]
    result = json.loads((tmp_path / "run/loop.json").read_bytes())
    assert result["hoverPoint"] == [102, 31]


def test_duplicate_field_and_trace_collision(tmp_path: Path) -> None:
    from ui_clone.fast import motion_loop
    from ui_clone.fast.motion_targets import route

    path = write(tmp_path, WHEEL)
    path.write_text(path.read_text().replace('"id":', '"id":"old","id":'))
    assert motion_loop.main([str(path)]) == 2
    assert route(dict(PHYSICAL, inputs=[dict(ms=3, deltaY=30)]))["driver"] == "blocked"
    assert route(dict(WHEEL, inputs=[]))["driver"] == "blocked"


def test_wheel_delivery_failure_stays_with_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui_clone.fast import motion_loop

    plan = write(tmp_path, PHYSICAL)
    issue = "a wheel delivery differs from plan by 42.200 ms"

    def measure(spec: dict[str, Any], out: Path, record: Any) -> Any:
        assert spec["reference"] == spec["candidate"]
        return dict(
            status="unmeasurable",
            clock=dict(
                status="observed",
                measured=1,
                requested=1,
                referenceExact=1,
                rows=[dict(comparison=dict(rgbSha256=dict(a="source")))],
            ),
            wheel=dict(status="unmeasurable", issues=[issue]),
        )

    monkeypatch.setattr(motion_loop.input_audit, "measure", measure)
    assert (
        motion_loop.main(
            [
                str(plan),
                "--target",
                "hero",
                "--plan-sha256",
                hashlib.sha256(plan.read_bytes()).hexdigest(),
                "--out",
                str(tmp_path / "results"),
                "--against",
                "https://base.test/",
            ]
        )
        == 2
    )
    result = json.loads((tmp_path / "results/loop.json").read_text())
    assert result["status"] == "reference-unresolved" and len(result["attempts"]) == 1
    assert result["attempts"][0]["wheel"] == {"status": "unmeasurable", "issues": [issue]}
    assert result["attempts"][0]["clock"]["status"] == "observed"
