"""Protected hover obligations cannot disappear behind a reduced fallback plan."""

import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/visual-debug/scripts/hover-state-compare.sh"


def test_scheduler_snapshots_every_protected_selector(tmp_path: Path) -> None:
    (tmp_path / "transition-spec.json").write_text(
        json.dumps(
            {
                "transitions": [
                    {"id": "Data", "trigger": "hover", "target": "#data"},
                    {"id": "Design", "trigger": "hover", "target": "#design"},
                ],
            }
        )
    )
    (tmp_path / "targets.txt").write_text("Data\tspec-hover\t#data\n")
    source = SCRIPT.read_text()
    block = (
        'python3 - "$TARGETS_FILE" "$MAX_HOVER_TARGETS"'
        + source.split('python3 - "$TARGETS_FILE" "$MAX_HOVER_TARGETS"', 1)[1].split(
            '\nmv "$CAPPED_TARGETS"', 1
        )[0]
    )
    declared = tmp_path / "declared.json"
    result = subprocess.run(
        ["bash", "-c", block],
        env={
            **os.environ,
            "TARGETS_FILE": str(tmp_path / "targets.txt"),
            "MAX_HOVER_TARGETS": "1",
            "REF_DIR": str(tmp_path),
            "RESULT": str(tmp_path / "result.txt"),
            "DECLARED_HOVER_FILE": str(declared),
            "CAPPED_TARGETS": str(tmp_path / "capped.txt"),
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert {row[2] for row in json.loads(declared.read_text())} == {"#data", "#design"}


def test_scheduler_accepts_documented_selector_key(tmp_path: Path) -> None:
    # recon-routing.md documents authored spec rows with "selector"; hover rows
    # written that way must stay protected obligations, not vanish silently.
    (tmp_path / "transition-spec.json").write_text(
        json.dumps({"transitions": [{"id": "View", "trigger": "hover", "selector": "nav a.view"}]})
    )
    (tmp_path / "targets.txt").write_text("")
    source = SCRIPT.read_text()
    block = (
        'python3 - "$TARGETS_FILE" "$MAX_HOVER_TARGETS"'
        + source.split('python3 - "$TARGETS_FILE" "$MAX_HOVER_TARGETS"', 1)[1].split(
            '\nmv "$CAPPED_TARGETS"', 1
        )[0]
    )
    declared = tmp_path / "declared.json"
    result = subprocess.run(
        ["bash", "-c", block],
        env={
            **os.environ,
            "TARGETS_FILE": str(tmp_path / "targets.txt"),
            "MAX_HOVER_TARGETS": "1",
            "REF_DIR": str(tmp_path),
            "RESULT": str(tmp_path / "result.txt"),
            "DECLARED_HOVER_FILE": str(declared),
            "CAPPED_TARGETS": str(tmp_path / "capped.txt"),
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(declared.read_text()) == [["View", "spec-hover", "nav a.view"]]
    assert "nav a.view" in (tmp_path / "capped.txt").read_text()


@pytest.mark.parametrize(
    ("measured", "known_skip", "fallback", "runtime_scanned", "expected"),
    [
        (["#data"], False, False, True, 2),
        (["#data", "#design"], False, False, True, 0),
        (["#data"], True, False, True, 0),
        (["#data"], False, True, True, 0),
        (["#data"], False, True, False, 2),
    ],
)
def test_per_selector_accounting(
    tmp_path: Path,
    measured: list[str],
    known_skip: bool,
    fallback: bool,
    runtime_scanned: bool,
    expected: int,
) -> None:
    (tmp_path / "declared.json").write_text(
        json.dumps(
            [
                ["Data", "spec-hover", "#data"],
                ["Design", "spec-hover", "#design"],
            ]
        )
    )
    (tmp_path / "measured.txt").write_text("\n".join(measured))
    (tmp_path / "result.txt").write_text(
        "## #design (spec-hover) — known-skip: documented mount condition\n" if known_skip else ""
    )
    # A reduced plan containing only Data must not erase the Design obligation.
    (tmp_path / "plan.json").write_text(
        json.dumps(
            [
                {"id": "Design", "selectors": ["#design"]}
                if fallback
                else {"id": "Data", "selectors": ["#data"]},
            ]
        )
    )
    (tmp_path / "hover-fallback.json").write_text(
        json.dumps(
            {
                "runtimeScanned": runtime_scanned,
                "entries": [{"id": "Design", "status": "verified"}],
            }
        )
    )
    source = SCRIPT.read_text()
    block = source.split("DECLARED_COVERAGE_STATUS=0", 1)[1].split("\n{\n", 1)[0]
    exit_block = source.split('if [ "$DECLARED_COVERAGE_STATUS" -ne 0 ]; then\n  exit 2', 1)[1]
    body = (
        "DECLARED_COVERAGE_STATUS=0"
        + block
        + ('\nif [ "$DECLARED_COVERAGE_STATUS" -ne 0 ]; then\n  exit 2' + exit_block)
    )
    result = subprocess.run(
        ["bash", "-c", body],
        env={
            **os.environ,
            "DECLARED_HOVER_FILE": str(tmp_path / "declared.json"),
            "MEASURED_SEL_FILE": str(tmp_path / "measured.txt"),
            "RESULT": str(tmp_path / "result.txt"),
            "PLAN_FILE": str(tmp_path / "plan.json"),
            "REF_DIR": str(tmp_path),
            "FALLBACK_RAN": "1" if fallback else "0",
            "FALLBACK_FAILED": "0",
            "FAIL_COUNT": "0",
            "UNMEASURABLE_COUNT": "0",
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == expected, result.stderr
    report = (tmp_path / "result.txt").read_text()
    assert ("INCOMPLETE" in report) == (expected == 2)
    if expected == 2:
        assert "#design" in report


def test_missing_obligation_takes_precedence_over_measured_divergence(tmp_path: Path) -> None:
    # Exit2 explicitly marks incomplete scope instead of presenting a complete
    # scope merely because a different target already has a measured failure.
    source = SCRIPT.read_text()
    exit_block = source.split('if [ "$DECLARED_COVERAGE_STATUS" -ne 0 ]; then\n  exit 2', 1)[1]
    result = subprocess.run(
        ["bash", "-c", 'if [ "$DECLARED_COVERAGE_STATUS" -ne 0 ]; then\n  exit 2' + exit_block],
        env={
            **os.environ,
            "DECLARED_COVERAGE_STATUS": "2",
            "FALLBACK_FAILED": "0",
            "FAIL_COUNT": "1",
            "UNMEASURABLE_COUNT": "0",
        },
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2


@pytest.mark.parametrize("declared", [False, True])
def test_hidden_ref_target_is_speculative_only_without_declared_obligation(tmp_path: Path, declared: bool) -> None:
    """Ref-only dev UI is recorded hidden; authored behavior stays measurable."""
    targets = tmp_path / "targets.txt"
    targets.write_text("Developer controls\tsynth-hover-css\t#tests-drawer\n")
    declared_file = tmp_path / "declared.json"
    declared_file.write_text(json.dumps([["Dev", "spec-hover", "#tests-drawer"]] if declared else []))
    source = SCRIPT.read_text()
    start = '  python3 - "$TARGETS_FILE" "$REF_PRESENT" "$IMPL_PRESENT"'
    block = start + source.split(start, 1)[1].split("\n  while IFS=", 1)[0]
    result_path = tmp_path / "result.txt"
    output_path = tmp_path / "kept.txt"
    proc = subprocess.run(
        ["bash", "-c", block],
        env={**os.environ, "TARGETS_FILE": str(targets),
             "REF_PRESENT": json.dumps({"#tests-drawer": "hidden"}),
             "IMPL_PRESENT": json.dumps({"#tests-drawer": False}),
             "RESULT": str(result_path), "VP_LABEL": "1440x900",
             "DECLARED_HOVER_FILE": str(declared_file), "VP_TARGETS": str(output_path)},
        capture_output=True, text=True, timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    assert ("#tests-drawer" in output_path.read_text()) is declared
    assert ("hidden speculative target on ref" in result_path.read_text()) is not declared
