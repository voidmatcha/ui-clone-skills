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

from ui_clone.fast import qa_hover, qa_reveal, qa_reveal_match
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
    assert qa_reveal_match.scroll_offsets(500, 900) == [0]


@pytest.mark.parametrize("height", [901, 5_000, 21_572, 50_000])
def test_scroll_offsets_are_capped_and_reach_the_document_end(height: int) -> None:
    offsets = qa_reveal_match.scroll_offsets(height, 900, max_steps=12)
    assert len(offsets) <= 13
    assert offsets[0] == 0 and offsets[-1] == height
    assert offsets == sorted(set(offsets))


def test_match_reveal_by_text_exact_match() -> None:
    ref = [{"idx": 0, "text": "Our Story"}, {"idx": 1, "text": "no match"}]
    impl = [{"idx": 5, "text": "our story"}]
    matches = qa_reveal_match.match_reveal_by_text(ref, impl)
    assert matches == {0: 5}


def test_match_reveal_by_text_skips_empty_text() -> None:
    ref = [{"idx": 0, "text": ""}]
    impl = [{"idx": 0, "text": ""}]
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {}


@pytest.mark.parametrize("ref_size", [(236, 70), (54, 396)])
def test_vucko_sidebar_link_matches_link_not_its_same_text_wrapper(ref_size: tuple[int, int]) -> None:
    # Retained Vucko C: the animated link and its static child have identical
    # text/size; transformed link bounds can also be farther from their rest size.
    ref = [{"idx": 4, "text": "Next 2026\n\nGoogle", "w": ref_size[0], "h": ref_size[1],
            "signature": "div:nth-of-type(4)>a:nth-of-type(1)"}]
    impl = [
        {"idx": 37, "text": "Next 2026\n\nGoogle", "w": 236, "h": 70,
         "signature": "main:nth-of-type(1)>a:nth-of-type(1)", "opacity": 1, "transform": "none"},
        {"idx": 38, "text": "Next 2026\n\nGoogle", "w": 236, "h": 70,
         "signature": "main:nth-of-type(1)>a:nth-of-type(1)>div:nth-of-type(1)",
         "opacity": 1, "transform": "matrix(1, 0, 0, 1, 0, 0)"},
    ]
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {4: 37}
    # A second link with the same identity is still ambiguous; DOM order is not evidence.
    assert qa_reveal_match.match_reveal_by_text(ref, [*impl, {**impl[0], "idx": 99}]) == {}


def test_article_context_distinguishes_repeated_ctas_without_using_position() -> None:
    headings = ["Communication Arts: How Motion Becomes a Brand's Body Language",
                "Brand Legacy: What Still Shapes Your Motion Today?",
                "Motion Identity Report: How Brands are Recognized by their Motion."]
    ref: list[dict[str, Any]] = [{"idx": n, "text": "Read article", "tag": "p", "articleHeading": heading,
            "sectionHeading": "Home", "w": 101, "h": 36} for n, heading in enumerate(headings)]
    impl = [{**r, "idx": r["idx"] + 10} for r in reversed(ref)]
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {0: 10, 1: 11, 2: 12}
    assert qa_reveal_match.match_reveal_by_text(ref[:1], [{**impl[-1], "articleHeading": "Other article"}]) == {}
    assert qa_reveal_match.match_reveal_by_text(ref[:1], [{**impl[-1], "articleHeading": ""}]) == {}
    assert qa_reveal_match.match_reveal_by_text(ref[:1], [impl[-1], {**impl[-1], "idx": 30}]) == {}


def test_article_probes_capture_the_animated_article_and_its_cta_context() -> None:
    import subprocess

    # Vucko C omitted ARTICLE on impl, leaving the two same-text ref nodes
    # (masonry LI and animated ARTICLE) competing for the sole LI counterpart.
    harness = r"""
const root = {tagName:'HTML', nodeType:1, parentElement:null, previousElementSibling:null,
 matches:()=>false};
const title = 'Brand Legacy: What Still Shapes Your Motion Today?';
const make = (tag, text, parent, width, height) => ({
 tagName:tag, innerText:text, nodeType:1, parentElement:parent, previousElementSibling:null,
 classList:[], id:'', children:[], getAttribute:()=>null, hasAttribute:()=>false,
 matches:()=>false, setAttribute:()=>{},
 getBoundingClientRect:()=>({width,height,left:438,top:1132}),
 closest(selector) { return selector === 'article,[role=article]' ? article : null; },
 querySelector:()=>({textContent:title})
});
const li = make('LI', 'Insights\n\n'+title+'\n\nRead article',root,356,581);
const article = make('ARTICLE',li.innerText,li,320,523);
li.closest = ()=>null;
const cta = make('P','Read article',article,101,36);
const nodes = [li,article,cta];
globalThis.document = {querySelectorAll: selector => nodes.filter(el =>
 selector === '*' || selector.split(',').includes(el.tagName.toLowerCase()))};
globalThis.getComputedStyle = () => ({display:'block',visibility:'visible',opacity:'0',transform:'none'});
globalThis.scrollX = 0; globalThis.scrollY = 0;
process.stdout.write(JSON.stringify([JSON.parse(REF_JS),JSON.parse(IMPL_JS)]));
""".replace("REF_JS", qa_reveal._reveal_candidates_js([])).replace("IMPL_JS", qa_reveal._TEXT_CANDIDATES_JS)
    result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True, timeout=10)
    ref, impl = json.loads(result.stdout)
    assert [c["tag"] for c in impl] == ["li", "article", "p"]
    assert ref[1]["articleHeading"] == impl[2]["articleHeading"] == (
        "brand legacy: what still shapes your motion today?"
    )
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {0: 0, 1: 1, 2: 2}


def test_split_text_group_preserves_its_article_context() -> None:
    fragments = [{"idx": n, "text": text, "parentText": "Read article",
                  "articleHeading": "Brand Legacy", "parentW": 101, "parentH": 36}
                 for n, text in enumerate(("Read", "article"))]
    paragraph = {"idx": 20, "text": "Read article", "articleHeading": "Brand Legacy",
                 "w": 101, "h": 36, "signature": "article:nth-of-type(1)>p:nth-of-type(1)"}
    resolved, unresolved = qa_reveal_match.match_split_text_groups({"ref-paragraph": fragments}, [paragraph])
    assert not unresolved
    assert resolved[0]["impl_parent"]["idx"] == 20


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
    matches = qa_reveal_match.match_reveal_by_text(ref, impl)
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
    matches = qa_reveal_match.match_reveal_by_text(ref, impl)
    assert matches == {39: 126}


def test_match_reveal_by_text_skips_ref_duplicate_with_no_impl_counterpart() -> None:
    ref = [{"idx": 0, "text": "dup"}, {"idx": 1, "text": "dup"}, {"idx": 2, "text": "dup"}]
    impl = [{"idx": 0, "text": "dup"}]
    matches = qa_reveal_match.match_reveal_by_text(ref, impl)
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
    matches = qa_reveal_match.match_reveal_by_text(ref, impl)
    assert matches == {57: 58}


def test_reveal_verdict_pass_when_both_reveal() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    impl = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    status, _ = qa_reveal_match.reveal_verdict(ref, impl)
    assert status == "pass"


def test_reveal_verdict_fails_static_impl() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    impl = [{"opacity": 1, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    status, reason = qa_reveal_match.reveal_verdict(ref, impl)
    assert status == "fail"
    assert "statically" in reason


def test_reveal_verdict_fails_never_revealing_impl() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    impl = [{"opacity": 0, "transform": "none"}, {"opacity": 0, "transform": "none"}]
    status, reason = qa_reveal_match.reveal_verdict(ref, impl)
    assert status == "fail"
    assert "never reveals" in reason


def test_reveal_verdict_skips_when_ref_never_reveals() -> None:
    ref = [{"opacity": 0, "transform": "none"}, {"opacity": 0, "transform": "none"}]
    impl = [{"opacity": 0, "transform": "none"}, {"opacity": 1, "transform": "none"}]
    status, _ = qa_reveal_match.reveal_verdict(ref, impl)
    assert status == "skip"


def test_is_hidden_style_offset_transform() -> None:
    assert qa_reveal_match._is_hidden_style(1.0, "matrix(1, 0, 0, 1, 0, 40)") is True
    assert qa_reveal_match._is_hidden_style(1.0, "none") is False
    assert qa_reveal_match._is_hidden_style(0.0, "none") is True


def test_run_reveal_trigger_no_candidates_passes(monkeypatch: Any) -> None:
    qa = MagicMock()
    qa._scroll_to = MagicMock()
    qa._eval_text.return_value = "[]"
    qa._unwrap_eval_json.return_value = []
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)
    assert row["pass"] is True
    assert row["name"] == "reveal-trigger"


@pytest.mark.parametrize("raw", ["", "not JSON", "{}", "null"])
def test_reveal_candidate_extraction_failure_is_unmeasurable(raw: str, tmp_path: Path) -> None:
    from ui_clone.fast import qa as real_qa

    fake_qa = MagicMock()
    fake_qa._eval_text.return_value = raw
    fake_qa._unwrap_eval_json.side_effect = real_qa._unwrap_eval_json
    row = qm._run_reveal_trigger("ref", "impl", None, tmp_path, fake_qa)
    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert row["detail"] == "reveal candidate extraction failed on ref"
    evidence = json.loads(Path(row["evidencePath"]).read_text())
    assert evidence["passes"][0]["error"] == row["detail"]


@pytest.mark.parametrize("returncode", [1, 124])
def test_reveal_candidate_browser_failure_is_unmeasurable(monkeypatch: Any, returncode: int) -> None:
    from ui_clone.fast import qa as real_qa
    from ui_clone.fast import qa_browser

    monkeypatch.setattr(qa_browser, "_run_agent_browser", lambda args: subprocess.CompletedProcess(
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
    js = qa_reveal._reveal_candidates_js([])
    assert "transitionDuration" not in js
    assert "animationName" not in js


def test_opacity_zero_image_without_text_is_not_a_reveal_candidate() -> None:
    """An image can be hidden on the reference but cannot join text-only impl probes."""
    import subprocess

    js = qa_reveal._reveal_candidates_js([])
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
    js = qa_reveal._reveal_candidates_js([])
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
    ref_js = qa_reveal._reveal_candidates_js([])
    assert "ariaHidden: el.getAttribute('aria-hidden')" in ref_js
    assert "ariaHidden: el.getAttribute('aria-hidden')" in qa_reveal._TEXT_CANDIDATES_JS
    assert "getAttribute('aria-hidden') === 'true'" not in ref_js
    assert "getAttribute('aria-hidden') === 'true'" not in qa_reveal._TEXT_CANDIDATES_JS


def test_reveal_matching_uses_aria_hidden_only_to_break_an_exact_tie() -> None:
    ref = [{"idx": 1, "text": "ring", "w": 100, "h": 100, "ariaHidden": "true"}]
    impl = [
        {"idx": 8, "text": "ring", "w": 100, "h": 100, "ariaHidden": None},
        {"idx": 9, "text": "ring", "w": 100, "h": 100, "ariaHidden": "true"},
    ]
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {1: 9}


def test_sample_reveal_states_pair_interleaves_ref_and_impl_per_offset(monkeypatch: Any) -> None:
    # Root-cause regression: 4/42 pairs failed EVEN in a same-site self-compare
    # (ref vs. ref), reproducing on the post-reload confirm pass too — a
    # deterministic ordering bias, not a random race. Cause: sweeping ref
    # through every offset before starting impl means impl accumulates far
    # more real elapsed time since ITS OWN page load before its "offset 0" is
    # ever sampled, letting a load-relative-timer / generous-rootMargin reveal
    # finish on impl before ref (sampled first, sooner) shows the same state.
    # The sampler must scroll+sample both sides TOGETHER at each offset.
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _s: None)
    qa = MagicMock()
    call_order: list[str] = []
    def _record_eval(session: str, _js: str) -> str:
        call_order.append(f"eval:{session}")
        return "{}"

    qa._scroll_to.side_effect = lambda session, _offset: call_order.append(f"scroll:{session}")
    qa._eval_text.side_effect = _record_eval
    qa._unwrap_eval_json.return_value = {}

    qa_reveal._sample_reveal_states_pair("ref", "impl", [0, 900], "REF_JS", "IMPL_JS", qa)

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


def _late_reveal_run(monkeypatch: Any, ref_at: float, impl_at: float) -> tuple[tuple[str, str], int]:
    """Two pages whose one element turns visible the given seconds after the last scroll."""
    now = [0.0]
    scrolled = {"ref": 0.0, "impl": 0.0}
    looks = [0]
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    qa = MagicMock()

    def scroll(session: str, offset: int) -> None:
        scrolled[session] = now[0] if offset else float("inf")

    def look(session: str, _js: str) -> dict[str, Any]:
        looks[0] += 1
        shown = now[0] - scrolled[session] >= {"ref": ref_at, "impl": impl_at}[session]
        return {"0" if session == "ref" else "7": {"opacity": 1.0 if shown else 0.0, "transform": "none"}}

    qa._scroll_to.side_effect = scroll
    qa._eval_text.side_effect = look
    qa._unwrap_eval_json.side_effect = lambda value: value
    ref, impl = qa_reveal._sample_reveal_states_pair("ref", "impl", [0, 900], "", "", qa, [(["0"], ["7"])])
    assert ref is not None and len(ref["0"]) == len(impl["7"])
    return qa_reveal_match.reveal_verdict(ref["0"], impl["7"]), looks[0]


def test_reveal_caught_between_the_two_pages_is_looked_at_again(monkeypatch: Any) -> None:
    # Same transition on both pages, ending within a frame of the single look: the page read second or
    # first could still be hidden, and the clone was failed as "never reveals".
    assert _late_reveal_run(monkeypatch, 0.35, 0.36)[0][0] == "pass"
    assert _late_reveal_run(monkeypatch, 0.36, 0.35)[0][0] == "pass"


def test_reveal_that_never_comes_still_fails_and_costs_a_bounded_wait(monkeypatch: Any) -> None:
    (status, reason), looks = _late_reveal_run(monkeypatch, 0.3, float("inf"))
    assert (status, reason) == ("fail", "impl never reveals the element after scrolling it into view")
    assert looks == 2 * (2 + qa_reveal.REVEAL_LATE_POLLS)


def test_waiting_stops_as_soon_as_the_late_page_catches_up(monkeypatch: Any) -> None:
    verdict, looks = _late_reveal_run(monkeypatch, 0.35, 0.36)
    assert verdict[0] == "pass"
    assert looks == 2 * (2 + 1)


def test_waiting_has_a_limit_for_the_whole_page_and_skips_a_dead_reference(monkeypatch: Any) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _s: None)
    count = 8
    offsets = list(range(count + 1))
    pairs = [([str(i)], [str(i)]) for i in range(count)]

    def run(ref_dies: bool) -> int:
        qa = MagicMock()
        at, looks = [0], [0]
        qa._scroll_to.side_effect = lambda _session, offset: at.__setitem__(0, offset)

        def look(session: str, _js: str) -> Any:
            looks[0] += 1
            if ref_dies and session == "ref" and at[0]:
                return None
            # One more element appears per scroll stop, and never on the clone.
            return {str(i): {"opacity": 1.0 if session == "ref" and i < at[0] else 0.0, "transform": "none"}
                    for i in range(count)}

        qa._eval_text.side_effect = look
        qa._unwrap_eval_json.side_effect = lambda value: value
        ref, _ = qa_reveal._sample_reveal_states_pair("ref", "impl", offsets, "", "", qa, pairs)
        assert (ref is None) is ref_dies
        return looks[0]

    assert count * qa_reveal.REVEAL_LATE_POLLS > qa_reveal.REVEAL_LATE_POLLS_TOTAL
    assert run(False) == 2 * (len(offsets) + qa_reveal.REVEAL_LATE_POLLS_TOTAL)
    assert run(True) == 2 * len(offsets)


def test_reveals_that_agree_are_not_looked_at_again(monkeypatch: Any) -> None:
    assert _late_reveal_run(monkeypatch, 0.3, 0.3) == (("pass", "reveal parity observed"), 4)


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
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _s: None)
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


def test_failed_reference_reveal_sample_is_unmeasurable(monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _s: None)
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
    row = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa)
    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert row["detail"] == "reveal state sample extraction failed on ref"
    evidence = json.loads(Path(row["evidencePath"]).read_text())["passes"][0]
    assert evidence["error"] == row["detail"]
    assert evidence["diagnostics"]["refCandidates"] == ref_candidates
    assert evidence["diagnostics"]["refSamples"] is None
    assert evidence["diagnostics"]["implSamples"]["3"][0]["opacity"] == 1


def test_run_reveal_trigger_flaky_failure_does_not_reproduce_on_confirm_pass(monkeypatch: Any) -> None:
    # Root-cause regression: a failure caused by sampling-timing race (e.g. an
    # above-the-fold "splash" reveal sampled a beat later on one side than
    # the other) does not reproduce on an independent, freshly reloaded pass
    # and must NOT be reported — only a failure confirmed on both passes is
    # a real defect.
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _s: None)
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
    assert qa_hover.hover_style_changed(before, after) is True


def test_hover_style_changed_no_delta() -> None:
    before = {"color": "rgb(0, 0, 0)", "opacity": "1", "transform": "none"}
    after = {"color": "rgb(0, 0, 0)", "opacity": "1", "transform": "none"}
    assert qa_hover.hover_style_changed(before, after) is False


def test_hover_style_changed_opacity_within_epsilon_is_not_a_change() -> None:
    before = {"opacity": "1"}
    after = {"opacity": "0.995"}
    assert qa_hover.hover_style_changed(before, after) is False


def test_select_transition_targets_dedupes_and_caps() -> None:
    transitions = [{"example": f".card-{i}", "property": "color"} for i in range(3)]
    transitions += [{"example": ".card-0", "property": "opacity"}]  # duplicate selector
    targets = qa_hover.select_transition_targets(transitions, max_targets=2)
    assert len(targets) == 2
    assert targets[0]["example"] == ".card-0"


def test_select_transition_targets_accepts_recon_and_legacy_selectors() -> None:
    current = {"target": "#toggle", "property": "background-color", "duration": "0.2s"}
    legacy = {"example": ".legacy", "property": "color"}
    transitions: list[dict[str, Any]] = [
        {}, {"target": 123}, {"target": " "}, current,
        {"example": " #toggle "}, legacy,
        {"target": "#toggle", "example": ".ignored"},
    ]
    assert qa_hover.select_transition_targets(transitions) == [current, legacy]


def test_transition_fires_result_pass_when_all_fire() -> None:
    entries = [{"selector": ".a", "outcome": "pass"}, {"selector": ".b", "outcome": "skip"}]
    row = qa_hover.transition_fires_result(entries)
    assert row["pass"] is True
    assert row["name"] == "transition-fires"


def test_transition_fires_result_fail_when_one_does_not_fire() -> None:
    entries = [{"selector": ".a", "outcome": "pass"}, {"selector": ".b", "outcome": "fail"}]
    row = qa_hover.transition_fires_result(entries)
    assert row["pass"] is False
    assert ".b" in row["detail"]


def test_transition_fires_missing_impl_selector_fails(monkeypatch: Any) -> None:
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda session, _selector, _qa: (True, {}, {}) if session == "ref" else None)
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
    same_style = {f: "1" for f in qa_hover.HOVER_STYLE_FIELDS}
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda *_args: (False, same_style, same_style))
    motion = {"transitions": [{"example": ".btn", "property": "color", "count": 5}]}
    row = qm._run_transition_fires("ref", "impl", motion, qa)
    assert row["pass"] is True
    assert row["entries"][0]["outcome"] == "skip"


@pytest.mark.parametrize("selector_key", ["target", "example"])
def test_run_transition_fires_detects_dead_impl_transition(monkeypatch: Any, selector_key: str) -> None:
    qa = MagicMock()
    ref_before = {f: "1" for f in qa_hover.HOVER_STYLE_FIELDS}
    ref_after = {**ref_before, "color": "rgb(255,0,0)"}
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda session, *_args: (
        (True, ref_before, ref_after) if session == "ref" else (False, ref_before, ref_before)
    ))
    motion = {"transitions": [{selector_key: ".btn", "property": "color", "duration": "0.2s"}]}
    row = qm._run_transition_fires("ref", "impl", motion, qa)
    assert row["pass"] is False
    assert row["entries"][0]["outcome"] == "fail"
    assert row["entries"][0]["selector"] == ".btn"


def test_run_transition_fires_unmatched_selector_on_ref(monkeypatch: Any) -> None:
    qa = MagicMock()
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda *_args: None)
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
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {1: 8}
    assert qa_reveal_match.match_reveal_by_text(ref, impl[:1]) == {}


def test_section_heading_can_identify_rebuilt_section_without_preserved_classes() -> None:
    ref = [{"idx": 1, "text": "underground", "sectionHeading": "Technology"}]
    impl = [
        {"idx": 2, "text": "underground", "sectionHeading": "About"},
        {"idx": 8, "text": "underground", "sectionHeading": "Technology"},
    ]
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {1: 8}


def test_partial_unmatched_reveals_cannot_pass(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        qa_reveal,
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
    row = qa_reveal._reveal_trigger_pass("ref", "impl", None, qa)
    assert row["checked"] == 0
    assert row["unresolved"][0]["text"] == "absent"


@pytest.mark.parametrize("include_matched", [False, True])
def test_unresolved_reveal_retains_candidate_and_sample_evidence(
    tmp_path: Path, monkeypatch: Any, include_matched: bool,
) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    monkeypatch.setattr(qa_reveal, "_annotate_reveal_text_variance", lambda entries, *_: entries)
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._doc_height.return_value = 1800.0
    candidate = {
        "text": "work", "sectionKey": "navigation", "sectionHeading": "Navigation",
        "x": 10, "y": 20, "w": 100, "h": 30, "opacity": 0, "transform": "none",
        "ariaHidden": None,
    }
    ref = [{**candidate, "idx": 0, "signature": "main>nav>a"}]
    impl = [
        {**candidate, "idx": 3, "signature": "main>nav>a"},
        {**candidate, "idx": 4, "signature": "main>nav>a>span"},
    ]
    ref_states: list[dict[str, Any]] = []
    impl_states: list[dict[str, Any]] = []
    if include_matched:
        ref.append({**candidate, "idx": 1, "text": "our story"})
        impl.append({**candidate, "idx": 5, "text": "our story"})
        ref_states = [{"1": {"opacity": opacity, "transform": "none"}} for opacity in [0, 1, 1]]
        impl_states = [{"5": {"opacity": opacity, "transform": "none"}} for opacity in [0, 1, 1]]
    evals, unwrapped = _pass_sequence(ref, impl, ref_states, impl_states)
    qa._eval_text.side_effect = evals
    qa._unwrap_eval_json.side_effect = unwrapped
    out_dir = tmp_path / "qa-attempts" / "attempt-a" / "checks" / "1440"

    row = qm._run_reveal_trigger("ref", "impl", None, out_dir, qa)

    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["checked"] == int(include_matched)
    assert row["failures"] == []
    assert row["reasonCounts"] == {qa_reveal_match._NO_COUNTERPART: 1}
    assert "diagnostics" not in row
    path = Path(row["evidencePath"])
    assert path.parent == out_dir
    evidence = json.loads(path.read_text())
    assert evidence["schemaVersion"] == 1
    assert len(evidence["passes"]) == 1
    captured = evidence["passes"][0]["diagnostics"]
    assert captured["refCandidates"] == ref
    assert captured["implCandidates"] == impl
    assert captured["implCandidateExtractionSucceeded"] is True
    assert captured["matches"] == ([{"refIdx": 1, "implIdx": 5}] if include_matched else [])
    assert captured["groupMatches"] == []
    assert captured["requestedScrollOffsets"] == ([0, 900, 1800] if include_matched else [])
    assert captured["refSamples"] == ({"1": [s["1"] for s in ref_states]} if include_matched else {})
    assert captured["implSamples"] == ({"5": [s["5"] for s in impl_states]} if include_matched else {})


def test_ambiguous_confirmation_retains_both_passes(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._doc_height.return_value = 1800.0
    ref = [{"idx": 0, "text": "our story", "opacity": 0, "transform": "none"}]
    impl = [{"idx": 3, "text": "our story", "opacity": 1, "transform": "none"}]
    ambiguous_impl = [*impl, {**impl[0], "idx": 4}]
    ref_states = [{"0": {"opacity": opacity, "transform": "none"}} for opacity in [0, 1, 1]]
    impl_states = [{"3": {"opacity": 1, "transform": "none"}} for _ in range(3)]
    eval1, unwrap1 = _pass_sequence(ref, impl, ref_states, impl_states)
    eval2, unwrap2 = _pass_sequence(ref, ambiguous_impl, [], [])
    qa._eval_text.side_effect = eval1 + eval2
    qa._unwrap_eval_json.side_effect = unwrap1 + unwrap2

    row = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa)

    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["failures"] == []
    assert len(row["observedFailures"]) == 1
    first, second = json.loads(Path(row["evidencePath"]).read_text())["passes"]
    assert first["diagnostics"]["matches"] == [{"refIdx": 0, "implIdx": 3}]
    assert first["diagnostics"]["refSamples"]["0"] == [s["0"] for s in ref_states]
    assert second["diagnostics"]["implCandidates"] == ambiguous_impl
    assert second["diagnostics"]["matches"] == []
    assert second["unresolved"][0]["reason"] == qa_reveal_match._NO_COUNTERPART


def test_reveal_evidence_write_error_preserves_verdict(tmp_path: Path) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    original = {"name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": "ambiguous"}

    row = qa_reveal._retain_reveal_evidence(dict(original), blocked, [])

    assert {key: row[key] for key in original} == original
    assert "evidencePath" not in row
    assert "could not retain reveal evidence" in row["evidenceError"]


def test_confirmation_extraction_error_retains_first_pass(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    first = {
        "checked": 1, "note": None,
        "failures": [{"candidateId": "pair", "category": "never-reveals"}],
        "diagnostics": {"refCandidates": [{"idx": 0, "text": "our story"}]},
    }
    second = {"error": "reveal candidate extraction failed on ref"}
    monkeypatch.setattr(qa_reveal, "_reveal_trigger_pass", MagicMock(side_effect=[first, second]))

    row = qm._run_reveal_trigger("ref", "impl", None, tmp_path, MagicMock())

    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert row["detail"] == second["error"]
    assert json.loads(Path(row["evidencePath"]).read_text())["passes"] == [first, second]


def test_confirmation_missing_evidence_cannot_be_timing_noise(monkeypatch: Any) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        qa_reveal,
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
    assert qa_reveal_match.match_reveal_by_text(
        [{"idx": 1, "text": "underground", "sectionKey": "section_technology"}],
        [{"idx": 8, "text": "underground"}],
    ) == {}



def test_unmatched_candidate_does_not_hide_confirmed_matched_failure(monkeypatch: Any) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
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
    ref_states = [{"0": {"opacity": opacity, "transform": "none"}} for opacity in [0, 1, 1] + [1] * qa_reveal.REVEAL_LATE_POLLS]
    impl_states = [{"3": {"opacity": 0, "transform": "none"}} for _ in range(3 + qa_reveal.REVEAL_LATE_POLLS)]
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
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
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
    monkeypatch.setattr(qa_reveal, "_sample_reveal_states_pair", lambda *_: samples)
    row = qa_reveal._reveal_trigger_pass("ref", "impl", None, qa)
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
    monkeypatch.setattr(qa_reveal, "_reveal_trigger_pass", lambda *_: {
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
        qa_reveal, "_reveal_trigger_pass",
        lambda *_: {"checked": 2, "matched": 2, "failures": [], "note": None, "unresolved": list(unresolved)},
    )
    monkeypatch.setattr(qa_reveal, "_annotate_reveal_text_variance", lambda entries, *_: entries)
    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), MagicMock())
    assert row["status"] == "unmeasurable" and row["pass"] is False  # counting never turns a reason into a limit
    assert row["reasonCounts"] == {
        "no unambiguous semantic/text counterpart": 7, "text-differs-per-load": 2}
    assert row["singleCharacterTexts"] == 8


def test_reveal_confirmation_unresolved_also_carries_reason_counts(monkeypatch: Any) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    first: dict[str, Any] = {"checked": 1, "matched": 1, "note": None, "unresolved": [], "outcomes": [],
             "failures": [{"text": "zinc", "candidateId": "c1", "category": "never-reveals", "reason": "static"}]}
    second: dict[str, Any] = {"checked": 1, "matched": 1, "note": None, "unresolved": [], "outcomes": [], "failures": []}
    monkeypatch.setattr(qa_reveal, "_reveal_trigger_pass", MagicMock(side_effect=[first, second]))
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
