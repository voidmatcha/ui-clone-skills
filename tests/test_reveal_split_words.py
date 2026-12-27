"""Words that GSAP SplitText wraps in <div> elements are paired by paragraph and occurrence."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_reveal
from ui_clone.fast.qa_reveal_match import match_reveal_by_text, match_split_words

TEXT = "you design and build and ship"


def _ref(text: str = TEXT) -> list[dict[str, Any]]:
    words = text.split()
    return [{"idx": i, "text": w, "signature": f"html>h2>div:nth-of-type({i + 1})", "w": 40, "h": 20, "opacity": 0.0,
             "wordParentText": text, "wordParentW": 400, "wordParentH": 20,
             "wordOrdinal": words[:i].count(w), "wordCount": words.count(w)} for i, w in enumerate(words)]


def _impl(text: str = TEXT, parent: str = "body>h2", start: int = 0) -> list[dict[str, Any]]:
    head = {"idx": start, "text": text, "signature": parent, "w": 400, "h": 20, "opacity": 1.0}
    return [head] + [{"idx": start + i + 1, "text": w, "signature": f"{parent}>div:nth-of-type({i + 1})", "w": 40, "h": 20,
                      "opacity": 0.0} for i, w in enumerate(text.split())]


def _pairs(ref: list[dict[str, Any]], impl: list[dict[str, Any]]) -> tuple[dict[int, int], dict[int, int]]:
    first = match_reveal_by_text(ref, impl)
    return first, match_split_words(ref, impl, first)


def test_repeated_words_pair_with_the_same_occurrence() -> None:
    first, words = _pairs(_ref(), _impl())
    assert 2 not in first and 4 not in first
    assert words == {2: 3, 4: 5}


def test_other_paragraphs_counts_and_labels_stay_unmatched() -> None:
    assert _pairs(_ref(), _impl("you design and build or ship"))[1] == {}
    assert _pairs(_ref(), _impl() + _impl(parent="body>p", start=20))[1] == {}
    narrow = [c for c in _impl() if c["idx"] != 3]
    assert _pairs(_ref(), narrow)[1] == {}
    unmarked = [{k: v for k, v in c.items() if not k.startswith("word")} for c in _ref()]
    assert _pairs(unmarked, _impl())[1] == {}


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH"), reason="needs Chromium")
def test_probe_marks_div_words_but_not_stacked_labels(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    word = '<div style="display:inline-block;opacity:0">%s</div>'
    label = '<div style="opacity:0">project</div>'
    page.write_text("<h2>" + " ".join(word % w for w in TEXT.split()) + "</h2><section>" + label * 3 + "</section>")
    script = ("const {chromium}=require('playwright-core');(async()=>{const b=await chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});"
              "const p=await b.newPage();await p.goto(process.argv[1]);console.log(await p.evaluate(process.argv[2]));await b.close()})()")
    done = subprocess.run(["node", "-e", script, page.as_uri(), qa_reveal._reveal_candidates_js([])],
                          cwd=Path(__file__).parents[1], capture_output=True, text=True, timeout=60, check=True)
    rows = json.loads(done.stdout)
    assert [(r["text"], r["wordOrdinal"], r["wordCount"]) for r in rows if "wordOrdinal" in r] == [
        ("you", 0, 1), ("design", 0, 1), ("and", 0, 2), ("build", 0, 1), ("and", 1, 2), ("ship", 0, 1)]
    assert sum(r["text"] == "project" and "wordOrdinal" not in r for r in rows) == 3
