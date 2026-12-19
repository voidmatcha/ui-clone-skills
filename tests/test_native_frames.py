"""Native capture audit preserves missing samples, raw clocks and natural repeats."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast.native_frames import audit_directory, compare_streams


def capture(
    root: Path,
    colors: list[str],
    times: list[float] | None = None,
    *,
    ready: list[float] | None = None,
    duration: int = 300,
) -> Path:
    root.mkdir()
    (root / "frames").mkdir()
    rows = []
    raw_rows: list[dict[str, Any]] = []
    for i, color in enumerate(colors):
        name = f"frames/f-{i + 1:06}.png"
        Image.new("RGB", (8, 8), color).save(root / name)
        content = (root / name).read_bytes()
        t = max(0.0001, times[i] if times else i * 100)
        timestamp = (1000000 + t) / 1000
        pts = timestamp * 1000 - 1000000
        digest = hashlib.sha256(content).hexdigest()
        rows.append(
            dict(
                index=i,
                rawIndex=i + 1,
                file=name,
                bytes=len(content),
                sha256=digest,
                ptsMs=pts,
                timestamp=timestamp,
            )
        )
        raw_rows.append(
            dict(
                index=i + 1,
                file=name,
                bytes=len(content),
                sha256=digest,
                width=8,
                height=8,
                metadata=dict(timestamp=timestamp),
                received=dict(monotonicMs=10 + i),
            )
        )
    clock = dict(
        origin=1000000,
        now=duration + 1,
        wall=1000000 + duration + 1,
        dcl=0.00001,
        fcp=0.01,
        visible="visible",
        url="https://reference.test/",
    )
    (root / "manifest.json").write_text(
        json.dumps(
            dict(
                schemaVersion=1,
                kind="browser-frame-stream",
                source="Page.screencastFrame",
                requestedFps=60,
                viewport=dict(width=8, height=8),
                format="png",
                url="https://reference.test/",
                documentUrl="https://reference.test/",
                durationMs=duration,
                complete=True,
                issues=[],
                readinessBasis="selector:fixture",
                anchors=dict(navigation=[0, 0], firstPaint=[0.00001, 0.00001], ready=ready),
                timeOriginMs=1000000,
                frames=rows,
                rawFrames=len(raw_rows),
                acceptanceEligible=False,
                wholeCloneCertified=False,
                syntheticFrames=0,
                clocks=dict(start=clock, end=clock),
            )
        )
    )
    receipt = dict(
        schemaVersion=1,
        kind="cdp-png-diagnostic",
        status="captured",
        stopReason="stop-file",
        error=None,
        validForCanonicalComparison=False,
        receivedFrames=len(raw_rows),
        retainedFrames=len(raw_rows),
        acknowledgedFrames=len(raw_rows),
        retainedBytes=sum(r["bytes"] for r in raw_rows),
        navigationEvents=[dict(monotonicMs=5, frame=dict(url=clock["url"]))],
        finalState=dict(visibility="visible", url=clock["url"]),
    )
    for i, key in enumerate(
        (
            "started",
            "startCommand",
            "startAcknowledged",
            "ready",
            "stopRequested",
            "stopAcknowledged",
            "finished",
        )
    ):
        receipt[key] = dict(monotonicMs=i if i < 4 else 1000 + i)
    (root / "receipt.json").write_text(json.dumps(receipt))
    (root / "frames.jsonl").write_text("".join(json.dumps(r) + "\n" for r in raw_rows))
    return root


def mutate(directory: Path, key: str, value: Any) -> None:
    manifest = directory / "manifest.json"
    report = json.loads(manifest.read_text())
    report[key] = value
    manifest.write_text(json.dumps(report))


def test_natural_repeated_frames_are_preserved_without_filling_gaps(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red", "red", "red"], [0, 100, 300])
    report = audit_directory(ref)
    assert report["valid"]
    assert len(report["frames"]) == 3
    assert report["cadence"]["identicalAdjacentHashes"] == 2
    assert report["cadence"]["maxGapMs"] == 200
    assert len(report["cadence"]["gaps"]) == 2
    result = compare_streams(ref, ref)
    raw = result["views"]["navigation"]
    assert raw["counts"]["reference:implementation"] == dict(
        requested=4, measured=3, exact=3, strictMeasured=3
    )
    assert raw["samples"][2]["frames"]["reference"] is None
    assert not result["acceptanceEligible"] and not result["wholeCloneCertified"]


def test_wrong_interior_motion_is_detected_despite_identical_endpoint(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue", "green", "green"])
    impl = capture(tmp_path / "impl", ["green", "green", "green", "green"])
    repeat = capture(tmp_path / "repeat", ["red", "blue", "green", "green"])
    result = compare_streams(ref, impl, repeat)
    rows = result["views"]["navigation"]["samples"]
    assert rows[0]["comparisons"]["reference:implementation"]["changedPixels"] == 64
    assert rows[0]["comparisons"]["reference:repeat"]["exact"]
    assert rows[-1]["comparisons"]["reference:implementation"]["exact"]
    assert result["views"]["navigation"]["counts"]["reference:implementation"]["exact"] == 2


def test_ready_alignment_preserves_raw_loading_delay(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue"], [100, 200], ready=[100, 100])
    impl = capture(tmp_path / "impl", ["red", "blue"], [0, 100], ready=[0, 0])
    result = compare_streams(ref, impl)
    nav = result["views"]["navigation"]["samples"]
    ready = result["views"]["ready"]["samples"]
    assert nav[1]["comparisons"]["reference:implementation"]["exact"] is False
    assert ready[0]["comparisons"]["reference:implementation"]["exact"]
    assert ready[0]["frames"]["reference"]["ptsMs"] == pytest.approx(100)
    assert ready[0]["frames"]["implementation"]["ptsMs"] == pytest.approx(0, abs=0.001)
    assert ready[-1]["frames"]["reference"] is None


def test_missing_or_uncertain_readiness_stays_unmeasurable(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red", "red"], ready=[0, 100])
    impl = capture(tmp_path / "impl", ["red", "red"])
    result = compare_streams(ref, impl)
    assert result["views"]["ready"]["counts"]["reference:implementation"]["measured"] == 0
    assert result["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 2


def test_single_frame_cannot_be_reused_to_fill_grid(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100])
    result = compare_streams(ref, ref, step_ms=50, max_skew_ms=200)
    assert result["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 1


def test_pixel_similarity_cannot_choose_the_time_sample(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100])
    impl = capture(tmp_path / "impl", ["blue", "red"], [90, 110])
    result = compare_streams(ref, impl, start_ms=100, end_ms=100)
    row = result["views"]["navigation"]["samples"][0]
    assert row["frames"]["implementation"]["ptsMs"] == 90
    assert row["comparisons"]["reference:implementation"]["changedPixels"] == 64


def test_two_near_target_samples_must_also_be_near_each_other(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], [80])
    impl = capture(tmp_path / "impl", ["red"], [120])
    result = compare_streams(ref, impl, start_ms=100, end_ms=100, max_skew_ms=25)
    row = result["views"]["navigation"]["samples"][0]
    assert all(row["frames"].values())
    assert row["comparisons"]["reference:implementation"]["status"] == "unmeasurable"
    assert result["views"]["navigation"]["unmeasuredReasons"]["reference:implementation"] == {
        "pair exceeds temporal uncertainty bound": 1
    }


def test_gap_counts_keep_the_missing_side_and_clock_separate(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue"], [0, 100])
    impl = capture(tmp_path / "impl", ["red", "blue"], [0, 200])
    result = compare_streams(ref, impl, ref, end_ms=300)
    view = result["views"]["navigation"]
    assert view["unmeasuredReasons"]["reference:implementation"] == {
        "no unique sample within tolerance for reference": 1,
        "no unique sample within tolerance for implementation": 1,
        "no unique sample within tolerance for reference and implementation": 1,
    }
    for clock in result["views"].values():
        for pair, counts in clock["counts"].items():
            gaps = clock["unmeasuredReasons"][pair]
            assert counts["requested"] == counts["measured"] + sum(gaps.values())


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("source", "encoded-video"),
        ("complete", False),
        ("syntheticFrames", 5),
        ("issues", ["write failed"]),
    ],
)
def test_bad_source_never_produces_comparisons(tmp_path: Path, key: str, value: Any) -> None:
    ref = capture(tmp_path / "ref", ["red"])
    mutate(ref, key, value)
    result = compare_streams(ref, ref)
    assert result["status"] == "unresolved"
    assert result["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 0


@pytest.mark.parametrize(
    "defect",
    [
        "hash",
        "dimensions",
        "timestamp",
        "reused-path",
        "index",
        "bytes",
        "traversal",
        "symlink",
        "clock",
        "order",
    ],
)
def test_corrupt_frames_block_matching(tmp_path: Path, defect: str) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue"])
    p = ref / "manifest.json"
    report = json.loads(p.read_text())
    f = report["frames"][0]
    if defect == "hash":
        f["sha256"] = "0" * 64
    elif defect == "dimensions":
        report["viewport"]["width"] = 9
    elif defect == "timestamp":
        f["ptsMs"] = float("nan")
    elif defect == "clock":
        f["timestamp"] += 1
    elif defect == "index":
        f["index"] = True
    elif defect == "bytes":
        f["bytes"] += 1
    elif defect == "traversal":
        f["file"] = "../outside.png"
    elif defect == "symlink":
        original = ref / f["file"]
        destination = tmp_path / "external.png"
        original.rename(destination)
        original.symlink_to(destination)
    elif defect == "order":
        report["frames"][1].update(ptsMs=0, timestamp=1000)
    else:
        report["frames"][1].update(file=f["file"])
    p.write_text(json.dumps(report))
    result = compare_streams(ref, ref)
    assert result["status"] == "unresolved"
    assert result["sources"]["reference"]["issues"]
    assert result["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 0


def test_grid_bounds_and_empty_denominators(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", [])
    result = compare_streams(ref, ref)
    assert result["status"] == "unresolved"
    assert result["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 0
    with pytest.raises(ValueError, match="1001"):
        compare_streams(ref, ref, step_ms=1, end_ms=2000)
    with pytest.raises(ValueError):
        compare_streams(ref, ref, max_skew_ms=float("nan"))


def test_cli_cannot_replace_source_manifest(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"])
    p = ref / "manifest.json"
    original = p.read_bytes()
    cmd = [sys.executable, "-m", "ui_clone.fast.native_frames", str(ref), str(ref), "--out", str(p)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    assert p.read_bytes() == original


def test_cli_report_has_fixed_denominators_and_provenance(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue"])
    out = tmp_path / "report.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ui_clone.fast.native_frames",
            str(ref),
            str(ref),
            "--repeat",
            str(ref),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(out.read_bytes())
    assert len(report["sources"]["reference"]["manifestSha256"]) == 64
    assert report["views"]["navigation"]["counts"]["reference:repeat"] == dict(
        requested=4, measured=2, exact=2, strictMeasured=2
    )
    assert report["sources"]["reference"]["producer"]["url"] == "https://reference.test/"


def test_one_frame_phase_error_is_diagnostic_only(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100], ready=[0, 0])
    impl = capture(tmp_path / "impl", ["red"], [116.7], ready=[0, 0])
    report = compare_streams(ref, impl, start_ms=100, end_ms=100)
    for basis in ("navigation", "ready"):
        counts = report["views"][basis]["counts"]["reference:implementation"]
        assert counts == dict(requested=1, measured=1, exact=1, strictMeasured=0)
        assert (
            report["views"][basis]["samples"][0]["comparisons"]["reference:implementation"][
                "strictTiming"
            ]
            is False
        )


def test_readiness_basis_mismatch_blocks_only_ready_view(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], ready=[0, 0])
    impl = capture(tmp_path / "impl", ["red"], ready=[0, 0])
    mutate(impl, "readinessBasis", "selector:main")
    report = compare_streams(ref, impl)
    assert report["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 1
    ready = report["views"]["ready"]
    assert ready["counts"]["reference:implementation"]["measured"] == 0
    assert (
        "readiness basis"
        in ready["samples"][0]["comparisons"]["reference:implementation"]["reason"]
    )


def test_symlink_frame_directory_is_rejected(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"])
    (ref / "frames").rename(tmp_path / "external")
    (ref / "frames").symlink_to(tmp_path / "external", target_is_directory=True)
    assert not audit_directory(ref)["valid"]


def test_metric_rechecks_hash_before_using_audited_frame(tmp_path: Path) -> None:
    from ui_clone.fast.native_frames import _metric

    ref = capture(tmp_path / "ref", ["red"])
    row = audit_directory(ref)["frames"][0]
    frame = ref / row["file"]
    Image.new("RGB", (8, 8), "blue").save(frame)
    with pytest.raises(ValueError, match="changed after source audit"):
        _metric(frame, frame, (row["sha256"], row["sha256"]))


def test_raw_frame_number_cannot_be_reassigned_without_receipt(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue"])
    manifest = ref / "manifest.json"
    data = json.loads(manifest.read_text())
    data["frames"][0]["rawIndex"] = 99
    manifest.write_text(json.dumps(data))
    assert not audit_directory(ref)["valid"]


@pytest.mark.parametrize(
    "defect",
    [
        "omitted",
        "substituted",
        "raw-count",
        "raw-status",
        "raw-clock",
        "raw-fence",
        "raw-file",
        "raw-flags",
        "analysis-flags",
        "document-clock",
        "paint",
        "receipt-missing",
        "raw-inventory-missing",
    ],
)
def test_raw_inventory_and_receipt_are_mandatory(tmp_path: Path, defect: str) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue", "green"])
    manifest_path = ref / "manifest.json"
    receipt_path = ref / "receipt.json"
    manifest = json.loads(manifest_path.read_text())
    receipt = json.loads(receipt_path.read_text())
    if defect == "omitted":
        del manifest["frames"][1]
        manifest["frames"][1]["index"] = 1
    elif defect == "substituted":
        manifest["frames"][1].update(
            file=manifest["frames"][0]["file"], sha256=manifest["frames"][0]["sha256"]
        )
    elif defect == "raw-count":
        receipt["retainedFrames"] -= 1
    elif defect == "raw-status":
        receipt["status"] = "incomplete"
    elif defect == "raw-clock":
        receipt["stopRequested"]["monotonicMs"] = 0
    elif defect == "raw-fence":
        receipt["navigationEvents"][0]["monotonicMs"] = 5000
    elif defect == "raw-file":
        (ref / manifest["frames"][0]["file"]).unlink()
    elif defect == "raw-flags":
        receipt["validForCanonicalComparison"] = True
    elif defect == "analysis-flags":
        del manifest["acceptanceEligible"]
    elif defect == "document-clock":
        manifest["clocks"]["start"] = None
    elif defect == "paint":
        manifest["anchors"]["firstPaint"] = [120, 120]
    manifest_path.write_text(json.dumps(manifest))
    receipt_path.write_text(json.dumps(receipt))
    if defect == "receipt-missing":
        receipt_path.unlink()
    elif defect == "raw-inventory-missing":
        (ref / "frames.jsonl").unlink()
    assert not audit_directory(ref)["valid"]


def test_incomplete_clock_does_not_erase_surviving_pair(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"])
    impl = capture(tmp_path / "impl", ["red"])
    repeat = capture(tmp_path / "repeat", ["red"])
    mutate(ref, "timeOriginMs", None)
    report = compare_streams(ref, impl, repeat)
    assert report["status"] == "unresolved"
    assert not report["sources"]["reference"]["valid"]
    assert report["views"]["navigation"]["counts"]["repeat:implementation"]["measured"] == 1


def observation_receipt(root: Path) -> None:
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(schemaVersion=2, rafMs=[10, 20])
    observation = dict(
        start=manifest["clocks"]["start"],
        end=manifest["clocks"]["end"],
        durationMs=manifest["durationMs"],
        selector="fixture",
        observation=dict(
            firstPaint=manifest["anchors"]["firstPaint"][0],
            origin=manifest["timeOriginMs"],
            ready=manifest["anchors"]["ready"],
            callbacks=[10, 20],
            error=None,
        ),
    )
    (root / "observation.json").write_text(json.dumps(observation))
    manifest_path.write_text(json.dumps(manifest))


@pytest.mark.parametrize("defect", [None, "paint", "ready", "raf", "missing"])
def test_v2_observation_binds_paint_and_readiness(tmp_path: Path, defect: str | None) -> None:
    ref = capture(tmp_path / "ref", ["red"], ready=[10, 20])
    observation_receipt(ref)
    path = ref / "observation.json"
    observed = json.loads(path.read_text())
    if defect == "paint":
        observed["observation"]["firstPaint"] = 0.005
    elif defect == "ready":
        observed["observation"]["ready"] = [20, 30]
    elif defect == "raf":
        observed["observation"]["callbacks"].append(30)
    path.write_text(json.dumps(observed))
    if defect == "missing":
        path.unlink()
    assert audit_directory(ref)["valid"] == (defect is None)


def test_valid_captures_without_comparable_slots_stay_unresolved(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100])
    impl = capture(tmp_path / "impl", ["red"], [150])
    report = compare_streams(ref, impl)
    assert report["sources"]["reference"]["valid"]
    assert report["sources"]["implementation"]["valid"]
    assert report["status"] == "unresolved"


def event_receipt(root: Path, onset: float, kind: str = "animationstart") -> None:
    observation_receipt(root)
    path = root / "observation.json"
    observed = json.loads(path.read_text())
    target = dict(selector=".hero", kind=kind, name="hero-in")
    event = dict(
        **target,
        atMs=onset,
        observedMs=onset + 1,
        elapsedMs=0,
        pseudoElement="",
        matchCount=1,
        isTrusted=True,
    )
    observed.update(eventTarget=target)
    observed["observation"]["events"] = [event]
    path.write_text(json.dumps(observed))
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(schemaVersion=3, eventTarget=target)
    manifest["anchors"]["event"] = [onset, onset]
    manifest_path.write_text(json.dumps(manifest))


@pytest.mark.parametrize("kind", ["animationstart", "transitionstart"])
def test_native_event_alignment_preserves_navigation_and_signed_delays(
    tmp_path: Path, kind: str
) -> None:
    ref = capture(tmp_path / "ref", ["red", "blue"], [100, 200])
    impl = capture(tmp_path / "impl", ["red", "blue"], [150, 250])
    repeat = capture(tmp_path / "repeat", ["red", "blue"], [110, 210])
    for root, onset in ((ref, 100), (impl, 150), (repeat, 110)):
        event_receipt(root, onset, kind)
    report = compare_streams(ref, impl, repeat)
    event = report["views"]["event"]
    assert event["counts"]["reference:implementation"] == dict(
        requested=4, measured=2, exact=2, strictMeasured=2
    )
    assert event["onsetDeltasMs"] == {
        "reference:implementation": 50,
        "repeat:implementation": 40,
        "reference:repeat": 10,
    }
    assert report["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 0
    assert report["views"]["ready"]["counts"]["reference:implementation"]["measured"] == 0
    assert not report["acceptanceEligible"]


@pytest.mark.parametrize(
    "defect",
    [
        "untrusted",
        "ambiguous",
        "repeated",
        "missing",
        "pseudo",
        "lower-bound",
        "late",
        "wrong-kind",
        "wrong-name",
        "wrong-selector",
        "missing-target",
        "forged-anchor",
        "target-substitution",
        "nan",
    ],
)
def test_unsafe_event_never_promotes_and_preserves_raw_clock(tmp_path: Path, defect: str) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100])
    impl = capture(tmp_path / "impl", ["red"], [100])
    event_receipt(ref, 100)
    event_receipt(impl, 100)
    path = impl / "observation.json"
    observed = json.loads(path.read_text())
    event = observed["observation"]["events"][0]
    if defect == "untrusted":
        event["isTrusted"] = False
    elif defect == "ambiguous":
        event["matchCount"] = 2
    elif defect == "repeated":
        observed["observation"]["events"].append(dict(event))
    elif defect == "missing":
        observed["observation"]["events"] = []
    elif defect == "pseudo":
        event["pseudoElement"] = "::before"
    elif defect == "lower-bound":
        event["elapsedMs"] = 20
    elif defect == "late":
        event.update(atMs=310, observedMs=311)
    elif defect == "wrong-kind":
        event["kind"] = "animationend"
    elif defect == "wrong-name":
        event["name"] = "other"
    elif defect == "wrong-selector":
        event["selector"] = ".footer"
    elif defect == "missing-target":
        observed["eventTarget"] = None
    elif defect == "target-substitution":
        observed["eventTarget"]["selector"] = ".other"
    elif defect == "nan":
        event["atMs"] = float("nan")
    path.write_text(json.dumps(observed))
    if defect == "forged-anchor":
        manifest_path = impl / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["anchors"]["event"] = [0, 0]
        manifest_path.write_text(json.dumps(manifest))
    report = compare_streams(ref, impl)
    assert report["sources"]["implementation"]["valid"]
    assert report["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 1
    assert report["views"]["event"]["counts"]["reference:implementation"]["measured"] == 0
    assert report["views"]["event"]["anchorIssues"]["implementation"]
    assert report["views"]["event"]["onsetDeltasMs"]["reference:implementation"] is None


def test_different_native_targets_cannot_be_aligned(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100])
    impl = capture(tmp_path / "impl", ["red"], [100])
    event_receipt(ref, 100, "animationstart")
    event_receipt(impl, 100, "transitionstart")
    report = compare_streams(ref, impl)
    assert report["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 1
    assert report["views"]["event"]["counts"]["reference:implementation"]["measured"] == 0
    assert report["views"]["event"]["onsetDeltasMs"]["reference:implementation"] is None


def test_event_delivery_latency_bounds_strict_joint_counts(tmp_path: Path) -> None:
    roots = [
        capture(tmp_path / name, ["red", "blue"], [100, 200]) for name in ("ref", "impl", "repeat")
    ]
    for root in roots:
        event_receipt(root, 100)
        path = root / "observation.json"
        observed = json.loads(path.read_text())
        observed["observation"]["events"][0]["observedMs"] = 120
        path.write_text(json.dumps(observed))
    report = compare_streams(*roots)
    event = report["views"]["event"]
    assert event["anchors"]["implementation"] == [100, 120]
    assert event["nominalOnsetsMs"]["implementation"] == 100
    assert event["deliveryLatencyMs"]["implementation"] == 20
    assert event["onsetDeltasMs"]["reference:implementation"] == 0
    assert event["allThree"] == 2
    assert event["allStrict"] == 0
    assert event["counts"]["reference:implementation"]["strictMeasured"] == 0
    assert report["views"]["navigation"]["allThree"] == 2
    assert report["views"]["navigation"]["allStrict"] == 2


@pytest.mark.parametrize(
    ("requested", "actual", "valid"),
    [
        ("::after", "::after", True),
        ("::before", "::before", True),
        (None, "::after", False),
        ("::before", "::after", False),
        ("::marker", "::marker", False),
    ],
)
def test_only_explicit_pseudo_element_can_anchor_event(
    tmp_path: Path, requested: str | None, actual: str, valid: bool
) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100])
    event_receipt(ref, 100)
    path = ref / "observation.json"
    observed = json.loads(path.read_text())
    observed["observation"]["events"][0]["pseudoElement"] = actual
    if requested is not None:
        observed["eventTarget"]["pseudoElement"] = requested
    path.write_text(json.dumps(observed))
    manifest_path = ref / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["eventTarget"] = observed["eventTarget"]
    manifest_path.write_text(json.dumps(manifest))
    report = compare_streams(ref, ref)
    assert report["sources"]["reference"]["valid"]
    assert (
        report["views"]["event"]["counts"]["reference:implementation"]["measured"] == 1
    ) == valid
    assert report["views"]["navigation"]["counts"]["reference:implementation"]["measured"] == 1


def startup_source(
    onset: float = 100, delivery: float = 110, *, ready: list[float] | None = None
) -> dict[str, Any]:
    return dict(
        valid=True,
        event=[onset, onset],
        eventInterval=[onset, delivery],
        ready=ready,
        eventTarget=dict(selector=".hero", kind="animationstart", name="hero-in"),
        issues=[],
        eventIssues=[],
    )


def test_startup_latency_signed_bounds_and_readiness_ranges() -> None:
    from ui_clone.fast.native_frames import _startup_latency

    sources = dict(
        reference=startup_source(100, 120, ready=[80, 90]),
        implementation=startup_source(80, 85, ready=[90, 100]),
        repeat=startup_source(110, 115),
    )
    pairs = [("reference", "implementation"), ("repeat", "implementation"), ("reference", "repeat")]
    result = _startup_latency(sources, pairs)
    assert result["pairs"]["reference:implementation"] == dict(
        status="observed", nominalDeltaMs=-20, boundsMs=[-40, -15]
    )
    assert result["pairs"]["repeat:implementation"] == dict(
        status="observed", nominalDeltaMs=-30, boundsMs=[-35, -25]
    )
    assert result["pairs"]["reference:repeat"]["boundsMs"] == [-10, 15]
    assert result["sources"]["reference"]["readyToEventMs"] == [10, 40]
    assert result["sources"]["implementation"]["readyToEventMs"] == [-20, -5]
    assert result["sources"]["repeat"]["readyToEventStatus"] == "missing-ready"
    assert result["candidateBracket"] == dict(
        status="earlier",
        referenceArms=["reference", "repeat"],
        referenceEnvelopeMs=[100, 120],
        candidateIntervalMs=[80, 85],
    )


@pytest.mark.parametrize(
    ("onset", "delivery", "expected"),
    [
        (90, 99, "earlier"),
        (111, 120, "later"),
        (99, 100, "overlap"),
        (110, 120, "overlap"),
        (105, 106, "overlap"),
    ],
)
def test_two_arm_startup_bracket_uses_delivery_intervals(
    onset: float, delivery: float, expected: str
) -> None:
    from ui_clone.fast.native_frames import _startup_latency

    sources = dict(reference=startup_source(), implementation=startup_source(onset, delivery))
    result = _startup_latency(sources, [("reference", "implementation")])
    assert result["candidateBracket"]["referenceArms"] == ["reference"]
    assert result["candidateBracket"]["referenceEnvelopeMs"] == [100, 110]
    assert result["candidateBracket"]["status"] == expected
    assert len(result["pairs"]) == 1


def test_three_arm_bracket_does_not_replace_first_reference_with_repeat() -> None:
    from ui_clone.fast.native_frames import _startup_latency

    sources = dict(
        reference=startup_source(100, 105),
        implementation=startup_source(150, 151),
        repeat=startup_source(200, 205),
    )
    result = _startup_latency(
        sources,
        [("reference", "implementation"), ("repeat", "implementation"), ("reference", "repeat")],
    )
    assert result["candidateBracket"]["status"] == "overlap"
    assert result["candidateBracket"]["referenceEnvelopeMs"] == [100, 205]
    assert result["pairs"]["reference:implementation"]["nominalDeltaMs"] == 50
    assert result["pairs"]["repeat:implementation"]["nominalDeltaMs"] == -50


@pytest.mark.parametrize("defect", ["missing-repeat", "invalid-candidate", "target-conflict"])
def test_startup_latency_missing_or_conflicting_arms_do_not_supply_bracket(defect: str) -> None:
    from ui_clone.fast.native_frames import _startup_latency

    sources = dict(
        reference=startup_source(), implementation=startup_source(), repeat=startup_source()
    )
    if defect == "missing-repeat":
        sources["repeat"].update(
            event=None, eventInterval=None, eventIssues=["missing native event"]
        )
    elif defect == "invalid-candidate":
        sources["implementation"].update(valid=False, issues=["invalid receipt"])
    else:
        sources["repeat"]["eventTarget"]["name"] = "other"
    result = _startup_latency(
        sources,
        [("reference", "implementation"), ("repeat", "implementation"), ("reference", "repeat")],
    )
    bracket = result["candidateBracket"]
    assert bracket["status"] == (
        "target-conflict" if defect == "target-conflict" else "missing-or-untrusted"
    )
    assert bracket["referenceEnvelopeMs"] is None
    if defect != "invalid-candidate":
        assert result["pairs"]["reference:implementation"]["status"] == "observed"
    if defect == "missing-repeat":
        assert result["pairs"]["repeat:implementation"]["boundsMs"] is None
        assert result["sources"]["repeat"]["issues"] == ["missing native event"]


def test_stream_report_adds_startup_diagnostics_without_changing_verdict(tmp_path: Path) -> None:
    ref = capture(tmp_path / "ref", ["red"], [100])
    impl = capture(tmp_path / "impl", ["red"], [100])
    event_receipt(ref, 100)
    event_receipt(impl, 110)
    report = compare_streams(ref, impl)
    startup = report["views"]["event"]["startupLatency"]
    assert startup["pairs"]["reference:implementation"]["nominalDeltaMs"] == 10
    assert startup["pairs"]["reference:implementation"]["boundsMs"] == [9, 11]
    assert startup["candidateBracket"]["status"] == "later"
    assert report["status"] == "observed"
    assert report["views"]["navigation"]["counts"]["reference:implementation"]["exact"] == 1
    assert report["views"]["event"]["onsetDeltasMs"]["reference:implementation"] == 10
    assert not report["acceptanceEligible"]
