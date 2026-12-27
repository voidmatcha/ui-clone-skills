"""Motion discovery is a lead. Only independently scoped captures count as observations."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import input_audit
from ui_clone.fast import motion_inventory as mi
from ui_clone.fast.input_frames import compare_frames, schedule

ROOT = Path(__file__).resolve().parents[1]
REF = "https://reference.test/"
CANDIDATE = "https://implementation.test/"
REPORT = dict(refUrl=REF, implUrl=CANDIDATE, widths={"32": {}})


def save(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="Node unavailable")
def test_starts_preserve_repeated_card_identity_and_bound_work() -> None:
    probe = ROOT / "skills/ui-reverse-engineering/scripts/probes/motion-probe.js"
    runner = r"""
;(() => {
  const handlers = {}, cards=[{tagName:'DIV',style:{}},{tagName:'DIV',style:{}}];
  let watch;
  global.window={};
  global.document={addEventListener:(type,cb)=>{handlers[type]=cb}};
  global.MutationObserver=class {constructor(cb){watch=cb}observe(){}disconnect(){}};
  instrumentMotion();
  const emit = (card, trusted=true) => handlers.transitionrun({
    isTrusted:trusted,target:cards[card],propertyName:'opacity',type:'transitionrun',timeStamp:12});
  emit(1,false);emit(0);emit(1);emit(0);
  for (const opacity of ['0','.2','.4']) {
    cards[0].style.opacity=opacity;
    watch([{target:cards[0]},{target:cards[0]}]);
  }
  const starts=window.__uiCloneMotionTrace.starts;
  const snapshot=JSON.parse(JSON.stringify(starts));
  for(let i=0;i<400;i++)emit(0);
  process.stdout.write(JSON.stringify([snapshot,starts.events.length,starts.dropped]));
})();
"""
    data = subprocess.run(
        ["node", "-e", probe.read_text() + runner],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    starts, bounded, dropped = json.loads(data.stdout)
    assert (bounded, dropped) == (384, 19)
    signals = mi.collect(REF, dict(starts=starts, transitions=[{}, {}]), {"sweep-32": None})
    first, second = signals["windows"]
    assert first["starts"] == 3 and first["inlineTargets"] == 1
    assert [s["count"] for s in first["signals"]] == [2, 1, 1]
    assert signals["declarationsAndLeads"]["transitions"] == 2
    assert second["status"] == "unavailable" and signals["acceptanceEligible"] is False


@pytest.mark.parametrize("loss", [{"truncated": True}, {"dropped": 2}, {"writesLimited": True}])
def test_capped_probes_do_not_create_a_target_denominator(
    tmp_path: Path, loss: dict[str, Any]
) -> None:
    row = dict(events=[], writes=[], dropped=0, writesLimited=False)
    row.update(loss)
    save(tmp_path / "motion-inventory.json", mi.collect(REF, dict(starts=row), {}))
    result = mi.review(tmp_path, REPORT)
    assert result["discovery"] == "partial" and result["declared"] is None
    assert "coverage unknown" in mi.disclosure({"motionReview": result})
    assert mi.review(tmp_path, dict(refUrl="other"))["discovery"] == "unavailable"


@pytest.mark.parametrize(
    "targets",
    [[], None, [None], [dict(id="../x", trigger="autoplay")], [dict(id="x", trigger="hover")] * 2],
)
def test_invalid_plan_never_claims_coverage(tmp_path: Path, targets: Any) -> None:
    save(tmp_path / "motion-targets.json", dict(reference=REF, targets=targets))
    assert mi.review(tmp_path, REPORT)["plan"] == "invalid"


@pytest.fixture
def recording(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "motion-audits/card"
    out.mkdir(parents=True)
    options = dict(
        selector="#card",
        width=32,
        height=24,
        startPx=0,
        endPx=100,
        readyWaitMs=0,
        durationMs=160,
        stepMs=40,
        controlCss=True,
    )
    spec = dict(reference=REF, candidate=CANDIDATE, options=options, inputs=None)
    save(
        tmp_path / "motion-targets.json",
        dict(
            reference=REF,
            targets=[
                dict(id="card", trigger="scroll-input", options=options),
                dict(id="hero", trigger="autoplay"),
            ],
        ),
    )
    save(out / "request.json", spec)
    arms = {}
    for side in "abc":
        frames = []
        for i, ms in enumerate(schedule(160, 40)):
            progress = min(1, ms / 160)
            frame: dict[str, Any] = dict(
                ms=ms,
                requestedMs=ms,
                endMs=ms,
                y=100,
                top=4,
                left=4,
                width=16,
                height=16,
                opacity=progress,
                effectiveOpacity=progress,
                visible=True,
                assetsReady=True,
                fontStatus="loaded",
                animations=0,
                controlledAnimations=0,
                transform="none",
            )
            frame["after"] = frame.copy()
            frame["file"] = f"clock-{side}-{i}.png"
            image = Image.new("RGB", (32, 24), "white")
            image.paste((int(progress * 200), 0, 0), (4, 4, 12, 12))
            image.save(out / frame["file"])
            frames.append(frame)
        arms[side] = dict(
            url=CANDIDATE if side == "c" else REF,
            status="observed",
            issues=[],
            identity={"tag": "div"},
            cssControl=dict(enabled=True, records=[], issues=[]),
            frames=frames,
        )
    save(
        out / "capture.json",
        dict(**spec, clock=arms, wheel={k: {"url": v["url"]} for k, v in arms.items()}),
    )
    clock = compare_frames(out, arms, options)
    assert clock["status"] == "observed"
    clock["status"] = "different"
    save(
        out / "motion.json",
        dict(
            **spec,
            driver="input-audit",
            diagnosticOnly=True,
            acceptanceEligible=False,
            clock=clock,
            wheel=dict(status="observed"),
            captureSha256=hashlib.sha256((out / "capture.json").read_bytes()).hexdigest(),
        ),
    )
    monkeypatch.setattr(input_audit, "compare_wheel", lambda *_: dict(status="observed"))
    return out


def test_original_receipts_override_saved_labels_and_keep_other_triggers_open(
    tmp_path: Path, recording: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    review = mi.review(tmp_path, REPORT)
    assert (review["declared"], review["observed"], review["unresolved"]) == (2, 1, 1)
    assert review["acceptanceEligible"] is False
    assert review["siteCoverage"] == "unknown" and not review["currentBuildVerified"]
    notice = mi.disclosure({"motionReview": review})
    assert "Diagnostic only" in notice
    assert "Site-wide coverage unknown" in notice and "Current build unverified" in notice
    for status, expected in (("different", "different"), ("unmeasurable", "unresolved")):
        monkeypatch.setattr(input_audit, "compare_wheel", lambda *_, s=status: dict(status=s))
        assert mi.review(tmp_path, REPORT)["rows"][0]["status"] == expected


@pytest.mark.parametrize(
    "defect", ["scope", "width", "digest", "missing", "changed", "symlink", "options"]
)
def test_incompatible_or_missing_receipts_stay_unresolved(
    tmp_path: Path, recording: Path, defect: str
) -> None:
    report: dict[str, Any] = dict(REPORT)
    frame = recording / "clock-c-2.png"
    if defect == "scope":
        report["implUrl"] = "https://other.test/"
    elif defect == "width":
        report["widths"] = {"320": {}}
    elif defect == "digest":
        with (recording / "capture.json").open("a") as handle:
            handle.write(" ")
    elif defect == "changed":
        frame.write_bytes((recording / "clock-c-0.png").read_bytes())
    elif defect == "options":
        plan = tmp_path / "motion-targets.json"
        data = json.loads(plan.read_text())
        data["targets"][0]["options"]["selector"] = "#sibling"
        save(plan, data)
    else:
        frame.unlink()
        if defect == "symlink":
            frame.symlink_to(recording / "clock-b-2.png")
    assert mi.review(tmp_path, report)["unresolved"] == 2


def test_localize_ignores_unstable_references_and_retains_outside_differences() -> None:
    def sample(ms: int, repeat: int, candidate: int, crop: bool = True) -> dict[str, Any]:
        return dict(
            ms=ms,
            comparison=dict(
                pairs=dict(ab=dict(ae=repeat), ac=dict(ae=candidate, bbox=[10, 15, 26, 16])),
                crop=dict(exact=crop),
            ),
        )

    assert mi._viewport_differences([sample(0, 1, 10), sample(16, 0, 0)]) is None
    rows = [sample(0, 1, 10), sample(16, 0, 3), sample(32, 0, 7, False), sample(48, 0, 0)]
    assert mi._viewport_differences(rows) == dict(
        frames=2,
        firstMs=16,
        lastMs=32,
        exactCropFrames=1,
        peakMs=32,
        peakPixels=7,
        peakBounds=[10, 15, 26, 16],
    )


@pytest.mark.parametrize("row_pass", [True, False])
def test_saved_observations_cannot_override_canonical_qa(
    tmp_path: Path, recording: Path, monkeypatch: pytest.MonkeyPatch, row_pass: bool
) -> None:
    from ui_clone.fast import qa

    widths = {"32": {"width": 32, "pass": row_pass, "slices": []}}

    def evaluate() -> dict[str, Any]:
        return qa.build_report("card", REF, CANDIDATE, widths, [], ref_dir=tmp_path)

    report = evaluate()
    assert report["motionReview"]["observed"] == 1
    assert report["pass"] is row_pass
    monkeypatch.setattr(input_audit, "compare_wheel", lambda *_: {"status": "different"})
    mismatched = evaluate()
    assert mismatched["motionReview"]["different"] == 1
    assert mismatched["completion"] == report["completion"]
    assert mismatched["pass"] is row_pass


def test_a_redirect_to_www_does_not_invalidate_the_plan(tmp_path: Path) -> None:
    recorded = "https://www.site.test/"
    save(tmp_path / "motion-inventory.json", mi.collect(recorded, dict(starts=dict(events=[], writes=[], dropped=0, writesLimited=False)), {}))
    save(tmp_path / "motion-targets.json", dict(reference=recorded, targets=[dict(id="hero", trigger="autoplay")]))
    result = mi.review(tmp_path, dict(REPORT, refUrl="http://site.test"))
    assert (result["discovery"], result["plan"]) == ("recorded", "declared")
    for other in ("https://www.site.test/about", "https://shop.site.test/", ""):
        assert mi.review(tmp_path, dict(REPORT, refUrl=other))["discovery"] == "unavailable"
