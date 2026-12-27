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
import sys
from pathlib import Path
from typing import Any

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


def test_partial_lifecycle_requires_unmeasured_splash(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {
        "status": "partial", "selfStopped": True, "hasTransientOverlay": False}}))
    coverage = motion_receipts.motion_coverage(ref)
    splash = coverage["families"]["splash"]
    assert splash["applicable"] is True
    assert splash["status"] in ("not-run", "unmeasurable")
    assert "lifecycle window ended while overlays were visible" in splash["detail"]
    tier = motion_receipts.final_completion({"pass": True}, ref)
    assert tier["tier"] == cl.TIER_INCOMPLETE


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
    env = {"PLUGIN_ROOT": str(project), "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "CLICK_TARGET_IDS": ""}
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


def test_receipt_requires_original_independent_evidence(tmp_path: Path) -> None:
    impl = _lifecycle(tmp_path / 'impl-lifecycle.json', 1800)
    _code, ref, _result = _run_video(tmp_path, _splash_compare(tmp_path, impl_load=226.0), impl)
    splash = ref / 'transitions/video-motion/splash'
    assert motion_receipts.read_receipt(splash, cl.REASON_LOAD_LATENCY) is not None
    (ref / 'load-lifecycle-summary.json').unlink()
    assert motion_receipts.read_receipt(splash, cl.REASON_LOAD_LATENCY) is None


def test_receipt_rejects_edited_evidence_and_self_attested_numbers(tmp_path: Path) -> None:
    impl = _lifecycle(tmp_path / 'impl-lifecycle.json', 1800)
    _code, ref, _result = _run_video(tmp_path, _splash_compare(tmp_path, impl_load=226.0), impl)
    splash = ref / 'transitions/video-motion/splash'
    path = splash / motion_receipts.RECEIPT_NAME
    stored = json.loads(path.read_text())
    stored['receipt']['exitMs']['ref'] += 100
    path.write_text(json.dumps(stored))
    assert motion_receipts.read_receipt(splash, cl.REASON_LOAD_LATENCY) is None


def test_click_receipt_rechecks_network_probe(tmp_path: Path) -> None:
    target = tmp_path / 'click'
    target.mkdir()
    rows = '\n'.join(f'| f-{n:06d} | 0.64 | ❌ |' for n in range(30, 40))
    (target / 'result.txt').write_text(rows)
    settled = {'asset': 'photo.webp', 'rect': {'x': 1, 'y': 1, 'w': 100, 'h': 100},
               'transform': 'none', 'opacity': 1, 'backdropFilter': 'none', 'backdropColor': 'transparent',
               'chain': ['fixed|1|none|none|transparent'], 'scrims': []}
    def side(duration: float) -> dict:
        return {'clicked': True, 'settled': [settled], 'fetches': [
            {'name': 'https://cdn.test/photo.webp', 'initiator': 'img', 'startMs': 12,
             'durationMs': duration, 'encodedBytes': 2000, 'decodedBytes': 2000}]}
    probe: dict[str, Any] = {'selector': '#photo', 'ref': side(539), 'impl': side(3)}
    (target / 'network-probe.json').write_text(json.dumps(probe))
    assert motion_receipts.write_click_receipt(target, probe, 'FPS: 60') is not None
    assert motion_receipts.read_receipt(target, cl.REASON_NETWORK_LATENCY) is not None
    probe['ref']['fetches'][0]['durationMs'] = 3
    (target / 'network-probe.json').write_text(json.dumps(probe))
    assert motion_receipts.read_receipt(target, cl.REASON_NETWORK_LATENCY) is None


# Original independent artifacts from the retained pragadheesh splash capture.
_PRAGADHEESH_SPLASH_FILES = {'load-lifecycle-summary.json': '{\n  "schemaVersion": 1,\n  "observedUntilMs": 5701,\n  "scanLimited": false,\n  "hasTransientOverlay": true,\n  "summarySchemaVersion": 1,\n  "status": "captured",\n  "rawArtifact": "/tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/load-lifecycle.json",\n  "overlayCount": 4,\n  "overlaysTruncated": false,\n  "limits": {\n    "overlays": 24,\n    "stringCharacters": 512\n  },\n  "overlays": [\n    {\n      "selector": "#preloader",\n      "firstSeenMs": 703,\n      "lastSeenMs": 4289,\n      "exitMs": 4305,\n      "markupTruncated": false,\n      "markupSampleMs": 1301,\n      "markupSamples": 3,\n      "markupDirty": true,\n      "rawOverlayIndex": 0,\n      "markupLength": 258,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "9999"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    },\n    {\n      "selector": "#gl-canvas",\n      "firstSeenMs": 3407,\n      "lastSeenMs": 5701,\n      "exitMs": null,\n      "markupTruncated": false,\n      "markupSampleMs": 4305,\n      "markupSamples": 3,\n      "markupDirty": false,\n      "rawOverlayIndex": 1,\n      "markupLength": 96,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "50"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    },\n    {\n      "selector": "div.parallax-field",\n      "firstSeenMs": 3407,\n      "lastSeenMs": 5701,\n      "exitMs": null,\n      "markupTruncated": false,\n      "markupSampleMs": 4305,\n      "markupSamples": 3,\n      "markupDirty": false,\n      "rawOverlayIndex": 2,\n      "markupLength": 3072,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "auto"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    },\n    {\n      "selector": "div.hero-text",\n      "firstSeenMs": 3407,\n      "lastSeenMs": 5701,\n      "exitMs": null,\n      "markupTruncated": false,\n      "markupSampleMs": 4305,\n      "markupSamples": 3,\n      "markupDirty": false,\n      "rawOverlayIndex": 3,\n      "markupLength": 4271,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "auto"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    }\n  ]\n}', '../../impl-recon/demo-impl/load-lifecycle-summary.json': '{\n  "schemaVersion": 1,\n  "observedUntilMs": 3552,\n  "scanLimited": false,\n  "hasTransientOverlay": true,\n  "summarySchemaVersion": 1,\n  "status": "captured",\n  "rawArtifact": "/tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/impl-recon/pragadheesh-impl/load-lifecycle.json",\n  "overlayCount": 4,\n  "overlaysTruncated": false,\n  "limits": {\n    "overlays": 24,\n    "stringCharacters": 512\n  },\n  "overlays": [\n    {\n      "selector": "#preloader",\n      "firstSeenMs": 315,\n      "lastSeenMs": 1701,\n      "exitMs": 1803,\n      "markupTruncated": false,\n      "markupSampleMs": 1302,\n      "markupSamples": 3,\n      "markupDirty": false,\n      "rawOverlayIndex": 0,\n      "markupLength": 325,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "9999"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    },\n    {\n      "selector": "#gl-canvas",\n      "firstSeenMs": 1301,\n      "lastSeenMs": 3552,\n      "exitMs": null,\n      "markupTruncated": false,\n      "markupSampleMs": 1903,\n      "markupSamples": 3,\n      "markupDirty": false,\n      "rawOverlayIndex": 1,\n      "markupLength": 96,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "50"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    },\n    {\n      "selector": "div.parallax-field",\n      "firstSeenMs": 1301,\n      "lastSeenMs": 3552,\n      "exitMs": null,\n      "markupTruncated": false,\n      "markupSampleMs": 1903,\n      "markupSamples": 3,\n      "markupDirty": false,\n      "rawOverlayIndex": 2,\n      "markupLength": 2628,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "auto"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    },\n    {\n      "selector": "div.hero-text",\n      "firstSeenMs": 1301,\n      "lastSeenMs": 3552,\n      "exitMs": null,\n      "markupTruncated": false,\n      "markupSampleMs": 1903,\n      "markupSamples": 3,\n      "markupDirty": false,\n      "rawOverlayIndex": 3,\n      "markupLength": 4402,\n      "initialStyle": {\n        "opacity": "1",\n        "transform": "none",\n        "zIndex": "auto"\n      },\n      "bbox": {\n        "x": 0,\n        "y": 0,\n        "width": 1440,\n        "height": 900\n      }\n    }\n  ]\n}', 'transitions/video-motion/splash/result.txt': 'Transition Compare Results\n==========================\nOriginal: https://www.spragadheeshraj.com\nImplementation: http://127.0.0.1:4185\nAction: splash\nTotal frames: 341\nPass: 106\nFail: 205\nVerdict: FAIL\nSelf-calibration usable: n/a\nThreshold: 0.90\nSplash mask selectors: none\nSplash mask scope: full-frame\n\n| f-000085 | 0.895823 | ❌ |\n| f-000086 | 0.894269 | ❌ |\n| f-000087 | 0.890235 | ❌ |\n| f-000088 | 0.882657 | ❌ |\n| f-000089 | 0.875998 | ❌ |\n| f-000090 | 0.883635 | ❌ |\n| f-000091 | 0.882643 | ❌ |\n| f-000092 | 0.876132 | ❌ |\n| f-000093 | 0.870189 | ❌ |\n| f-000094 | 0.871862 | ❌ |\n| f-000095 | 0.856291 | ❌ |\n| f-000096 | 0.854539 | ❌ |\n| f-000097 | 0.831991 | ❌ |\n| f-000098 | 0.831433 | ❌ |\n| f-000099 | 0.798916 | ❌ |\n| f-000100 | 0.798779 | ❌ |\n| f-000101 | 0.787529 | ❌ |\n| f-000102 | 0.787529 | ❌ |\n| f-000103 | 0.777393 | ❌ |\n| f-000104 | 0.777393 | ❌ |\n| f-000105 | 0.765722 | ❌ |\n| f-000106 | 0.765555 | ❌ |\n| f-000107 | 0.759575 | ❌ |\n| f-000108 | 0.759445 | ❌ |\n| f-000109 | 0.754558 | ❌ |\n| f-000110 | 0.754050 | ❌ |\n| f-000111 | 0.741234 | ❌ |\n| f-000112 | 0.741234 | ❌ |\n| f-000113 | 0.725270 | ❌ |\n| f-000114 | 0.722351 | ❌ |\n| f-000115 | 0.692249 | ❌ |\n| f-000116 | 0.686229 | ❌ |\n| f-000117 | 0.671437 | ❌ |\n| f-000118 | 0.667556 | ❌ |\n| f-000119 | 0.655776 | ❌ |\n| f-000120 | 0.650595 | ❌ |\n| f-000121 | 0.640018 | ❌ |\n| f-000122 | 0.629533 | ❌ |\n| f-000123 | 0.622903 | ❌ |\n| f-000124 | 0.621952 | ❌ |\n| f-000125 | 0.617618 | ❌ |\n| f-000126 | 0.616625 | ❌ |\n| f-000127 | 0.612962 | ❌ |\n| f-000128 | 0.611737 | ❌ |\n| f-000129 | 0.608731 | ❌ |\n| f-000130 | 0.600721 | ❌ |\n| f-000131 | 0.599723 | ❌ |\n| f-000132 | 0.599658 | ❌ |\n| f-000133 | 0.597712 | ❌ |\n| f-000134 | 0.597151 | ❌ |\n| f-000135 | 0.596151 | ❌ |\n| f-000136 | 0.595690 | ❌ |\n| f-000137 | 0.593908 | ❌ |\n| f-000138 | 0.593908 | ❌ |\n| f-000139 | 0.592704 | ❌ |\n| f-000140 | 0.592201 | ❌ |\n| f-000141 | 0.591788 | ❌ |\n| f-000142 | 0.591530 | ❌ |\n| f-000143 | 0.590608 | ❌ |\n| f-000144 | 0.590413 | ❌ |\n| f-000145 | 0.589062 | ❌ |\n| f-000146 | 0.587540 | ❌ |\n| f-000147 | 0.587512 | ❌ |\n| f-000148 | 0.585379 | ❌ |\n| f-000149 | 0.584795 | ❌ |\n| f-000150 | 0.584881 | ❌ |\n| f-000151 | 0.584972 | ❌ |\n| f-000152 | 0.584205 | ❌ |\n| f-000153 | 0.584289 | ❌ |\n| f-000154 | 0.584384 | ❌ |\n| f-000155 | 0.584461 | ❌ |\n| f-000156 | 0.584346 | ❌ |\n| f-000157 | 0.583997 | ❌ |\n| f-000158 | 0.582615 | ❌ |\n| f-000159 | 0.582021 | ❌ |\n| f-000160 | 0.581502 | ❌ |\n| f-000161 | 0.581335 | ❌ |\n| f-000162 | 0.581217 | ❌ |\n| f-000163 | 0.581417 | ❌ |\n| f-000164 | 0.581408 | ❌ |\n| f-000165 | 0.581168 | ❌ |\n| f-000166 | 0.579828 | ❌ |\n| f-000167 | 0.575428 | ❌ |\n| f-000168 | 0.573652 | ❌ |\n| f-000169 | 0.569817 | ❌ |\n| f-000170 | 0.560927 | ❌ |\n| f-000171 | 0.565940 | ❌ |\n| f-000172 | 0.567864 | ❌ |\n| f-000173 | 0.573701 | ❌ |\n| f-000174 | 0.578417 | ❌ |\n| f-000175 | 0.583886 | ❌ |\n| f-000176 | 0.587683 | ❌ |\n| f-000177 | 0.590645 | ❌ |\n| f-000178 | 0.591924 | ❌ |\n| f-000179 | 0.594752 | ❌ |\n| f-000180 | 0.595670 | ❌ |\n| f-000181 | 0.588391 | ❌ |\n| f-000182 | 0.589586 | ❌ |\n| f-000183 | 0.591714 | ❌ |\n| f-000184 | 0.591468 | ❌ |\n| f-000185 | 0.591908 | ❌ |\n| f-000186 | 0.592808 | ❌ |\n| f-000187 | 0.593904 | ❌ |\n| f-000188 | 0.594606 | ❌ |\n| f-000189 | 0.595795 | ❌ |\n| f-000190 | 0.596053 | ❌ |\n| f-000191 | 0.595960 | ❌ |\n| f-000192 | 0.597367 | ❌ |\n| f-000193 | 0.599050 | ❌ |\n| f-000194 | 0.600783 | ❌ |\n| f-000195 | 0.601719 | ❌ |\n| f-000196 | 0.601308 | ❌ |\n| f-000197 | 0.602332 | ❌ |\n| f-000198 | 0.604601 | ❌ |\n| f-000199 | 0.606307 | ❌ |\n| f-000200 | 0.607925 | ❌ |\n| f-000201 | 0.610193 | ❌ |\n| f-000202 | 0.612479 | ❌ |\n| f-000203 | 0.614413 | ❌ |\n| f-000204 | 0.620083 | ❌ |\n| f-000205 | 0.621630 | ❌ |\n| f-000206 | 0.623662 | ❌ |\n| f-000207 | 0.626324 | ❌ |\n| f-000208 | 0.629156 | ❌ |\n| f-000209 | 0.632009 | ❌ |\n| f-000210 | 0.636497 | ❌ |\n| f-000211 | 0.641657 | ❌ |\n| f-000212 | 0.645510 | ❌ |\n| f-000213 | 0.648409 | ❌ |\n| f-000214 | 0.654438 | ❌ |\n| f-000215 | 0.656654 | ❌ |\n| f-000216 | 0.659546 | ❌ |\n| f-000217 | 0.666015 | ❌ |\n| f-000218 | 0.668918 | ❌ |\n| f-000219 | 0.672794 | ❌ |\n| f-000220 | 0.675916 | ❌ |\n| f-000221 | 0.679412 | ❌ |\n| f-000222 | 0.683375 | ❌ |\n| f-000223 | 0.687005 | ❌ |\n| f-000224 | 0.693108 | ❌ |\n| f-000225 | 0.695713 | ❌ |\n| f-000226 | 0.699331 | ❌ |\n| f-000227 | 0.702801 | ❌ |\n| f-000228 | 0.706742 | ❌ |\n| f-000229 | 0.710417 | ❌ |\n| f-000230 | 0.714201 | ❌ |\n| f-000231 | 0.717451 | ❌ |\n| f-000232 | 0.721040 | ❌ |\n| f-000233 | 0.725021 | ❌ |\n| f-000234 | 0.731226 | ❌ |\n| f-000235 | 0.733912 | ❌ |\n| f-000236 | 0.737168 | ❌ |\n| f-000237 | 0.740848 | ❌ |\n| f-000238 | 0.744892 | ❌ |\n| f-000239 | 0.748619 | ❌ |\n| f-000240 | 0.747662 | ❌ |\n| f-000241 | 0.750666 | ❌ |\n| f-000242 | 0.754056 | ❌ |\n| f-000243 | 0.757441 | ❌ |\n| f-000244 | 0.764190 | ❌ |\n| f-000245 | 0.766361 | ❌ |\n| f-000246 | 0.769701 | ❌ |\n| f-000247 | 0.773837 | ❌ |\n| f-000248 | 0.777563 | ❌ |\n| f-000249 | 0.781072 | ❌ |\n| f-000250 | 0.785288 | ❌ |\n| f-000251 | 0.790072 | ❌ |\n| f-000252 | 0.794530 | ❌ |\n| f-000253 | 0.798544 | ❌ |\n| f-000254 | 0.804165 | ❌ |\n| f-000255 | 0.808265 | ❌ |\n| f-000256 | 0.812259 | ❌ |\n| f-000257 | 0.825675 | ❌ |\n| f-000258 | 0.827716 | ❌ |\n| f-000259 | 0.829765 | ❌ |\n| f-000260 | 0.832530 | ❌ |\n| f-000261 | 0.835301 | ❌ |\n| f-000262 | 0.838416 | ❌ |\n| f-000263 | 0.841573 | ❌ |\n| f-000264 | 0.844624 | ❌ |\n| f-000265 | 0.846988 | ❌ |\n| f-000266 | 0.849486 | ❌ |\n| f-000267 | 0.852519 | ❌ |\n| f-000268 | 0.855294 | ❌ |\n| f-000269 | 0.857648 | ❌ |\n| f-000270 | 0.860391 | ❌ |\n| f-000271 | 0.863051 | ❌ |\n| f-000272 | 0.865082 | ❌ |\n| f-000273 | 0.867475 | ❌ |\n| f-000274 | 0.871107 | ❌ |\n| f-000275 | 0.872618 | ❌ |\n| f-000276 | 0.874920 | ❌ |\n| f-000277 | 0.876429 | ❌ |\n| f-000278 | 0.878106 | ❌ |\n| f-000279 | 0.879862 | ❌ |\n| f-000280 | 0.881249 | ❌ |\n| f-000281 | 0.882425 | ❌ |\n| f-000282 | 0.883637 | ❌ |\n| f-000283 | 0.885223 | ❌ |\n| f-000284 | 0.887104 | ❌ |\n| f-000285 | 0.888647 | ❌ |\n| f-000286 | 0.890523 | ❌ |\n| f-000287 | 0.892876 | ❌ |\n| f-000288 | 0.895718 | ❌ |\n| f-000289 | 0.898630 | ❌ |\n', 'transitions/video-motion/splash/splash-navigation-ref.txt': '"{\\"readyState\\":\\"complete\\",\\"nowMs\\":9712.600000023842,\\"navigation\\":{\\"type\\":\\"navigate\\",\\"domContentLoadedEndMs\\":2776.899999976158,\\"loadEventEndMs\\":3825.5,\\"responseEndMs\\":1787},\\"scope\\":\\"navigation timing only; recording-frame anchor not established\\"}"\n', 'transitions/video-motion/splash/splash-navigation-impl.txt': '"{\\"readyState\\":\\"complete\\",\\"nowMs\\":6283.299999952316,\\"navigation\\":{\\"type\\":\\"navigate\\",\\"domContentLoadedEndMs\\":257.7999999523163,\\"loadEventEndMs\\":258.2999999523163,\\"responseEndMs\\":2.399999976158142},\\"scope\\":\\"navigation timing only; recording-frame anchor not established\\"}"\n', 'transitions/video-motion/splash/checker-limit.json': '{\n  "reason": "load-latency-driven",\n  "receipt": {\n    "overlaySequence": [\n      "#preloader",\n      "#gl-canvas",\n      "div.parallax-field",\n      "div.hero-text"\n    ],\n    "splashOverlay": "#preloader",\n    "exitMs": {\n      "ref": 4305.0,\n      "impl": 1803.0\n    },\n    "loadEventEndMs": {\n      "ref": 3825.5,\n      "impl": 258.2999999523163\n    },\n    "failingFrames": {\n      "count": 205,\n      "spanMs": 3416.7,\n      "minSsim": 0.560927\n    },\n    "settledTailFrames": 146,\n    "arcFrames": 311\n  },\n  "row": "splash",\n  "boundFile": "result.txt",\n  "boundSha256": "c0a725d5b567920ff60f6c018a7c459274deecf16bc3e84711d076b0bc947a20"\n}\n', 'transitions/video-motion-result.txt': '# video-motion-compare\n# generated: 2026-10-12T23:08:29Z\n# signals: scrollScrub=true splash=true ioCandidate=false waapiCandidate=true\n\n## pre-filter: settled-position trajectory probe\n\nref scroll-range: 6321px  impl scroll-range: 6321px\nWrote /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/trajectory-result.txt\n✓ Browser closed\n✓ Browser closed\n✓ trajectory pre-filter passed\n\n## Splash / intro (splash)\n\nPrevious invocation evidence: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/attempts/prior-9xz3xunp\n\x1b[1m═══ Transition Compare ═══\x1b[0m\nOriginal: https://www.spragadheeshraj.com\nImplementation: http://127.0.0.1:4185\nAction: splash\nDuration: 5s, FPS: 60, SSIM threshold: 0.90\n\n\x1b[1m▸ Recording original...\x1b[0m\n✓ \n✓ Done\n✓ Recording started: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/ref-video/raw.webm (60 fps)\n✓ Pragadheesh Raj\n✓ Recording saved to /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/ref-video/raw.webm (60 fps)\n✓ Browser closed\n  ✓ Original recorded\n\x1b[1m▸ Recording implementation...\x1b[0m\n✓ \n✓ Done\n✓ Recording started: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/impl-video/raw.webm (60 fps)\n✓ Pragadheesh Raj\n✓ Recording saved to /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/impl-video/raw.webm (60 fps)\n✓ Browser closed\n  ✓ Implementation recorded\n\x1b[1m▸ Extracting frames at 60fps...\x1b[0m\n  Ref frames: 561, Impl frames: 341, Comparing: 341\n\x1b[1m▸ Analyzing transition timing...\x1b[0m\n  Original: 257 change points detected (changed-pixel threshold: 5000)\n    First change: f-000125.png:changed=1284020\n    Last change: f-000560.png:changed=6195\n    Timing cluster: ignored 8 late isolated change point(s) after a 30-frame settled gap\n  Implementation: 140 change points detected (changed-pixel threshold: 5000)\n    First change: f-000031.png:changed=1296000\n    Last change: f-000340.png:changed=5256\n\x1b[1m▸ Running SSIM comparison (threshold=0.90)...\x1b[0m\n  First-change alignment: ref offset +124, impl offset +30, comparing 311 aligned frames\n  note: first-change offset delta 94 frames (load-latency lead-in; informational)\n  looping video on both sides — arc bounded symmetrically per side (budget 310 frames from each first-change)\n  arc timing: ref 310 frames, impl 309 frames, delta 1 (max 18)\n\x1b[1m▸ Splash strict comparison pending calibration (arc=within-static-bound, ssimSubthresholdRows=205) — recording a live refcal baseline...\x1b[0m\n✓ \n✓ Done\n✓ Recording started: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/refcal-video/raw.webm (60 fps)\n✓ Pragadheesh Raj\n✓ Recording saved to /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/refcal-video/raw.webm (60 fps)\n✓ Browser closed\n  Refcal (calibration): 258 change points detected (changed-pixel threshold: 5000)\n    First change: f-000073.png:changed=1284030\n    Last change: f-000486.png:changed=5207\n\x1b[0;31m  ✗ impl SSIM distribution materially worse than ref-vs-ref (or baseline not phase-noisy) — strict FAIL stands\x1b[0m\n    engaged=True\n    p50 impl 0.8549 vs ref 0.9694 (-0.050 margin) -> WORSE [structural]\n    p75 impl 0.9263 vs ref 0.9825 (-0.020 margin) -> WORSE [near-match fraction]\n    evidence (NOT gated — phase-lottery tail): failRate impl 0.595 vs ref 0.145; p10 impl 0.5999 vs ref 0.8685; minSsim impl 0.5639 vs ref 0.8011\n    Implementation diverges from stable ref-vs-ref baseline (median 0.969) but impl matches neither reference (best median 0.855); cause unresolved, no automatic retry\n\n\x1b[1m═══ Results ═══\x1b[0m\nTotal frames compared: 311\nPass: \x1b[0;32m106\x1b[0m, Fail: \x1b[0;31m205\x1b[0m\n\n| Frame | SSIM | Status |\n|-------|------|--------|\n| f-000085 | 0.895823 | ❌ |\n| f-000086 | 0.894269 | ❌ |\n| f-000087 | 0.890235 | ❌ |\n| f-000088 | 0.882657 | ❌ |\n| f-000089 | 0.875998 | ❌ |\n| f-000090 | 0.883635 | ❌ |\n| f-000091 | 0.882643 | ❌ |\n| f-000092 | 0.876132 | ❌ |\n| f-000093 | 0.870189 | ❌ |\n| f-000094 | 0.871862 | ❌ |\n| frame-output | 195 additional frame rows omitted from stdout; see result.txt | INFO |\n\nDiff images saved to: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/diff-frames/\n\x1b[0;33mInvestigate FAIL frames by reading diff images.\x1b[0m\n\x1b[0;31m205 FAIL\x1b[0m — transition differs from original\n✓ Browser closed\n✓ Browser closed\n✓ Browser closed\n❌ Splash / intro divergence — inspect /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/diff-frames/\nchecker-limit receipt: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/splash/checker-limit.json\n\n## Scroll-driven motion (scroll)\n\nPrevious invocation evidence: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/video-motion/scroll/attempts/prior-vgrrf3m5\n\x1b[1m═══ Transition Compare ═══\x1b[0m\nOriginal: https://www.spragadheeshraj.com\nImplementation: http://127.0.0.1:4185\nAction: scroll\nDuration: 5s, FPS: 60, SSIM threshold: 0.90\n\n\x1b[1m▸ Capturing position-aligned scroll samples (N=25, settle=0.45s)...\x1b[0m\n✓ Browser closed\n  ✓ Original positions captured\n✓ Browser closed\n  ✓ Implementation positions captured\n\x1b[1m▸ Comparing position-aligned frames (threshold=0.90)...\x1b[0m\nTotal positions compared: 25\nPass: 25, Fail: 0\n\x1b[0;32mALL PASS\x1b[0m — scroll-position states match original\n✓ Browser closed\n✓ Browser closed\n✓ Browser closed\n✅ Scroll-driven motion clean\n\n\n❌ 1/2 mode(s) diverged — tighten easing / threshold params\n# video-motion-compare: COMPLETE\n'}

def test_archived_pragadheesh_splash_receipt_recomputes_exactly(tmp_path: Path) -> None:
    ref = tmp_path / "tmp/ref/demo"
    for name, text in _PRAGADHEESH_SPLASH_FILES.items():
        path = ref / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    limit = motion_receipts.read_receipt(ref / "transitions/video-motion/splash", cl.REASON_LOAD_LATENCY)
    assert limit is not None
    assert limit["receipt"]["failingFrames"]["count"] == 205
