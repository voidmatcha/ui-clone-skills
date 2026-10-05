"""Tests for ui_clone.fast.qa_content — typography-parity and
runtime-image-validity detection logic, browser calls mocked out."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_content


def _el(
    tag: str,
    text: str,
    *,
    font_weight: str = "400",
    font_size: str = "16px",
    line_height: str = "24px",
    letter_spacing: str = "0px",
    text_transform: str = "none",
    font_style: str = "normal",
) -> dict[str, Any]:
    return {
        "tag": tag,
        "text": text,
        "fontWeight": font_weight,
        "fontSize": font_size,
        "lineHeight": line_height,
        "letterSpacing": letter_spacing,
        "textTransform": text_transform,
        "fontStyle": font_style,
    }


# --------------------------------------------------------------------------
# typography-parity: matching
# --------------------------------------------------------------------------


def test_match_typography_elements_pairs_by_tag_and_text() -> None:
    ref = [_el("h1", "hello world")]
    impl = [_el("h1", "hello world", font_weight="700")]
    pairs = qa_content.match_typography_elements(ref, impl)
    assert len(pairs) == 1
    assert pairs[0][0]["tag"] == "h1"
    assert pairs[0][1]["fontWeight"] == "700"


def test_match_typography_elements_zips_duplicate_signatures_positionally() -> None:
    ref = [_el("span", "dup", font_weight="400"), _el("span", "dup", font_weight="600")]
    impl = [_el("span", "dup", font_weight="400"), _el("span", "dup", font_weight="700")]
    pairs = qa_content.match_typography_elements(ref, impl)
    assert len(pairs) == 2
    assert pairs[0][0]["fontWeight"] == "400" and pairs[0][1]["fontWeight"] == "400"
    assert pairs[1][0]["fontWeight"] == "600" and pairs[1][1]["fontWeight"] == "700"


def test_match_typography_elements_drops_unmatched() -> None:
    ref = [_el("p", "only in ref")]
    impl: list[dict[str, Any]] = []
    assert qa_content.match_typography_elements(ref, impl) == []


# --------------------------------------------------------------------------
# typography-parity: diff tolerance
# --------------------------------------------------------------------------


def test_diff_typography_pair_within_tolerance_is_clean() -> None:
    ref = _el("p", "text", font_size="16px", line_height="24px", letter_spacing="0.1px")
    impl = _el("p", "text", font_size="16.5px", line_height="24.2px", letter_spacing="0.3px")
    assert qa_content.diff_typography_pair(ref, impl) == []


def test_diff_typography_pair_flags_weight_and_size() -> None:
    ref = _el("h1", "text", font_weight="800", font_size="32px")
    impl = _el("h1", "text", font_weight="400", font_size="20px")
    mismatches = qa_content.diff_typography_pair(ref, impl)
    assert "font-weight" in mismatches
    assert "font-size" in mismatches


def test_diff_typography_pair_flags_letter_spacing_beyond_tolerance() -> None:
    ref = _el("p", "text", letter_spacing="0px")
    impl = _el("p", "text", letter_spacing="-0.5px")
    assert "letter-spacing" in qa_content.diff_typography_pair(ref, impl)


def test_diff_typography_pair_flags_text_transform_and_style() -> None:
    ref = _el("a", "text", text_transform="uppercase", font_style="italic")
    impl = _el("a", "text", text_transform="none", font_style="normal")
    mismatches = qa_content.diff_typography_pair(ref, impl)
    assert "text-transform" in mismatches
    assert "font-style" in mismatches


def test_diff_typography_pair_ignores_normal_line_height_pairing() -> None:
    ref = _el("p", "text", line_height="normal")
    impl = _el("p", "text", line_height="30px")
    assert "line-height" not in qa_content.diff_typography_pair(ref, impl)


# --------------------------------------------------------------------------
# typography-parity: overall evaluation
# --------------------------------------------------------------------------


def test_evaluate_typography_parity_passes_when_all_match() -> None:
    ref = [_el("h1", "title"), _el("p", "body text")]
    impl = [_el("h1", "title"), _el("p", "body text")]
    row = qa_content.evaluate_typography_parity(ref, impl)
    assert row["pass"] is True
    assert row["name"] == "typography-parity"
    assert row["matched_pairs"] == 2
    assert row["mismatched_pairs"] == 0


def test_evaluate_typography_parity_fails_on_any_heading_mismatch() -> None:
    ref = [_el("h1", "title", font_weight="800")] + [_el("p", f"body {i}") for i in range(20)]
    impl = [_el("h1", "title", font_weight="400")] + [_el("p", f"body {i}") for i in range(20)]
    row = qa_content.evaluate_typography_parity(ref, impl)
    assert row["pass"] is False
    assert "h1/h2 mismatch" in row["detail"]


def test_evaluate_typography_parity_fails_when_mismatch_share_exceeds_threshold() -> None:
    ref = [_el("p", f"body {i}") for i in range(10)]
    impl = [_el("p", f"body {i}", font_weight="700") for i in range(2)] + [_el("p", f"body {i}") for i in range(2, 10)]
    row = qa_content.evaluate_typography_parity(ref, impl)
    assert row["pass"] is False
    assert row["mismatched_pairs"] == 2


def test_evaluate_typography_parity_tolerates_small_minority_mismatch() -> None:
    ref = [_el("p", f"body {i}") for i in range(20)]
    impl = [_el("p", f"body {i}", font_weight="700") if i == 0 else _el("p", f"body {i}") for i in range(20)]
    row = qa_content.evaluate_typography_parity(ref, impl)
    assert row["pass"] is True


def test_evaluate_typography_parity_fails_on_no_matches() -> None:
    row = qa_content.evaluate_typography_parity([_el("p", "a")], [_el("p", "b")])
    assert row["pass"] is False
    assert row["matched_pairs"] == 0


def test_evaluate_typography_parity_reports_worst_ten() -> None:
    ref = [_el("p", f"body {i}", font_weight="800") for i in range(15)]
    impl = [_el("p", f"body {i}", font_weight="400") for i in range(15)]
    row = qa_content.evaluate_typography_parity(ref, impl)
    assert len(row["worst"]) == 10


# --------------------------------------------------------------------------
# runtime-image-validity
# --------------------------------------------------------------------------


def _img(src: str, *, complete: bool = True, natural_width: int = 100, visible: bool = True) -> dict[str, Any]:
    return {"src": src, "complete": complete, "naturalWidth": natural_width, "visible": visible}


def test_evaluate_image_validity_passes_when_all_load() -> None:
    row = qa_content.evaluate_image_validity([_img("/a.png"), _img("/b.png")])
    assert row["pass"] is True
    assert row["total"] == 2


def test_evaluate_image_validity_flags_broken_visible_image() -> None:
    row = qa_content.evaluate_image_validity([_img("/a.png", complete=True, natural_width=0)])
    assert row["pass"] is False
    assert row["broken"][0]["src"] == "/a.png"
    assert row["broken"][0]["reason"] == "complete-zero-naturalWidth"


def test_evaluate_image_validity_ignores_invisible_broken_image() -> None:
    row = qa_content.evaluate_image_validity([_img("/a.png", complete=True, natural_width=0, visible=False)])
    assert row["pass"] is True
    assert row["total"] == 0


def test_evaluate_image_validity_ignores_incomplete_image() -> None:
    row = qa_content.evaluate_image_validity([_img("/a.png", complete=False, natural_width=0)])
    assert row["pass"] is True


def test_evaluate_image_validity_flags_ref_loads_when_impl_broken_but_ref_ok() -> None:
    impl = [_img("/hero.png", complete=True, natural_width=0)]
    ref = [_img("https://ref.example/hero.png", complete=True, natural_width=200)]
    row = qa_content.evaluate_image_validity(impl, ref)
    assert row["pass"] is False
    assert row["broken"][0].get("ref_loads") is True


def test_evaluate_image_validity_no_ref_loads_flag_when_ref_also_broken() -> None:
    impl = [_img("/hero.png", complete=True, natural_width=0)]
    ref = [_img("https://ref.example/hero.png", complete=True, natural_width=0)]
    row = qa_content.evaluate_image_validity(impl, ref)
    assert "ref_loads" not in row["broken"][0]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
@pytest.mark.parametrize(
    ("case", "visible"),
    [
        ({"style": {"visibility": "hidden"}}, False),
        ({"ancestor": {"visibility": "hidden"}}, False),
        ({"ancestor": {"visibility": "hidden"}, "style": {"visibility": "visible"}}, True),
        ({"style": {"visibility": "collapse"}}, False),
        ({"ancestor": {"opacity": "0"}}, False),
        ({"style": {"opacity": "0"}}, False),
        ({"ancestor": {"opacity": "0.5"}}, True),
        ({"ancestor": {"display": "none"}}, False),
        ({"ancestor": {"contentVisibility": "hidden"}}, False),
        ({"style": {"contentVisibility": "hidden"}}, False),
        ({"rect": {"width": 1}}, False),
        ({"rect": {"height": 0}}, False),
        ({"rect": {"top": 5000, "left": -1000}}, True),
        ({"src": ""}, True),
        ({"src": "/broken.png"}, True),
        ({"src": "", "dataSrc": "/lazy.png"}, True),
        ({"ancestorTag": "CANVAS"}, True),
    ],
)
def test_image_sampler_respects_rendered_visibility(case: dict[str, Any], visible: bool) -> None:
    setup = """
      const testCase = JSON.parse(process.argv[1]);
      const ancestor = {
        parentElement: null, tagName: testCase.ancestorTag || 'DIV',
        css: testCase.ancestor || {},
      };
      const img = {
        parentElement: ancestor, css: testCase.style || {},
        src: testCase.src || '', complete: true, naturalWidth: 0,
        getAttribute: name => name === 'src' ? testCase.src || '' : testCase.dataSrc,
        getBoundingClientRect: () => ({width: 100, height: 100, top: 0, left: 0,
          ...testCase.rect}),
      };
      global.document = {images: [img]};
      global.getComputedStyle = node => ({
        display: 'block', contentVisibility: 'visible', opacity: '1',
        visibility: node.css.visibility ||
          (node.parentElement ? getComputedStyle(node.parentElement).visibility : 'visible'),
        ...node.css,
      });
    """
    result = subprocess.run(
        ["node", "-e", setup + "process.stdout.write(" + qa_content._IMAGES_JS + ");", json.dumps(case)],
        capture_output=True,
        text=True,
        check=True,
    )
    images = json.loads(result.stdout)
    assert images[0]["visible"] is visible
    # Exercise the consumer too: visible empty/lazy/broken sources still fail.
    row = qa_content.evaluate_image_validity(images, images)
    assert row["pass"] is (not visible)
    assert row["total"] == int(visible)


# --------------------------------------------------------------------------
# run_content_checks: browser plumbing mocked
# --------------------------------------------------------------------------


def test_run_content_checks_returns_two_rows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from ui_clone.fast import qa as _qa

    typography_payload = json.dumps([_el("h1", "title")])
    images_payload = json.dumps([_img("/a.png")])

    def fake_eval_text(session: str, js: str) -> str:
        if "getComputedStyle" in js:
            return typography_payload
        return images_payload

    monkeypatch.setattr(_qa, "_eval_text", fake_eval_text)
    monkeypatch.setattr(_qa, "_unwrap_eval_json", lambda raw: json.loads(raw))
    monkeypatch.setattr(_qa, "_doc_height", lambda session: 2000.0)
    scrolled: list[tuple[str, float]] = []
    monkeypatch.setattr(_qa, "_scroll_to", lambda session, y: scrolled.append((session, y)))

    rows = qa_content.run_content_checks(
        "ref-session", "impl-session", width=1440, out_dir=tmp_path, recon=None
    )
    names = {row["name"] for row in rows}
    assert names == {"typography-parity", "runtime-image-validity"}
    # scroll restored to 0 for both sessions after image settling.
    assert ("ref-session", 0) in scrolled
    assert ("impl-session", 0) in scrolled


def test_typography_check_handles_bad_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import qa as _qa

    monkeypatch.setattr(_qa, "_eval_text", lambda session, js: "not json")
    monkeypatch.setattr(_qa, "_unwrap_eval_json", lambda raw: None)
    row = qa_content._typography_check("ref", "impl")
    assert row["pass"] is False


def test_image_check_handles_bad_impl_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import qa as _qa

    monkeypatch.setattr(_qa, "_doc_height", lambda session: 1000.0)
    monkeypatch.setattr(_qa, "_scroll_to", lambda session, y: None)
    monkeypatch.setattr(_qa, "_eval_text", lambda session, js: "not json")
    monkeypatch.setattr(_qa, "_unwrap_eval_json", lambda raw: None)
    row = qa_content._image_check("ref", "impl")
    assert row["pass"] is False
