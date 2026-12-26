"""Source-range comparison: expression forms, tolerance, context, statuses, guards."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa, qa_report, repair_plan, source_ranges, stochastic


def recs(text: str) -> list[dict[str, Any]]:
    return source_ranges.primitives_in_text(text, "f.js")


def interval(text: str) -> list[float] | None:
    out = recs(text)
    assert len(out) == 1
    value: list[float] | None = out[0]["interval"]
    return value


@pytest.mark.parametrize(("text", "expected"), [
    ("gsap.utils.random(1.5, 3, 0.1)", [1.5, 3.0]),
    ("gsap.utils.random(-15, 15, 1)", [-15.0, 15.0]),
    ("x = gsap.utils.random(15, -15)", [-15.0, 15.0]),
    ("rotate: 'random(-40, 40)'", [-40.0, 40.0]),
    ("Math.random() * 30 - 15", [-15.0, 15.0]),
    ("Math.random() * 0.7 + 0.4", [0.4, 1.1]),
    ("Math.random() * 12", [0.0, 12.0]),
    ("x = (Math.random() - 0.5) * 10", [-5.0, 5.0]),
    ("x = (Math.random() - 0.5) * -10", [-5.0, 5.0]),
    ("x = (Math.random() * 2 - 1) * 20", [-20.0, 20.0]),
    ("Math.round(Math.random() * 9)", [0.0, 9.0]),
    ("Math.random() - 0.5", [-0.5, 0.5]),
    ("y = Math.random();", [0.0, 1.0]),
])
def test_expression_forms(text: str, expected: list[float]) -> None:
    assert interval(text) == expected


@pytest.mark.parametrize("text", [
    "Math.random() * arr.length", "Math.random() * n - 3", "Math.random().toString(36)",
    "Math.floor(Math.random() * (max - min + 1)) + min", "random(min, max)", "crypto.getRandomValues(buf)",
    "Math.random() * 5 * k", "(Math.random() - 0.5) * r",
])
def test_unparseable_forms_have_no_interval(text: str) -> None:
    assert interval(text) is None


def test_kind_step_context_and_line() -> None:
    out = recs("a\n{ rotation: gsap.utils.random(-15, 15, 1),\n  yPercent: (Math.random() - 0.5) * 10 }\n"
               "const delay = Math.round(Math.random() * 3)\nel.style.setProperty('--r', gsap.utils.random(-5, 5))")
    assert [(r["kind"], r["line"], r["context"]) for r in out] == [
        ("gsap.utils.random", 2, "rotation"), ("Math.random", 3, "y"),
        ("Math.round(Math.random)", 4, "delay"), ("gsap.utils.random", 5, "rotation")]
    assert out[0]["step"] == 1.0


def rec(lo: float, hi: float, ctx: str | None = None, line: int = 1) -> dict[str, Any]:
    return {"file": "f", "line": line, "kind": "k", "interval": [lo, hi], "context": ctx}


def test_tolerance_merges_retuned_literals_but_not_neighbours() -> None:
    assert source_ranges.intervals_match([-15, 15], [-16, 16])
    assert source_ranges.intervals_match([1.5, 3], [1.5, 3.1])
    assert not source_ranges.intervals_match([-33, 33], [-40, 40])
    assert not source_ranges.intervals_match([3, 9], [1.5, 3])


def test_context_match_is_preferred_over_interval_match() -> None:
    ref = [rec(-15, 15, "rotation"), rec(-15, 15, "x")]
    impl = [rec(-15, 15, "x"), rec(-15, 15, "rotation")]
    out = source_ranges.compare_records(ref, impl)
    assert out["contextMatched"] == 2 and out["multisetMatched"] == 2
    # Without context on the clone the interval still matches.
    out = source_ranges.compare_records(ref, [rec(-15, 15)])
    assert out["matched"] == 2 and out["contextMatched"] == 0 and out["multisetMatched"] == 1


def test_statuses_and_lists() -> None:
    ref = [rec(-15, 15, line=1), rec(3, 9, line=2), rec(-40, 40, line=3)]
    missing = source_ranges.compare_records(ref, [rec(-15, 15), rec(3, 9), rec(0, 100, line=7)])
    assert missing["status"] == "ranges-missing" and missing["coverage"] == 0.667
    assert [r["line"] for r in missing["refOnly"]] == [3] and [r["line"] for r in missing["implOnly"]] == [7]
    covered = source_ranges.compare_records(ref, ref)
    assert covered["status"] == "ranges-covered" and covered["refOnly"] == []


def test_unparseable_status_and_coverage_is_visible() -> None:
    unparsed = {"file": "f", "line": 1, "kind": "Math.random", "interval": None, "context": None}
    low = source_ranges.compare_records([rec(0, 1), unparsed, unparsed, unparsed], [rec(0, 1)])
    assert low["status"] == "unparseable" and low["refParseRatio"] == 0.25
    assert low["counts"] == {"refTotal": 4, "refParseable": 1, "implTotal": 1, "implParseable": 1}
    assert source_ranges.compare_records([], [rec(0, 1)])["reason"] == "no-reference-primitives"
    assert source_ranges.compare_records([rec(0, 1), rec(1, 2)], [], impl_scanned=False)["reason"] == "no-impl-root"
    # A clone with unparseable randomness flags refOnly as possibly non-literal.
    out = source_ranges.compare_records([rec(0, 1), rec(5, 9)], [unparsed, unparsed, rec(0, 1)])
    assert out["status"] == "ranges-missing" and "caveat" in out and len(out["implUnparsed"]) == 2


def test_duplicate_reference_copies_covered_by_one_clone_primitive() -> None:
    out = source_ranges.compare_records([rec(1.5, 3), rec(1.5, 3), rec(3, 9)], [rec(1.5, 3), rec(3, 9)])
    assert out["status"] == "ranges-covered" and out["matched"] == 3 and out["multisetMatched"] == 2


def test_source_compare_reads_roots(tmp_path: Path) -> None:
    ref, impl = tmp_path / "ref", tmp_path / "impl"
    ref.mkdir()
    impl.mkdir()
    (ref / "a.js").write_text("gsap.utils.random(-15, 15)\nrotate: 'random(-40, 40)'\n")
    (impl / "b.ts").write_text("gsap.utils.random(-15, 15)\n")
    out = stochastic.stochastic_source(ref, impl)["sourceCompare"]
    assert out["status"] == "ranges-missing" and out["refOnly"][0]["interval"] == [-40.0, 40.0]
    assert stochastic.source_compare(ref, None)["reason"] == "no-impl-root"


COMPARE = {"status": "ranges-missing", "coverage": 0.5, "counts": {"refTotal": 4, "refParseable": 4,
           "implTotal": 2, "implParseable": 2},
           "refOnly": [{"file": "a.js", "line": 9, "kind": "random", "interval": [-40.0, 40.0], "context": "rotation"}],
           "implUnparsed": []}


def width(w: int, *, pass_: bool = False, envelope: str | None = None) -> dict[str, Any]:
    return {"width": w, "pass": pass_, "heightPass": True, "docHeightRef": 1, "docHeightImpl": 1, "checks": [],
            "sections": [], "noiseBound": {"offsets": [], "count": 0, "only": False},
            "slices": [{"offset": 0, "diffFraction": 0.2, "pass": False, "diffPath": "d.png"}],
            "envelope": {"status": envelope} if envelope else None,
            "stochastic": {"stochastic": True, "sourceCompare": COMPARE}}


def test_guards_report_surfaces_status_but_never_passes() -> None:
    report = qa.build_report("c", "r", "i", {"1280": width(1280)}, [], {"pass": True, "checks": []})
    assert report["pass"] is False and report["verdict"] == "FAIL"
    assert report["stochastic"]["sourceCompare"]["status"] == "ranges-missing"
    md = qa.build_markdown(report)
    assert "stochastic source ranges: ranges-missing" in md and "a.js:9" in md and "not a pass" in md
    covered = {**COMPARE, "status": "ranges-covered", "refOnly": []}
    wr = width(1280)
    wr["stochastic"]["sourceCompare"] = covered
    ok = qa.build_report("c", "r", "i", {"1280": wr}, [], {"pass": True, "checks": []})
    assert ok["pass"] is False and "ranges-covered" in qa.build_markdown(ok)


def test_no_source_compare_line_for_deterministic_pages() -> None:
    wr = {**width(768, pass_=True), "stochastic": {"stochastic": False,
          "sourceCompare": COMPARE}}
    report = qa.build_report("c", "r", "i", {"768": wr}, [], {"pass": True, "checks": []})
    assert report["pass"] is True and "stochastic source ranges" not in qa.build_markdown(report)


def plan(widths: dict[str, Any], tmp_path: Path) -> list[dict[str, Any]]:
    stoch = qa_report.stochastic_summary(widths)
    data = {"pass": False, "health": {"pass": True, "checks": []}, "gpu": [], "widths": widths, "stochastic": stoch}
    return repair_plan._failed_fast_qa(data, qa_path=tmp_path / "q.json", ref_url="r", impl_url="i", component="c",
                                       session="s", ref_root=tmp_path, impl_root=None)


def test_repair_plan_lists_one_source_range_gap_in_order(tmp_path: Path) -> None:
    widths = {"1280": width(1280, envelope="envelope-consistent"), "1600": width(1600, envelope="envelope-exceeded"),
              "1024": width(1024)}
    kinds = [(i["kind"], i["target"]) for i in plan(widths, tmp_path)]
    assert kinds == [("static-width", "1600"), ("static-width", "1024"), ("source-range-gap", "c"),
                     ("checker-limit-stochastic", "1280")]
    gap = next(i for i in plan(widths, tmp_path) if i["kind"] == "source-range-gap")
    assert gap["refOnly"][0]["line"] == 9 and gap["refOnly"][0]["interval"] == [-40.0, 40.0]


def test_repair_plan_has_no_gap_when_covered_or_not_stochastic(tmp_path: Path) -> None:
    wr = width(1280)
    wr["stochastic"]["sourceCompare"] = {**COMPARE, "status": "ranges-covered", "refOnly": []}
    assert "source-range-gap" not in [i["kind"] for i in plan({"1280": wr}, tmp_path)]
    wr = {**width(1280), "stochastic": {"stochastic": False, "sourceCompare": COMPARE}}
    assert "source-range-gap" not in [i["kind"] for i in plan({"1280": wr}, tmp_path)]


# Trimmed from the real Aardvark bundle: definitions near the top of the function, the gsap call far below.
HERO_JS = """function runPageOnceAnimation(next) {
  const introBookCta = document.querySelector("[data-hero-book-cta]");

  const introGift = document.querySelector("[data-hero-gift]");
  const introGiftBg = introGift?.querySelector("[data-hero-gift-bg]");
  const introGiftOverlayPaths = introGift?.querySelectorAll("[data-hero-gift-svg-overlay] path");
  const cta = introBookCta;

  function later() {
    if (next) { console.log("x"); }
  }

  const tl = gsap.timeline();
  tl.set(introGiftOverlayPaths, {
    transformOrigin: "50% 50%",
    scale: 0,
    rotate: "random(-40, 40)",
    yPercent: -100,
  });
  tl.set(cta, { rotate: "random(-5, 5)" });
  tl.set(unknownThing.words, { rotate: "random(-7, 7)" });
  gsap.fromTo(".lit-target", { opacity: 0 }, { rotate: "random(-3, 3)" });
}
"""
CYCLE_JS = """function f() {
  const a = b.querySelector(".x-a");
  const b = a.querySelector(".x-b");
  gsap.set(a, { rotate: "random(-9, 9)" });
}
"""


def real_refs(tmp_path: Path, js: str, dom: str | None, sub: str = "ref") -> dict[tuple[float, float], dict[str, Any]]:
    ref = tmp_path / sub
    ref.mkdir()
    (ref / "bundle.js").write_text(js)
    if dom is not None:
        (ref / "dom-scaffold.json").write_text(dom)
    out = stochastic.source_compare(ref, None)
    return {(r["interval"][0], r["interval"][1]): r for r in out["refOnly"]}


def test_route_gated_resolves_target_through_identifier_chain(tmp_path: Path) -> None:
    refs = real_refs(tmp_path, HERO_JS, '{"html": "<a data-hero-book-cta></a><i data-benefits-item></i>"}')
    gift = refs[(-40.0, 40.0)]
    assert gift["routeGatedLikely"] is True and gift["routeGateReason"] == "target-selectors-absent"
    assert gift["absentSelectors"] == ["[data-hero-gift-svg-overlay] path", "[data-hero-gift]"]
    # Target resolves through `cta` -> introBookCta to a selector that is in the DOM.
    present = refs[(-5.0, 5.0)]
    assert "routeGatedLikely" not in present and present["routeGateReason"] == "target-present-in-dom"
    # Unresolvable identifier: unmarked with a reason.
    unknown = refs[(-7.0, 7.0)]
    assert "routeGatedLikely" not in unknown and unknown["routeGateReason"] == "unresolved-target"
    # fromTo with a literal selector target (random sits in the third argument).
    assert refs[(-3.0, 3.0)]["absentSelectors"] == [".lit-target"]


def test_route_gated_cycles_terminate_and_no_dom_means_no_annotation(tmp_path: Path) -> None:
    refs = real_refs(tmp_path, CYCLE_JS, '{"x": 1}')
    assert refs[(-9.0, 9.0)]["absentSelectors"] == [".x-a", ".x-b"]
    bare = real_refs(tmp_path, HERO_JS, None, "nodom")
    assert all("routeGateReason" not in r and "routeGatedLikely" not in r for r in bare.values())


def test_math_random_target_resolves_from_enclosing_function(tmp_path: Path) -> None:
    js = """function initCallout() {
  const cards = element.querySelectorAll("[data-call-out-item]");
  function resetPortion(index) {
    gsap.to(cards[index], {
      xPercent: 1,
      rotation: (Math.random() - 0.5) * 20,
      scale: 1,
    });
  }
}
"""
    refs = real_refs(tmp_path, js, '{"html": "data-call-out-item"}')
    assert refs[(-10.0, 10.0)]["routeGateReason"] == "target-present-in-dom"
    refs = real_refs(tmp_path, js, '{"html": "other"}', "other")
    assert refs[(-10.0, 10.0)]["absentSelectors"] == ["[data-call-out-item]"]
    assert source_ranges.selector_tokens("div") == [] and source_ranges.selector_tokens("[data-a='${x}']") == []


def test_repair_plan_mentions_routes_command_for_route_gated(tmp_path: Path) -> None:
    first: dict[str, Any] = COMPARE["refOnly"][0]  # type: ignore[index]
    gated = {**first, "routeGatedLikely": True, "absentSelectors": ["[data-hero-gift]"]}
    wr = width(1280)
    wr["stochastic"]["sourceCompare"] = {**COMPARE, "refOnly": [gated]}
    gap = next(i for i in plan({"1280": wr}, tmp_path) if i["kind"] == "source-range-gap")
    assert "routeGatedLikely" in gap["detail"] and "ui_clone.fast routes" in gap["detail"]
    plain = next(i for i in plan({"1280": width(1280)}, tmp_path) if i["kind"] == "source-range-gap")
    assert "ui_clone.fast routes" not in plain["detail"]
