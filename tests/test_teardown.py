"""Tests for the human-readable teardown report generator (ui_clone.teardown)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ui_clone import teardown


def _write(ref: Path, rel: str, data: object) -> None:
    path = ref / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data), encoding="utf-8")


# --- tag logic -------------------------------------------------------------


def test_classify_effect_runtime_and_spec_is_confirmed() -> None:
    assert teardown.classify_effect(has_spec=True, has_runtime=True) == teardown.CONFIRMED


def test_classify_effect_runtime_only_is_observed() -> None:
    assert teardown.classify_effect(has_spec=False, has_runtime=True) == teardown.OBSERVED


def test_classify_effect_spec_only_is_inferred() -> None:
    assert teardown.classify_effect(has_spec=True, has_runtime=False) == teardown.INFERRED


def test_classify_effect_neither_is_inferred() -> None:
    # No evidence at all still needs a tag; INFERRED is the conservative default.
    assert teardown.classify_effect(has_spec=False, has_runtime=False) == teardown.INFERRED


def test_transition_pixel_corroborated_counts_as_runtime_signal() -> None:
    transition = {
        "id": "t1",
        "trigger": "hover",
        "target": ".foo",
        "animation": {"type": "css-hover", "pixelCorroborated": True},
    }
    assert teardown.transition_has_runtime_signal(transition, None) is True


def test_transition_live_capture_branch_counts_as_runtime_signal() -> None:
    transition = {
        "id": "t2",
        "target": ".bar",
        "bundle_branch": "live-capture: agent-browser CDP hover",
        "animation": {},
    }
    assert teardown.transition_has_runtime_signal(transition, None) is True


def test_transition_matches_runtime_dump_by_selector_token() -> None:
    transition = {"id": "t3", "target": ".word-reveal", "animation": {}}
    runtime_dump = {"gsapTimelines": [{"targets": [".word-reveal"]}]}
    assert teardown.transition_has_runtime_signal(transition, runtime_dump) is True


def test_transition_no_runtime_signal() -> None:
    transition = {"id": "t4", "target": ".unrelated-xyz", "animation": {}}
    runtime_dump = {"gsapTimelines": [{"targets": [".word-reveal"]}]}
    assert teardown.transition_has_runtime_signal(transition, runtime_dump) is False


def test_generic_runtime_key_does_not_corroborate_transition() -> None:
    runtime_dump = {"sections": [{"name": "other"}], "gsapTimelines": [{"targets": [".word-reveal"]}]}
    assert teardown.transition_has_runtime_signal(
        {"id": "a", "target": ".sections", "animation": {}}, runtime_dump) is False
    # A bare tag-name selector never corroborates, even if a dump string mentions it.
    assert teardown.transition_has_runtime_signal(
        {"id": "b", "target": "section", "animation": {}},
        {"gsapTimelines": [{"targets": ["section.hero"]}]}) is False
    # Token boundaries: ".word" must not match ".word-reveal".
    assert teardown.transition_has_runtime_signal(
        {"id": "c", "target": ".word", "animation": {}}, runtime_dump) is False
    assert teardown.transition_has_runtime_signal(
        {"id": "d", "target": ".word-reveal", "animation": {}}, runtime_dump) is True


def test_build_motion_inventory_tags_confirmed_and_inferred() -> None:
    transition_spec = {
        "transitions": [
            {
                "id": "confirmed-1",
                "trigger": "scroll",
                "target": ".hero",
                "source_chunk": "bundles/a.js",
                "animation": {"type": "gsap-tween", "pixelCorroborated": True, "duration": "0.5s"},
                "reference_frames": ["a.png", "b.png"],
            },
            {
                "id": "inferred-1",
                "trigger": "load",
                "target": ".footer",
                "source_chunk": "bundles/b.js",
                "animation": {"type": "css-transition", "duration": "0.2s"},
                "reference_frames": [],
            },
        ]
    }
    rows = teardown.build_motion_inventory(transition_spec, None, None)
    by_id = {r.source.split("#")[1].split(" ")[0]: r for r in rows}
    assert by_id["confirmed-1"].tag == teardown.CONFIRMED
    assert by_id["inferred-1"].tag == teardown.INFERRED


def test_build_motion_inventory_runtime_only_row_when_no_spec() -> None:
    runtime_dump = {"lenis": {"detected": True}}
    rows = teardown.build_motion_inventory(None, runtime_dump, None)
    assert len(rows) == 1
    assert rows[0].tag == teardown.OBSERVED
    assert "animation-runtime-dump.json" in rows[0].source


def test_build_motion_inventory_bundle_only_row() -> None:
    bundle_extraction = {
        "extractions": {
            "gsap": [
                {"classification": "library-internal"},
                {"classification": "application"},
                {"classification": "application"},
            ]
        }
    }
    rows = teardown.build_motion_inventory(None, None, bundle_extraction)
    assert len(rows) == 1
    assert rows[0].tag == teardown.INFERRED
    assert "2 non-library-internal" in rows[0].params
    assert "bundle-extraction.json" in rows[0].source


def test_build_motion_inventory_preload_probe_rows_are_observed() -> None:
    preload_probe = {
        "captureStatus": "ok",
        "intersectionObservers": [
            {
                "root": None,
                "rootMargin": "0px 0px -20% 0px",
                "threshold": 0.25,
                "targets": [".reveal-1", ".reveal-2"],
                "firstIntersections": [{"selector": ".reveal-1", "ts": 42}],
            }
        ],
        "listeners": [
            {"type": "scroll", "passive": True, "capture": False, "targetKind": "window"},
            {"type": "scroll", "passive": True, "capture": False, "targetKind": "window"},
            {"type": "resize", "passive": False, "capture": False, "targetKind": "window"},
        ],
        "rafCallsPerSecond": [{"second": 0, "count": 5, "origins": []}, {"second": 1, "count": 3, "origins": []}],
    }
    rows = teardown.build_motion_inventory(None, None, None, preload_probe)
    assert all(row.tag == teardown.OBSERVED for row in rows)
    sources = [row.source for row in rows]
    assert "preload-probe.json#intersectionObservers[0]" in sources
    io_row = next(r for r in rows if "intersectionObservers" in r.source)
    assert "2 observed target(s)" in io_row.params
    assert "1 first-intersection(s)" in io_row.params
    listener_rows = {r.effect: r.params for r in rows if r.source == "preload-probe.json#listeners"}
    assert listener_rows["scroll listener registration(s) (pre-navigation probe)"] == "2 registration(s)"
    assert listener_rows["resize listener registration(s) (pre-navigation probe)"] == "1 registration(s)"
    raf_row = next(r for r in rows if r.source == "preload-probe.json#rafCallsPerSecond")
    assert "8 call(s) across 2 sampled second(s)" in raf_row.params


def test_build_motion_inventory_preload_probe_ignored_when_capture_errored() -> None:
    preload_probe = {"captureStatus": "error", "captureError": {"kind": "open-failed"}}
    rows = teardown.build_motion_inventory(None, None, None, preload_probe)
    assert rows == []


# --- graceful handling of missing artifacts --------------------------------


def test_load_json_missing_file_returns_none(tmp_path: Path) -> None:
    assert teardown.load_json(tmp_path, "does-not-exist.json") is None


def test_load_json_malformed_returns_none(tmp_path: Path) -> None:
    _write(tmp_path, "broken.json", "{not valid json")
    assert teardown.load_json(tmp_path, "broken.json") is None


def test_generate_report_on_empty_ref_dir_is_graceful(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    report = teardown.generate_report(ref)
    assert "# Teardown" in report
    assert "unknown" in report.lower()
    # Legacy mode remains explicit when no current recon exists.
    assert "pipeline-state.json" in report


def test_generate_report_uses_current_fast_artifacts(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    _write(
        ref,
        "recon.json",
        {
            "url": "https://example.com",
            "captureStatus": "ok",
            "steps": [{"step": "open", "ok": True}],
            "sections": [{"index": 0, "selector": "main > section", "top": 0, "height": 900}],
            "gpuSurfaces": [],
            "clippedContent": [],
        },
    )
    _write(ref, "tokens-1440.json", {"fonts": [{"value": "Inter / 400"}], "colors": [{"value": "#fff"}]})
    _write(ref, "motion.json", {"lenis": {"detected": True}})
    _write(ref, "motion-summary.json", {"counts": {"transitions": 4}})
    _write(
        ref,
        "fast-qa.json",
        {
            "pass": True,
            "scope": {"mode": "final", "acceptanceEligible": True,
                      "executedWidths": [1440, 768, 390, 1024, 1280, 1600]},
            "widths": {"1440": {"pass": True}},
            "gpu": [],
        },
    )

    report = teardown.generate_report(ref)

    assert "Recon status: ok" in report
    assert "Transitions detected: 4" in report
    assert "main > section" in report
    assert "Final Fast QA: INCOMPLETE" in report  # the observed scroll signal has no motion result
    assert "pipeline-state.json" not in report
    assert "clonability-report.json" not in report


def test_stored_pass_with_unrun_scroll_is_not_teardown_pass(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    _write(ref, "fast-qa.json", {"pass": True, "scope": {"mode": "final", "acceptanceEligible": True,
                                                            "executedWidths": [1440, 768, 390, 1024, 1280, 1600]}})
    _write(ref, "motion.json", {"scrollTrigger": [{"target": ".reveal"}]})
    status = "\n".join(teardown._verification_section(ref))
    assert "Final Fast QA: INCOMPLETE" in status
    assert "Final Fast QA: PASS (" not in status


def test_current_artifacts_win_over_stale_legacy_artifacts(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    _write(
        ref,
        "recon.json",
        {
            "url": "https://current.example",
            "captureStatus": "ok",
            "steps": [],
            "sections": [{"index": 0, "selector": "main.current"}],
        },
    )
    _write(ref, "tokens-1440.json", {})
    _write(ref, "motion-summary.json", {"counts": {"transitions": 1}})
    _write(ref, "motion.json", {"transitions": [{"property": "opacity"}]})
    _write(
        ref,
        "transition-spec.json",
        {
            "transitions": [
                {
                    "id": "stale",
                    "trigger": "load",
                    "target": ".stale",
                    "animation": {"type": "old-effect"},
                }
            ]
        },
    )
    _write(ref, "extracted.json", {"sections": [{"index": 0, "selector": "main.stale"}]})
    _write(ref, "animation-runtime-dump.json", {"gsap": {"tweens": [1]}})

    report = teardown.generate_report(ref)

    assert "main.current" in report
    assert "main.stale" not in report
    assert "motion.json#transitions" in report
    assert "animation-runtime-dump.json#gsap" not in report


def test_iteration_fast_qa_is_not_reported_as_final_pass(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    _write(
        ref,
        "fast-qa.json",
        {
            "pass": True,
            "scope": {"mode": "iteration", "acceptanceEligible": False},
            "widths": {"390": {"pass": True}},
            "gpu": [],
        },
    )

    report = teardown._verification_section(ref)

    rendered = "\n".join(report)
    assert "Final Fast QA: INCOMPLETE" in rendered
    assert "Final Fast QA: PASS" not in rendered


# --- determinism ------------------------------------------------------------


def test_generate_report_is_deterministic(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    _write(
        ref,
        "extracted.json",
        {
            "head": {"url": "https://example.com", "title": "Example"},
            "sections": [
                {"index": 0, "tag": "header", "className": "nav", "childCount": 2, "textPreview": "Hi"},
                {"index": 1, "tag": "section", "className": "hero", "childCount": 3, "textPreview": "Hero"},
            ],
            "fonts": {"faces": [{"family": "Inter"}, {"family": "Inter"}, {"family": "Mono"}]},
            "transitions": [{"id": "x"}],
        },
    )
    _write(
        ref,
        "transition-spec.json",
        {
            "transitions": [
                {
                    "id": "x",
                    "trigger": "scroll",
                    "target": ".hero",
                    "source_chunk": "bundles/a.js",
                    "animation": {"type": "gsap-tween", "duration": "0.4s", "easing": "power2"},
                    "reference_frames": ["a.png"],
                }
            ]
        },
    )
    _write(ref, "pipeline-state.json", {"completed_steps": ["reference", "extraction"], "current_gate": "spec"})
    r1 = teardown.generate_report(ref)
    r2 = teardown.generate_report(ref)
    assert r1 == r2


# --- CLI ---------------------------------------------------------------


def test_teardown_inventories_removed_initial_overlay(tmp_path: Path) -> None:
    _write(tmp_path, "load-lifecycle.json", {"overlays": [
        {"selector": ".fruit-loader", "firstSeenMs": 100, "exitMs": 3500},
        {"selector": ".hero", "firstSeenMs": 0, "exitMs": None},
    ]})
    report = teardown.generate_report(tmp_path)
    initial = report.split("## Initial-load overlays")[1].split("## Typography")[0]
    assert ".fruit-loader" in initial
    assert "OBSERVED" in initial
    assert "load-lifecycle.json" in initial
    assert ".hero" not in initial


def test_cli_writes_default_output_file(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    rc = teardown.main([str(ref)])
    assert rc == 0
    out = ref / "TEARDOWN.md"
    assert out.is_file()
    assert out.read_text(encoding="utf-8").startswith("# Teardown")


def test_cli_writes_custom_output_path(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    out = tmp_path / "custom" / "report.md"
    rc = teardown.main([str(ref), "--out", str(out)])
    assert rc == 0
    assert out.is_file()


def test_cli_missing_ref_dir_returns_usage_error(tmp_path: Path) -> None:
    rc = teardown.main([str(tmp_path / "nope")])
    assert rc == 2


def test_module_entrypoint_dispatches(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    import subprocess

    result = subprocess.run(
        [sys.executable, "-m", "ui_clone.teardown", str(ref)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(Path(__file__).resolve().parents[1]),
    )
    assert result.returncode == 0, result.stderr
    assert (ref / "TEARDOWN.md").is_file()


def test_blocked_recon_is_reported_as_unmeasurable(tmp_path: Path) -> None:
    ref = tmp_path / "site"
    ref.mkdir()
    _write(ref, "recon.json", {
        "url": "https://example.com", "captureStatus": "blocked", "steps": [{"step": "open", "ok": True}],
        "blockedCaptures": [{"phase": "variant", "loadIndex": 1, "width": 1440, "status": 429,
                             "title": "HTTP 429", "evidence": ["http-status-429", "block-text"]}],
    })

    report = teardown.generate_report(ref)

    assert "Recon status: blocked" in report
    assert "Reference capture BLOCKED" in report
    assert "variant load 1 width 1440: status 429, title 'HTTP 429', evidence http-status-429, block-text" in report
