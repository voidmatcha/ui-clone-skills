"""The motion wrappers write checker-limit receipts; they never write a pass.

``video-motion-compare.sh`` writes a splash receipt next to the splash result
when load latency explains a divergence; ``click-state-compare.sh`` records a
first-fetch probe and a receipt when a click diverges. Both are driven here with
stub recorders so no browser runs.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

from ui_clone.fast import checker_limits as cl
from ui_clone.fast import motion_receipts

ROOT = Path(__file__).resolve().parents[1]
VIDEO_WRAPPER = ROOT / "skills" / "visual-debug" / "scripts" / "video-motion-compare.sh"
CLICK_WRAPPER = ROOT / "skills" / "visual-debug" / "scripts" / "click-state-compare.sh"


def _lifecycle(path: Path, exit_ms: int) -> Path:
    overlays = [{"selector": s, "firstSeenMs": 100 + 1000 * i, "lastSeenMs": 5000, "rawOverlayIndex": i,
                 "exitMs": exit_ms if i == 0 else None} for i, s in enumerate(["#preloader", "div.hero-text"])]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"status": "captured", "scanLimited": False, "overlaysTruncated": False,
                                "overlays": overlays}))
    return path


def _stub(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _splash_compare(tmp_path: Path, *, impl_load: float) -> Path:
    """Stub recorder: a failing splash whose failures end 100 frames before the arc."""
    rows = "\n".join(f"| f-{n:06d} | 0.8 | ❌ |" for n in range(150, 200))
    return _stub(tmp_path / "compare-splash.sh", (
        'out="$4"; mkdir -p "$out"\n'
        f'printf "Transition Compare Results\\n\\n{rows.replace(chr(10), chr(92) + "n")}\\n" > "$out/result.txt"\n'
        'echo \'"{\\"navigation\\": {\\"loadEventEndMs\\": 2992.0}}"\' > "$out/splash-navigation-ref.txt"\n'
        f'echo \'"{{\\"navigation\\": {{\\"loadEventEndMs\\": {impl_load}}}}}"\' > "$out/splash-navigation-impl.txt"\n'
        'echo "Duration: 5s, FPS: 60, SSIM threshold: 0.90"\n'
        'echo "First-change alignment: ref offset +86, impl offset +28, comparing 314 aligned frames"\n'
        "exit 1\n"
    ))


def _run_video(tmp_path: Path, compare: Path, impl_lifecycle: Path) -> tuple[int, Path, str]:
    ref = tmp_path / "ref" / "demo"
    (ref / "transitions").mkdir(parents=True)
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True},
                                                 "intersectionObservers": [], "waapi": []}))
    _lifecycle(ref / "load-lifecycle-summary.json", 4300)
    env = dict(os.environ, UI_CLONE_VMC_COMPARE_SCRIPT=str(compare), UI_CLONE_IMPL_LIFECYCLE=str(impl_lifecycle))
    proc = subprocess.run(["bash", str(VIDEO_WRAPPER), "https://r.test", "http://i.test", "s", str(ref)],
                          capture_output=True, text=True, timeout=60, env=env)
    return proc.returncode, ref, (ref / "transitions" / "video-motion-result.txt").read_text()


def test_splash_divergence_explained_by_load_latency_gets_a_receipt_but_stays_a_failure(tmp_path: Path) -> None:
    impl = _lifecycle(tmp_path / "impl-lifecycle.json", 1800)
    code, ref, result = _run_video(tmp_path, _splash_compare(tmp_path, impl_load=226.0), impl)
    assert code == 1, result  # a receipt is not a pass: the wrapper still fails
    assert "❌ Splash / intro divergence" in result and "checker-limit receipt:" in result
    splash = ref / "transitions" / "video-motion" / "splash"
    limit = motion_receipts.read_receipt(splash, cl.REASON_LOAD_LATENCY)
    assert limit is not None and limit["receipt"]["failingFrames"]["count"] == 50
    coverage = motion_receipts.motion_coverage(ref)
    assert coverage["families"]["splash"]["status"] == "limit" and coverage["unresolved"] == []


def test_splash_divergence_without_a_latency_gap_gets_no_receipt(tmp_path: Path) -> None:
    impl = _lifecycle(tmp_path / "impl-lifecycle.json", 4200)
    code, ref, result = _run_video(tmp_path, _splash_compare(tmp_path, impl_load=2900.0), impl)
    assert code == 1
    assert "checker-limit receipt: none" in result
    splash = ref / "transitions" / "video-motion" / "splash"
    assert not (splash / motion_receipts.RECEIPT_NAME).exists()
    assert motion_receipts.motion_coverage(ref)["families"]["splash"]["status"] == "fail"


def test_a_stale_splash_receipt_does_not_survive_a_rerun(tmp_path: Path) -> None:
    impl = _lifecycle(tmp_path / "impl-lifecycle.json", 1800)
    _code, ref, _result = _run_video(tmp_path, _splash_compare(tmp_path, impl_load=226.0), impl)
    splash = ref / "transitions" / "video-motion" / "splash"
    assert (splash / motion_receipts.RECEIPT_NAME).exists()
    clean = _stub(tmp_path / "compare-clean.sh", 'echo "Total frames compared: 1"\necho "Pass: 1, Fail: 0"\nexit 0\n')
    env = dict(os.environ, UI_CLONE_VMC_COMPARE_SCRIPT=str(clean), UI_CLONE_IMPL_LIFECYCLE=str(impl))
    proc = subprocess.run(["bash", str(VIDEO_WRAPPER), "https://r.test", "http://i.test", "s", str(ref)],
                          capture_output=True, text=True, timeout=60, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (splash / motion_receipts.RECEIPT_NAME).exists()


# --- click wrapper -----------------------------------------------------------------


def _click_project(tmp_path: Path, compare_exit: int) -> tuple[Path, Path, Path]:
    """Project root with a stub recorder and stub probe/receipt modules that log their argv."""
    project = tmp_path / "project"
    _stub(project / "scripts" / "verify" / "video-transition-compare.sh",
          f'mkdir -p "$4"\necho "stub compare: $*"\nexit {compare_exit}\n')
    calls = tmp_path / "calls.log"
    for package in ("ui_clone", "ui_clone/fast"):
        (project / package).mkdir(parents=True, exist_ok=True)
        (project / package / "__init__.py").write_text("")
    (project / "ui_clone" / "fast" / "click_probe.py").write_text(
        "import sys\n"
        f"open({str(calls)!r}, 'a').write('probe ' + ' '.join(sys.argv[1:]) + '\\n')\n"
        "open(sys.argv[5], 'w').write('{}')\n")
    (project / "ui_clone" / "fast" / "motion_receipts.py").write_text(
        f"import sys\nopen({str(calls)!r}, 'a').write('receipt ' + ' '.join(sys.argv[1:]) + '\\n')\n")
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "regions.json").write_text(json.dumps({"regions": [
        {"name": "tab-1", "triggerType": "click-toggle", "selector": ".tab-1"}]}))
    return project, ref, calls


def _run_click(project: Path, ref: Path) -> tuple[int, str]:
    env = {"PLUGIN_ROOT": str(project), "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "CLICK_TARGET_IDS": ""}
    proc = subprocess.run(["bash", str(CLICK_WRAPPER), "https://r.test/", "http://i.test/", "sess", str(ref)],
                          capture_output=True, text=True, timeout=30, env=env, cwd=project)  # cwd: `-m` must find the stubs
    return proc.returncode, (ref / "transitions" / "click-state-result.txt").read_text()


def test_diverging_click_runs_the_first_fetch_probe_then_the_receipt_writer(tmp_path: Path) -> None:
    project, ref, calls = _click_project(tmp_path, compare_exit=1)
    code, result = _run_click(project, ref)
    assert code == 1 and "❌ tab-1 divergence" in result  # still a failure
    target = ref / "transitions" / "click-state" / "tab-1"
    probe_call, receipt_call = calls.read_text().splitlines()
    assert probe_call == f"probe https://r.test/ http://i.test/ .tab-1 sess-cp-1 {target}/network-probe.json"
    assert receipt_call == f"receipt click {target} {target}/network-probe.json {ref}/transitions/click-state-result.txt tab-1 single"


def test_clean_or_unmeasurable_click_never_probes(tmp_path: Path) -> None:
    for exit_code in (0, 2):
        project, ref, calls = _click_project(tmp_path / str(exit_code), compare_exit=exit_code)
        _run_click(project, ref)
        assert not calls.exists(), exit_code
