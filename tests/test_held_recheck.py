"""A failed slice is photographed again on a held clock to name its cause. That never changes its verdict."""
from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from ui_clone.fast import checker_limits, held, held_recheck, qa

DIFFERS = {"status": "attribution-unverified", "reason": "paired visible image state differs"}
SAME = {"status": "observed-state-equal"}


def _picture(path: Path, left: int) -> str:
    image = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(image).rectangle((left, 40, left + 150, 250), fill="navy")
    image.save(path)
    return str(path)


def _row(offset: int = 0, **changes: Any) -> dict[str, Any]:
    return {"offset": offset, "pass": False, "domPass": False, "diffFraction": 0.3, "ssim": 0.697, "refPath": "live-ref.png", "implPath": "live-impl.png",
            "selfCalibration": {"pass": True, "ssim": 1.0, "diffFraction": 0.0}, "imagePhase": DIFFERS, **changes}


def _recheck(monkeypatch: pytest.MonkeyPatch, folder: Path, rows: list[dict[str, Any]], lefts: dict[str, int],
             seeded: dict[str, int] | None = None, random_calls: int = 0) -> dict[str, Any] | None:
    def capture(_ref: str, _impl: str, _width: int, offsets: list[int], out: Path, same_random: bool) -> dict[int, dict[str, Any]]:
        out.mkdir()
        shown = seeded if same_random and seeded else lefts
        found = {}
        for offset in offsets:
            visits = {name: {"file": _picture(out / f"{name}-{offset}.png", left), "films": [], "fontsReady": True, "imagesReady": True, "reached": offset,
                             "randomCalls": random_calls} for name, left in shown.items()}
            found[offset] = {**held.explain(visits, False, offset), "visits": visits}
        return found
    monkeypatch.setattr(held_recheck, "_capture", capture)
    return held_recheck.recheck(rows, ref_url="https://ref", impl_url="http://impl", width=1440, slice_dir=folder,
                                slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, compare_slice=qa.compare_slice)


def test_random_sizes_match_only_when_the_clone_follows_the_same_numbers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    drawn = {"ref-1": 20, "ref-2": 90, "impl-1": 60, "impl-2": 150}
    for index, (seeded, calls, matches) in enumerate([(EQUAL, 8, True), ({**EQUAL, "impl-1": 200, "impl-2": 200}, 8, False), (EQUAL, 0, False)]):
        folder = tmp_path / str(index)
        folder.mkdir()
        row = _row()
        done = _recheck(monkeypatch, folder, [row], drawn, seeded, calls)
        assert done is not None and done["matched"] == ([0] if matches else [])
        assert row["pass"] is False
        assert row["heldRecheck"]["sameRandom"] is (calls > 0)


EQUAL = dict.fromkeys(held.VISITS, 20)


def test_a_match_on_a_held_clock_is_a_diagnosis_and_changes_no_verdict(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # A static picture and a carousel in another order match at one moment too.
    row = _row(rendered={"pass": False, "ssim": 0.5, "imagePhase": DIFFERS})
    before = copy.deepcopy(row)
    assert _recheck(monkeypatch, tmp_path, [row], EQUAL) == {"offsets": [0], "matched": [0], "diagnosticOnly": True}
    receipt = row.pop("heldRecheck")
    assert row == before
    assert (receipt["matches"], receipt["diagnosticOnly"], receipt["cause"]) == (True, True, "conditions")


@pytest.mark.parametrize("lefts", [
    {**EQUAL, "impl-1": 200, "impl-2": 200},  # The clone shows something else.
    {**EQUAL, "ref-2": 200},  # The reference does not repeat itself.
    {**EQUAL, "impl-2": 200},
    {**EQUAL, "impl-1": 23, "impl-2": 23},  # More than two visits to one page may differ.
])
def test_a_slice_that_still_differs_keeps_its_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, lefts: dict[str, int]) -> None:
    row = _row()
    assert _recheck(monkeypatch, tmp_path, [row], lefts) == {"offsets": [0], "matched": [], "diagnosticOnly": True}
    assert (row["pass"], row["ssim"], row["refPath"]) == (False, 0.697, "live-ref.png")
    assert row["heldRecheck"]["cause"] in {"clone", "clone-part", "not-held"} and row["heldRecheck"]["matches"] is False


@pytest.mark.parametrize("changes", [
    {"imagePhase": SAME}, {"pass": True}, {"reason": "screenshot capture failed"}, {"scrollTakenOver": {"at": 1}},
    {"frameUniformity": {"reason": "implementation-frame-uniform"}}, {"diffFraction": None}, {"status": "unmeasurable"},
    {"imagePhase": {"status": "attribution-unverified", "reason": "bounded image-state receipt truncated"}},
    {"videoPhaseSync": {"scriptedReelsNotPaired": "one page plays no film"}},
])
def test_other_failures_are_not_photographed_again(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, changes: dict[str, Any]) -> None:
    row = _row(**changes)
    before = copy.deepcopy(row)
    assert _recheck(monkeypatch, tmp_path, [row], EQUAL) is None and row == before


def test_it_can_be_turned_off_and_a_failed_capture_changes_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def broken(*_args: Any) -> dict[int, dict[str, Any]]:
        raise OSError("no browser")

    def run(capture: Callable[..., Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        monkeypatch.setattr(held_recheck, "_capture", capture)
        row = _row()
        return held_recheck.recheck([row], ref_url="r", impl_url="i", width=1440, slice_dir=tmp_path, slice_threshold=0.03, ssim_threshold=0.9,
                                    compare_slice=qa.compare_slice), row

    done, row = run(broken)
    assert done is not None and "no browser" in done["error"] and row == _row()
    monkeypatch.setenv(held_recheck.ENV, "0")
    assert run(broken)[0] is None


def test_two_equal_blank_pictures_prove_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    row = _row()
    assert _recheck(monkeypatch, tmp_path, [row], dict.fromkeys(held.VISITS, 500)) == {"offsets": [0], "matched": [], "diagnosticOnly": True}
    assert (row["pass"], row["ssim"]) == (False, 0.697) and "flat colour" in row["heldRecheck"]["problems"][0]


def test_an_old_report_that_passed_a_slice_on_a_held_clock_is_no_pass() -> None:
    row = {"offset": 0, "pass": True, "domPass": True, "ssim": 1.0, "diffFraction": 0.0, "effectiveSliceThreshold": 0.03, "effectiveSsimThreshold": 0.9}
    assert checker_limits.passing_slice_agrees(row, require_metrics=True)
    assert not checker_limits.passing_slice_agrees({**row, "gradedBy": "held-clock"}, require_metrics=True)
