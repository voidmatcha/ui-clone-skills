"""Regressions for ordered text and two-sided phase evidence in Fast QA."""

from __future__ import annotations

import json
import os
import re
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_text


def _record(text: str, *, tag: str = "H4", slot: str = "body>h4::run(1)") -> dict[str, Any]:
    return {"text": text, "tag": tag, "slot": slot, "initialViewport": False}


def _capture(texts: list[str]) -> dict[str, Any]:
    records = [
        _record(text, slot=f"p:nth-of-type({index})::run(1)") for index, text in enumerate(texts)
    ]
    return {
        "blocks": texts,
        "records": records,
        "samples": [records] * 4,
        "phaseSampleStartIndex": 0,
        "actualUrl": "https://example.com/",
        "captureReceipt": {"responseStatus": 200, "errorDocument": False},
        "sweep": {"reachedEnd": True},
    }


def _cycling(*, final_present: bool) -> dict[str, Any]:
    capture = _capture(["Before", "Recurring copy", "After"])
    present = capture["records"]
    absent = [present[0], present[2]]
    capture["samples"] = [absent, present, absent, present, absent]
    capture["records"] = present if final_present else absent
    capture["blocks"] = [r["text"] for r in capture["records"]]
    return capture


def test_exact_authored_sequence_passes() -> None:
    ref = _capture(["Hero", "Prefix", "Link", "Suffix"])
    assert qa_text.compare_text(ref, deepcopy(ref))["status"] == "pass"


@pytest.mark.parametrize(
    "actual",
    [
        ["Wrong hero", "Prefix", "Link", "Suffix"],
        ["Hero", "Wrong prefix", "Link", "Suffix"],
        ["Hero", "Link", "Prefix", "Suffix"],
        ["Hero", "Prefix", "Link"],
        ["Hero", "Prefix", "Link", "Suffix", "Extra"],
    ],
)
def test_unmatched_text_is_never_dropped(actual: list[str]) -> None:
    artifact = qa_text.compare_text(
        _capture(["Hero", "Prefix", "Link", "Suffix"]), _capture(actual)
    )
    assert artifact["status"] == "fail"
    assert "canonical-block-sequence-mismatch" in {v["kind"] for v in artifact["violations"]}


@pytest.mark.parametrize("final_present", [False, True])
def test_missing_block_requires_recurrence_on_both_pages(final_present: bool) -> None:
    ref, impl = _cycling(final_present=final_present), _cycling(final_present=not final_present)
    artifact = qa_text.compare_text(ref, impl)
    assert artifact["status"] == "pass"
    assert artifact["phaseVariance"]["accepted"] is True
    proof = artifact["phaseVariance"]["proof"][0]
    assert (
        proof["matchedReferenceCandidateAbsentStartSample"]
        < proof["matchedReferenceCandidatePresentSample"]
        < proof["matchedReferenceCandidateRecurredSample"]
    )
    impl["samples"] = [impl["records"]] * 5
    assert qa_text.compare_text(ref, impl)["status"] == "fail"


def test_matching_final_copy_cannot_hide_missing_intermediate_text() -> None:
    ref, impl = _cycling(final_present=True), _cycling(final_present=True)
    impl["samples"] = [impl["records"]] * 5
    assert qa_text.compare_text(ref, impl)["status"] == "fail"


@pytest.mark.parametrize("field,value", [("tag", "H1"), ("initialViewport", True)])
def test_hero_copy_cannot_be_excused_as_a_phase(field: str, value: Any) -> None:
    ref, impl = _cycling(final_present=True), _cycling(final_present=False)
    for capture in (ref, impl):
        for sample in capture["samples"]:
            for record in sample:
                if record["text"] == "Recurring copy":
                    record[field] = value
    assert qa_text.compare_text(ref, impl)["status"] == "fail"


def test_incomplete_scroll_or_failed_navigation_cannot_pass() -> None:
    ref = _capture(["Hero"])
    for patch in ({"sweep": {"reachedEnd": False}}, {"captureReceipt": {"responseStatus": 404}}):
        impl = {**deepcopy(ref), **patch}
        assert qa_text.compare_text(ref, impl)["status"] == "fail"


def test_failed_capture_reports_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fail(_url: str, _width: int, *_args: Any) -> dict[str, Any]:
        raise ValueError("capture unavailable")

    monkeypatch.setattr(qa_text, "_capture_url", fail)
    row = qa_text.check_urls("https://ref.example/", "https://impl.example/", tmp_path)
    assert row["pass"] is False
    assert "capture unavailable" in row["detail"]
    assert row["status"] == "unmeasurable"


def test_changed_destination_names_the_address_that_was_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from ui_clone.fast import qa

    monkeypatch.setattr(qa, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa, "_inner_width", lambda _s: 1440)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *_a: None)
    monkeypatch.setattr(qa_text, "capture_text", lambda _s: {"actualUrl": "https://ref.example/#works"})
    with pytest.raises(ValueError, match=r"opened https://ref\.example/, read 'https://ref\.example/#works'"):
        qa_text._capture_url("https://ref.example/", 1440, "ref", tmp_path, None)


def test_empty_text_is_valid_only_with_two_observed_navigation_receipts() -> None:
    ref = _capture([])
    assert qa_text.compare_text(ref, deepcopy(ref))["status"] == "pass"
    assert qa_text.compare_text(ref, {})["status"] == "fail"
    assert qa_text.compare_text(ref, _capture(["Unexpected copy"]))["status"] == "fail"


def test_transient_scroll_text_cannot_disappear_from_the_observation_set() -> None:
    ref, impl = _capture(["Heading"]), _capture(["Heading"])
    ref["samples"] = [[*ref["records"], _record("Transient scroll reveal")], *ref["samples"]]
    ref["phaseSampleStartIndex"] = 1
    artifact = qa_text.compare_text(ref, impl)
    assert artifact["status"] == "fail"
    assert {v["kind"] for v in artifact["violations"]} == {"scroll-window-text-catalog-mismatch"}
    assert artifact["violations"][0]["refOnly"] == ["Transient scroll reveal"]
    assert artifact["violations"][0]["implOnly"] == []


def test_a_clock_that_moved_on_is_named_and_still_fails() -> None:
    def scrolled(text: str) -> dict[str, Any]:
        side = _capture(["Heading"])
        side["samples"] = [[*side["records"], _record(text)], *side["samples"]]
        side["phaseSampleStartIndex"] = 1
        return side

    late = qa_text.compare_text(scrolled("local time22:55:08 (GMT+1)"), scrolled("local time22:55:04 (GMT+1)"))
    assert late["status"] == "fail" and "only the time" in late["violations"][0]["note"]
    zone = qa_text.compare_text(scrolled("local time22:55:08 (GMT+1)"), scrolled("local time22:55:04 (GMT+2)"))
    assert zone["status"] == "fail" and "note" not in zone["violations"][0]


def test_text_check_uses_fresh_sessions_and_observed_viewport(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from ui_clone.fast import qa

    observed = []
    monkeypatch.setattr(
        qa,
        "_eval_text",
        lambda session, js: json.dumps(json.dumps({"url": "https://" + session + ".example/"})),
    )
    monkeypatch.setattr(qa, "_inner_width", lambda _session: 390)

    def urls(ref_url: str, impl_url: str, out_dir: Path, *, width: int, entry: Any, **_k: Any) -> dict[str, Any]:
        assert entry is None
        observed.append((ref_url, impl_url, out_dir, width))
        return {"name": "runtime-text-sequence", "pass": True}

    monkeypatch.setattr(qa_text, "check_urls", urls)
    assert qa_text.check_text("ref", "impl", tmp_path)["pass"] is True
    assert observed == [("https://ref.example/", "https://impl.example/", tmp_path, 390)]


@pytest.mark.parametrize(("address", "opened"), [
    ("https://ref.example/#contact", "https://ref.example/"),
    ("https://ref.example/?a=1#contact", "https://ref.example/?a=1"),
    ("https://ref.example/#/works", "https://ref.example/#/works"),
    ("https://ref.example/#!works", "https://ref.example/#!works"),
])
def test_text_check_drops_the_section_that_scrolling_put_in_the_address(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, address: str, opened: str,
) -> None:
    from ui_clone.fast import qa

    seen: list[str] = []
    monkeypatch.setattr(qa, "_eval_text", lambda *_a: json.dumps(json.dumps({"url": address})))
    monkeypatch.setattr(qa, "_inner_width", lambda _session: 390)

    def urls(ref: str, impl: str, *_a: Any, **_k: Any) -> dict[str, Any]:
        seen.extend([ref, impl])
        return {"pass": True}

    monkeypatch.setattr(qa_text, "check_urls", urls)
    qa_text.check_text("ref", "impl", tmp_path)
    assert seen == [opened, opened]


def test_text_capture_waits_for_the_intro_recon_measured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from ui_clone.fast import qa, qa_content

    waits: list[Any] = []
    monkeypatch.setattr(qa_content, "_typography_check", lambda *_a: {"pass": True})
    monkeypatch.setattr(qa_content, "_image_check", lambda *_a: {"pass": True})
    monkeypatch.setattr(qa, "_eval_text", lambda *_a: json.dumps(json.dumps({"url": "https://page.example/"})))
    monkeypatch.setattr(qa, "_inner_width", lambda *_a: 1440)
    monkeypatch.setattr(qa, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *_a: None)

    def settle(_session: str, _dir: Path, ms: int | None) -> bool:
        waits.append(ms)
        return True

    monkeypatch.setattr(qa, "wait_intro_settle", settle)
    monkeypatch.setattr(qa_text, "capture_text", lambda _s: {**_capture(["Hero"]), "actualUrl": "https://page.example/"})
    for recon in ({"introSettleMs": 4314}, None):
        qa_content.run_content_checks("ref", "impl", width=1440, out_dir=tmp_path, recon=recon)
    assert waits == [4314, 4314, None, None]


@pytest.mark.parametrize("rotates", [False, True])
def test_capture_starts_after_the_first_copy_has_appeared(monkeypatch: pytest.MonkeyPatch, rotates: bool) -> None:
    from ui_clone.fast import qa

    now = [0.0]
    states: list[list[str]] = []

    def evaluate(_session: str, script: str) -> str:
        now[0] += 0.05
        if "delete window" in script:
            states.clear()
            return "null"
        if script == qa_text._SWEEP_JS:
            return json.dumps({"steps": 1})
        late = ["Scroll"] if now[0] > 1.5 else []
        states.append([f"Word {int(now[0] * 4)}"] if rotates else ["Hero", *late])
        return json.dumps({"blocks": states[-1], "samples": list(states)})

    monkeypatch.setattr(qa, "_eval_text", evaluate)
    monkeypatch.setattr(qa_text.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(qa_text.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    result = qa_text.capture_text("s")
    # The collect after the sweep adds the second sample; waiting itself leaves only one.
    assert len(result["samples"]) == 2
    if rotates:
        assert now[0] < qa_text.START_CAP_S + 1
    else:
        assert result["samples"][0] == ["Hero", "Scroll"]


def test_text_check_missing_observed_url_never_launches_replacement_page(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from ui_clone.fast import qa

    monkeypatch.setattr(qa, "_eval_text", lambda *_args: "")
    monkeypatch.setattr(
        qa_text, "check_urls", lambda *_a, **_k: pytest.fail("must fail before opening pages")
    )
    assert qa_text.check_text("ref", "impl", tmp_path)["pass"] is False


@pytest.mark.parametrize(
    ("reference", "candidate", "kind"),
    [
        (["A", "B"], ["B", "A"], "scroll-window-text-order-mismatch"),
        (["A", "A"], ["A"], "scroll-window-text-catalog-mismatch"),
    ],
)
def test_matching_endpoints_cannot_hide_changed_intermediate_cards(
    reference: list[str], candidate: list[str], kind: str,
) -> None:
    ref, impl = _capture(["Heading"]), _capture(["Heading"])
    for capture, cards in ((ref, reference), (impl, candidate)):
        capture["samples"].insert(0, [_record(card) for card in cards])
        capture["phaseSampleStartIndex"] = 1
    result = qa_text.compare_text(ref, impl)
    assert result["status"] == "fail"
    assert kind in {violation["kind"] for violation in result["violations"]}


def test_unproven_entry_cannot_replay_or_certify_visible_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    from ui_clone.fast import qa, scroll_entry

    monkeypatch.setattr(qa, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa, "_inner_width", lambda *_a: 390)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *_a: None)
    monkeypatch.setattr(scroll_entry, "replay", lambda *_a: pytest.fail("unexpected entry"))
    entry = {"status": "unmeasurable", "before": {"ref": {}, "impl": {}}, "selector": "#go"}
    row = qa_text.check_urls("https://ref.test/", "https://impl.test/", tmp_path, width=390, entry=entry)
    assert row["status"] == "unmeasurable"
    assert row["pass"] is False


def _slides(states: list[tuple[str, str]]) -> dict[str, Any]:
    """A slide number and its caption, sampled once per entry."""
    capture = _capture(["1", "First"])
    capture["samples"] = [
        [_record(number, slot="i::run(1)"), _record(caption, slot="p::run(1)")] for number, caption in states]
    capture["records"] = capture["samples"][-1]
    capture["blocks"] = [r["text"] for r in capture["records"]]
    return capture


@pytest.mark.parametrize(("extra", "status"), [
    ([("2", "First")], "pass"),  # The number changed before the caption.
    ([("2", "First"), ("2", "First")], "fail"),  # It stayed that way.
    ([("2", "Wrong")], "fail"),  # A text that no neighbor shows.
])
def test_a_sample_taken_during_a_change_is_not_a_difference(extra: list[tuple[str, str]], status: str) -> None:
    before, after = [("1", "First")] * 3, [("2", "Second")] * 3
    ref, impl = _slides(before + extra + after), _slides(before + after)
    assert qa_text.compare_text(ref, impl)["status"] == status
    assert qa_text.compare_text(impl, ref)["status"] == status


def _slots(rows: dict[str, list[str]], records: list[str]) -> dict[str, Any]:
    capture = _capture(records)
    for record, slot in zip(capture["records"], rows, strict=True):
        record["slot"] = slot
    capture["samples"] = [[_record(texts[index], slot=slot) for slot, texts in rows.items()]
                          for index in range(len(next(iter(rows.values()))))]
    capture["phaseSampleStartIndex"] = 0
    return capture


def test_a_clock_whose_colon_blinks_is_one_text() -> None:
    on, off = "09:30", "09 30"
    ref, impl = _slots({"a": [on, off, on, off]}, [on]), _slots({"a": [off, on, off, on]}, [off])
    assert qa_text.compare_text(ref, impl)["status"] == "pass"
    assert qa_text.compare_text(ref, impl)["ref"] is ref
    # The same marks on a page where nothing blinks are other text.
    assert qa_text.compare_text(ref, _slots({"a": [off] * 4}, [off]))["status"] == "fail"
    # Letters and digits are never excused.
    late = _slots({"a": ["09:31", "09 31", "09:31", "09 31"]}, ["09:31"])
    assert qa_text.compare_text(ref, late)["status"] == "fail"


def test_a_label_cut_by_the_window_edge_is_not_other_text() -> None:
    whole, cut = "[Work]", "]"

    def page(label: list[str], other: str = "x") -> dict[str, Any]:
        capture = _slots({"a": [*label, *[whole] * 4], "b": [other, *["x"] * (len(label) + 3)]}, [whole, "x"])
        capture["phaseSampleStartIndex"] = len(label)
        return capture

    ref = page([whole] * 4)
    assert qa_text.compare_text(ref, page([whole, whole, cut, whole]))["status"] == "pass"
    stays = qa_text.compare_text(ref, page([whole, cut, cut, whole]))
    assert stays["violations"] == [{"kind": "scroll-window-text-catalog-mismatch", "refOnly": [], "implOnly": [cut]}]
    # Another element shows it, and that one never shows the whole label.
    assert qa_text.compare_text(ref, page([whole] * 4, other=cut))["status"] == "fail"


def _scramble(noise: str, slots: str = "abcd") -> dict[str, Any]:
    return _slots({slot: [slot] * 4 + list(noise) + [slot] * 4 for slot in slots}, list(slots))


def test_random_letters_of_a_scramble_effect_are_not_other_text() -> None:
    ref = _scramble("x?")
    assert qa_text.compare_text(ref, _scramble("%k"))["status"] == "pass"
    # The effect is missing, or the wrong letters stay.
    calm = _slots({slot: [slot] * 10 for slot in "abcd"}, list("abcd"))
    assert qa_text.compare_text(ref, calm)["status"] == "fail"
    assert qa_text.compare_text(ref, _scramble("kkkk"))["status"] == "fail"


def _letters(states: list[str]) -> dict[str, Any]:
    capture = _capture([states[-1]])
    capture["samples"] = [[_record(text, slot="a::run(1)")] if text else [] for text in states] + [capture["records"]] * 4
    for record in capture["records"]:
        record["slot"] = "a::run(1)"
    capture["phaseSampleStartIndex"] = len(states)
    return capture


@pytest.mark.parametrize(("states", "status"), [
    (["", "Pro", "Projec", "Projects"], "pass"),  # Letters were still arriving.
    (["", "Pro", "Pro", "Projects"], "fail"),  # The short text stayed.
    (["", "Wro", "Projects"], "fail"),  # The next text does not start with it.
])
def test_letters_that_are_still_arriving_are_not_other_words(states: list[str], status: str) -> None:
    ref, impl = _letters(["", "Projects", "Projects"]), _letters(states)
    assert qa_text.compare_text(ref, impl)["status"] == status
    assert qa_text.compare_text(impl, ref)["status"] == status


@pytest.mark.parametrize(("style", "reached"), [
    # The body is 60 px taller than the page can scroll.
    ("main{margin-top:-60px}", True),
    # The body scrolls by itself, so moving the window shows nothing new.
    ("html,body{height:100%;overflow:auto}html{overflow:hidden}", False),
])
def test_sweep_ends_where_the_page_can_scroll(style: str, reached: bool) -> None:
    if not os.getenv("UI_CLONE_CHROMIUM_PATH"):
        pytest.skip("Set UI_CLONE_CHROMIUM_PATH for the text sweep browser test")
    program = r"""
import fs from 'node:fs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
const {style, collect, sweep} = JSON.parse(fs.readFileSync(0, 'utf8'));
const browser = await loadMotionRuntime().chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
try {
  const page = await browser.newPage({viewport: {width: 1440, height: 900}});
  await page.setContent(`<!doctype html><style>body{margin:0}main{height:3000px}${style}</style><main><p>Copy</p></main>`);
  const heights = await page.evaluate(() => [document.body.scrollHeight, document.documentElement.scrollHeight]);
  await page.evaluate(collect);
  console.log(JSON.stringify({heights, ...JSON.parse(await page.evaluate(sweep))}));
} finally { await browser.close(); }
"""
    done = subprocess.run(
        ["node", "--input-type=module", "-e", program], cwd=Path(__file__).resolve().parents[1],
        input=json.dumps({"style": style, "collect": qa_text._COLLECT_JS, "sweep": qa_text._SWEEP_JS}),
        capture_output=True, text=True, timeout=90, check=False,
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["heights"][0] > result["heights"][1]
    assert result["reachedEnd"] is reached


def _clock(start_s: float, *, zone_s: int = 3600, runs: float = 1, label: str = "local time") -> dict[str, Any]:
    """A page with a clock, sampled every half second from `start_s` seconds after midnight."""
    capture = _capture(["Hero", ""])
    capture["samples"], capture["sampleTimes"] = [], []
    for step in range(8):
        shown = int(start_s + zone_s + runs * step / 2)
        text = f"{label}{shown // 3600:02d}:{shown // 60 % 60:02d}:{shown % 60:02d} (GMT+1)"
        capture["samples"].append([_record("Hero", slot="h1"), _record(text, slot="p")])
        capture["sampleTimes"].append((start_s + step / 2) * 1000)
    capture["records"] = capture["samples"][-1]
    capture["blocks"] = [record["text"] for record in capture["records"]]
    return capture


@pytest.mark.parametrize(("clone", "status"), [
    ({}, "pass"), ({"runs": 0}, "fail"), ({"runs": -1}, "fail"), ({"runs": 3}, "fail"), ({"zone_s": 7200}, "fail"), ({"zone_s": 46800}, "fail"), ({"label": "time"}, "fail"),
])
def test_a_running_clock_matches_only_a_clock_that_tells_the_same_time(clone: dict[str, Any], status: str) -> None:
    assert qa_text.compare_text(_clock(10000), _clock(10004, **clone))["status"] == status


def test_a_clock_without_sample_times_is_compared_as_text() -> None:
    ref, impl = _clock(10000), _clock(10004)
    del impl["sampleTimes"]
    assert qa_text.compare_text(ref, impl)["status"] == "fail"


def _in_parts(capture: dict[str, Any]) -> dict[str, Any]:
    """The same page with one element for each number and colon of its clock."""
    def split(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        parts = re.split("(:)", re.findall(r"[0-9:]{8}", records[1]["text"])[0])
        return [records[0], *(_record(part, slot=f"div>span:nth-of-type({index})::run(1)") for index, part in enumerate(parts, 1)),
                _record("KRW", slot="p")]
    samples = [split(sample) for sample in capture["samples"]]
    return {**capture, "samples": samples, "records": samples[-1], "blocks": [record["text"] for record in samples[-1]]}


@pytest.mark.parametrize(("clone", "status"), [({}, "pass"), ({"runs": 0}, "fail"), ({"zone_s": 7200}, "fail")])
def test_a_clock_with_an_element_for_each_number_is_one_clock(clone: dict[str, Any], status: str) -> None:
    ref, impl = _in_parts(_clock(10000)), _in_parts(_clock(10004, **clone))
    assert qa_text.compare_text(ref, impl)["status"] == status
    impl["samples"] = [[*sample[:-1], {**sample[-1], "text": "USD"}] for sample in impl["samples"]]
    assert qa_text.compare_text(ref, impl)["status"] == "fail"


@pytest.mark.parametrize(("slots", "status"), [
    (["a", "ab", "b"], "pass"), (["a", "ab", "a"], "fail"), (["a", "ab", "ab", "b"], "fail"), (["ab", "b", "b"], "fail"), (["a", "abc", "b"], "fail"),
])
def test_a_text_seen_twice_while_slides_hand_over_is_not_a_second_copy(slots: list[str], status: str) -> None:
    def page(shown: list[str]) -> dict[str, Any]:
        capture = _capture(["Hero", "Read more"])
        capture["samples"] = [[_record("Hero", slot="h1"), *(_record("Read more", slot=slot) for slot in names)]
                              for names in [shown[0], *shown, *[shown[-1]] * 4]]
        capture["records"] = capture["samples"][-1]
        capture["blocks"] = [record["text"] for record in capture["records"]]
        return {**capture, "phaseSampleStartIndex": 4}
    assert qa_text.compare_text(page(["a", "a", "b"]), page(slots))["status"] == status


COUNT = ["1 teams", "1 teams", "47 teams", "82 teams", "102 teams", "115 teams", "115 teams", "115 teams"]


@pytest.mark.parametrize(("shown", "status"), [
    (["1 teams", "1 teams", "49 teams", "83 teams", "103 teams", "115 teams", "115 teams", "115 teams"], "pass"),
    (["1 teams", "1 teams", "49 teams", "83 teams", "103 teams", "116 teams", "116 teams", "116 teams"], "fail"),  # Another end.
    (["2 teams", "2 teams", "49 teams", "83 teams", "103 teams", "115 teams", "115 teams", "115 teams"], "fail"),  # Another start.
    (["1 teams", "1 teams", "83 teams", "49 teams", "103 teams", "115 teams", "115 teams", "115 teams"], "fail"),  # Not a count.
    (["1 people", "1 people", "49 people", "83 people", "103 people", "115 people", "115 people", "115 people"], "fail"),
    (["1 teams", "1 teams", "49 teams", "83 teams", "103 teams", "110 teams", "114 teams", "115 teams"], "fail"),  # It does not stay.
    (["103 teams"] * 8, "fail"),
    (["1 teams"] * 5 + ["49 teams", "83 teams", "115 teams"], "fail"),  # It starts late and jumps.
    (["1 teams", "49 teams", "49 teams", "49 teams", "103 teams", "115 teams", "115 teams", "115 teams"], "fail"),  # It rests between.
])
def test_a_count_up_may_pass_other_numbers_between_the_same_two(shown: list[str], status: str) -> None:
    def page(texts: list[str]) -> dict[str, Any]:
        capture = _capture(["Hero", texts[-1]])
        capture["samples"] = [[_record("Hero", slot="h1"), _record(text, slot="b")] for text in texts]
        capture["records"] = capture["samples"][-1]
        return {**capture, "phaseSampleStartIndex": 5}
    assert qa_text.compare_text(page(COUNT), page(shown))["status"] == status


@pytest.mark.parametrize(("own", "status"), [("Slide one", "pass"), ("Slide 1", "fail")])
def test_slides_that_move_among_their_siblings_for_one_sample_are_a_handover(own: str, status: str) -> None:
    def page(states: list[tuple[str, str, str]]) -> dict[str, Any]:
        """Each state: the news text, the slide and the position of the slide among its siblings."""
        capture = _capture(["Hero", "News", "Slide"])
        capture["samples"] = [[_record("Hero", slot="h1"), _record(news, slot="ul>li:nth-of-type(1)"),
                               _record(slide, slot=f"ol>li:nth-of-type({at})")] for news, slide, at in states]
        capture["records"] = capture["samples"][-1]
        return {**capture, "blocks": [r["text"] for r in capture["records"]], "phaseSampleStartIndex": 0}
    # The news changes a moment before the slide on one page, and together with it on the other.
    before, after = ("News A", "Slide one", "1"), ("News B", "Slide two", "1")
    ref = page([before, before, ("News B", own, "2"), after, after])
    ref["samples"][2][2]["text"] = own
    result = qa_text.compare_text(ref, page([before, before, before, after, after]))
    assert result["status"] == status


@pytest.mark.parametrize(("clone", "status"), [
    ([1, 1, 49, 83, 103, *[115] * 15], "pass"),
    ([1, 1, *[20, 20, 40, 40, 60, 60, 80, 80, 100, 100], *[115] * 8], "fail"),  # As many numbers, but it takes much longer.
    ([1] * 14 + [49, 83, 103, 115, 115, 115], "fail"),  # It starts much later.
    ([1, 1, 60, 60, 60, *[115] * 15], "fail"),  # It jumps where the reference counts.
])
def test_a_count_up_takes_the_same_time_on_both_pages(clone: list[int], status: str) -> None:
    def page(numbers: list[int]) -> dict[str, Any]:
        capture = _capture(["Hero", f"{numbers[-1]} teams"])
        capture["samples"] = [[_record("Hero", slot="h1"), _record(f"{number} teams", slot="b")] for number in numbers]
        capture["records"] = capture["samples"][-1]
        return {**capture, "phaseSampleStartIndex": 17}
    assert qa_text.compare_text(page([1, 1, 20, 47, 82, 102, *[115] * 14]), page(clone))["status"] == status


def test_a_count_up_that_is_slow_between_equal_samples_fails() -> None:
    def page(interval_ms: int) -> dict[str, Any]:
        capture = _capture(["Hero", COUNT[-1]])
        capture["samples"] = [[_record("Hero", slot="h1"), _record(text, slot="b")] for text in (COUNT if interval_ms == 100 else [
            "1 teams", "1 teams", "49 teams", "83 teams", "103 teams", "115 teams", "115 teams", "115 teams"])]
        capture["records"] = capture["samples"][-1]
        return {**capture, "phaseSampleStartIndex": 5, "sampleTimesMs": [at * interval_ms for at in range(8)]}
    assert qa_text.compare_text(page(100), page(120))["status"] == "pass"
    assert qa_text.compare_text(page(100), page(500))["status"] == "fail"


def _count_page(numbers: list[int], times_ms: list[int]) -> dict[str, Any]:
    capture = _capture(["Hero", f"{numbers[-1]} teams"])
    capture["samples"] = [[_record("Hero", slot="h1"), _record(f"{number} teams", slot="b")] for number in numbers]
    capture["records"] = capture["samples"][-1]
    return {**capture, "phaseSampleStartIndex": len(numbers) - 3, "sampleTimesMs": times_ms}


def test_a_count_up_is_timed_by_the_clock_and_not_by_the_number_of_samples() -> None:
    # The same count, read more often before it starts on one page.
    ref = _count_page([0, 0, 0, 25, 50, 75, 100, 100, 100], [0, 800, 1400, 1600, 1800, 2000, 2200, 2400, 2600])
    impl = _count_page([0, 0, 0, 0, 0, 0, 0, 24, 49, 74, 100, 100, 100], [0, 200, 400, 600, 800, 1000, 1400, 1600, 1800, 2000, 2200, 2400, 2600])
    assert qa_text.compare_text(ref, impl)["status"] == "pass"
    late = _count_page([0, 0, 0, 24, 49, 74, 100, 100, 100], [0, 3000, 5000, 5200, 5400, 5600, 5800, 6000, 6200])
    assert qa_text.compare_text(ref, late)["status"] == "fail"


def test_a_count_up_may_rest_on_a_number_only_where_the_other_page_does() -> None:
    times = [at * 200 for at in range(12)]
    ref = _count_page([0, 40, 70, 90, 98, 99, 99, 99, 100, 100, 100, 100], times)
    assert qa_text.compare_text(ref, _count_page([0, 38, 69, 89, 97, 99, 99, 99, 99, 100, 100, 100], times))["status"] == "pass"
    assert qa_text.compare_text(ref, _count_page([0, 38, 38, 38, 38, 97, 98, 99, 100, 100, 100, 100], times))["status"] == "fail"


def test_an_impossible_hour_is_no_clock() -> None:
    assert qa_text.CLOCK.search("23:59:59") and qa_text.CLOCK.search("3:04:05")
    assert not qa_text.CLOCK.search("34:00:00") and not qa_text.CLOCK.search("24:00:00")


def _scrambled_in(*noise: str, stays: str = "CONTACT US", slot: str = "a") -> dict[str, Any]:
    """A link whose letters are drawn at random while it appears and while it leaves."""
    capture = _capture(["Work"])
    heading = capture["records"][0]
    shown = [noise[0], *[stays] * 4, *noise[1:]]
    capture["samples"] = [[heading, _record(text, tag="A", slot=slot)] for text in shown] + [[heading]] * 4
    capture["phaseSampleStartIndex"] = len(shown)
    return capture


def test_random_letters_while_a_text_appears_or_leaves_are_not_other_text() -> None:
    ref = _scrambled_in("CONTACT QZ", "CONTACT UU", "CONTAC", "COLZ")
    assert qa_text.compare_text(ref, _scrambled_in("CONTACT OT", "CONTACT UI", "COULX", slot="b"))["status"] == "pass"


@pytest.mark.parametrize("clone", [
    _scrambled_in("CONTACT OT", "CONTACT UI", "COULX", stays="CONTACT ME"),  # settles on another text
    _scrambled_in("CONTACT OT", "Write us", "COULX"),  # not letters of this text
    _scrambled_in("CONTACT OT", "CONTACT UI", "CONTACT US NOW"),  # longer than the text
])
def test_other_text_next_to_a_scramble_still_fails(clone: dict[str, Any]) -> None:
    ref = _scrambled_in("CONTACT QZ", "CONTACT UU", "COLZ")
    assert qa_text.compare_text(ref, clone)["status"] == "fail"


def _terminal(visits: str, *, drop: int | None = None) -> dict[str, Any]:
    """A terminal prints two lines, clears and starts again: ``2`` samples both lines, ``1`` the first, ``0`` none."""
    capture = _capture(["Title", "Epoch 1", "Saved", "Outro"])
    rows = [{**record, "tag": "DIV", "initialViewport": False} for record in capture["records"]]
    capture["samples"] = [[row for index, row in enumerate(rows) if index in (0, 3) or index <= int(count)]
                          for count in visits]
    if drop is not None:
        capture["samples"][drop:] = [[row for row in sample if row["text"] != "Saved"] for sample in capture["samples"][drop:]]
    capture["records"] = capture["samples"][-1]
    capture["blocks"] = [row["text"] for row in capture["records"]]
    capture["phaseSampleStartIndex"] = len(visits) - 3
    return capture


def test_a_terminal_that_prints_and_clears_may_end_at_another_line() -> None:
    ref = _terminal("0012220012220012222")
    assert qa_text.compare_text(ref, _terminal("0012220012220012200"))["status"] == "pass"
    # Away for good, seen to return only once, or never printed.
    for other in (_terminal("0012220012220012222", drop=8), _terminal("0012222222220012200"), _terminal("0011110011110011100")):
        assert qa_text.compare_text(ref, other)["status"] == "fail"
