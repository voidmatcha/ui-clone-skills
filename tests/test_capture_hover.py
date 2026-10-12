"""Tests for scripts/extract/capture-hover.sh — Phase C hover-state
snapshots. Mirrors the fake-`agent-browser`-on-PATH pattern from
test_capture_states.py / test_capture_scroll.py.

## Phase C design (codex review applied, 2026-05-25)

Codex review surfaced that synthetic `dispatchEvent(MouseEvent)` does NOT
activate CSS `:hover` (item [1]) — pseudo-class state is set by UA
hit-testing, not by JS events. agent-browser has CDP `hover <selector>`
but it's a shell command, not callable from inside an in-page eval.

**Phase C therefore does TWO things in one in-page eval** (no shell-loop
round-trips):
  - **CSS hover signal (kind="css")**: static extraction from CSSOM
    `:hover` rules. For each rule (e.g. `.btn:hover { transform: ... }`),
    parse the rule into activation target + affected scope (e.g.
    `.card:hover .title` → activation=".card", affected=".card .title").
    Record declared properties (transform, opacity, color, ...). No
    runtime trigger required — the rule body IS the signal.
  - **JS hover signal (kind="js")**: synthetic `dispatchEvent(mouseenter)`
    on candidate elements. Captures DOM/computed-style mutations produced
    by JS hover handlers (GSAP, Framer Motion, vanilla listeners). Diff
    uses computed-style hash (codex [2] — DOM-attr-only hashes miss
    paint-only changes), restricted to candidate's affected-scope subtree.

A candidate may report both signals (kind="css+js") when a `:hover` rule
AND a JS handler exist on the same target.

## Limitations (documented)

  - **C1 grid sweep dropped**: agent-browser exposes no pixel-coord cursor
    primitive. Real cursor-following effects (spotlights, magnetic
    regions) need a future C3 mode driven by CDP `Input.dispatchMouseEvent`
    at the shell level. Codex [3] flagged the original 10×10 design as
    OVER-ENG (20s wall floor for cells most of which produce no diff).
  - **Real-pointer pure-CSS-hover paint changes** that depend on hover-driven
    descendant transforms ARE detected via CSSOM extraction (no real
    activation needed — declared properties are the signal). For visual
    verification of the actual paint, visual-debug's hover-state-compare
    gate uses real `agent-browser hover` round-trips at a coarser level.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "extract" / "capture-hover.sh"


def test_browser_eval_records_css_stylesheet_href() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert 'typeof sheet.href === "string"' in source
    assert "sourceHrefs: sourceHref ? [sourceHref] : []" in source


def test_browser_eval_frame_wait_has_background_tab_fallback() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "const boundedFrameWait" in source
    assert "setTimeout(finish, delayMs + 50)" in source
    assert "await boundedFrameWait(SETTLE_MS)" in source
    assert "new Promise(r => requestAnimationFrame" not in source


def test_browser_eval_has_bounded_wall_clock_timeout() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert 'HOVER_EVAL_TIMEOUT_MS="${CAPTURE_HOVER_TIMEOUT_MS:-90000}"' in source
    assert 'AGENT_BROWSER_DEFAULT_TIMEOUT="$HOVER_EVAL_TIMEOUT_MS"' in source
    assert "export AGENT_BROWSER_DEFAULT_TIMEOUT" in source
    assert '| AGENT_BROWSER_DEFAULT_TIMEOUT="$HOVER_EVAL_TIMEOUT_MS" agent-browser' not in source


def test_browser_eval_candidate_cap_is_bounded_and_configurable() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert 'HOVER_CANDIDATE_CAP="${CAPTURE_HOVER_CANDIDATE_CAP:-50}"' in source
    assert '[ "$HOVER_CANDIDATE_CAP" -gt 50 ]' in source
    assert "const CAP = ${HOVER_CANDIDATE_CAP};" in source


def test_runtime_candidates_require_hover_evidence_and_use_unique_selectors() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "if (!semantic && !pointer && !hasTransition) continue;" in source
    assert "document.querySelectorAll(candidate).length === 1" in source
    assert ":nth-of-type(${sameTag.indexOf(el) + 1})" in source


def test_css_hover_parser_preserves_functional_selector_lists() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "const splitSelectorList" in source
    assert "parenDepth === 0 && bracketDepth === 0" in source
    assert "const expandHoverBranches" in source
    assert "stripTopLevelHovers(trimmed)" in source
    assert "split(/,(?![^()]*\\))/)" not in source


def _make_fake_agent_browser(
    tmp_path: Path,
    eval_payload: str,
    open_returncode: int = 0,
    eval_returncode: int = 0,
) -> Path:
    """Build a fake `agent-browser` shell wrapper. Same shape as Phase A/B."""
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "agent-browser"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f'printf \'%s %s %s\\n\' "$1" "$2" "$3" >> \'{tmp_path / "calls.log"}\'\n'
        "shift 2  # consume --session NAME\n"
        'if [ "$1" = "open" ]; then\n'
        f"  exit {open_returncode}\n"
        'elif [ "$1" = "eval" ]; then\n'
        # capture-hover.sh pipes a ~14.5 KB eval script in on stdin. Consume
        # it, or the writer takes SIGPIPE and `set -o pipefail` reports a
        # spurious "agent-browser eval failed" (exit 3).
        #
        # The pipe buffer does NOT make this safe. 14,522 bytes fits a 64 KiB
        # pipe, but that only protects the writer while the READER holds the
        # read end open. A reader that echoes and exits closes it, buffered
        # data is discarded, and the outstanding write() takes SIGPIPE — so the
        # outcome is a race between printf's write and the fake's exit.
        #
        # Measured on linux/arm64 with 4 CPUs, payload 14,522 B, pipe capacity
        # 65,536 B: idle, the writer won 200/200; under CPU load it lost
        # 35/200 (exit 141 = 128 + SIGPIPE). Draining won 200/200 in both.
        # End to end, the same box ran this file 25x at -n 4 under load:
        # 0/25 failures with the drain, 24/25 without.
        f"  cat >'{tmp_path / 'eval.js'}' 2>/dev/null || true\n"
        f"  python3 '{tmp_path / 'async-response.py'}'\n"
        f"  exit {eval_returncode}\n"
        "fi\n"
        "exit 0\n"
    )
    (tmp_path / "async-response.py").write_text(
        "import json\n"
        f"raw = {eval_payload!r}\n"
        "try:\n"
        "    payload = json.loads(raw)\n"
        "except ValueError:\n"
        "    print(raw)\n"
        "else:\n"
        "    if isinstance(payload, dict) and 'success' in payload:\n"
        "        data = payload.get('data')\n"
        "        if isinstance(data, dict):\n"
        "            data['result'] = {'state': 'done', 'value': data.get('result')}\n"
        "    else:\n"
        "        payload = {'success': True, 'data': {'origin': 'https://example.test', 'result': {'state': 'done', 'value': payload}}}\n"
        "    print(json.dumps(payload))\n"
    )
    fake.chmod(0o755)
    return bin_dir


def _run_capture_hover(
    ref_dir: Path, bin_dir: Path, *, reuse_session: bool = False
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    # Keep the fake bash-backed agent-browser from emitting host locale
    # warnings into stdout/stderr that the capture script parses as JSON.
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    env["STATE_STRUCTURE_SPEC"] = "0"
    args = [str(SCRIPT), "https://example.test", "sess1", str(ref_dir)]
    if reuse_session:
        args.append("--reuse-session")
    return subprocess.run(args, capture_output=True, text=True, env=env, timeout=20)


def test_derived_session_wait_uses_splash_summary_duration(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    summary_dir = ref_dir / "states" / "splash"
    summary_dir.mkdir(parents=True)
    (summary_dir / "summary.json").write_text(
        json.dumps({"checked": True, "durationMs": 2700}),
        encoding="utf-8",
    )
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload([]))

    proc = _run_capture_hover(ref_dir, bin_dir, reuse_session=False)

    assert proc.returncode == 0, proc.stderr
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert "--session sess1-hover wait" in calls
    close_index = calls.index("--session sess1-hover close")
    open_index = calls.index("--session sess1-hover open")
    viewport_index = calls.index("--session sess1-hover set")
    wait_index = calls.index("--session sess1-hover wait")
    eval_index = calls.index("--session sess1-hover eval")
    assert close_index < viewport_index < open_index < wait_index < eval_index


def test_about_blank_eval_envelope_fails_closed(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    payload = json.dumps({"success": True, "data": {"origin": "about:blank", "result": {}}})
    bin_dir = _make_fake_agent_browser(tmp_path, payload)

    proc = _run_capture_hover(ref_dir, bin_dir)

    assert proc.returncode == 3
    assert "lost the page target" in proc.stderr


def _result(
    activation: str,
    *,
    affected: str | None = None,
    activation_validated: bool = True,
    source_hrefs: list[str] | None = None,
    kind: str = "css+js",
    css_props: dict | None = None,
    js_changes: list[dict] | None = None,
    dom_changes: list[dict] | None = None,
) -> dict:
    """Build one per-candidate hover result entry.

    kind: "css" | "js" | "css+js" — which signal class produced this entry.
    css_props: declared properties from CSSOM :hover rule (kind in css|css+js).
    js_changes: runtime computed-style changes from synthetic mouseenter
                dispatch (kind in js|css+js).
    """
    if css_props is None and kind in ("css", "css+js"):
        css_props = {"transform": "scale(1.05)", "opacity": "0.9"}
    if js_changes is None and kind in ("js", "css+js"):
        js_changes = [
            {
                "selector": affected or activation,
                "computedStyleBefore": {"transform": "none"},
                "computedStyleAfter": {"transform": "scale(1.05)"},
            },
        ]
    return {
        "activation": activation,
        "affected": affected if affected else activation,
        "activationValidated": activation_validated,
        "kind": kind,
        "cssProperties": css_props or {},
        "sourceHrefs": source_hrefs or [],
        "jsChanges": js_changes or [],
        "domChanges": dom_changes or [],
        "eventDriver": "agent-browser.eval.synthetic-hover",
    }


def _eval_payload(
    results: list[dict],
    duration_ms: int = 5000,
    candidates_found: int | None = None,
    candidates_processed: int | None = None,
    candidates_capped_at: int = 50,
    selectors_absent_from_page: int = 0,
    selectors_invalid: int = 0,
) -> str:
    css_count = len([r for r in results if r.get("kind") in ("css", "css+js")])
    js_count = len([r for r in results if r.get("kind") in ("js", "css+js")])
    any_signal = len(
        [r for r in results if r.get("cssProperties") or r.get("jsChanges") or r.get("domChanges")]
    )
    payload = {
        "results": results,
        "durationMs": duration_ms,
        "candidatesFound": candidates_found if candidates_found is not None else len(results),
        "candidatesProcessed": candidates_processed
        if candidates_processed is not None
        else len(results),
        "candidatesCappedAt": candidates_capped_at,
        "selectorsAbsentFromPage": selectors_absent_from_page,
        "selectorsInvalid": selectors_invalid,
        "candidatesWithCssRule": css_count,
        "candidatesWithJsDiff": js_count,
        "candidatesWithAnySignal": any_signal,
    }
    return json.dumps(payload, ensure_ascii=False).replace("'", "'\\''")


# ── tests ────────────────────────────────────────────────────────────


def test_no_hover_candidates_emits_empty_manifest(tmp_path: Path) -> None:
    """Site with no :hover rules + no JS hover handlers → results empty,
    manifest.entries empty, summary records 0 found / 0 with signal."""
    ref_dir = tmp_path / "ref"
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload([], duration_ms=500))
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, f"stderr: {proc.stderr}"

    hover_dir = ref_dir / "states" / "hover"
    summary = json.loads((hover_dir / "summary.json").read_text())
    assert summary["checked"] is True
    assert summary["candidatesFound"] == 0
    assert summary["candidatesWithCssRule"] == 0
    assert summary["candidatesWithJsDiff"] == 0

    manifest = json.loads((hover_dir / "manifest.json").read_text())
    assert manifest == {"entries": []}


def test_css_only_candidate_emits_entry_with_declared_properties(
    tmp_path: Path,
) -> None:
    """A `.btn:hover { transform: ... }` rule with no JS handler →
    one entry kind="css", file contains the declared properties, manifest
    records it. CSSOM extraction is the signal — no runtime trigger needed
    (codex [1] [6]: synthetic events cannot activate CSS :hover)."""
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            ".btn",
            kind="css",
            css_props={"transform": "scale(1.05)", "opacity": "0.9"},
            js_changes=[],
        ),
    ]
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload(results))
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, f"stderr: {proc.stderr}"

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    assert len(manifest["entries"]) == 1
    entry = manifest["entries"][0]
    assert entry["kind"] == "css"
    assert entry["activation"] == ".btn"
    assert entry["id"], "manifest entries must carry stable id (codex [5])"
    assert entry["file"].startswith("elem-")
    assert entry["file"].endswith(".json")
    assert entry["changedCount"] == 0  # no JS changes for CSS-only

    snap = json.loads((hover_dir / entry["file"]).read_text())
    assert snap["kind"] == "css"
    assert snap["cssProperties"]["transform"] == "scale(1.05)"
    assert snap["cssProperties"]["opacity"] == "0.9"
    hover_css = json.loads((ref_dir / "hover-css-rules.json").read_text())
    assert hover_css["status"] == "pass"
    assert hover_css["count"] == 1
    assert hover_css["rules"][0]["selector"] == ".btn:hover"
    assert hover_css["rules"][0]["cssProperties"]["transform"] == "scale(1.05)"


def test_absent_css_only_candidate_is_not_emitted(tmp_path: Path) -> None:
    """A stylesheet rule whose activation selector is absent from the current
    document must not pollute either hover artifact."""
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            ".download-button",
            activation_validated=False,
            kind="css",
            css_props={"transform": "translateY(-2px)"},
            js_changes=[],
        ),
    ]
    bin_dir = _make_fake_agent_browser(
        tmp_path,
        _eval_payload(
            results,
            candidates_found=0,
            candidates_processed=0,
            selectors_absent_from_page=1,
        ),
    )
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    summary = json.loads((hover_dir / "summary.json").read_text())
    hover_css = json.loads((ref_dir / "hover-css-rules.json").read_text())
    assert manifest == {"entries": []}
    assert hover_css["count"] == 0
    assert summary["candidatesFound"] == 0
    assert summary["candidatesProcessed"] == 0
    assert summary["selectorsAbsentFromPage"] == 1
    assert summary["selectorsInvalid"] == 0


def test_present_css_candidate_preserves_validation_provenance(
    tmp_path: Path,
) -> None:
    """A selector confirmed on the current page remains eligible and absent /
    invalid discovery counts survive into summary provenance."""
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            ".product-card",
            affected=".product-card>.title",
            kind="css",
            css_props={"color": "red"},
            js_changes=[],
        ),
    ]
    bin_dir = _make_fake_agent_browser(
        tmp_path,
        _eval_payload(
            results,
            candidates_found=1,
            candidates_processed=1,
            selectors_absent_from_page=3,
            selectors_invalid=2,
        ),
    )
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    summary = json.loads((hover_dir / "summary.json").read_text())
    hover_css = json.loads((ref_dir / "hover-css-rules.json").read_text())
    assert len(manifest["entries"]) == 1
    assert hover_css["count"] == 1
    assert hover_css["rules"][0]["selector"] == ".product-card:hover>.title"
    assert summary["candidatesFound"] == 1
    assert summary["candidatesProcessed"] == 1
    assert summary["selectorsAbsentFromPage"] == 3
    assert summary["selectorsInvalid"] == 2


def test_cssom_stylesheet_href_maps_to_downloaded_css_source(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    (ref_dir / "css").mkdir(parents=True)
    (ref_dir / "css" / "site.css").write_text(".card:hover{color:red}", encoding="utf-8")
    results = [
        _result(
            ".card",
            kind="css",
            css_props={"color": "red"},
            js_changes=[],
            source_hrefs=["https://cdn.example.test/assets/site.css?v=42"],
        ),
    ]
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload(results))

    proc = _run_capture_hover(ref_dir, bin_dir)

    assert proc.returncode == 0, proc.stderr
    hover_css = json.loads((ref_dir / "hover-css-rules.json").read_text())
    assert hover_css["rules"][0]["sourceHrefs"] == ["https://cdn.example.test/assets/site.css?v=42"]
    assert hover_css["rules"][0]["sourceFile"] == "css/site.css"


def test_deduped_hover_rule_preserves_all_stylesheet_hrefs(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            ".card",
            kind="css",
            css_props={"color": "red"},
            js_changes=[],
            source_hrefs=["https://cdn.example.test/a.css"],
        ),
        _result(
            ".card",
            kind="css",
            css_props={"opacity": ".8"},
            js_changes=[],
            source_hrefs=["https://cdn.example.test/b.css"],
        ),
    ]
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload(results))

    proc = _run_capture_hover(ref_dir, bin_dir)

    assert proc.returncode == 0, proc.stderr
    hover_css = json.loads((ref_dir / "hover-css-rules.json").read_text())
    assert hover_css["rules"][0]["sourceHrefs"] == [
        "https://cdn.example.test/a.css",
        "https://cdn.example.test/b.css",
    ]
    assert "sourceFile" not in hover_css["rules"][0]


def test_equivalent_selector_pairs_are_deduplicated_before_emission(
    tmp_path: Path,
) -> None:
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            ".card",
            affected=".card > .title",
            kind="css",
            css_props={"color": "red"},
            js_changes=[],
        ),
        _result(
            ".card",
            affected=".card>.title",
            kind="css",
            css_props={"opacity": "0.8"},
            js_changes=[],
        ),
    ]
    bin_dir = _make_fake_agent_browser(
        tmp_path,
        _eval_payload(results, candidates_found=1, candidates_processed=1),
    )
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    summary = json.loads((hover_dir / "summary.json").read_text())
    hover_css = json.loads((ref_dir / "hover-css-rules.json").read_text())
    assert len(manifest["entries"]) == 1
    assert summary["candidatesProcessed"] == 1
    assert hover_css["count"] == 1
    assert hover_css["rules"][0]["selector"] == ".card:hover>.title"
    assert hover_css["rules"][0]["cssProperties"] == {
        "color": "red",
        "opacity": "0.8",
    }


def test_js_only_candidate_emits_entry_with_runtime_changes(
    tmp_path: Path,
) -> None:
    """A button with vanilla `addEventListener('mouseenter')` mutating
    style but no CSS :hover rule → entry kind="js", jsChanges populated
    with computed-style before/after."""
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            "button.cta",
            kind="js",
            css_props={},
            js_changes=[
                {
                    "selector": "button.cta",
                    "computedStyleBefore": {"backgroundColor": "rgb(255, 0, 0)"},
                    "computedStyleAfter": {"backgroundColor": "rgb(200, 0, 0)"},
                },
            ],
        ),
    ]
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload(results))
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    entry = manifest["entries"][0]
    assert entry["kind"] == "js"
    assert entry["changedCount"] == 1
    snap = json.loads((hover_dir / entry["file"]).read_text())
    assert snap["jsChanges"][0]["computedStyleAfter"]["backgroundColor"] == "rgb(200, 0, 0)"


def test_descendant_hover_records_affected_scope_distinct_from_activation(
    tmp_path: Path,
) -> None:
    """Codex item [4]: `.card:hover .title` means hover `.card`, observe
    `.title` — activation and affected are NOT the same selector. Entry
    must record both so downstream gate can resolve correctly."""
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            ".card", affected=".card .title", kind="css", css_props={"color": "rgb(255, 100, 0)"}
        ),
    ]
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload(results))
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    entry = manifest["entries"][0]
    assert entry["activation"] == ".card"
    snap = json.loads((hover_dir / entry["file"]).read_text())
    assert snap["affected"] == ".card .title"
    assert snap["activation"] == ".card"


def test_combined_css_and_js_signal(tmp_path: Path) -> None:
    """Element with BOTH a :hover rule AND a JS mouseenter handler →
    one entry kind="css+js", both cssProperties + jsChanges populated."""
    ref_dir = tmp_path / "ref"
    results = [
        _result("a.combined", kind="css+js"),
    ]
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload(results))
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    entry = manifest["entries"][0]
    assert entry["kind"] == "css+js"
    snap = json.loads((hover_dir / entry["file"]).read_text())
    assert snap["cssProperties"]
    assert snap["jsChanges"]


def test_dom_hover_mutation_counts_as_runtime_signal(tmp_path: Path) -> None:
    """JS hover handlers may mutate classes/aria/text without changing the
    tracked computed-style set. Preserve compact domChanges so generation can
    clone class/state flips instead of guessing from CSSOM alone."""
    ref_dir = tmp_path / "ref"
    results = [
        _result(
            ".card",
            kind="js",
            css_props={},
            js_changes=[],
            dom_changes=[
                {
                    "selector": "div.card",
                    "changes": {"className": {"before": "card", "after": "card is-hover"}},
                }
            ],
        )
    ]
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload(results))
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    hover_dir = ref_dir / "states" / "hover"
    manifest = json.loads((hover_dir / "manifest.json").read_text())
    entry = manifest["entries"][0]
    assert entry["changedCount"] == 1
    snap = json.loads((hover_dir / entry["file"]).read_text())
    assert snap["domChanges"][0]["changes"]["className"]["after"] == "card is-hover"
    assert snap["eventDriver"] == "agent-browser.eval.synthetic-hover"
    summary = json.loads((hover_dir / "summary.json").read_text())
    assert summary["candidatesWithDomDiff"] == 1


def test_agent_browser_open_failure_exit_2(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    bin_dir = _make_fake_agent_browser(
        tmp_path,
        _eval_payload([]),
        open_returncode=1,
    )
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 2
    assert "open failed" in proc.stderr


def test_invalid_eval_response_exit_3(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    bin_dir = _make_fake_agent_browser(tmp_path, "not json{{{")
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 3


def test_unexpected_payload_shape_exit_3(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    bad = json.dumps({"durationMs": 100}).replace("'", "'\\''")
    bin_dir = _make_fake_agent_browser(tmp_path, bad)
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 3


def test_derived_session_used_by_default(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload([]))
    proc = _run_capture_hover(ref_dir, bin_dir, reuse_session=False)
    assert proc.returncode == 0, proc.stderr
    calls = (tmp_path / "calls.log").read_text()
    assert "sess1-hover" in calls
    assert "--session sess1-hover close" in calls
    lines = calls.splitlines()
    close_index = lines.index("--session sess1-hover close")
    viewport_index = lines.index("--session sess1-hover set")
    open_index = lines.index("--session sess1-hover open")
    assert close_index < viewport_index < open_index
    assert not any("open about:blank" in line for line in lines)
    bare_lines = [
        line
        for line in calls.splitlines()
        if "--session sess1 " in (line + " ") and "sess1-hover" not in line
    ]
    assert not bare_lines, f"derived session must be used: {calls}"


def test_reuse_session_flag_uses_callers_session(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload([]))
    proc = _run_capture_hover(ref_dir, bin_dir, reuse_session=True)
    assert proc.returncode == 0, proc.stderr
    calls = (tmp_path / "calls.log").read_text()
    assert "--session sess1 " in (calls + " ")
    assert "sess1-hover" not in calls
    assert "--session sess1 close" not in calls


def test_summary_carries_cap_metadata(tmp_path: Path) -> None:
    """Summary records candidatesFound (total enumerated) vs Processed
    (post-cap) vs CappedAt (the cap itself). State-coverage gate uses
    this to detect "this site has 200 hover targets but we only sampled
    50" provenance."""
    ref_dir = tmp_path / "ref"
    results = [_result(f"a.item-{i}", kind="css") for i in range(50)]
    bin_dir = _make_fake_agent_browser(
        tmp_path,
        _eval_payload(
            results, candidates_found=150, candidates_processed=50, candidates_capped_at=50
        ),
    )
    proc = _run_capture_hover(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads((ref_dir / "states" / "hover" / "summary.json").read_text())
    assert summary["candidatesFound"] == 150
    assert summary["candidatesProcessed"] == 50
    assert summary["candidatesCappedAt"] == 50


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_generic_transition_targets_survive_default_capture_budget(tmp_path: Path) -> None:
    """Run production candidate selection against thirty nonsemantic JS targets."""
    bin_dir = _make_fake_agent_browser(tmp_path, _eval_payload([]))
    proc = _run_capture_hover(tmp_path / "ref", bin_dir)
    assert proc.returncode == 0, proc.stderr
    script = (tmp_path / "eval.js").read_text()
    cap = script.split("const CAP = ", 1)[1].split(";", 1)[0]
    selection = script.split("  const selectorSegment =", 1)[1].split("  // Fixed property set", 1)[
        0
    ]
    program = (
        """
const targets = Array.from({length:30}, (_, i) => ({
  id: `target-${i}`, localName: 'div', matches: () => false,
  getBoundingClientRect: () => ({width:100, height:100})
}));
const document = {
  querySelectorAll: () => targets,
  querySelector: selector => targets.find(el => '#' + el.id === selector)
};
const CSS = {escape: value => value};
const getComputedStyle = () => ({display:'block', visibility:'visible',
  cursor:'auto', transitionDuration:'0s, 0.2s'});
const candidates = new Map();
const unsupportedHoverSelectors = 0;
"""
        + f"const CAP = {cap};\nconst selectorSegment ="
        + selection
        + """
console.log(JSON.stringify(orderedCandidates.map(row => row.activation)));
"""
    )
    result = subprocess.run(
        ["node", "-e", program], capture_output=True, text=True, check=True, timeout=10
    )
    assert json.loads(result.stdout) == [f"#target-{i}" for i in range(30)]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("selector, expected", [
    (".link:hover", [(".link", ".link")]),
    (".nav .link:hover .icon", [(".nav .link", ".nav .link .icon")]),
    (".nav :is(.link:hover)", [(".nav :is(.link)", ".nav :is(.link)")]),
    (".nav :where(.link:hover) .icon", [(".nav :where(.link)", ".nav :where(.link) .icon")]),
    (".nav .link:is(:hover)", [(".nav .link:is(*)", ".nav .link:is(*)")]),
    (".nav :is(.idle, .link:hover)", [(".nav :is(.link)", ".nav :is(.link)")]),
    (".nav :is(.a:hover, .b:hover)", [
        (".nav :is(.a)", ".nav :is(.a)"), (".nav :is(.b)", ".nav :is(.b)")]),
    (".nav :is(:where(.link:hover))", [
        (".nav :is(:where(.link))", ".nav :is(:where(.link))")]),
    (".nav :is(.a, .b):hover .icon", [
        (".nav :is(.a, .b)", ".nav :is(.a, .b) .icon")]),
    (".nav :is(.link:hover).enabled .icon", [
        (".nav :is(.link).enabled", ".nav :is(.link).enabled .icon")]),
    ('.nav :is([data-label="a,b"]:hover)', [
        ('.nav :is([data-label="a,b"])', '.nav :is([data-label="a,b"])')]),
    *[
        (f".nav :is(.link:hover):{pseudo}", [
            (".nav :is(.link)", f".nav :is(.link):{pseudo}")])
        for pseudo in (
            "before", "BEFORE", "after", "AFTER",
            "first-letter", "FIRST-LETTER", "first-line", "FIRST-LINE",
        )
    ],
    (".nav :is(.link:hover)::before", [
        (".nav :is(.link)", ".nav :is(.link)::before")]),
    (".nav :is(.link:hover .label)", []),
    (".nav :is(.link:hover).active .icon:hover", []),
    (".nav :is(.link:hover, .other).active .icon:hover", []),
    (".nav :is(.link:hover) > .icon:hover", []),
    (".nav :where(.link:hover) + .icon:hover", []),
    (".nav :is(.link:hover) ~ .icon:is(:hover)", []),
    (".nav :is(.link:hover):hover", [
        (".nav :is(.link)", ".nav :is(.link)")]),
    (".nav:hover :is(.link:hover)", []),
    (".nav:hover > :where(.link:hover)", []),
    (".link:hover:is(:hover)", [(".link:is(*)", ".link:is(*)")]),
    (".nav :is(.link:hover):hover.enabled", [
        (".nav :is(.link).enabled", ".nav :is(.link).enabled")]),
    (".nav :is(.link:hover).enabled:hover", [
        (".nav :is(.link).enabled", ".nav :is(.link).enabled")]),
    (".link:hover:is(.enabled:hover)", [
        (".link:is(.enabled)", ".link:is(.enabled)")]),
    (".link:is(.enabled:hover):hover", [
        (".link:is(.enabled)", ".link:is(.enabled)")]),
    (".link:hover.enabled", [(".link.enabled", ".link.enabled")]),
    (".link:hover:where(:is(.enabled:hover)):focus .icon", [
        (".link:where(:is(.enabled)):focus", ".link:where(:is(.enabled)):focus .icon")]),
    ('.link:hover:is([data-label=":hover"].enabled:hover)', [
        ('.link:is([data-label=":hover"].enabled)', '.link:is([data-label=":hover"].enabled)')]),
    ('.link:hover:is([data-label=":hover"]):focus', [
        ('.link:is([data-label=":hover"]):focus', '.link:is([data-label=":hover"]):focus')]),
    ('.link[data-label=":hover"]:hover.enabled', [
        ('.link[data-label=":hover"].enabled', '.link[data-label=":hover"].enabled')]),
    ('.link[data-label=":hover"]', []),
    (".link:hover:not(:hover)", []),
    (".link:hover:is(.enabled:not(:hover))", []),
    (".link:hover .icon:hover", []),
    (".link:hover:is(.enabled:hover .icon)", []),
    (".link:hover:is(.enabled:hover)::before", [
        (".link:is(.enabled)", ".link:is(.enabled)::before")]),
    (".nav :not(.link:hover)", []),
    (".nav :has(.link:hover)", []),
    (".nav :is(.a:hover), .other:hover", [
        (".nav :is(.a)", ".nav :is(.a)"), (".other", ".other")]),
])
def test_functional_hover_parser_preserves_activation_scope(
    selector: str, expected: list[tuple[str, str]],
) -> None:
    """Execute production CSSOM parsing; outside matches must not enter its activation selector."""
    script = SCRIPT.read_text()
    parser = script.split("  const normalizeSelector =", 1)[1].split(
        "  // 2. Deduplicate", 1
    )[0]
    program = (
        "const document = {styleSheets: [{cssRules: [{selectorText: "
        + json.dumps(selector)
        + ', style: {length: 1, 0: "color", getPropertyValue: () => "red"}}]}]};\n'
        + "const normalizeSelector =" + parser
        + "console.log(JSON.stringify(cssHoverRules.map(r => [r.activation, r.affected])));"
    )
    result = subprocess.run(
        ["node", "-e", program], capture_output=True, text=True, check=True, timeout=10,
    )
    assert json.loads(result.stdout) == [list(pair) for pair in expected]


def test_hover_parser_reads_nested_css_group_rules() -> None:
    script = SCRIPT.read_text()
    parser = script.split("  const normalizeSelector =", 1)[1].split(
        "  // 2. Deduplicate", 1
    )[0]
    program = (
        "const document = {styleSheets: [{cssRules: [{cssRules: ["
        '{selectorText: ".cta:hover", style: {length: 1, 0: "color", '
        'getPropertyValue: () => "red"}}]}]}]};\n'
        + "const normalizeSelector =" + parser
        + "console.log(JSON.stringify(cssHoverRules.map(r => [r.activation, r.affected])));"
    )
    result = subprocess.run(
        ["node", "-e", program], capture_output=True, text=True, check=True, timeout=10,
    )
    assert json.loads(result.stdout) == [[".cta", ".cta"]]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_hidden_css_candidates_do_not_consume_capture_budget() -> None:
    """Use live visibility before capping global stylesheet hover candidates."""
    script = SCRIPT.read_text()
    selection = script.split("  let selectorsAbsentFromPage =", 1)[1].split(
        "  // Fixed property set", 1
    )[0]
    program = """
const targets = ['#tests-drawer', '.tp-dfwv', '.controls button', '.nav'].map((selector, index) => ({
  selector, getBoundingClientRect: () => ({width: index === 0 ? 0 : 20, height: 20}),
  checkVisibility: () => index !== 1,
  style: {display: 'block', visibility: index === 2 ? 'hidden' : 'visible'}
}));
const document = {
  querySelector: selector => targets.find(el => el.selector === selector),
  querySelectorAll: selector => targets.filter(el => el.selector === selector)
};
const getComputedStyle = element => element.style;
targets.unshift({...targets[0], selector: '.nav'});
const candidates = new Map(targets.map(el => [el.selector, {activation: el.selector, affected: el.selector}]));
const unsupportedHoverSelectors = 0;
const CAP = 1;
let selectorsAbsentFromPage =""" + selection + """
console.log(JSON.stringify({kept: orderedCandidates.map(row => row.activation), hidden: selectorsHiddenOnPage}));
"""
    result = subprocess.run(
        ["node", "-e", program], capture_output=True, text=True, check=True, timeout=10,
    )
    assert json.loads(result.stdout) == {
        "kept": [".nav"], "hidden": ["#tests-drawer", ".tp-dfwv", ".controls button"],
    }
