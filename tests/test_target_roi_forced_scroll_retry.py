"""Regression: capture_target_roi must retry when a forced replay scroll misses.

Root cause (ref-vs-ref click-state self-comparison against
https://2024.feconf.kr/, selector `section:nth-of-type(4) ul li:nth-child(3)
button`): the reference side resolves the click target with a three-tier
search (direct match, scrollIntoView per candidate, then a fixed-step and a
curated-position scroll sweep). The implementation side instead scrolls to
the exact scrollY the reference side settled at (`forcedScrollY`) and,
before this fix, ALL THREE of those retry tiers were gated on
`forcedScrollY === null` — so a forced-position miss (a few px of layout
drift from image reflow, a webfont swap, a still-animating sticky header —
enough to happen twice loading the SAME page) went straight to
UNMEASURABLE with zero retry margin, asymmetric with the reference side's
search. This is exactly the class of bug that made a self-test (ref==impl)
fail.

video-transition-compare.sh has no jsdom/browser test harness — every
existing capture_target_roi test in tests/test_video_compare_roi.py is
structural (asserts on the embedded JS source), so these tests follow the
same convention: assert the retry-chain source no longer gates on
forcedScrollY, and that a forced-position miss retries at the same forced
position before ever falling through to the reference side's full sweep.
"""

from __future__ import annotations

from pathlib import Path

VIDEO_COMPARE = (
    Path(__file__).resolve().parents[1] / "scripts" / "verify" / "video-transition-compare.sh"
)


def _capture_target_roi_source() -> str:
    script = VIDEO_COMPARE.read_text(encoding="utf-8")
    return script.split("capture_target_roi() {", 1)[1].split(
        "\n}\n\ntarget_center_from_rect", 1
    )[0]


def test_scroll_into_view_fallback_no_longer_skipped_when_scroll_is_forced() -> None:
    capture = _capture_target_roi_source()
    # The old code read `if (!el && forcedScrollY === null) {` immediately
    # before the scrollIntoView-per-candidate loop, and the same guard
    # gated the fixed-step and curated-position sweeps below it. None of
    # those three retry tiers may still be unconditionally skipped in
    # forced-scroll mode.
    assert "if (!el && forcedScrollY === null) {" not in capture
    assert "if (!el && matches.length && forcedScrollY === null) {" not in capture


def test_forced_scroll_gets_its_own_settle_and_retry_before_full_sweep() -> None:
    capture = _capture_target_roi_source()
    forced_retry = capture.split(
        "if (!el && forcedScrollY !== null) {", 1
    )[1].split("if (!el) {", 1)[0]
    assert "await settle();" in forced_retry
    assert "forcedMatchIndex !== null && matches[forcedMatchIndex]" in forced_retry
    assert "scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' })" in forced_retry
    assert "'forced-position-settled-after-retry'" in forced_retry

    # The forced-position retry must run BEFORE the reference side's
    # unconditional scrollIntoView/sweep/probe chain, not instead of it —
    # both sides end up with the same full search available.
    forced_index = capture.index("if (!el && forcedScrollY !== null) {")
    generic_scroll_into_view_index = capture.index(
        "for (const candidate of matches) {\n        if (!rendered(candidate)) continue;"
    )
    sweep_index = capture.index("const scrollStep = Math.max(400, Math.floor(innerHeight * 0.75));")
    probe_index = capture.index("fallbackReason = 'scroll-probe-visible-match';")
    assert forced_index < generic_scroll_into_view_index < sweep_index < probe_index


def test_forced_scroll_state_unavailable_reason_is_reached_only_after_all_retries() -> None:
    capture = _capture_target_roi_source()
    assert (
        "reason: forcedScrollY !== null ? 'forced-scroll-state-unavailable' : unavailableReason"
        in capture
    )
    # That terminal reason line must come after every retry tier, not
    # instead of them.
    terminal_index = capture.index("const unavailableReason =")
    probe_index = capture.index("fallbackReason = 'scroll-probe-visible-match';")
    assert probe_index < terminal_index
