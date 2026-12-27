"""Regression: hover-state-compare's default-mode (recon-only) bootstrap path.

Default-mode ref dirs (produced by `ui_clone.fast recon`, no strict pipeline)
never produce regions.json, verification-plan.json, hover-css-rules.json,
hover-candidates.json, or states/hover/manifest.json — all of those are
strict-pipeline-only artifacts. Before this fix, hover-state-compare.sh's
`if [ ! -f "$REGIONS" ]` guard fired unconditionally in that situation and the
script exited 0 with "hover-state compare skipped" WITHOUT ever attempting to
discover real hover behavior on the reference — a silent unverified-hover
pass on exactly the ref dirs final-qa.md runs this script against.

hover-state-compare.sh now, in that situation, shells out to
scripts/extract/extract-hover-css-rules.sh (a standalone, already-decoupled
extractor that queries the live reference URL) to bootstrap
hover-css-rules.json before falling through to the existing target-resolution
pass, and no longer exits early just because regions.json is missing.

This test extracts the bootstrap conditional as an isolated bash snippet (the
same technique tests/gates/test_hover_state_skips.py uses for this script's
python heredocs) and runs it against a stub extract-hover-css-rules.sh, so it
exercises the real gating logic without needing agent-browser or a live page.
"""

from __future__ import annotations

import base64
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "hover-state-compare.sh"


def test_css_hover_activation_preserves_escaped_variant_colons(tmp_path: Path) -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    start = body.index("    jq -r '(if type==\"array\" then . else (.rules // []) end)")
    end_marker = '"$HOVER_CSS" 2>/dev/null >> "$TARGETS_FILE" || true'
    block = body[start:body.index(end_marker, start) + len(end_marker)]
    css = tmp_path / "hover-css-rules.json"
    targets = tmp_path / "targets.tsv"
    css.write_text(json.dumps({"rules": [
        {"selector": r".hover\:border-white\/60:hover"},
        {"selector": r".group:hover .group-hover\:opacity-100"},
        {"selector": ".custom-arrow:hover"},
        {"selector": ".button:is(:hover, :focus)", "activation": ".button"},
        {"selector": ".item:not(:hover)", "activation": ""},
    ]}), encoding="utf-8")

    proc = subprocess.run(
        ["bash", "-c", block],
        env={**os.environ, "HOVER_CSS": str(css), "TARGETS_FILE": str(targets)},
        capture_output=True, text=True, timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    assert [line.split("\t")[-1] for line in targets.read_text().splitlines()] == [
        r".hover\:border-white\/60", ".group", ".custom-arrow", ".button",
    ]


def _extract_bootstrap_block() -> str:
    code = SCRIPT.read_text(encoding="utf-8")
    anchor = "if [ ! -f \"$REGIONS\" ] && [ ! -f \"$HOVER_CSS\" ]"
    start = code.index(anchor)
    end = code.index("\nfi\n", start) + len("\nfi")
    return code[start:end]


def _write_stub_extractor(project_root: Path, marker: Path, *, mode: str = "ok") -> None:
    extract_dir = project_root / "scripts" / "extract"
    extract_dir.mkdir(parents=True, exist_ok=True)
    stub = extract_dir / "extract-hover-css-rules.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        f"echo \"called: session=$1 ref_dir=$2 url=$3\" > {marker}\n"
        + (
            "exit 7\n"
            if mode == "fail"
            else "exit 0\n"
            if mode == "missing"
            else "echo '{\"rules\": []}' > \"$2/hover-css-rules.json\"\n"
        ),
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)


def _run(
    tmp_path: Path, *, precreate: list[str], mode: str = "ok"
) -> tuple[int, Path, Path]:
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    for name in precreate:
        initial_artifact: dict[str, object] = (
            {"candidates": []} if name == "hover-candidates.json" else {}
        )
        (ref_dir / name).write_text(json.dumps(initial_artifact), encoding="utf-8")

    project_root = tmp_path / "project"
    marker = tmp_path / "bootstrap-called.txt"
    _write_stub_extractor(project_root, marker, mode=mode)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    browser_marker = tmp_path / "browser-close.txt"
    browser_stub = bin_dir / "agent-browser"
    browser_stub.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{browser_marker}"\n', encoding="utf-8"
    )
    browser_stub.chmod(browser_stub.stat().st_mode | stat.S_IEXEC)

    body = _extract_bootstrap_block()
    script = (
        "set -uo pipefail\n"
        f'REGIONS="{ref_dir}/regions.json"\n'
        f'HOVER_CSS="{ref_dir}/hover-css-rules.json"\n'
        f'HOVER_CAND="{ref_dir}/hover-candidates.json"\n'
        f'HOVER_MANIFEST="{ref_dir}/states/hover/manifest.json"\n'
        f'PROJECT_ROOT="{project_root}"\n'
        f'REF_DIR="{ref_dir}"\n'
        f'OUT_DIR="{ref_dir}"\n'
        f'RESULT="{ref_dir}/hover-result.txt"\n'
        'SESSION="test-session"\n'
        'ORIG_URL="https://example.test/"\n'
        + body
        + "\n"
    )
    proc = subprocess.run(
        ["bash", "-c", script],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    return proc.returncode, marker, ref_dir


def test_bootstrap_runs_when_no_hover_artifact_exists(tmp_path: Path) -> None:
    code, marker, ref_dir = _run(tmp_path, precreate=[])
    assert code == 0
    assert marker.exists(), "extract-hover-css-rules.sh stub was never invoked"
    assert "url=https://example.test/" in marker.read_text(encoding="utf-8")
    assert (ref_dir / "hover-css-rules.json").exists()
    assert (tmp_path / "browser-close.txt").read_text(encoding="utf-8").strip() == (
        "--session test-session-hover-bootstrap close"
    )


def test_bootstrap_skipped_when_regions_json_present(tmp_path: Path) -> None:
    code, marker, _ref_dir = _run(tmp_path, precreate=["regions.json"])
    assert code == 0
    assert not marker.exists(), "must not re-derive hover signal when regions.json exists"


def test_bootstrap_skipped_when_hover_css_rules_present(tmp_path: Path) -> None:
    code, marker, _ref_dir = _run(tmp_path, precreate=["hover-css-rules.json"])
    assert code == 0
    assert not marker.exists()


def test_bootstrap_skipped_when_hover_candidates_present(tmp_path: Path) -> None:
    code, marker, _ref_dir = _run(tmp_path, precreate=["hover-candidates.json"])
    assert code == 0
    assert not marker.exists()


def test_bootstrap_failure_is_unmeasurable_with_retained_log(tmp_path: Path) -> None:
    code, marker, ref_dir = _run(tmp_path, precreate=[], mode="fail")
    assert code == 2
    assert marker.exists()
    assert "UNMEASURABLE: hover discovery failed" in (
        ref_dir / "hover-result.txt"
    ).read_text(encoding="utf-8")
    assert (ref_dir / "hover-discovery.log").exists()


def test_bootstrap_missing_artifact_is_not_no_hover_pass(tmp_path: Path) -> None:
    code, _marker, ref_dir = _run(tmp_path, precreate=[], mode="missing")
    assert code == 2
    assert "produced no artifact" in (ref_dir / "hover-result.txt").read_text(
        encoding="utf-8"
    )


def test_no_hover_requires_complete_capture_discovery(tmp_path: Path) -> None:
    code = SCRIPT.read_text(encoding="utf-8")
    start = code.index('if [ ! -s "$TARGETS_FILE" ] || [ "$RESOLVED_POOL_EMPTY" = 1 ]; then')
    block = code[start:code.index("\nfi\n", start) + len("\nfi")]
    ref_dir = tmp_path / "ref"
    hover_dir = ref_dir / "states" / "hover"
    hover_dir.mkdir(parents=True)
    manifest = hover_dir / "manifest.json"
    manifest.write_text('{"entries": []}', encoding="utf-8")
    result = ref_dir / "result.txt"
    targets = ref_dir / "targets.txt"
    targets.touch()

    css_path = ref_dir / "hover-css-rules.json"

    def run(summary: object | None) -> subprocess.CompletedProcess[str]:
        result.write_text("", encoding="utf-8")
        summary_path = hover_dir / "summary.json"
        if summary is None:
            summary_path.unlink(missing_ok=True)
        else:
            summary_path.write_text(json.dumps(summary), encoding="utf-8")
        return subprocess.run(
            ["bash", "-c", 'hover_expected() { return 1; }\n' + block],
            env={
                **os.environ, "REF_DIR": str(ref_dir), "HOVER_MANIFEST": str(manifest),
                "HOVER_CSS": str(css_path), "TARGETS_FILE": str(targets),
                "RESOLVED_POOL_EMPTY": "1",
                "RESULT": str(result),
            },
            capture_output=True, text=True, timeout=10,
        )

    incomplete = run({
        "checked": True, "candidatesFound": 171,
        "candidatesProcessed": 50, "candidatesWithAnySignal": 0,
    })
    assert incomplete.returncode == 2
    assert "UNMEASURABLE" in result.read_text(encoding="utf-8")
    assert run(None).returncode == 2
    assert run({"checked": True, "candidatesFound": "50", "candidatesProcessed": 50,
                "candidatesWithAnySignal": 0}).returncode == 2
    complete = run({
        "checked": True, "candidatesFound": 50,
        "candidatesProcessed": 50, "candidatesWithAnySignal": 0,
    })
    assert complete.returncode == 0
    assert "no hover regions" in result.read_text(encoding="utf-8")

    manifest.unlink()
    css_path.write_text(json.dumps({
        "source": "scripts/extract/capture-hover.sh", "rules": [],
    }), encoding="utf-8")
    assert run(None).returncode == 2
    assert run({"checked": True, "candidatesFound": 0,
                "candidatesProcessed": 0, "candidatesWithAnySignal": 0}).returncode == 2
    css_path.write_text(json.dumps({
        "source": "scripts/extract/extract-hover-css-rules.sh", "rules": [],
    }), encoding="utf-8")
    assert run(None).returncode == 0


def test_zero_measured_and_skip_only_fallback_cannot_pass(tmp_path: Path) -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    block = "ZERO_MEASURED_COVERAGE=0" + body.split("ZERO_MEASURED_COVERAGE=0", 1)[1].split("\n{\n", 1)[0]
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    result = tmp_path / "result.txt"
    result.touch()
    fallback = ref_dir / "hover-fallback.json"
    fallback.write_text(json.dumps({"runtimeScanned": True, "entries": [{"status": "skip"}]}))
    env = {
        "REF_DIR": str(ref_dir), "RESULT": str(result), "RUN_COUNT": "0", "FALLBACK_RAN": "1"
    }
    proc = subprocess.run(
        ["bash", "-c", block + '\nprintf "%s" "$ZERO_MEASURED_COVERAGE"'],
        capture_output=True, text=True, env=env, timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "1"
    assert "fallback verified none" in result.read_text()

    result.write_text("")
    fallback.write_text(json.dumps({"runtimeScanned": True, "entries": [{"status": "verified"}]}))
    verified = subprocess.run(
        ["bash", "-c", block + '\nprintf "%s" "$ZERO_MEASURED_COVERAGE"'],
        capture_output=True, text=True, env=env, timeout=10,
    )
    assert verified.returncode == 0, verified.stderr
    assert verified.stdout == "0"
    assert result.read_text() == ""


def test_existing_discovery_artifact_must_parse_and_report_success(tmp_path: Path) -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    start = source.index("# Existing artifacts suppress live discovery")
    end = source.index("# Extract (name, triggerType, selector) tuples", start)
    block = source[start:end]
    artifact = tmp_path / "hover-css-rules.json"
    result = tmp_path / "result.txt"
    for payload, expected in [
        ("{", 2),
        (json.dumps({"status": "fail", "rules": []}), 2),
        (json.dumps({"status": "pass", "rules": []}), 0),
    ]:
        artifact.write_text(payload, encoding="utf-8")
        result.write_text("", encoding="utf-8")
        proc = subprocess.run(
            ["bash", "-c", block],
            env={
                "REGIONS": str(tmp_path / "regions.json"),
                "HOVER_CSS": str(artifact),
                "HOVER_CAND": str(tmp_path / "hover-candidates.json"),
                "HOVER_MANIFEST": str(tmp_path / "manifest.json"),
                "REF_DIR": str(tmp_path),
                "RESULT": str(result),
            },
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert proc.returncode == expected, proc.stderr
        if expected == 2:
            assert "UNMEASURABLE" in result.read_text(encoding="utf-8")

    artifact.unlink()
    candidates = tmp_path / "hover-candidates.json"
    candidates.write_text("{", encoding="utf-8")
    result.write_text("", encoding="utf-8")
    malformed_candidates = subprocess.run(
        ["bash", "-c", block],
        env={
            "REGIONS": str(tmp_path / "regions.json"),
            "HOVER_CSS": str(artifact),
            "HOVER_CAND": str(candidates),
            "HOVER_MANIFEST": str(tmp_path / "manifest.json"),
            "REF_DIR": str(tmp_path),
            "RESULT": str(result),
        },
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert malformed_candidates.returncode == 2
    assert "UNMEASURABLE" in result.read_text(encoding="utf-8")

    candidates.unlink()
    for name, failed_artifact in [
        ("regions.json", {"status": "fail"}),
        ("manifest.json", {"status": "fail", "entries": []}),
    ]:
        failed = tmp_path / name
        failed.write_text(json.dumps(failed_artifact), encoding="utf-8")
        result.write_text("", encoding="utf-8")
        proc = subprocess.run(
            ["bash", "-c", block],
            env={
                "REGIONS": str(tmp_path / "regions.json"),
                "HOVER_CSS": str(artifact),
                "HOVER_CAND": str(candidates),
                "HOVER_MANIFEST": str(tmp_path / "manifest.json"),
                "REF_DIR": str(tmp_path),
                "RESULT": str(result),
            },
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert proc.returncode == 2
        assert "UNMEASURABLE" in result.read_text(encoding="utf-8")
        failed.unlink()


def test_all_known_skips_require_positive_fallback_coverage(tmp_path: Path) -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    start = source.index('    if [ "$_known_skip_fallback_status" -eq 0 ]; then')
    end = source.index('    elif [ "$_known_skip_fallback_status" -eq 1 ]; then', start)
    block = source[start:end] + "    fi\n"
    fallback = tmp_path / "hover-fallback.json"
    result = tmp_path / "result.txt"
    for status, expected in [("skip", 2), ("verified", 0)]:
        fallback.write_text(
            json.dumps({"runtimeScanned": True, "entries": [{"status": status}]}),
            encoding="utf-8",
        )
        result.write_text("", encoding="utf-8")
        proc = subprocess.run(
            ["bash", "-c", block],
            env={
                "_known_skip_fallback_status": "0",
                "REF_DIR": str(tmp_path),
                "RESULT": str(result),
            },
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert proc.returncode == expected, proc.stderr
        if expected == 2:
            assert "fallback verified none" in result.read_text(encoding="utf-8")


@pytest.mark.parametrize("gap", [
    None, "capped", "missing-runtime", "missing-side", "probe-error", "css-error",
    "visible-target", "declared", "planned", "excluded", "failed", "unmeasurable",
    "missing-viewport", "missing-css", "malformed-spec", "secondary-candidate",
])
def test_zero_measurements_require_complete_scoped_nonapplicability(
    tmp_path: Path, gap: str | None,
) -> None:
    """Daybreak-shaped unused global CSS plus hidden devtools is not a measured PASS."""
    source = SCRIPT.read_text(encoding="utf-8")
    block = "ZERO_MEASURED_COVERAGE=0" + source.split("ZERO_MEASURED_COVERAGE=0", 1)[1].split("\n{\n", 1)[0]
    rows = [["unused", "synth-hover-css", r".hover\:scale-110"],
            ["devtools", "synth-hover-css", ".leva-c-ctBOWy"]]
    inventory = {"complete": True, "errors": [], "scannedElements": 104,
                 "stylesheetCount": 2, "hoverRuleCount": 85, "visibleCandidates": 0}
    sample: dict[str, object] = {rows[0][2]: False, rows[1][2]: "hidden",
                               "__hoverInventory": inventory}
    receipt: dict[str, object] = {"viewport": "1440x900", "ref": sample, "impl": sample}
    pool = {"total": 2, "dropped": int(gap == "capped"), "selected": rows, "declared": []}
    if gap == "missing-side":
        receipt.pop("impl")
    if gap == "probe-error":
        sample[rows[0][2]] = None
    if gap == "css-error":
        inventory.update(complete=False, errors=["cssom-unreadable"])
    if gap == "visible-target":
        inventory["visibleCandidates"] = 1
    if gap == "missing-viewport":
        receipt["viewport"] = "390x900"
    artifacts: dict[str, object] = {
        "pool.json": pool, "declared.json": rows[:1] if gap == "declared" else [],
        "plan.json": [{"id": "hover"}] if gap == "planned" else [],
        "hover-css-rules.json": {"status": "pass", "rules": [{"selector": ".unused:hover"}]},
        "hover-fallback.json": {"runtimeScanned": False, "status": "skip", "entries": []},
    }
    for name, artifact in artifacts.items():
        (tmp_path / name).write_text(json.dumps(artifact), encoding="utf-8")
    (tmp_path / "runtime.jsonl").write_text(json.dumps(receipt) + "\n", encoding="utf-8")
    (tmp_path / "skips.txt").write_text(".excluded" if gap == "excluded" else "", encoding="utf-8")
    if gap == "missing-runtime":
        (tmp_path / "runtime.jsonl").unlink()
    if gap == "missing-css":
        (tmp_path / "hover-css-rules.json").unlink()
    if gap == "malformed-spec":
        (tmp_path / "transition-spec.json").write_text("{", encoding="utf-8")
    if gap == "secondary-candidate":
        (tmp_path / "hover-candidates.json").write_text('{"candidates":[{"selector":".other"}]}')
    result = tmp_path / "result.txt"
    result.touch()
    env = {**os.environ, "REF_DIR": str(tmp_path), "RESULT": str(result),
           "RUN_COUNT": "0", "FALLBACK_RAN": "1", "VIEWPORTS": "1440x900",
           "FAIL_COUNT": str(int(gap == "failed")),
           "UNMEASURABLE_COUNT": str(int(gap == "unmeasurable")),
           "HOVER_POOL_RECEIPT": str(tmp_path / "pool.json"),
           "HOVER_INVENTORY_FILE": str(tmp_path / "runtime.jsonl"),
           "DECLARED_HOVER_FILE": str(tmp_path / "declared.json"),
           "PLAN_FILE": str(tmp_path / "plan.json"),
           "SKIP_SELECTORS_FILE": str(tmp_path / "skips.txt")}
    proc = subprocess.run(
        ["bash", "-c", block + '\nprintf "%s/%s" "$ZERO_MEASURED_COVERAGE" "$HOVER_NOT_APPLICABLE"'],
        env=env, capture_output=True, text=True, timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ("0/1" if gap is None else "1/0")
    assert ("applicability: N/A" in result.read_text()) == (gap is None)
    if gap is None:
        from ui_clone.fast.motion_receipts import _hover_status

        # Exercise the actual closing branch and its existing consumer. The
        # family accepts the gate, while the text explicitly identifies N/A.
        closing = "{\n" + source.split("ZERO_MEASURED_COVERAGE=0", 1)[1].split("\n{\n", 1)[1]
        closing = closing.split('HOVER_RESULT_CLOSED=1', 1)[0]
        subprocess.run(["bash", "-c", closing], env={**env, "DECLARED_COVERAGE_STATUS": "0",
            "ZERO_MEASURED_COVERAGE": "0", "HOVER_NOT_APPLICABLE": "1", "FALLBACK_FAILED": "0"},
            check=True, capture_output=True, text=True, timeout=10)
        transitions = tmp_path / "transitions"
        transitions.mkdir()
        (transitions / "hover-state-result.txt").write_text(result.read_text(), encoding="utf-8")
        assert "✅ no hover targets applicable (N/A)" in result.read_text()
        assert "✅ all 0 measured" not in result.read_text()
        status = _hover_status(tmp_path, {"hover": "CSS evidence"})
        assert status is not None and status[0]["status"] == "pass" and status[1] == []


@pytest.mark.parametrize("case,error", [
    ("empty", None), ("hidden", None), ("button", None), ("hover-rule", None),
    ("react-handler", None), ("inline-handler", None), ("click-handler", None),
    ("pointer-none", None),
    ("css-error", "cssom-unreadable"), ("invalid-selector", "hover-selector-unresolved"),
    ("iframe", "opaque-subtree"), ("shadow", "opaque-subtree"),
    ("unregistered-custom", None), ("unregistered-interactive", None),
    ("registered-custom", "opaque-subtree"), ("custom-registry-unavailable", "opaque-subtree"),
    ("customized-builtin", "opaque-subtree"),
    ("scroll", "scroll-surface-unobserved"), ("loading", "not-ready"),
    ("global-handler", "global-hover-handler"),
])
def test_runtime_hover_inventory_is_complete_only_for_observed_scope(
    case: str, error: str | None,
) -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    js = source.split('  PROBE_JS="$(cat <<\'JS\'\n', 1)[1].split("\nJS\n", 1)[0]
    js = js.replace("__SELECTORS_B64__", base64.b64encode(b'[".target"]').decode())
    harness = r"""
const mode = process.argv[1];
const el = {localName: mode === 'iframe' ? 'iframe' : 'div',
  getAttribute: key => key === 'is' && mode === 'customized-builtin' ? 'custom-button' : null,
  checkVisibility: () => mode !== 'hidden',
  getBoundingClientRect: () => ({width: 100, height: 100}),
  matches: () => mode === 'button' || mode === 'unregistered-interactive'};
if (['unregistered-custom', 'unregistered-interactive', 'registered-custom', 'custom-registry-unavailable'].includes(mode))
  el.localName = 'custom-wrapper';
if (mode === 'shadow') el.shadowRoot = {};
if (mode === 'react-handler') el.__reactProps$test = {onMouseEnter: () => {}};
if (mode === 'inline-handler') el.onmouseover = () => {};
if (mode === 'click-handler') el.onclick = () => {};
global.window = {customElements: {get: () => ['registered-custom', 'customized-builtin'].includes(mode) ? function CustomElement() {} : undefined}};
if (mode === 'custom-registry-unavailable') delete window.customElements;
if (mode === 'global-handler') window.onpointermove = () => {};
global.innerHeight = 900; global.innerWidth = 1440;
global.getComputedStyle = () => ({display:'block', visibility:'visible', opacity:'1', cursor:'auto',
  pointerEvents:mode === 'pointer-none' ? 'none' : 'auto'});
const sheet = mode === 'css-error' ? {get cssRules() {throw Error('cross origin')}} :
  {cssRules: [{selectorText: mode === 'hover-rule' || mode === 'invalid-selector' ? '.x:hover' : '.unused'}]};
global.document = {readyState: mode === 'loading' ? 'loading' : 'complete', fonts: {status:'loaded'},
  documentElement: {scrollHeight: mode === 'scroll' ? 1800 : 900, scrollWidth:1440},
  body: {scrollHeight:900,scrollWidth:1440}, styleSheets:[sheet],
  querySelectorAll: s => {if (s !== '*' && mode === 'invalid-selector') throw Error('bad selector'); return [el];}};
console.log(PROBE);
""".replace("PROBE", js.rstrip().rstrip(";"))
    proc = subprocess.run(["node", "-e", harness, case], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    sample = json.loads(proc.stdout)
    inventory = sample["__hoverInventory"]
    assert inventory["complete"] is (error is None)
    if error:
        assert error in inventory["errors"]
    assert inventory["visibleCandidates"] == int(case in {"button", "hover-rule", "react-handler", "inline-handler", "click-handler", "unregistered-interactive"})
    if case == "pointer-none":
        assert sample[".target"] == "hidden"


@pytest.mark.parametrize(("intro_ms", "expected"), [(7653, "8"), (1200, "4"), (None, "4"), (90000, "15")])
def test_presence_probe_waits_out_the_measured_intro(
    tmp_path: Path, intro_ms: int | None, expected: str,
) -> None:
    """A menu still covered by the intro must not be recorded as hidden."""
    source = SCRIPT.read_text(encoding="utf-8")
    line = next(row for row in source.splitlines() if row.strip().startswith("PROBE_WAIT="))
    assert source.count('sleep "$PROBE_WAIT"') == 2
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": intro_ms}), encoding="utf-8")
    helper = SCRIPT.parent / "lib" / "intro-settle.sh"
    env = {k: v for k, v in os.environ.items() if k != "UI_CLONE_INTRO_SETTLE_MS"}
    proc = subprocess.run(
        ["bash", "-c", f'source "{helper}"\nREF_DIR="{tmp_path}"\n{line}\necho "$PROBE_WAIT"'],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert proc.stdout.strip() == expected, proc.stderr
