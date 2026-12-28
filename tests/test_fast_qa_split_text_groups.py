"""Regression: split-text reveals are compared as one paragraph, not letter by letter.

On run4 the reveal-trigger check reported "55 x no unambiguous semantic/text counterpart":
the unresolved candidates were the one-character spans of a single split-text paragraph, and
a letter repeats across the paragraph so no span can match its clone twin on its own. The
spans are grouped under the paragraph they sit in; the paragraph's text and reveal timing are
compared. A fragment that cannot be grouped stays unresolved.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_motion as qm
from ui_clone.fast import qa_reveal, qa_reveal_match

REF_PARENT = "html:nth-of-type(1)>body:nth-of-type(1)>div:nth-of-type(5)>section:nth-of-type(2)>div:nth-of-type(1)>p:nth-of-type(2)"
IMPL_PARENT = "html:nth-of-type(1)>body:nth-of-type(1)>main:nth-of-type(1)>p:nth-of-type(1)"
PARAGRAPH = "eat tea"  # e, a, t, t, e, a: every letter repeats, so no span matches alone
SECTION = {"sectionKey": "philosophy", "sectionHeading": "philosophy"}


def _ref_fragments(parent: str = REF_PARENT, text: str = PARAGRAPH) -> list[dict[str, Any]]:
    letters = [ch for ch in text if ch != " "]
    return [
        {"idx": i, "text": ch, "signature": f"{parent}>span:nth-of-type({i + 1})", "parentSignature": parent,
         "parentText": text, "parentW": 400, "parentH": 60, "opacity": 0.0, "transform": "none",
         "x": 10 + 8 * i, "y": 100, "w": 8, "h": 20, **SECTION}
        for i, ch in enumerate(letters)
    ]


def _impl_paragraph(text: str = PARAGRAPH, parent: str = IMPL_PARENT, split: bool = True) -> list[dict[str, Any]]:
    paragraph = {"idx": 0, "text": text, "signature": parent, "opacity": 1.0, "transform": "none",
                 "x": 10, "y": 100, "w": 400, "h": 60, **SECTION}
    if not split:
        return [paragraph]
    letters = [ch for ch in text if ch != " "]
    return [paragraph] + [
        {"idx": i + 1, "text": ch, "signature": f"{parent}>span:nth-of-type({i + 1})", "opacity": 0.12, "transform": "none",
         "x": 10 + 8 * i, "y": 100, "w": 8, "h": 20, **SECTION}
        for i, ch in enumerate(letters)
    ]


class _FakeQa:
    """Serves candidates and per-offset samples through the agent-browser helper surface the pass uses."""

    DEFAULT_VIEWPORT_HEIGHT = 900

    def __init__(self, ref: list[dict[str, Any]], impl: list[dict[str, Any]], impl_visible_at_load: bool = False) -> None:
        self.ref, self.impl, self.impl_visible_at_load = ref, impl, impl_visible_at_load
        self.offset = {"ref": 0, "impl": 0}

    def _scroll_to(self, session: str, offset: int) -> None:
        self.offset[session] = offset

    def _doc_height(self, _session: str) -> int:
        return 3000

    def _reload(self, _session: str) -> None:
        return None

    def _unwrap_eval_json(self, raw: str) -> Any:
        return json.loads(raw)

    def _eval_text(self, session: str, js: str) -> str:
        if js in (qa_reveal._REVEAL_CLEANUP_JS, qa_reveal._TEXT_CLEANUP_JS):
            return "true"
        if js == qa_reveal._TEXT_CANDIDATES_JS:
            return json.dumps(self.ref if session == "ref" else self.impl)
        if "data-ui-clone-reveal-probe" in js and "MAX" in js:
            return json.dumps(self.ref)
        if js == qa_reveal._REVEAL_SAMPLE_JS:  # reference: hidden at load, revealed once scrolled
            shown = self.offset["ref"] > 0
            return json.dumps({str(c["idx"]): {"opacity": 1.0 if shown else 0.0, "transform": "none"} for c in self.ref})
        shown = self.offset["impl"] > 0 or self.impl_visible_at_load
        return json.dumps({str(c["idx"]): {"opacity": 1.0 if shown else 0.12, "transform": "none"} for c in self.impl})


def _pass(monkeypatch: pytest.MonkeyPatch, qa: _FakeQa) -> dict[str, Any]:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _seconds: None)
    return qa_reveal._reveal_trigger_pass("ref", "impl", None, qa)


def test_run4_shaped_fragments_group_under_their_paragraph() -> None:
    saved = [
        {"text": ch, "signature": f"{REF_PARENT}>span:nth-of-type({i + 2})", "reason": "no unambiguous semantic/text counterpart"}
        for i, ch in enumerate("believegreatproducts")
    ]

    groups, rest = qa_reveal_match.group_split_fragments([dict(entry, idx=i) for i, entry in enumerate(saved)])

    assert list(groups) == [REF_PARENT]
    assert len(groups[REF_PARENT]) == len(saved)
    assert rest == []


def test_a_lone_fragment_and_non_span_candidates_are_not_groups() -> None:
    lone = {"idx": 0, "text": "x", "signature": "html>body>p:nth-of-type(1)>span:nth-of-type(1)"}
    heading = {"idx": 1, "text": "x", "signature": "html>body>h1:nth-of-type(1)"}
    word = {"idx": 2, "text": "two words", "signature": "html>body>p:nth-of-type(2)>span:nth-of-type(1)"}
    other_a = {"idx": 3, "text": "a", "signature": "html>body>p:nth-of-type(3)>span:nth-of-type(1)"}

    groups, rest = qa_reveal_match.group_split_fragments([lone, heading, word, other_a])

    assert groups == {}
    assert rest == [lone, heading, word, other_a]


def test_matching_paragraph_makes_the_group_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _pass(monkeypatch, _FakeQa(_ref_fragments(), _impl_paragraph()))

    assert result["unresolved"] == []
    assert result["failures"] == []
    assert result["checked"] == 1  # one paragraph, not six letters
    assert result["matched"] == 1
    outcome = result["outcomes"][0]
    assert outcome["status"] == "pass" and outcome["fragments"] == 6
    assert "text-group=eat tea" in outcome["candidateId"]


def test_paragraph_shown_statically_in_the_clone_fails_after_two_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _seconds: None)
    qa = _FakeQa(_ref_fragments(), _impl_paragraph(), impl_visible_at_load=True)

    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)

    assert row["pass"] is False
    assert [f["category"] for f in row["failures"]] == ["static-at-load"]
    assert row["failures"][0]["text"] == PARAGRAPH


def test_clone_paragraph_with_other_text_leaves_one_unresolved_group(monkeypatch: pytest.MonkeyPatch) -> None:
    ref = _ref_fragments()
    result = _pass(monkeypatch, _FakeQa(ref, _impl_paragraph(text="tea eat tea")))

    assert result["checked"] == 0
    assert len(result["unresolved"]) == 1  # was one entry per fragment
    entry = result["unresolved"][0]
    assert entry["fragments"] == len(ref)
    assert entry["signature"] == REF_PARENT and entry["reason"] == "no unambiguous semantic/text counterpart"
    summary = qa_reveal.unresolved_summary(result["unresolved"])
    assert summary["reasonCounts"] == {"no unambiguous semantic/text counterpart": 1}


def test_two_equal_clone_paragraphs_are_ambiguous_and_stay_unresolved() -> None:
    twin = [dict(c, idx=c["idx"] + 100, signature=c["signature"].replace("main", "aside")) for c in _impl_paragraph(split=False)]
    groups, _ = qa_reveal_match.group_split_fragments(_ref_fragments())

    resolved, unresolved = qa_reveal_match.match_split_text_groups(groups, _impl_paragraph(split=False) + twin)

    assert resolved == []
    assert [e["fragments"] for e in unresolved] == [6]


def test_a_visible_word_wrapper_does_not_show_its_hidden_letters() -> None:
    letters = _impl_paragraph()
    for letter in letters[1:]:
        letter["signature"] = letter["signature"].replace(">span", ">div:nth-of-type(1)>div")
    wrapper = {**letters[0], "idx": 90, "text": "eat", "signature": f"{IMPL_PARENT}>div:nth-of-type(1)"}
    groups, _ = qa_reveal_match.group_split_fragments(_ref_fragments())

    resolved, _ = qa_reveal_match.match_split_text_groups(groups, [*letters, wrapper])

    assert [c["idx"] for c in resolved[0]["impl"]] == [1, 2, 3, 4, 5, 6]


def test_the_paragraph_is_matched_by_its_tag_too() -> None:
    link = {**_impl_paragraph(split=False)[0], "idx": 70, "signature": IMPL_PARENT.replace("p:nth", "a:nth")}
    groups, _ = qa_reveal_match.group_split_fragments(_ref_fragments())

    resolved, _ = qa_reveal_match.match_split_text_groups(groups, [link, *_impl_paragraph()])

    assert resolved[0]["impl_parent"]["idx"] == 0


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_the_probe_groups_inline_div_letters_but_not_block_divs(tmp_path: Path) -> None:
    letter = "<div style='display:inline-block;opacity:0'>{}</div>"
    word = "<div style='display:inline-block'>{}</div>"
    words = " ".join(word.format("".join(letter.format(ch) for ch in part)) for part in PARAGRAPH.split())
    html = f"<main><h2>{words}</h2><section><div style='opacity:0'>one</div><div style='opacity:0'>two</div></section></main>"
    runtime = json.dumps((Path(__file__).resolve().parents[1] / "scripts/extract/motion-runtime.mjs").as_uri())
    script = f"import {{loadMotionRuntime}} from {runtime};" + """
import {readFileSync} from 'node:fs';
const {html, js} = JSON.parse(readFileSync(0, 'utf8'));
const browser = await loadMotionRuntime().chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
const page = await browser.newPage(); await page.setContent(html);
process.stdout.write(await page.evaluate(js)); await browser.close();"""
    (tmp_path / "probe.mjs").write_text(script, encoding="utf-8")
    done = subprocess.run(["node", str(tmp_path / "probe.mjs")], input=json.dumps({"html": html, "js": qa_reveal._reveal_candidates_js([])}),
                          capture_output=True, text=True, timeout=60, check=True)
    groups, loose = qa_reveal_match.group_split_fragments(json.loads(done.stdout))

    assert [(path.rsplit(">", 1)[-1], len(members), members[0]["parentText"]) for path, members in groups.items()] == [("h2:nth-of-type(1)", 6, PARAGRAPH)]
    assert [c["text"] for c in loose] == ["one", "two"]


def test_a_repeated_paragraph_is_matched_by_an_equal_full_path() -> None:
    menu = _impl_paragraph(parent=REF_PARENT)
    footer = [dict(c, idx=c["idx"] + 100) for c in _impl_paragraph()]
    groups, _ = qa_reveal_match.group_split_fragments(_ref_fragments())

    resolved, unresolved = qa_reveal_match.match_split_text_groups(groups, [*footer, *menu])

    assert unresolved == []
    assert [c["idx"] for c in resolved[0]["impl"]] == [1, 2, 3, 4, 5, 6]


def test_group_without_parent_text_is_not_compared() -> None:
    saved_shape = [{k: v for k, v in c.items() if k not in ("parentSignature", "parentText")} for c in _ref_fragments()]
    groups, _ = qa_reveal_match.group_split_fragments(saved_shape)

    resolved, unresolved = qa_reveal_match.match_split_text_groups(groups, _impl_paragraph())

    assert resolved == []
    assert unresolved[0]["fragments"] == 6 and unresolved[0]["fragmentText"] == "eattea"


def test_truncated_clone_candidate_list_is_not_read_as_a_static_paragraph() -> None:
    groups, _ = qa_reveal_match.group_split_fragments(_ref_fragments())
    filler = [{"idx": 500 + i, "text": f"filler {i}", "signature": f"html>body>div:nth-of-type({i})"} for i in range(qa_reveal_match.MAX_TEXT_CANDIDATES)]

    resolved, unresolved = qa_reveal_match.match_split_text_groups(groups, _impl_paragraph(split=False) + filler)

    assert resolved == []
    assert "cut off" in unresolved[0]["reason"]


def test_group_samples_are_visible_when_any_member_is() -> None:
    hidden = {"opacity": 0.0, "transform": "none"}
    shown = {"opacity": 1.0, "transform": "none"}

    merged = qa_reveal_match.aggregate_group_samples([[hidden, hidden, shown], [hidden, shown, shown]])

    assert merged == [hidden, shown, shown]
    assert qa_reveal_match.reveal_verdict(merged, merged)[0] == "pass"


def test_the_candidate_probe_reports_the_split_parent() -> None:
    js = qa_reveal._reveal_candidates_js([])

    assert "parentSignature" in js and "splitParentOf(el, text)" in js
    assert js.index("const splitParentOf") < js.index("const consider")  # defined before the closure that calls it


def _row(count: int, step: int, top: int = 100, text: str = "works (01)", width: int = 200) -> list[dict[str, Any]]:
    return [{"idx": i, "text": text, "tag": "div", "signature": f"html>div:nth-of-type({i + 1 + top})", "opacity": 1.0,
             "transform": "none", "x": i * step, "y": top, "w": width, "h": 40, **SECTION} for i in range(count)]


def test_marquee_copies_are_paired_in_order_when_laid_out_alike() -> None:
    assert qa_reveal_match.match_repeats(_row(3, 220), _row(3, 220, top=130), {}) == {0: 0, 1: 1, 2: 2}


@pytest.mark.parametrize("clone", [
    _row(2, 220),  # a copy is missing
    _row(3, 300),  # another gap
    _row(3, 220, width=260),  # another size
    _row(3, 220, text="works (02)"),
])
def test_marquee_copies_that_differ_stay_unpaired(clone: list[dict[str, Any]]) -> None:
    assert qa_reveal_match.match_repeats(_row(3, 220), clone, {}) == {}


def test_a_copy_that_already_has_a_partner_is_not_used_again() -> None:
    assert qa_reveal_match.match_repeats(_row(3, 220), _row(3, 220), {0: 0}) == {1: 1, 2: 2}
    assert qa_reveal_match.match_repeats(_row(3, 220), _row(3, 220), {9: 0}) == {}


def test_a_live_clock_is_paired_with_the_clock_of_the_clone() -> None:
    def clock(text: str) -> list[dict[str, Any]]:
        return _row(1, 0, text=text)

    assert qa_reveal_match.match_reveal_by_text(clock("10:53:44 PM GMT+9"), clock("9:05:01 am GMT+9")) == {0: 0}
    assert qa_reveal_match.match_reveal_by_text(clock("10:53:44 PM GMT+9"), clock("10:53:44 PM CEST")) == {}
    assert qa_reveal_match.match_reveal_by_text(clock("ratio 16:9"), clock("ratio 4:3")) == {}


def test_a_large_parent_is_judged_by_the_words_that_hide_not_by_its_other_text() -> None:
    ref = [{**m, "parentText": "number service branding"} for m in _ref_fragments(text="ab")]
    parent, *words = _impl_paragraph(text="ab")
    parent = {**parent, "text": "number service branding"}
    always_shown = {**parent, "idx": 9, "text": "branding", "signature": f"{IMPL_PARENT}>h2:nth-of-type(1)"}
    resolved, unresolved = qa_reveal_match.match_split_text_groups({REF_PARENT: ref}, [parent, *words, always_shown])
    assert not unresolved and [c["idx"] for c in resolved[0]["impl"]] == [1, 2]
    # A clone without those words is still judged by everything it has there.
    resolved, _ = qa_reveal_match.match_split_text_groups({REF_PARENT: ref}, [parent, words[0], always_shown])
    assert [c["idx"] for c in resolved[0]["impl"]] == [1, 9]


def test_repeated_reveals_ignore_a_matching_label_outside_the_section() -> None:
    ref = _row(3, 66, text="project")
    other = {**ref[0], "idx": 9, "sectionKey": "", "sectionHeading": ""}
    impl = [other, *_row(3, 66, top=250, text="project")]
    assert qa_reveal_match.match_repeats(ref, impl, {}) == {0: 0, 1: 1, 2: 2}
    # An extra copy inside the section still makes the alignment ambiguous.
    impl[0].update(SECTION)
    assert qa_reveal_match.match_repeats(ref, impl, {}) == {}


@pytest.mark.parametrize("field", ["sectionHeading", "sectionKey", "articleHeading"])
def test_identical_rows_in_another_context_are_not_counterparts(field: str) -> None:
    impl = [{**c, field: "other"} for c in _row(3, 66)]
    assert qa_reveal_match.match_repeats(_row(3, 66), impl, {}) == {}


def test_repeated_reveals_need_distinct_and_complete_boxes() -> None:
    stacked = _row(3, 0)
    assert qa_reveal_match.match_repeats(stacked, stacked, {}) == {}
    ref = _row(3, 66)
    extra = {**ref[0], "idx": 9, "w": None}
    assert qa_reveal_match.match_repeats(ref, [*ref, extra], {}) == {}
    collapsed = _row(3, 66, width=0)
    assert qa_reveal_match.match_repeats(collapsed, collapsed, {}) == {}


@pytest.mark.parametrize("bad", [
    {"opacity": None, "transform": None}, {"opacity": True, "transform": "none"},
    {"opacity": float("nan"), "transform": "none"}, {"opacity": 1, "transform": ""},
])
def test_invalid_state_cannot_prove_a_reveal(bad: dict[str, Any]) -> None:
    hidden = {"opacity": 0, "transform": "none"}
    shown = {"opacity": 1, "transform": "none"}
    valid = [hidden, shown]
    for incomplete in ([hidden, bad], [bad, shown], [hidden], []):
        assert qa_reveal_match.reveal_verdict(valid, incomplete)[0] == "missing"
        assert qa_reveal_match.reveal_verdict(incomplete, valid)[0] == "missing"
        assert not qa_reveal_match.aggregate_group_samples([valid, incomplete])


@pytest.mark.parametrize("when", ["load", "scroll", "always"])
def test_missing_fragment_stays_unmeasurable(monkeypatch: pytest.MonkeyPatch, when: str) -> None:
    class MissingFragment(_FakeQa):
        def _eval_text(self, session: str, js: str) -> str:
            raw = super()._eval_text(session, js)
            if js == qa_reveal._REVEAL_SAMPLE_JS and when in ("always", "scroll" if self.offset[session] else "load"):
                states = json.loads(raw)
                del states["0"]
                return json.dumps(states)
            return raw

    result = _pass(monkeypatch, MissingFragment(_ref_fragments(), _impl_paragraph()))
    assert result["checked"] == 0
    assert [entry["status"] for entry in result["unresolved"]] == ["missing"]
    if when == "load":
        samples = result["diagnostics"]["refSamples"]
        assert len(samples["0"]) == len(samples["1"])
        assert samples["0"][0]["opacity"] is None


@pytest.mark.parametrize("static", [False, True])
def test_section_repeat_needs_a_measured_transition(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, static: bool,
) -> None:
    class OneUnproven(_FakeQa):
        def _eval_text(self, session: str, js: str) -> str:
            raw = super()._eval_text(session, js)
            if js == qa_reveal._REVEAL_SAMPLE_JS:
                states = json.loads(raw)
                states["0"]["opacity"] = 1.0
                return json.dumps(states)
            return raw

    ref, impl = _row(3, 66), _row(3, 66, top=250)
    impl.append({**impl[0], "idx": 9, "sectionKey": "", "sectionHeading": ""})
    result = _pass(monkeypatch, _FakeQa(ref, impl, impl_visible_at_load=static))
    assert result["checked"] == 3
    assert [entry["status"] for entry in result["outcomes"]] == ["fail" if static else "pass"] * 3
    row = qm._run_reveal_trigger("ref", "impl", None, tmp_path, OneUnproven(ref, impl))
    assert row["checked"] == 2
    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert [entry["status"] for entry in row["unresolved"]] == ["skip"]
