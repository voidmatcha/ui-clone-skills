"""A reference that does not reproduce itself cannot attribute a divergence to the clone."""
from __future__ import annotations

import subprocess
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "scripts/verify/lib/frame-align.sh"
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/video-transition-compare.sh"


def _unusable(tmp_path: Path, values: list[float], threshold: str = "0.90") -> str:
    series = tmp_path / "self.txt"
    series.write_text("".join(f"{value}\n" for value in values))
    return subprocess.run(
        ["bash", "-c", f'source "{LIB}"; self_calibration_unusable "{series}" {threshold}'],
        capture_output=True, text=True, check=True, timeout=10,
    ).stdout.strip()


def test_irreproducible_reference_series_are_unusable(tmp_path: Path) -> None:
    # Shapes measured on penguin run8 hover attempts: every row below 0.90.
    assert _unusable(tmp_path, [0.27] * 283) == "1"
    assert _unusable(tmp_path, [0.65, 0.66, 0.71] * 90) == "1"


def test_reproducible_reference_series_stay_usable(tmp_path: Path) -> None:
    # Shapes measured on penguin run8 click attempts: 0-6% of rows below 0.90.
    assert _unusable(tmp_path, [0.98] * 230 + [0.5] * 15) == "0"
    assert _unusable(tmp_path, [0.99] * 239) == "0"


def test_majority_boundary_and_empty_series(tmp_path: Path) -> None:
    assert _unusable(tmp_path, [0.1, 0.1, 0.95, 0.95]) == "0"  # exactly half is not "most"
    assert _unusable(tmp_path, [0.1, 0.1, 0.1, 0.95]) == "1"
    assert _unusable(tmp_path, []) == "0"
    missing = subprocess.run(["bash", "-c", f'source "{LIB}"; self_calibration_unusable /nonexistent 0.9'],
                             capture_output=True, text=True, timeout=10)
    assert missing.stdout.strip() == "0"


def test_verdict_uses_the_rule_only_for_selector_self_calibration() -> None:
    source = SCRIPT.read_text()
    block = source[source.index("NOISE_BOUND_ONLY=0\nSELF_CAL_USABLE"):source.index('if [[ "$ACTION" == "splash" && -n "$SPLASH_MASK_SELECTORS" ]] \\\n    || [[ "$CAPTURE_RETRYABLE"')]
    assert 'SELF_CAL_ACTIVE:-0}" -eq 1 && "$ACTION" != "splash"' in block
    # Arc-timing failures (FAIL != LOOP_FAIL) must still be failures.
    assert '"$FAIL" -eq "$LOOP_FAIL"' in block
    assert "Self-calibration usable: $SELF_CAL_USABLE" in source


def test_verdict_block_marks_unusable_failures_noise_bound(tmp_path: Path) -> None:
    source = SCRIPT.read_text()
    block = source[source.index("NOISE_BOUND_ONLY=0\nSELF_CAL_USABLE"):source.index('if [[ "$ACTION" == "splash" && -n "$SPLASH_MASK_SELECTORS" ]] \\\n    || [[ "$CAPTURE_RETRYABLE"')]
    series = tmp_path / "self.txt"

    def run(values: list[float], fail: int, loop_fail: int, noise_frames: int) -> str:
        series.write_text("".join(f"{v}\n" for v in values))
        harness = (
            f'source "{LIB}"\nSELF_CAL_ACTIVE=1 ACTION=click SSIM_THRESHOLD=0.90\n'
            f'SELF_SSIM_SERIES="{series}" FAIL={fail} LOOP_FAIL={loop_fail} NOISE_BOUND_FRAMES={noise_frames}\n'
            f"{block}\necho \"$NOISE_BOUND_ONLY $SELF_CAL_USABLE\"\n"
        )
        return subprocess.run(["bash", "-c", harness], capture_output=True, text=True, timeout=10).stdout.strip()

    # 172 failures, only 89 within the margin, reference irreproducible -> noise-bound.
    assert run([0.13] * 283, 172, 172, 89) == "1 no"
    # Same counts against a reproducible reference stay a real divergence.
    assert run([0.98] * 283, 172, 172, 89) == "0 yes"
    # An arc-timing failure on top of loop failures is never absorbed.
    assert run([0.13] * 283, 173, 172, 89) == "0 no"


def test_unusable_calibration_cannot_rescue_a_pass(tmp_path: Path) -> None:
    source = SCRIPT.read_text()
    start = source.index("NOISE_BOUND_ONLY=0\nSELF_CAL_USABLE")
    end = source.index("{\n  printf", start)
    verdict = source[start:end]
    loop_start = source.index("  SELF_CAL_WIDENED_COUNT=0\n  for k in ")
    loop_end = source.index("  # A comparison that produced ZERO measurement rows", loop_start)
    frame_loop = source[loop_start:loop_end]
    ending = source[source.index('if [[ "$ACTION" == "splash" && -n "$SPLASH_MASK_SELECTORS" ]]; then', source.index('} > "$OUT_DIR/result.txt"')):]

    def run(self_scores: list[float], impl_scores: list[float], arc_rescued: int = 0) -> subprocess.CompletedProcess[str]:
        series = tmp_path / "self.txt"
        series.write_text("")
        out_dir = tmp_path / "out"
        (out_dir / "diff-frames").mkdir(parents=True, exist_ok=True)
        ref = tmp_path / "ref"
        impl = tmp_path / "impl"
        ref.mkdir(exist_ok=True)
        impl.mkdir(exist_ok=True)
        for k in range(1, len(impl_scores) + 1):
            (ref / f"f-{k:06d}.png").touch()
            (impl / f"f-{k:06d}.png").touch()
        impl_values = " ".join(str(value) for value in impl_scores)
        self_values = " ".join(str(value) for value in self_scores)
        harness = (
            f'source "{LIB}"\nSELF_CAL_ACTIVE=1 ACTION=hover SSIM_THRESHOLD=0.90 '
            f'SELF_SSIM_SERIES="{series}" OUT_DIR="{out_dir}" '
            f'COMPARE_REF_FRAMES="{ref}" COMPARE_IMPL_FRAMES="{impl}" '
            f'COMPARE_REFCAL_FRAMES="{tmp_path / "refcal"}"\n'
            'REF_OFF=0 IMPL_OFF=0 REFCAL_OFF=0 JITTER_FRAMES=0 '
            f'ALIGNED_COUNT={len(impl_scores)} '
            'TARGET_RAW_SERIES="" SPLASH_SERIES="" '
            'UI_CLONE_VMC_SELF_CALIBRATE_MARGIN=0.03 UI_CLONE_VMC_NOISE_BOUND_MARGIN=0.03\n'
            'PASS=0 FAIL=0 PIXEL_FAIL=0 LOOP_FAIL=0 NOISE_BOUND_FRAMES=0 '
            'SELF_CAL_RESCUED_COUNT=0 RESULTS="" '
            f'ARC_CAL_RESCUED={arc_rescued}\n'
            'SPLASH_MASK_SELECTORS="" CAPTURE_RETRYABLE=0 SPLASH_ARC_UNMEASURABLE=0 '
            'SPLASH_STRUCTURAL_ONLY=0 ORIG_URL=ref IMPL_URL=impl MIN_COUNT=3 RESULTS="" '
            'YELLOW="" NC="" GREEN="" RED=""\n'
            f'IMPL_VALUES=({impl_values}) SELF_VALUES=({self_values})\n'
            '_best_frame_ssim() { local n=$(( $3 - 1 )); '
            'if [[ "$2" == "$COMPARE_IMPL_FRAMES" ]]; then echo "${IMPL_VALUES[$n]}"; '
            'else echo "${SELF_VALUES[$n]}"; fi; }\n'
            f'{frame_loop}\n{verdict}\n'
            'echo "Verdict: $VERDICT_STATUS"\n'
            f'{ending}'
        )
        return subprocess.run(["bash", "-c", harness], capture_output=True, text=True, timeout=10)

    # zainab _nav-link shape: every implementation row needed calibration.
    rescued = run([0.155, 0.20, 0.232], [0.57, 0.68, 0.79])
    assert rescued.returncode == 2
    assert "Verdict: NOISE-BOUND" in rescued.stdout
    assert "ALL PASS" not in rescued.stdout

    # Calibration may be unusable while the implementation clears the static bar.
    static = run([0.155, 0.20, 0.232], [0.972, 0.985, 0.994])
    assert static.returncode == 0
    assert "Verdict: PASS" in static.stdout

    arc = run([0.155, 0.20, 0.232], [0.972, 0.985, 0.994], arc_rescued=1)
    assert arc.returncode == 2
    assert "Verdict: NOISE-BOUND" in arc.stdout

    usable = run([0.98, 0.98, 0.98], [0.92, 0.93, 0.94])
    assert usable.returncode == 0
    assert "Verdict: PASS" in usable.stdout
