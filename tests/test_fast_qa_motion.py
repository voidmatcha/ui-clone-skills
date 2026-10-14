"""ui_clone.fast.qa_motion — pure-logic tests with the browser mocked.

Covers the three ported checks' decision logic directly (keyframes diffing,
reveal-trigger text matching + hidden/visible classification, transition-fires
hover-delta classification) plus the orchestration functions with
``ui_clone.fast.qa``'s browser primitives monkeypatched, so no agent-browser
session is required.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from ui_clone.fast import qa_motion as qm

# --------------------------------------------------------------------------
# keyframes-diff
# --------------------------------------------------------------------------


def test_keyframe_step_diffs_flags_changed_property() -> None:
    ref = [{"stop": "0%", "opacity": "0"}, {"stop": "100%", "opacity": "1"}]
    impl = [{"stop": "0%", "opacity": "0"}, {"stop": "100%", "opacity": "0.5"}]
    diffs = qm.keyframe_step_diffs(ref, impl)
    assert diffs == [{"stop": "100%", "prop": "opacity", "ref": "1", "impl": "0.5"}]


def test_keyframe_step_diffs_tolerates_small_numeric_drift() -> None:
    ref = [{"stop": "50%", "transform": "translateY(10px)"}]
    impl = [{"stop": "50%", "transform": "translateY(10.03px)"}]
    assert qm.keyframe_step_diffs(ref, impl) == []


def test_keyframe_step_diffs_exact_match_for_non_numeric_props() -> None:
    ref = [{"stop": "0%", "animationTimingFunction": "ease-in"}]
    impl = [{"stop": "0%", "animationTimingFunction": "ease-out"}]
    diffs = qm.keyframe_step_diffs(ref, impl)
    assert len(diffs) == 1
    assert diffs[0]["prop"] == "animationTimingFunction"


def test_keyframes_diff_result_only_checks_used_keyframes() -> None:
    ref_kf = {
        "fadeIn": [{"stop": "0%", "opacity": "0"}, {"stop": "100%", "opacity": "1"}],
        "unusedSpin": [{"stop": "0%", "transform": "rotate(0deg)"}],
    }
    impl_kf = {"fadeIn": [{"stop": "0%", "opacity": "0"}, {"stop": "100%", "opacity": "1"}]}
    result = qm.keyframes_diff_result(ref_kf, {"fadeIn"}, impl_kf)
    assert result["pass"] is True
    assert result["missing"] == []


def test_keyframes_diff_result_flags_missing_used_keyframe() -> None:
    ref_kf = {"fadeIn": [{"stop": "0%", "opacity": "0"}]}
    result = qm.keyframes_diff_result(ref_kf, {"fadeIn"}, {})
    assert result["pass"] is False
    assert result["missing"] == ["fadeIn"]
    assert result["name"] == "keyframes-diff"


def test_run_keyframes_diff_orchestration(monkeypatch: Any) -> None:
    ref_payload = json.dumps({"keyframes": {"fadeIn": [{"stop": "0%", "opacity": "0"}]}, "used": ["fadeIn"]})
    impl_payload = json.dumps({"keyframes": {}, "used": []})
    qa = MagicMock()
    qa._eval_text.side_effect = [ref_payload, impl_payload]
    qa._unwrap_eval_json.side_effect = [json.loads(ref_payload), json.loads(impl_payload)]
    row = qm._run_keyframes_diff("ref-sess", "impl-sess", qa)
    assert row["pass"] is False
    assert row["missing"] == ["fadeIn"]


# --------------------------------------------------------------------------
# reveal-trigger
# --------------------------------------------------------------------------


def test_scroll_offsets_short_page_is_single_step() -> None:
    assert qm.scroll_offsets(500, 900) == [0]


def test_scroll_offsets_caps_at_max_steps() -> None:
    offsets = qm.scroll_offsets(50_000, 900, max_steps=12)
    assert len(offsets) <= 12
    assert offsets[0] == 0


def test_match_reveal_by_text_exact_match() -> None:
    ref = [{"idx": 0, "text": "Our Story"}, {"idx": 1, "text": "no match"}]
    impl = [{"idx": 5, "text": "our story"}]
    matches = qm.match_reveal_by_text(ref, impl)
    assert matches == {0: 5}


def test_match_reveal_by_text_skips_empty_text() -> None:
    ref = [{"idx": 0, "text": ""}]
    impl = [{"idx": 0, "text": ""}]
    assert qm.match_reveal_by_text(ref, impl) == {}


def test_match_reveal_by_text_refuses_duplicates_without_identity() -> None:
    # DOM order alone cannot resolve repeated labels.
    ref = [
        {"idx": 0, "text": "hero copy"},
        {"idx": 4, "text": "hero copy"},
        {"idx": 9, "text": "unique"},
    ]
    impl = [
        {"idx": 10, "text": "hero copy"},
        {"idx": 20, "text": "hero copy"},
        {"idx": 30, "text": "unique"},
    ]
    matches = qm.match_reveal_by_text(ref, impl)
    assert matches == {9: 30}


def test_match_reveal_by_text_prefers_hidden_candidate_on_size_tie() -> None:
    # Root-cause regression: a hidden wrapper DIV and its only child commonly
    # share the exact same text AND exact same rendered size (the wrapper's
    # box == its single child's box). impl's broader candidate scan also
    # picks up an ALWAYS-VISIBLE ancestor container sharing that same
    # concatenated text and (since it too just wraps the same content) the
    # same size — confirmed live on 2024.feconf.kr with a "다양성 ..." paragraph:
    # its hidden wrapper (1110x190) tied in size with an always-visible
    # ancestor (1110x190). Picking whichever came first in DOM order landed
    # on the always-visible ancestor and read as "impl already shows it at
    # load" on a same-site self-compare. On an exact size tie, the candidate
    # that is ALSO hidden-at-this-moment must win.
    ref = [{"idx": 39, "text": "diversity blurb", "w": 1110, "h": 190}]
    impl = [
        {"idx": 125, "text": "diversity blurb", "w": 1110, "h": 190, "opacity": 1, "transform": "none"},
        {"idx": 126, "text": "diversity blurb", "w": 1110, "h": 190, "opacity": 0, "transform": "matrix(1,0,0,1,0,20)"},
    ]
    matches = qm.match_reveal_by_text(ref, impl)
    assert matches == {39: 126}


def test_match_reveal_by_text_skips_ref_duplicate_with_no_impl_counterpart() -> None:
    ref = [{"idx": 0, "text": "dup"}, {"idx": 1, "text": "dup"}, {"idx": 2, "text": "dup"}]
    impl = [{"idx": 0, "text": "dup"}]
    matches = qm.match_reveal_by_text(ref, impl)
    assert matches == {}


def test_match_reveal_by_text_prefers_same_size_duplicate_over_decoy() -> None:
    # Root-cause regression: 2024.feconf.kr's hero "Speaker" section heading
    # (normalized text "speaker a", 944x52, duplicated across a foreground H2
    # + a decorative DIV wrapper — confirmed live) normalizes to the SAME
    # text as a completely unrelated small tab-filter button/list item also
    # labeled "Speaker" (116x37 / 88x25) a few hundred px away. Plain DOM-order
    # (ordinal) matching picked the decoy first because it appears earlier in
    # the document — even a same-site self-compare then failed on it, since
    # the decoy obviously doesn't share the heading's reveal behavior.
    # Matching by closest bounding-box size must prefer the real, same-size
    # duplicate counterpart over the same-text, wrong-size decoy.
    ref = [{"idx": 57, "text": "speaker a", "w": 944, "h": 52}]
    impl = [
        {"idx": 50, "text": "speaker a", "w": 116, "h": 37},  # decoy: tab button
        {"idx": 51, "text": "speaker a", "w": 88, "h": 25},  # decoy: tab list item
        {"idx": 58, "text": "speaker a", "w": 944, "h": 52},  # true counterpart
    ]
    matches = qm.match_reveal_by_text(ref, impl)
    assert matches == {57: 58}


def test_reveal_verdict_pass_when_both_reveal() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    impl = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    status, _ = qm.reveal_verdict(ref, impl)
    assert status == "pass"


def test_reveal_verdict_fails_static_impl() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    impl = [{"opacity": 1, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    status, reason = qm.reveal_verdict(ref, impl)
    assert status == "fail"
    assert "statically" in reason


def test_reveal_verdict_fails_never_revealing_impl() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    impl = [{"opacity": 0, "transform": "none"}, {"opacity": 0, "transform": "none"}]
    status, reason = qm.reveal_verdict(ref, impl)
    assert status == "fail"
    assert "never reveals" in reason


def test_reveal_verdict_skips_when_ref_never_reveals() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 0, "transform": "none"}]
    impl = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    status, _ = qm.reveal_verdict(ref, impl)
    assert status == "skip"


def test_is_hidden_style_offset_transform() -> None:
    assert qm._is_hidden_style(1.0, "matrix(1, 0, 0, 1, 0, 40)") is True
    assert qm._is_hidden_style(1.0, "none") is False
    assert qm._is_hidden_style(0.0, "none") is True


def test_run_reveal_trigger_no_candidates_passes(monkeypatch: Any) -> None:
    qa = MagicMock()
    qa._scroll_to = MagicMock()
    qa._eval_text.return_value = "[]"
    qa._unwrap_eval_json.return_value = []
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["pass"] is True
    assert row["name"] == "reveal-trigger"


@pytest.mark.parametrize("raw", ["", "not JSON", "{}", "null"])
def test_reveal_candidate_extraction_failure_is_unmeasurable(raw: str) -> None:
    from ui_clone.fast import qa as real_qa

    fake_qa = MagicMock()
    fake_qa._eval_text.return_value = raw
    fake_qa._unwrap_eval_json.side_effect = real_qa._unwrap_eval_json
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), fake_qa)
    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert row["detail"] == "reveal candidate extraction failed on ref"


@pytest.mark.parametrize("returncode", [1, 124])
def test_reveal_candidate_browser_failure_is_unmeasurable(monkeypatch: Any, returncode: int) -> None:
    from ui_clone.fast import qa as real_qa

    monkeypatch.setattr(real_qa, "_run_agent_browser", lambda args: subprocess.CompletedProcess(
        args, returncode, stdout="", stderr="eval failed",
    ))
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), real_qa)
    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert row["detail"] == "reveal candidate extraction failed on ref"


def test_reveal_candidates_js_does_not_require_declared_transition() -> None:
    # Regression: 2024.feconf.kr's live ref reveals ~58 elements on scroll
    # (App.tsx's setupReveal()) that carry NO CSS transitionDuration/
    # animationName at load — the reveal's transition is applied by JS only
    # at trigger time, not declared upfront. An earlier version of this probe
    # additionally required hasTimedTransition/hasAnimation before tagging a
    # hidden-at-load candidate, so it found 0 candidates on that site and
    # reveal-trigger silently passed with nothing checked. The candidate
    # collector must accept ANY hidden-at-load element regardless of whether
    # a transition/animation is declared yet — the sweep itself (not this
    # filter) is what proves or disproves a real reveal.
    js = qm._reveal_candidates_js([])
    assert "transitionDuration" not in js
    assert "animationName" not in js


def test_opacity_zero_image_without_text_is_not_a_reveal_candidate() -> None:
    """An image can be hidden on the reference but cannot join text-only impl probes."""
    import subprocess

    js = qm._reveal_candidates_js([])
    harness = """
const root = {tagName:'HTML', nodeType:1, parentElement:null, previousElementSibling:null};
const image = {
  tagName:'IMG', nodeType:1, parentElement:root, previousElementSibling:null,
  innerText:'', classList:[], id:'',
  getAttribute: () => null, hasAttribute: () => false,
  closest: () => null, matches: () => false,
  getBoundingClientRect: () => ({width:100,height:80,left:0,top:0}),
  setAttribute: () => {}
};
globalThis.document = {querySelectorAll: () => [image]};
globalThis.getComputedStyle = () => ({display:'block',visibility:'visible',opacity:'0',transform:'none'});
globalThis.scrollX = 0; globalThis.scrollY = 0;
process.stdout.write(REVEAL_JS);
""".replace("REVEAL_JS", js)
    result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == []


def test_parallax_only_candidate_is_routed_without_a_false_reveal_pass() -> None:
    js = qm._reveal_candidates_js([])
    assert "plugins.includes('parallax')" in js
    assert "!plugins.includes('reveal')" in js
    assert "parallaxOnly" in js

    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._doc_height.side_effect = [1800.0, 1800.0]
    ref = [{"idx": 0, "text": "class a", "parallaxOnly": True,
            "opacity": 1, "transform": "matrix(1, 0, 0, 1, 0, 90)"}]
    impl = [{"idx": 3, "text": "class a"}]
    states = [{"0": {"opacity": 1, "transform": "matrix(1, 0, 0, 1, 0, 90)"}},
              {"0": {"opacity": 1, "transform": "matrix(1, 0, 0, 1, 0, -90)"}},
              {"0": {"opacity": 1, "transform": "none"}}]
    impl_states = [{"3": {"opacity": 1, "transform": "matrix(1, 0, 0, 1, 0, 90)"}},
                   {"3": {"opacity": 1, "transform": "matrix(1, 0, 0, 1, 0, -90)"}},
                   {"3": {"opacity": 1, "transform": "none"}}]
    evals, unwraps = _pass_sequence(ref, impl, states, impl_states)
    qa._eval_text.side_effect = evals
    qa._unwrap_eval_json.side_effect = unwraps
    result = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert result["pass"] is False
    assert result["status"] == "unmeasurable"
    assert result["checked"] == 0
    assert result["failures"] == []
    assert result["unresolved"][0]["status"] == "routed"


def test_reveal_candidate_collectors_keep_aria_hidden_visuals() -> None:
    ref_js = qm._reveal_candidates_js([])
    assert "ariaHidden: el.getAttribute('aria-hidden')" in ref_js
    assert "ariaHidden: el.getAttribute('aria-hidden')" in qm._TEXT_CANDIDATES_JS
    assert "getAttribute('aria-hidden') === 'true'" not in ref_js
    assert "getAttribute('aria-hidden') === 'true'" not in qm._TEXT_CANDIDATES_JS


def test_reveal_matching_uses_aria_hidden_only_to_break_an_exact_tie() -> None:
    ref = [{"idx": 1, "text": "ring", "w": 100, "h": 100, "ariaHidden": "true"}]
    impl = [
        {"idx": 8, "text": "ring", "w": 100, "h": 100, "ariaHidden": None},
        {"idx": 9, "text": "ring", "w": 100, "h": 100, "ariaHidden": "true"},
    ]
    assert qm.match_reveal_by_text(ref, impl) == {1: 9}


def test_sample_reveal_states_pair_interleaves_ref_and_impl_per_offset(monkeypatch: Any) -> None:
    # Root-cause regression: 4/42 pairs failed EVEN in a same-site self-compare
    # (ref vs. ref), reproducing on the post-reload confirm pass too — a
    # deterministic ordering bias, not a random race. Cause: sweeping ref
    # through every offset before starting impl means impl accumulates far
    # more real elapsed time since ITS OWN page load before its "offset 0" is
    # ever sampled, letting a load-relative-timer / generous-rootMargin reveal
    # finish on impl before ref (sampled first, sooner) shows the same state.
    # The sampler must scroll+sample both sides TOGETHER at each offset.
    monkeypatch.setattr(qm.time, "sleep", lambda _s: None)
    qa = MagicMock()
    call_order: list[str] = []
    def _record_eval(session: str, _js: str) -> str:
        call_order.append(f"eval:{session}")
        return "{}"

    qa._scroll_to.side_effect = lambda session, _offset: call_order.append(f"scroll:{session}")
    qa._eval_text.side_effect = _record_eval
    qa._unwrap_eval_json.return_value = {}

    qm._sample_reveal_states_pair("ref", "impl", [0, 900], "REF_JS", "IMPL_JS", qa)

    # Each offset's ref work must complete before impl's for that SAME offset
    # is even started — not "all of ref's offsets, then all of impl's".
    assert call_order == [
        "scroll:ref",
        "scroll:impl",
        "eval:ref",
        "eval:impl",
        "scroll:ref",
        "scroll:impl",
        "eval:ref",
        "eval:impl",
    ]


def _pass_sequence(
    ref_candidates: list[dict[str, Any]],
    impl_candidates: list[dict[str, Any]],
    ref_states: list[dict[str, Any]],
    impl_states: list[dict[str, Any]],
) -> tuple[list[str], list[Any]]:
    """Build the (eval_text, unwrap_eval_json) side-effect lists for ONE
    ``_reveal_trigger_pass`` call, in call order: ref candidates, impl
    candidates, then per-offset samples INTERLEAVED (ref, impl, ref, impl,
    ...) — the sampler scrolls+samples both sides together at each offset
    rather than sweeping one side fully before the other — then two cleanup
    evals (whose return value is unused)."""
    assert len(ref_states) == len(impl_states)
    eval_returns = [json.dumps(ref_candidates), json.dumps(impl_candidates)]
    unwrap_returns: list[Any] = [ref_candidates, impl_candidates]
    for ref_state, impl_state in zip(ref_states, impl_states, strict=True):
        eval_returns += [json.dumps(ref_state), json.dumps(impl_state)]
        unwrap_returns += [ref_state, impl_state]
    eval_returns += ["true", "true"]
    return eval_returns, unwrap_returns


def test_run_reveal_trigger_end_to_end_detects_static_impl(monkeypatch: Any) -> None:
    monkeypatch.setattr(qm.time, "sleep", lambda _s: None)
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._scroll_to = MagicMock()
    qa._reload = MagicMock()
    qa._doc_height.side_effect = [1800.0, 1800.0, 1800.0, 1800.0]

    ref_candidates = [{"idx": 0, "text": "our story", "opacity": 0, "transform": "none"}]
    impl_candidates = [{"idx": 3, "text": "our story"}]
    # offsets for a 1800px doc at 900 viewport height -> [0, 900, 1800] (<=12)
    ref_states = [
        {"0": {"opacity": 0, "transform": "none"}},
        {"0": {"opacity": 1, "transform": "none"}},
        {"0": {"opacity": 1, "transform": "none"}},
    ]
    impl_states = [
        {"3": {"opacity": 1, "transform": "none"}},
        {"3": {"opacity": 1, "transform": "none"}},
        {"3": {"opacity": 1, "transform": "none"}},
    ]
    # A genuine defect (impl statically visible at load) reproduces on both
    # the first pass AND the post-reload confirm pass.
    eval1, unwrap1 = _pass_sequence(ref_candidates, impl_candidates, ref_states, impl_states)
    eval2, unwrap2 = _pass_sequence(ref_candidates, impl_candidates, ref_states, impl_states)
    qa._eval_text.side_effect = eval1 + eval2
    qa._unwrap_eval_json.side_effect = unwrap1 + unwrap2

    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["pass"] is False
    assert row["checked"] == 1
    assert "statically" in row["failures"][0]["reason"]
    qa._reload.assert_any_call("ref")
    qa._reload.assert_any_call("impl")


def test_failed_reference_reveal_sample_is_unmeasurable(monkeypatch: Any) -> None:
    monkeypatch.setattr(qm.time, "sleep", lambda _s: None)
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._doc_height.return_value = 900.0
    ref_candidates = [{"idx": 0, "text": "our story", "opacity": 0, "transform": "none"}]
    impl_candidates = [{"idx": 3, "text": "our story"}]
    evals, unwrapped = _pass_sequence(
        ref_candidates, impl_candidates,
        [{"0": {"opacity": 0, "transform": "none"}}],
        [{"3": {"opacity": 1, "transform": "none"}}],
    )
    unwrapped[2] = None  # reference sample eval failed at offset 0
    qa._eval_text.side_effect = evals
    qa._unwrap_eval_json.side_effect = unwrapped
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert row["detail"] == "reveal state sample extraction failed on ref"


def test_run_reveal_trigger_flaky_failure_does_not_reproduce_on_confirm_pass(monkeypatch: Any) -> None:
    # Root-cause regression: a failure caused by sampling-timing race (e.g. an
    # above-the-fold "splash" reveal sampled a beat later on one side than
    # the other) does not reproduce on an independent, freshly reloaded pass
    # and must NOT be reported — only a failure confirmed on both passes is
    # a real defect.
    monkeypatch.setattr(qm.time, "sleep", lambda _s: None)
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._scroll_to = MagicMock()
    qa._reload = MagicMock()
    qa._doc_height.side_effect = [1800.0, 1800.0, 1800.0, 1800.0]

    ref_candidates = [{"idx": 0, "text": "hero copy", "opacity": 0, "transform": "none"}]
    impl_candidates = [{"idx": 3, "text": "hero copy"}]

    # Pass 1: race — impl's first sample already reads revealed.
    ref_states_1 = [
        {"0": {"opacity": 0, "transform": "none"}},
        {"0": {"opacity": 1, "transform": "none"}},
        {"0": {"opacity": 1, "transform": "none"}},
    ]
    impl_states_1 = [
        {"3": {"opacity": 1, "transform": "none"}},
        {"3": {"opacity": 1, "transform": "none"}},
        {"3": {"opacity": 1, "transform": "none"}},
    ]
    # Pass 2 (post-reload): both sides sampled cleanly hidden -> revealed.
    ref_states_2 = [
        {"0": {"opacity": 0, "transform": "none"}},
        {"0": {"opacity": 1, "transform": "none"}},
        {"0": {"opacity": 1, "transform": "none"}},
    ]
    impl_states_2 = [
        {"3": {"opacity": 0, "transform": "none"}},
        {"3": {"opacity": 1, "transform": "none"}},
        {"3": {"opacity": 1, "transform": "none"}},
    ]
    eval1, unwrap1 = _pass_sequence(ref_candidates, impl_candidates, ref_states_1, impl_states_1)
    eval2, unwrap2 = _pass_sequence(ref_candidates, impl_candidates, ref_states_2, impl_states_2)
    qa._eval_text.side_effect = eval1 + eval2
    qa._unwrap_eval_json.side_effect = unwrap1 + unwrap2

    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["pass"] is True
    assert row["failures"] == []
    assert "did not reproduce" in row["detail"]


def test_run_reveal_trigger_passes_js_driven_reveal_with_no_declared_transition(monkeypatch: Any) -> None:
    # Regression companion to test_reveal_candidates_js_does_not_require_declared_transition:
    # a candidate like feconf's `.op_0` divs (opacity 0 at load, IO-driven JS
    # reveal, no CSS transitionDuration/animationName ever recorded in the
    # candidate payload) must still be checked end-to-end and pass when both
    # sides reveal it correctly.
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._scroll_to = MagicMock()
    qa._doc_height.side_effect = [1800.0, 1800.0]

    ref_candidates = [{"idx": 0, "text": "speaker lineup", "opacity": 0, "transform": "translateY(20px)"}]
    impl_candidates = [{"idx": 7, "text": "speaker lineup"}]

    ref_states = [
        {"0": {"opacity": 0, "transform": "translateY(20px)"}},
        {"0": {"opacity": 1, "transform": "none"}},
        {"0": {"opacity": 1, "transform": "none"}},
    ]
    impl_states = [
        {"7": {"opacity": 0, "transform": "translateY(20px)"}},
        {"7": {"opacity": 1, "transform": "none"}},
        {"7": {"opacity": 1, "transform": "none"}},
    ]
    eval_returns, unwrap_returns = _pass_sequence(ref_candidates, impl_candidates, ref_states, impl_states)
    qa._eval_text.side_effect = eval_returns
    qa._unwrap_eval_json.side_effect = unwrap_returns

    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["pass"] is True
    assert row["checked"] == 1
    assert row["failures"] == []


# --------------------------------------------------------------------------
# transition-fires
# --------------------------------------------------------------------------


def test_hover_style_changed_detects_color_delta() -> None:
    before = {"color": "rgb(0, 0, 0)", "opacity": "1", "transform": "none"}
    after = {"color": "rgb(255, 0, 0)", "opacity": "1", "transform": "none"}
    assert qm.hover_style_changed(before, after) is True


def test_hover_style_changed_no_delta() -> None:
    before = {"color": "rgb(0, 0, 0)", "opacity": "1", "transform": "none"}
    after = {"color": "rgb(0, 0, 0)", "opacity": "1", "transform": "none"}
    assert qm.hover_style_changed(before, after) is False


def test_hover_style_changed_opacity_within_epsilon_is_not_a_change() -> None:
    before = {"opacity": "1"}
    after = {"opacity": "0.995"}
    assert qm.hover_style_changed(before, after) is False


def test_select_transition_targets_dedupes_and_caps() -> None:
    transitions = [{"example": f".card-{i}", "property": "color"} for i in range(3)]
    transitions += [{"example": ".card-0", "property": "opacity"}]  # duplicate selector
    targets = qm.select_transition_targets(transitions, max_targets=2)
    assert len(targets) == 2
    assert targets[0]["example"] == ".card-0"


def test_transition_fires_result_pass_when_all_fire() -> None:
    entries = [{"selector": ".a", "outcome": "pass"}, {"selector": ".b", "outcome": "skip"}]
    row = qm.transition_fires_result(entries)
    assert row["pass"] is True
    assert row["name"] == "transition-fires"


def test_transition_fires_result_fail_when_one_does_not_fire() -> None:
    entries = [{"selector": ".a", "outcome": "pass"}, {"selector": ".b", "outcome": "fail"}]
    row = qm.transition_fires_result(entries)
    assert row["pass"] is False
    assert ".b" in row["detail"]


def test_transition_fires_missing_impl_selector_fails(monkeypatch: Any) -> None:
    monkeypatch.setattr(qm, "_measure_hover_delta", lambda session, _selector, _qa: (True, {}, {}) if session == "ref" else None)
    row = qm._run_transition_fires("ref", "impl", {"transitions": [{"example": ".missing", "property": "color"}]}, MagicMock())
    assert row["pass"] is False
    assert row["entries"][0]["outcome"] == "fail"
    assert row["entries"][0]["reason"] == "selector not found on impl"


def test_run_transition_fires_no_transitions_recorded() -> None:
    qa = MagicMock()
    row = qm._run_transition_fires("ref", "impl", {}, qa)
    assert row["pass"] is True
    assert row["entries"] == []


def test_run_transition_fires_skips_when_ref_shows_no_delta(monkeypatch: Any) -> None:
    qa = MagicMock()
    qa._run_agent_browser = MagicMock()
    same_style = json.dumps({f: "1" for f in qm.HOVER_STYLE_FIELDS})
    qa._eval_text.return_value = same_style
    qa._unwrap_eval_json.return_value = json.loads(same_style)
    motion = {"transitions": [{"example": ".btn", "property": "color", "count": 5}]}
    row = qm._run_transition_fires("ref", "impl", motion, qa)
    assert row["pass"] is True
    assert row["entries"][0]["outcome"] == "skip"


def test_run_transition_fires_detects_dead_impl_transition(monkeypatch: Any) -> None:
    qa = MagicMock()
    qa._run_agent_browser = MagicMock()
    ref_before = json.dumps({f: "1" for f in qm.HOVER_STYLE_FIELDS})
    ref_after = {**json.loads(ref_before), "color": "rgb(255,0,0)"}
    impl_before = json.loads(ref_before)
    impl_after = json.loads(ref_before)  # impl: no change on hover
    qa._eval_text.side_effect = [
        ref_before,
        json.dumps(ref_after),
        json.dumps(impl_before),
        json.dumps(impl_after),
    ]
    qa._unwrap_eval_json.side_effect = [
        json.loads(ref_before),
        ref_after,
        impl_before,
        impl_after,
    ]
    motion = {"transitions": [{"example": ".btn", "property": "color", "count": 5}]}
    row = qm._run_transition_fires("ref", "impl", motion, qa)
    assert row["pass"] is False
    assert row["entries"][0]["outcome"] == "fail"


def test_run_transition_fires_unmatched_selector_on_ref() -> None:
    qa = MagicMock()
    qa._run_agent_browser = MagicMock()
    qa._eval_text.return_value = "null"
    qa._unwrap_eval_json.return_value = None
    motion = {"transitions": [{"example": ".missing", "property": "color", "count": 1}]}
    row = qm._run_transition_fires("ref", "impl", motion, qa)
    assert row["pass"] is True
    assert row["entries"][0]["outcome"] == "unmatched"


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def test_run_motion_checks_restores_scroll_and_returns_three_rows(monkeypatch: Any) -> None:
    fake_qa = MagicMock()
    fake_qa.DEFAULT_VIEWPORT_HEIGHT = 900
    fake_qa._eval_text.return_value = "null"
    fake_qa._unwrap_eval_json.return_value = None
    fake_qa._doc_height.return_value = 900.0
    monkeypatch.setitem(__import__("sys").modules, "ui_clone.fast.qa", fake_qa)
    # `from ui_clone.fast import qa` reads the package attribute once the real
    # module has been imported by another test, so patch that too.
    import ui_clone.fast as fast_pkg

    monkeypatch.setattr(fast_pkg, "qa", fake_qa, raising=False)

    rows = qm.run_motion_checks(
        "ref-sess", "impl-sess", width=1440, out_dir=Path("/tmp/out"), recon=None, motion=None
    )
    names = {row["name"] for row in rows}
    assert names == {"keyframes-diff", "reveal-trigger", "transition-fires"}
    reveal = next(row for row in rows if row["name"] == "reveal-trigger")
    assert reveal["pass"] is False and reveal["status"] == "unmeasurable"
    assert all(row["pass"] for row in rows) is False
    assert fake_qa._scroll_to.call_count >= 2
    fake_qa._scroll_to.assert_any_call("ref-sess", 0)
    fake_qa._scroll_to.assert_any_call("impl-sess", 0)


@pytest.mark.parametrize("ref,impl", [("200", "200px"), ("100px", "100"), ("-1.5", "-1.50px")])
def test_stroke_dashoffset_user_units_equal_px(ref: str, impl: str) -> None:
    assert (
        qm.keyframe_step_diffs(
            [{"stop": "100%", "stroke-dashoffset": ref}],
            [{"stop": "100%", "stroke-dashoffset": impl}],
        )
        == []
    )


@pytest.mark.parametrize("impl", ["200%", "200em", "calc(200px)", "201px", "200.001px", ""])
def test_stroke_dashoffset_preserves_context_and_numeric_differences(impl: str) -> None:
    assert qm.keyframe_step_diffs(
        [{"stop": "100%", "stroke-dashoffset": "200"}],
        [{"stop": "100%", "stroke-dashoffset": impl}],
    )


def test_unitless_px_normalization_does_not_apply_to_other_properties() -> None:
    assert qm.keyframe_step_diffs(
        [{"stop": "100%", "width": "200"}], [{"stop": "100%", "width": "200px"}]
    )


def test_repeated_reveal_text_matches_semantic_section_before_size() -> None:
    ref = [{"idx": 1, "text": "underground", "sectionKey": "section_technology", "w": 200, "h": 40}]
    impl = [
        {"idx": 2, "text": "underground", "sectionKey": "section_about", "w": 200, "h": 40},
        {"idx": 8, "text": "underground", "sectionKey": "section_technology", "w": 210, "h": 40},
    ]
    assert qm.match_reveal_by_text(ref, impl) == {1: 8}
    assert qm.match_reveal_by_text(ref, impl[:1]) == {}


def test_section_heading_can_identify_rebuilt_section_without_preserved_classes() -> None:
    ref = [{"idx": 1, "text": "underground", "sectionHeading": "Technology"}]
    impl = [
        {"idx": 2, "text": "underground", "sectionHeading": "About"},
        {"idx": 8, "text": "underground", "sectionHeading": "Technology"},
    ]
    assert qm.match_reveal_by_text(ref, impl) == {1: 8}


def test_partial_unmatched_reveals_cannot_pass(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        qm,
        "_reveal_trigger_pass",
        lambda *_: {
            "checked": 1,
            "matched": 1,
            "failures": [],
            "note": None,
            "unresolved": [{"text": "underground", "reason": "ambiguous"}],
        },
    )
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), MagicMock())
    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["unresolved"][0]["text"] == "underground"


def test_unmatched_reveal_pass_records_unresolved_candidates() -> None:
    qa = MagicMock()
    qa._unwrap_eval_json.side_effect = [[{"idx": 1, "text": "absent"}], []]
    row = qm._reveal_trigger_pass("ref", "impl", None, qa)
    assert row["checked"] == 0
    assert row["unresolved"][0]["text"] == "absent"


def test_confirmation_missing_evidence_cannot_be_timing_noise(monkeypatch: Any) -> None:
    monkeypatch.setattr(qm.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        qm,
        "_reveal_trigger_pass",
        MagicMock(
            side_effect=[
                {
                    "checked": 1,
                    "failures": [{"candidateId": "x", "category": "never-reveals"}],
                    "note": None,
                },
                {"checked": 0, "failures": [], "note": "no candidates"},
            ]
        ),
    )
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), MagicMock())
    assert row["pass"] is False
    assert row["status"] == "unmeasurable"



def test_known_section_cannot_match_unidentified_same_text_candidate() -> None:
    assert qm.match_reveal_by_text(
        [{"idx": 1, "text": "underground", "sectionKey": "section_technology"}],
        [{"idx": 8, "text": "underground"}],
    ) == {}



def test_unmatched_candidate_does_not_hide_confirmed_matched_failure(monkeypatch: Any) -> None:
    monkeypatch.setattr(qm.time, "sleep", lambda _: None)
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._doc_height.side_effect = [1800.0] * 4
    ref_candidates = [
        {"idx": 0, "text": "zinc", "sectionKey": "section_minerals", "opacity": 0},
        {"idx": 1, "text": "underground", "sectionKey": "section_technology", "opacity": 0},
    ]
    impl_candidates = [
        {"idx": 3, "text": "zinc", "sectionKey": "section_minerals", "opacity": 0},
        {"idx": 4, "text": "underground", "sectionKey": "section_about", "opacity": 1},
    ]
    ref_states = [{"0": {"opacity": opacity, "transform": "none"}} for opacity in [0, 1, 1]]
    impl_states = [{"3": {"opacity": 0, "transform": "none"}} for _ in range(3)]
    eval1, unwrap1 = _pass_sequence(ref_candidates, impl_candidates, ref_states, impl_states)
    eval2, unwrap2 = _pass_sequence(ref_candidates, impl_candidates, ref_states, impl_states)
    qa._eval_text.side_effect = eval1 + eval2
    qa._unwrap_eval_json.side_effect = unwrap1 + unwrap2
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["checked"] == 1
    assert [failure["text"] for failure in row["failures"]] == ["zinc"]
    assert row["failures"][0]["category"] == "never-reveals"
    assert row["observedFailures"] == row["failures"]
    assert [entry["text"] for entry in row["unresolved"]] == ["underground"]
    assert qa._reload.call_count == 2


@pytest.mark.parametrize("status", ["pass", "fail", "skip", "missing"])
def test_reveal_pass_records_every_matched_pair_outcome(monkeypatch: Any, status: str) -> None:
    monkeypatch.setattr(qm.time, "sleep", lambda _: None)
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._doc_height.side_effect = [1800.0, 1800.0]
    ref_candidates = [{"idx": 0, "text": "zinc", "signature": "section>div>p"}]
    impl_candidates = [{"idx": 3, "text": "zinc", "signature": "section>p"}]
    qa._unwrap_eval_json.side_effect = [ref_candidates, impl_candidates]
    ref_seq = [{"opacity": value, "transform": "none"} for value in [0, 1, 1]]
    impl_seq = [{"opacity": value, "transform": "none"} for value in [0, 1, 1]]
    if status == "fail":
        impl_seq = [{"opacity": 0, "transform": "none"}] * 3
    elif status == "skip":
        ref_seq = [{"opacity": 0, "transform": "none"}] * 3
    samples = ({"0": ref_seq}, {} if status == "missing" else {"3": impl_seq})
    monkeypatch.setattr(qm, "_sample_reveal_states_pair", lambda *_: samples)
    row = qm._reveal_trigger_pass("ref", "impl", None, qa)
    assert len(row["outcomes"]) == 1
    outcome = row["outcomes"][0]
    assert outcome["status"] == status
    assert outcome["candidateId"] == "ref:text=zinc|path=section>div>p|impl:text=zinc|path=section>p"
    assert row["checked"] == (1 if status in {"pass", "fail"} else 0)
    assert bool(row["unresolved"]) == (status == "missing")
    if status == "fail":
        assert row["failures"][0]["candidateId"] == outcome["candidateId"]
        assert outcome["category"] == "never-reveals"


def test_initial_non_revealing_pair_remains_inapplicable(monkeypatch: Any) -> None:
    monkeypatch.setattr(qm, "_reveal_trigger_pass", lambda *_: {
        "checked": 0, "matched": 1, "failures": [], "note": None, "unresolved": [],
        "outcomes": [{"candidateId": "closed-modal", "status": "skip"}],
    })
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), MagicMock())
    assert row["pass"] is True
    assert row["checked"] == 0


def test_reveal_unresolved_receipt_counts_each_reason_and_single_character_texts(monkeypatch: Any) -> None:
    unresolved = (
        [{"text": ch, "reason": "no unambiguous semantic/text counterpart"} for ch in "believe"]
        + [{"text": "Rotating headline", "reason": "text-differs-per-load"}]
        + [{"text": "x", "reason": "text-differs-per-load"}]
    )
    monkeypatch.setattr(
        qm, "_reveal_trigger_pass",
        lambda *_: {"checked": 2, "matched": 2, "failures": [], "note": None, "unresolved": list(unresolved)},
    )
    monkeypatch.setattr(qm, "_annotate_reveal_text_variance", lambda entries, *_: entries)
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), MagicMock())
    assert row["status"] == "unmeasurable" and row["pass"] is False  # counting never turns a reason into a limit
    assert row["reasonCounts"] == {
        "no unambiguous semantic/text counterpart": 7, "text-differs-per-load": 2}
    assert row["singleCharacterTexts"] == 8


def test_reveal_confirmation_unresolved_also_carries_reason_counts(monkeypatch: Any) -> None:
    monkeypatch.setattr(qm.time, "sleep", lambda _: None)
    first: dict[str, Any] = {"checked": 1, "matched": 1, "note": None, "unresolved": [], "outcomes": [],
             "failures": [{"text": "zinc", "candidateId": "c1", "category": "never-reveals", "reason": "static"}]}
    second: dict[str, Any] = {"checked": 1, "matched": 1, "note": None, "unresolved": [], "outcomes": [], "failures": []}
    monkeypatch.setattr(qm, "_reveal_trigger_pass", MagicMock(side_effect=[first, second]))
    qa = MagicMock()
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["status"] == "unmeasurable" and row["reasonCounts"] == {
        "first failing pair absent from confirmation outcomes": 1}
    assert row["singleCharacterTexts"] == 0


def test_tier_message_names_the_dominant_unresolved_reason() -> None:
    from ui_clone.fast import checker_limits as cl

    check = {"name": "reveal-trigger", "pass": False, "status": "unmeasurable",
             "reasonCounts": {"no unambiguous semantic/text counterpart": 55}}
    tier = cl.completion_tier({
        "pass": False, "health": {"pass": True}, "opaqueFrames": {"pass": True}, "gpu": [],
        "widths": {"1440": {"width": 1440, "pass": False, "heightPass": True, "checks": [check], "sections": [], "slices": []}},
    })
    assert tier["tier"] == cl.TIER_INCOMPLETE
    assert any("55 x no unambiguous semantic/text counterpart" in reason for reason in tier["incompleteReasons"])
