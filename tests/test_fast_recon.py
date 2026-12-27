from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from ui_clone import teardown
from ui_clone.fast import qa, recon

# ---------------------------------------------------------------------------
# Pure-function unit tests (no subprocess, no browser)
# ---------------------------------------------------------------------------


def test_validate_component_accepts_simple_slug() -> None:
    assert recon.validate_component("fast-smoke") == "fast-smoke"


@pytest.mark.parametrize(
    "bad",
    ["../etc", "a/b", "a\\b", "", "..", "a b", ".hidden"],
)
def test_validate_component_rejects_path_traversal_and_bad_chars(bad: str) -> None:
    with pytest.raises(ValueError):
        recon.validate_component(bad)


def test_validate_url_accepts_http_and_https() -> None:
    assert recon.validate_url("https://example.com/") == "https://example.com/"
    assert recon.validate_url("http://example.com") == "http://example.com"


@pytest.mark.parametrize("bad", ["ftp://example.com", "file:///etc/passwd", "not-a-url", "javascript:alert(1)"])
def test_validate_url_rejects_non_http_schemes(bad: str) -> None:
    with pytest.raises(ValueError):
        recon.validate_url(bad)


def test_slugify_produces_filesystem_safe_slug() -> None:
    assert recon.slugify(".hero.Section_1", "section-0") == "hero-section-1"
    assert recon.slugify("", "section-0") == "section-0"
    assert recon.slugify("###", "section-0") == "section-0"


def test_parse_args_defaults() -> None:
    args = recon.parse_args(["https://example.com", "comp", "sess"])
    assert args.url == "https://example.com"
    assert args.component == "comp"
    assert args.session == "sess"
    assert args.ref_root == "tmp/ref"
    assert args.widths == "1440,768,390"
    assert args.timeout_ms == recon.DEFAULT_TIMEOUT_MS


def test_parse_args_overrides() -> None:
    args = recon.parse_args([
        "https://example.com", "comp", "sess",
        "--ref-root", "/tmp/x", "--widths", "1920,375", "--timeout-ms", "5000",
    ])
    assert args.ref_root == "/tmp/x"
    assert args.widths == "1920,375"
    assert args.timeout_ms == 5000


def test_build_manifest_sections_merges_tokens_and_specs() -> None:
    tokens = {"page": {"sections": [
        {"selector": ".hero", "top": 0, "height": 800},
        {"selector": ".features", "top": 800, "height": 600},
    ]}}
    specs = [
        {"index": 0, "slug": "hero", "specPath": "/tmp/00-hero.json"},
    ]
    sections = recon.build_manifest_sections(tokens, specs)
    assert len(sections) == 2
    assert sections[0]["slug"] == "hero"
    assert sections[0]["specPath"] == "/tmp/00-hero.json"
    assert "slug" not in sections[1]


def test_build_manifest_sections_handles_missing_page() -> None:
    assert recon.build_manifest_sections({}, []) == []
    assert recon.build_manifest_sections({"page": {}}, []) == []


def test_truncated_section_spec_is_explicitly_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class TruncatedBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "tokensProbe" in script:
                return {"page": {"sections": [{
                    "selector": ".page-wrapper", "top": 0, "height": 21942,
                }]}}
            if "sectionSpec" in script:
                return {
                    "selector": ".page-wrapper", "elementCount": 600,
                    "maxElements": 600, "truncated": True,
                    "rect": {"x": 0, "y": 0, "width": 1440, "height": 21942},
                    "tree": {"tag": "div"},
                }
            return super().eval_json(script)

    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})
    manifest = recon.run_recon(
        "https://example.com", "truncated", "truncated-session",
        ref_root=tmp_path, widths=[1440], timeout_ms=5000,
        browser_factory=TruncatedBrowser,
    )
    assert manifest["captureStatus"] == "partial"
    coverage = manifest["sectionSpecCoverage"]
    assert coverage["status"] == "incomplete"
    assert coverage["incompleteSpecs"][0]["selector"] == ".page-wrapper"
    assert coverage["incompleteSpecs"][0]["reason"] == "element-limit-truncated"
    assert Path(coverage["incompleteSpecs"][0]["specPath"]).exists()
    assert coverage["boundedRetries"][0]["complete"] is False
    assert Path(coverage["boundedRetries"][0]["partialPath"]).exists()
    assert Path(coverage["boundedRetries"][0]["retryPath"]).exists()
    step = next(s for s in manifest["steps"] if s["step"] == "section-specs")
    assert step["ok"] is False
    assert step["detail"]["incompleteCount"] == 1


def test_truncated_section_retries_once_with_bounded_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RetryBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "tokensProbe" in script:
                return {"page": {"sections": [{"selector": "#large", "top": 0, "height": 1800}]}}
            if "sectionSpec" in script:
                enlarged = "maxElements: 3000" in script
                return {
                    "selector": "#large", "elementCount": 2264 if enlarged else 600,
                    "maxElements": 3000 if enlarged else 600,
                    "truncated": not enlarged, "tree": {"tag": "section"},
                }
            return super().eval_json(script)

    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})
    manifest = recon.run_recon(
        "https://example.com", "large-section", "large-section-session",
        ref_root=tmp_path, widths=[390], timeout_ms=5000, browser_factory=RetryBrowser,
    )
    assert manifest["captureStatus"] == "ok"
    coverage = manifest["sectionSpecCoverage"]
    assert coverage["status"] == "complete"
    assert coverage["boundedRetries"][0]["complete"] is True
    spec_path = tmp_path / "large-section" / "specs" / "00-large.json"
    assert json.loads(spec_path.read_text())["elementCount"] == 2264
    assert json.loads(spec_path.with_suffix(".partial.json").read_text())["truncated"] is True


def test_failed_section_probe_cannot_report_complete_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class PartialBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "tokensProbe" in script:
                return {"page": {"sections": [
                    {"selector": ".hero", "top": 0, "height": 800},
                    {"selector": ".footer", "top": 800, "height": 400},
                    {"selector": ".missing", "top": 1200, "height": 400},
                ]}}
            if "sectionSpec" in script:
                if "index: 1" in script:
                    raise RuntimeError("probe timed out")
                if "index: 2" in script:
                    return {"error": "section root not found", "selector": ".missing"}
                return {"selector": ".hero", "truncated": False, "tree": {"tag": "section"}}
            return super().eval_json(script)

    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})
    manifest = recon.run_recon(
        "https://example.com", "partial-spec", "partial-spec-session",
        ref_root=tmp_path, widths=[1440], timeout_ms=5000,
        browser_factory=PartialBrowser,
    )
    assert manifest["captureStatus"] == "partial"
    coverage = manifest["sectionSpecCoverage"]
    assert coverage["status"] == "incomplete"
    assert coverage["incompleteSpecs"][0]["selector"] == ".footer"
    assert coverage["incompleteSpecs"][0]["reason"] == "probe-error"
    assert coverage["incompleteSpecs"][0]["error"] == "probe timed out"
    assert coverage["incompleteSpecs"][1]["reason"] == "invalid-spec"
    assert coverage["incompleteSpecs"][1]["error"] == "section root not found"
    assert next(s for s in manifest["steps"] if s["step"] == "section-specs")["ok"] is False


def test_describe_opaque_frames_preserves_small_and_incomplete_rows(tmp_path: Path) -> None:
    artifact = tmp_path / "surface-map.json"
    rows = recon.describe_opaque_frames([
        None,
        {"surface": "VIDEO"},
        {"surface": "IFRAME_OPAQUE", "selector": "iframe.metrics", "rect": {"w": 1, "h": 1}},
        {"surface": "IFRAME_OPAQUE"},
    ], artifact)
    assert len(rows) == 2
    assert rows[0]["rect"] == {"w": 1, "h": 1}
    assert rows[0]["evidence"] == {"artifact": str(artifact), "surfaceIndex": 2}
    assert rows[1]["selector"] is None
    assert all(row["classification"] == "unknown" and row["evidenceStatus"] == "unresolved" for row in rows)
    assert recon.describe_opaque_frames(None, artifact) == []


def test_describe_gpu_surfaces_preserves_distinct_identity_and_geometry() -> None:
    surfaces = [
        {"id": f"canvas-{index}", "surface": "WEBGL2",
         "selector": f"html > body:nth-of-type(1) > section:nth-of-type({index + 1}) > canvas:nth-of-type(1)",
         "rect": {"x": 20, "y": top, "w": 800, "h": 400}}
        for index, top in enumerate((10, 600))
    ]

    class GeometryBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "const sels = " not in script:
                return super().eval_json(script)
            identities = json.loads(script.split("const sels = ", 1)[1].split("; return", 1)[0])
            assert identities == [{"id": row["id"], "selector": row["selector"]} for row in surfaces]
            # Return out of order to prove identity, not array position, joins.
            return [{**row, "found": True, "fixed": False,
                     "bbox": {"x": 20, "y": top, "width": 800, "height": 400},
                     "range": {"top": top, "bottom": top + 500}}
                    for row, top in zip(reversed(identities), (600, 10))]

    rows = recon.describe_gpu_surfaces(cast(recon.AgentBrowser, GeometryBrowser("surfaces")), surfaces)
    assert [row["id"] for row in rows] == ["canvas-0", "canvas-1"]
    assert len({row["selector"] for row in rows}) == 2
    assert [row["bbox"]["y"] for row in rows] == [10, 600]
    assert [row["range"]["top"] for row in rows] == [10, 600]


def test_a_canvas_that_a_lagging_scrub_still_shows_shrunk_is_kept() -> None:
    surfaces = [{"id": name, "selector": f"#{name}", "surface": "WEBGL2", "rect": {"x": 0, "y": 0, "w": 215, "h": 153}} for name in ("model", "icon")]
    widths = iter([215, 330, 430, 430])

    class LaggingBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "const sels = " not in script:
                return super().eval_json(script)
            width = next(widths)
            return [{"id": name, "found": True, "fixed": True, "bbox": {"x": 0, "y": 0, "width": size, "height": size * 0.71}, "range": None}
                    for name, size in (("model", width), ("icon", 215))]

    rows = recon.describe_gpu_surfaces(cast(recon.AgentBrowser, LaggingBrowser("surfaces")), surfaces)
    assert [(row["id"], row["bbox"]["width"]) for row in rows] == [("model", 430)]


def test_describe_gpu_surfaces_keeps_unaddressable_effect_obligations() -> None:
    surfaces = [{"id": "canvas-unaddressable", "selector": None, "surface": "WEBGL2",
                 "rect": {"x": 0, "y": 0, "w": 1440, "h": 900}}]
    rows = recon.describe_gpu_surfaces(cast(recon.AgentBrowser, FakeBrowser("surfaces")), surfaces)
    assert len(rows) == 1
    assert rows[0]["selector"] is None
    assert rows[0]["contextType"] == "WEBGL2"
    assert rows[0]["bbox"] == {"x": 0, "y": 0, "width": 1440, "height": 900}


def test_describe_gpu_surfaces_keeps_raw_bounds_when_measurement_is_unavailable() -> None:
    surfaces = [{"id": f"canvas-{index}", "selector": "canvas", "surface": "WEBGL2",
                 "rect": {"x": 20, "y": top, "w": 800, "h": 400}}
                for index, top in enumerate((10, 600))]
    rows = recon.describe_gpu_surfaces(cast(recon.AgentBrowser, FakeBrowser("surfaces")), surfaces)
    assert [row["id"] for row in rows] == ["canvas-0", "canvas-1"]
    assert [row["bbox"]["y"] for row in rows] == [10, 600]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_describe_gpu_surfaces_does_not_remeasure_ambiguous_legacy_selectors() -> None:
    surfaces = [{"id": f"canvas-{index}", "selector": "canvas", "surface": "WEBGL2",
                 "rect": {"x": 20, "y": top, "w": 800, "h": 400}}
                for index, top in enumerate((10, 600))]

    class AmbiguousBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "const sels = " not in script:
                return super().eval_json(script)
            harness = (
                "global.document = {querySelectorAll() { return [{}, {}]; }};"
                "process.stdout.write(JSON.stringify(" + script + "));"
            )
            result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True, timeout=10)
            measured = json.loads(result.stdout)
            assert all(row["found"] is False for row in measured)
            return measured

    rows = recon.describe_gpu_surfaces(cast(recon.AgentBrowser, AmbiguousBrowser("surfaces")), surfaces)
    assert [row["id"] for row in rows] == ["canvas-0", "canvas-1"]
    assert [row["bbox"]["y"] for row in rows] == [10, 600]


def test_write_init_wrapper_calls_both_instrumenters(tmp_path: Path) -> None:
    bundle = tmp_path / "probes.bundle.js"
    bundle.write_text("function instrumentGetContext(){}\nfunction instrumentMotion(){}\n", encoding="utf-8")
    dest = tmp_path / "init-wrapper.js"
    recon.write_init_wrapper(bundle, dest)
    content = dest.read_text(encoding="utf-8")
    assert "instrumentGetContext();" in content
    assert "instrumentMotion();" in content
    assert "function instrumentGetContext(){}" in content
    assert "GENERATED by ui_clone.fast.recon" in content


def test_page_scroll_height_uses_lenis_limit_and_exact_scroll() -> None:
    scripts: list[str] = []

    class Browser:
        def eval_json(self, script: str) -> Any:
            scripts.append(script)
            if "nativeHeight" in script:
                return 17504
            return True

    browser = Browser()
    assert recon.page_scroll_height(browser) == 17504  # type: ignore[arg-type]
    recon.scroll_to_offset(browser, 900)  # type: ignore[arg-type]
    assert "window.lenis.scrollTo(y, { immediate: true, force: true })" in scripts[-1]
    assert "const y = 900" in scripts[-1]
    assert "locomotive.scrollTo(y, { duration: 0, disableLerp: true })" in scripts[-1]


def test_clipped_content_ignores_lenis_scroll_root() -> None:
    class Browser:
        def eval_json(self, script: str) -> Any:
            assert "el === scrollRoot || el === scrollContent" in script
            return []

    assert recon.detect_clipped_content(Browser()) == []  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# run_recon with a fully mocked browser (no subprocess, no real browser)
# ---------------------------------------------------------------------------


class FakeBrowser:
    """Stand-in for AgentBrowser: scripted eval responses, no subprocess."""

    def __init__(self, session: str, timeout_ms: int = 0) -> None:
        self.session = session
        self.closed = False
        self.opened_url: str | None = None
        self.opened_urls: list[str] = []
        self.screenshots: list[Path] = []
        self._doc_height = 2000
        self._scroll_y = 0
        self.reloads = 0

    def open(self, url: str, *, init_script: str | None = None) -> None:
        self.opened_url = url
        self.opened_urls.append(url)
        if init_script:
            self.init_script = init_script

    def reload(self) -> None:
        self.reloads += 1

    def set_viewport(self, width: int, height: int) -> None:
        self.viewport = (width, height)

    def wait_ms(self, ms: int) -> None:
        pass

    def scroll(self, direction: str, px: int) -> None:
        pass

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake-png")
        self.screenshots.append(path)

    def eval_json(self, script: str) -> Any:
        if "const findings = []" in script:
            return {"schemaVersion": 1, "width": self.viewport[0], "atMs": 15000, "findings": [],
                    "scanLimited": False, "locked": False, "blank": False}
        if "selectors.map((selector, index)" in script:
            return [{"index": 0, "selector": ".hero", "elementCount": 10}]
        if "locomotive.scroll.instance.scroll.y" in script:
            return self._scroll_y
        if "const y = " in script and "scrollTo" in script:
            self._scroll_y = int(script.split("const y = ", 1)[1].split(";", 1)[0])
            return self._scroll_y
        if "surfaceMap" in script:
            return {
                "surfaces": [{"selector": "canvas.hero", "rect": {"x": 0, "y": 0, "w": 1440, "h": 900}, "surface": "WEBGL2", "driver": "three.js"}],
                "routingSummary": {"gpuRebuild": ["canvas.hero"]},
            }
        if "__uiCloneLoadLifecycle" in script:
            return {"schemaVersion": 1, "hasTransientOverlay": True,
                    "overlays": [{"selector": ".fruit-loader", "exitMs": 3500}]}
        if "motionSummary" in script:
            return {"animationStack": ["gsap"], "libraries": {"gsap": "3.12"}}
        if "motionProbe" in script:
            return {"gsap": {"version": "3.12"}}
        if "tokensProbe" in script:
            return {"page": {"sections": [{"selector": ".hero", "top": 0, "height": 800}]}}
        if "sectionSpec" in script:
            return {"selector": ".hero", "tree": {"tag": "section"}}
        if "scrollHeight" in script:
            return self._doc_height
        if "signature" in script:
            return {"signature": ""}
        if "scrollTo" in script:
            return True
        return None

    def close(self) -> None:
        self.closed = True


def _factory(session: str, timeout_ms: int = 0) -> FakeBrowser:
    return FakeBrowser(session, timeout_ms=timeout_ms)


@pytest.mark.parametrize(
    ("mode", "status"), [
        ("complete", "recorded"), ("limited", "partial"), ("other-width", "unavailable"),
        ("missing-delivery", "unavailable"), ("failed", "unavailable"),
    ],
)
def test_after_scroll_observers_are_scoped_to_each_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, status: str,
) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})

    class WatchBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "intersectionTrace" in script:
                if mode == "failed":
                    raise ValueError("observer unavailable")
                return {
                    "width": 123 if mode == "other-width" else self.viewport[0],
                    "intersectionTrace": {"deliveryCount": 1, "dropped": {"targets": int(mode == "limited")}},
                    "intersectionObservers": [{"deliveries": [] if mode == "missing-delivery" else [
                        {"entries": [{"id": 1, "isIntersecting": True}], "scroll": self._scroll_y}
                    ]}],
                }
            return super().eval_json(script)

    manifest = recon.run_recon(
        "https://example.com", "watch", "watch-session",
        ref_root=tmp_path, widths=[768, 390], timeout_ms=5000, browser_factory=WatchBrowser,
    )
    assert manifest["captureStatus"] == "ok"
    for width in [768, 390]:
        sweep = manifest["artifacts"][f"sweep-{width}"]
        saved = sweep["intersections"]
        assert saved["status"] == status
        if status == "unavailable":
            assert "path" not in saved
            continue
        data = json.loads(Path(saved["path"]).read_bytes())
        assert data["width"] == width
        assert data["diagnosticOnly"] and not data["acceptanceEligible"]
        assert data["intersectionObservers"][0]["deliveries"][0]["scroll"] > 0


def test_scroll_inserted_section_markup_is_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})

    class ExpandingBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "selectors.map((selector, index)" in script:
                return [{"index": 0, "selector": ".hero",
                         "elementCount": 10 if self._scroll_y < 900 else 85}]
            if "sectionSpec" in script:
                return {"selector": ".hero", "tree": {"tag": "section"},
                        "truncated": False}
            return super().eval_json(script)

    manifest = recon.run_recon(
        "https://example.com", "dynamic-section", "dynamic-session",
        ref_root=tmp_path, widths=[390], timeout_ms=5000, browser_factory=ExpandingBrowser,
    )
    states = manifest["dynamicSectionStates"]
    assert manifest["captureStatus"] == "ok"
    assert states["status"] == "complete"
    assert len(states["captures"]) == 1
    assert states["captures"][0]["offset"] == 900
    assert states["captures"][0]["previousElementCount"] == 10
    assert states["captures"][0]["elementCount"] == 85
    assert Path(states["captures"][0]["specPath"]).exists()


@pytest.mark.parametrize(
    ("rows", "cost", "expected", "reason"),
    [
        (4, 400, 12, None),
        (7, 100, 18, "attempt-limit"),
        (4, 3000, 6, "element-limit"),
        (4, 2500, 8, "element-limit"),
    ],
)
def test_sweep_budgets_dynamic_trees_independently_for_each_width(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    rows: int, cost: int, expected: int, reason: str | None,
) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})
    selectors = [".services", ".wrapper", ".cards"]

    class NestedBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            self._doc_height = 900 * (rows + 1)
            if "tokensProbe" in script:
                return {"page": {"sections": [{"selector": s, "top": 0, "height": 800} for s in selectors]}}
            if "selectors.map((selector, index)" in script:
                return [{"index": i, "selector": s, "elementCount": cost + 60 * (self._scroll_y // 900) - i}
                        for i, s in enumerate(selectors)]
            if "sectionSpec" in script:
                limit = (int(script.split("maxElements: ")[1].split(" ")[0])
                         if "maxElements: " in script else 3000)
                return {"tree": {"tag": "section"}, "truncated": cost > limit,
                        "elementCount": min(cost, limit), "maxElements": limit}
            return super().eval_json(script)

    manifest = recon.run_recon(
        "https://example.com", "multi-growth", "sweep-budget",
        ref_root=tmp_path, widths=[1440, 390], timeout_ms=5000, browser_factory=NestedBrowser,
    )
    states = manifest["dynamicSectionStates"]
    assert len(states["captures"]) == expected * 2
    assert states["scanLimited"] is (reason is not None)
    assert states["status"] == ("incomplete" if reason else "complete")
    assert manifest["captureStatus"] == ("partial" if reason else "ok")
    for width in (1440, 390):
        budget = states["budgets"][str(width)]
        assert budget["attempts"] == expected
        assert budget["chargedElements"] == min(18000, expected * cost)
        assert budget["skipped"] == rows * 3 - expected
        if reason:
            assert budget["firstSkipped"]["reason"] == reason
            assert budget["firstSkipped"]["offset"] == (expected // 3 + 1) * 900
            assert budget["firstSkipped"]["selector"] == selectors[expected % 3]
        else:
            assert budget["firstSkipped"] is None
        if cost == 2500:
            last = [c for c in states["captures"] if c["width"] == width][-1]
            assert json.loads(Path(last["specPath"]).read_text())["maxElements"] == 500
            assert last["complete"] is False


@pytest.mark.parametrize("invalid", [True, 0, -1, 3001, None, 1.5, "250"])
def test_bad_dynamic_element_count_cannot_refund_the_budget(invalid: object) -> None:
    budget = recon._DynamicSectionBudget()
    limit = budget.reserve(900, ".cards", 0)
    assert limit == 3000
    assert not budget.account({"tree": {"tag": "div"}, "truncated": False,
                               "elementCount": invalid}, limit)
    assert budget.charged == 3000


def test_unmeasured_or_partial_dynamic_trees_consume_the_reservation() -> None:
    budget = recon._DynamicSectionBudget()
    for i in range(6):
        limit = budget.reserve(900 * i, ".grid", 0)
        if i == 0:
            continue  # A thrown browser probe has no result to account for.
        assert not budget.account({"tree": {"tag": "div"}, "truncated": True,
                                   "elementCount": 10}, limit)
    assert budget.reserve(6300, ".grid", 0) == 0
    assert budget.reserve(7200, ".footer", 1) == 0
    assert budget.charged == 18000
    assert budget.skipped == 2
    assert budget.first_skipped == {"selector": ".grid", "index": 0, "offset": 6300,
                                    "reason": "element-limit"}


def test_truncated_dynamic_section_is_not_marked_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})

    class TruncatedDynamicBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "selectors.map((selector, index)" in script:
                return [{"index": 0, "selector": ".hero",
                         "elementCount": 10 if self._scroll_y < 900 else 85}]
            if "sectionSpec" in script:
                return {"selector": ".hero", "tree": {"tag": "section"},
                        "truncated": self._scroll_y == 900}
            return super().eval_json(script)

    manifest = recon.run_recon(
        "https://example.com", "truncated-dynamic", "dynamic-session",
        ref_root=tmp_path, widths=[390], timeout_ms=5000,
        browser_factory=TruncatedDynamicBrowser,
    )
    assert manifest["dynamicSectionStates"]["captures"][0]["complete"] is False
    assert manifest["dynamicSectionStates"]["status"] == "incomplete"
    assert manifest["captureStatus"] == "partial"


@pytest.mark.parametrize("relative_root", [False, True])
def test_run_recon_happy_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative_root: bool) -> None:
    monkeypatch.chdir(tmp_path.parent)
    # build_bundle needs node + the real probes dir; skip the real build and
    # just materialize a stub bundle file at the requested destination.
    def fake_build_bundle(dest: Path) -> None:
        dest.write_text("function instrumentGetContext(){}\nfunction instrumentMotion(){}\n", encoding="utf-8")

    monkeypatch.setattr(recon, "build_bundle", fake_build_bundle)
    monkeypatch.setattr(recon, "INTRO_SETTLE_POLL_MS", 1)
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(
        recon, "detect_reference_variants", lambda browser, out_dir, settle_ms: {"loads": 4, "distinct": 1}
    )
    created: list[FakeBrowser] = []

    def tracking_factory(session: str, timeout_ms: int = 0) -> FakeBrowser:
        browser = _factory(session, timeout_ms)
        created.append(browser)
        return browser

    manifest = recon.run_recon(
        "https://example.com",
        "fast-smoke",
        "fast-smoke-session",
        ref_root=Path(tmp_path.name) if relative_root else tmp_path,
        widths=[1440],
        timeout_ms=5000,
        browser_factory=tracking_factory,
    )

    assert manifest["captureStatus"] == "ok"
    draft = json.loads(Path(manifest["artifacts"]["motionTargetDraft"]).read_bytes())
    assert draft["diagnosticOnly"] and not draft["acceptanceEligible"]
    assert any(c["selector"] == "canvas.hero" for c in draft["candidates"])
    assert manifest["opaqueFrameInspectionStatus"] == "not-required"
    assert manifest["opaqueFrameInspections"] == []
    assert manifest["introSettleMs"] == 123
    assert manifest["gpuSurfaces"] == [
        {
            "id": "surface-0",
            "selector": "canvas.hero",
            "contextType": "WEBGL2",
            "driver": "three.js",
            "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900},
            "fixed": False,
            "range": None,
        }
    ]
    assert created[0].opened_urls == ["about:blank", "https://example.com"]
    assert Path(created[0].init_script).is_absolute()
    assert all(path.is_absolute() for path in created[0].screenshots)
    # Only the later width-specific reload refreshes responsive Lenis limits.
    assert created[0].reloads == 1
    assert manifest["animationStack"] == ["gsap"]
    assert manifest["sections"][0]["slug"] == "hero"

    out_dir = tmp_path / "fast-smoke"
    assert (out_dir / "recon.json").exists() is False  # manifest is written by main(), not run_recon()
    assert (out_dir / "surface-map.json").exists()
    assert (out_dir / "motion.json").exists()
    lifecycle = json.loads((out_dir / "load-lifecycle.json").read_text())
    assert lifecycle["overlays"][0]["selector"] == ".fruit-loader"
    motion = json.loads((out_dir / "motion.json").read_text())
    assert motion["loadLifecycle"]["hasTransientOverlay"] is True
    summary = json.loads((out_dir / "motion-summary.json").read_text())
    assert summary["libraries"]["gsap"] == "3.12"
    assert (out_dir / "tokens-1440.json").exists()
    assert (out_dir / "specs" / "00-hero.json").exists()
    assert (out_dir / "init-wrapper.js").exists()

    step_names = {s["step"] for s in manifest["steps"]}
    assert {"build-bundle", "open", "intro-settle", "settle-scroll", "surface-map", "motion-probe", "section-specs", "close"} <= step_names


@pytest.mark.parametrize(("landed", "recorded"), [
    ("https://www.example.org/", "https://www.example.org/"), ("https://example.com/home", None)])
def test_recon_records_a_redirect_to_another_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, landed: str, recorded: str | None,
) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("// fixture"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"distinct": 1})

    class RedirectedBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if script == recon.capture_block.PAGE_STATE_SCRIPT:
                return {"url": landed, "status": 200, "title": "Home", "text": "x" * 300}
            return super().eval_json(script)

    manifest = recon.run_recon("https://example.com", "redirected", "redirect-session", ref_root=tmp_path,
                               widths=[1440], timeout_ms=5000, browser_factory=RedirectedBrowser)
    assert manifest.get("finalUrl") == recorded


def test_persistent_cover_with_no_sections_records_gate_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("// fixture"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"distinct": 1})

    class CoverBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "tokensProbe" in script:
                return {"page": {"sections": []}}
            if "__uiCloneLoadLifecycle" in script:
                return {"schemaVersion": 1, "hasTransientOverlay": False, "overlays": [{
                    "selector": "#cover", "exitMs": None,
                    "initialStyle": {"pointerEvents": "auto"},
                    "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900},
                }]}
            return super().eval_json(script)

    manifest = recon.run_recon("https://example.com", "cover", "cover-session",
                               ref_root=tmp_path, widths=[1440], timeout_ms=5000,
                               browser_factory=CoverBrowser)
    assert manifest["captureStatus"] != "blocked"
    assert manifest["gateSuspect"]["selector"] == "#cover"
    monkeypatch.setattr(recon, "run_recon", lambda *args, **kwargs: manifest)
    recon.main(["https://example.com", "cover", "cover-session", "--ref-root", str(tmp_path)])
    assert "Fast QA covers only the landing state" in capsys.readouterr().out


def test_canvas_only_no_sections_has_no_gate_suspect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("// fixture"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"distinct": 1})

    class CanvasBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "tokensProbe" in script:
                return {"page": {"sections": []}}
            if "__uiCloneLoadLifecycle" in script:
                return {"schemaVersion": 1, "hasTransientOverlay": False, "overlays": []}
            return super().eval_json(script)

    manifest = recon.run_recon("https://example.com", "canvas", "canvas-session",
                               ref_root=tmp_path, widths=[1440], timeout_ms=5000,
                               browser_factory=CanvasBrowser)
    assert "gateSuspect" not in manifest


def test_mobile_only_recon_specs_use_requested_width(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})
    manifest = recon.run_recon(
        "https://example.com", "mobile-only", "mobile-only-session",
        ref_root=tmp_path, widths=[390], timeout_ms=5000, browser_factory=FakeBrowser,
    )
    assert manifest["captureStatus"] == "ok"
    assert manifest["sectionSpecCoverage"] == {
        "status": "complete", "width": 390, "incompleteSpecs": [], "boundedRetries": [],
    }
    assert manifest["sections"][0]["slug"] == "hero"
    assert (tmp_path / "mobile-only" / "specs" / "00-hero.json").exists()


@pytest.mark.parametrize("surfaces", [
    [{"surface": "IFRAME_OPAQUE", "selector": "iframe.hero-effects",
      "rect": {"x": 0, "y": 0, "w": 1440, "h": 900}, "src": "https://effects.example/hero"}],
    None,
])
def test_empty_gpu_inventory_does_not_clear_unknown_frame_obligations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, surfaces: Any,
) -> None:
    class OpaqueFrameBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "surfaceMap" in script:
                return {"surfaces": surfaces, "routingSummary": {"gpuRebuild": []}}
            return super().eval_json(script)

    def fake_build_bundle(dest: Path) -> None:
        dest.write_text("function instrumentGetContext(){}\nfunction instrumentMotion(){}\n", encoding="utf-8")

    monkeypatch.setattr(recon, "build_bundle", fake_build_bundle)
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})
    manifest = recon.run_recon(
        "https://example.com", "opaque-content", "opaque-content-session",
        ref_root=tmp_path, widths=[1440], timeout_ms=5000, browser_factory=OpaqueFrameBrowser,
    )
    assert manifest["gpuSurfaces"] == []
    # Successful capture is not a fidelity pass or evidence about frame contents.
    assert manifest["captureStatus"] == "ok"
    if surfaces is None:
        assert manifest["opaqueFrameInspectionStatus"] == "unknown"
        assert manifest["opaqueFrameInspections"] == []
    else:
        assert manifest["opaqueFrameInspectionStatus"] == "unresolved"
        assert manifest["opaqueFrameInspections"] == [{
            "selector": "iframe.hero-effects",
            "rect": {"x": 0, "y": 0, "w": 1440, "h": 900},
            "src": "https://effects.example/hero",
            "classification": "unknown",
            "evidenceStatus": "unresolved",
            "evidence": {"artifact": str(tmp_path / "opaque-content" / "surface-map.json"), "surfaceIndex": 0},
        }]
        step = next(row for row in manifest["steps"] if row["step"] == "surface-map")
        assert step["detail"]["opaqueFrameCount"] == 1
        assert step["detail"]["opaqueFrameInspectionStatus"] == "unresolved"


@pytest.mark.parametrize("invalid", ["exception", "empty", "missing-summary"])
def test_failed_load_lifecycle_is_not_no_intro(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                              invalid: str) -> None:
    class BrokenLifecycleBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "__uiCloneLoadLifecycle" in script:
                if invalid == "empty":
                    return {}
                if invalid == "missing-summary":
                    return {"overlays": []}
                raise RuntimeError("preload unavailable")
            return super().eval_json(script)

    monkeypatch.setattr(recon, "build_bundle", lambda dest: dest.write_text("// fixture"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"distinct": 1})
    manifest = recon.run_recon("https://example.com", "load-failure", "fixture",
                               ref_root=tmp_path, widths=[1440], timeout_ms=5000,
                               browser_factory=BrokenLifecycleBrowser)
    assert manifest["captureStatus"] != "ok"
    assert "loadLifecycle" not in manifest
    assert next(step for step in manifest["steps"] if step["step"] == "load-lifecycle")["ok"] is False
    motion = json.loads((tmp_path / "load-failure" / "motion.json").read_text())
    assert motion["loadLifecycle"]["status"] == "unknown"


def test_run_recon_fatal_on_bundle_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_build_bundle(dest: Path) -> None:
        raise recon.ReconError("node not found")

    monkeypatch.setattr(recon, "build_bundle", failing_build_bundle)

    manifest = recon.run_recon(
        "https://example.com",
        "fast-smoke",
        "fast-smoke-session",
        ref_root=tmp_path,
        widths=[1440],
        timeout_ms=5000,
        browser_factory=_factory,
    )
    assert manifest["captureStatus"] == "error"
    assert manifest["steps"][0]["step"] == "build-bundle"
    assert manifest["steps"][0]["ok"] is False


def test_run_recon_fatal_on_open_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_build_bundle(dest: Path) -> None:
        dest.write_text("function instrumentGetContext(){}\nfunction instrumentMotion(){}\n", encoding="utf-8")

    class FailOpenBrowser(FakeBrowser):
        def open(self, url: str, *, init_script: str | None = None) -> None:
            raise recon.ReconError("agent-browser open failed")

    monkeypatch.setattr(recon, "build_bundle", fake_build_bundle)

    created: list[FailOpenBrowser] = []

    def failing_factory(session: str, timeout_ms: int = 0) -> FailOpenBrowser:
        browser = FailOpenBrowser(session, timeout_ms=timeout_ms)
        created.append(browser)
        return browser

    manifest = recon.run_recon(
        "https://example.com",
        "fast-smoke",
        "fast-smoke-session",
        ref_root=tmp_path,
        widths=[1440],
        timeout_ms=5000,
        browser_factory=failing_factory,
    )
    assert manifest["captureStatus"] == "error"
    open_step = next(s for s in manifest["steps"] if s["step"] == "open")
    assert open_step["ok"] is False
    assert created[0].closed is True
    assert manifest["steps"][-1] == {"step": "close", "ok": True}


def test_run_recon_closes_after_viewport_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_build_bundle(dest: Path) -> None:
        dest.write_text("function instrumentGetContext(){}\nfunction instrumentMotion(){}\n", encoding="utf-8")

    class FailViewportBrowser(FakeBrowser):
        def set_viewport(self, width: int, height: int) -> None:
            raise RuntimeError("viewport unavailable")

    monkeypatch.setattr(recon, "build_bundle", fake_build_bundle)
    created: list[FailViewportBrowser] = []

    def failing_factory(session: str, timeout_ms: int = 0) -> FailViewportBrowser:
        browser = FailViewportBrowser(session, timeout_ms=timeout_ms)
        created.append(browser)
        return browser

    manifest = recon.run_recon(
        "https://example.com",
        "fast-smoke",
        "fast-smoke-session",
        ref_root=tmp_path,
        widths=[1440],
        timeout_ms=5000,
        browser_factory=failing_factory,
    )
    assert manifest["captureStatus"] == "error"
    assert created[0].closed is True
    assert manifest["steps"][-1] == {"step": "close", "ok": True}


def test_run_recon_continues_when_a_non_fatal_step_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_build_bundle(dest: Path) -> None:
        dest.write_text("function instrumentGetContext(){}\nfunction instrumentMotion(){}\n", encoding="utf-8")

    class FlakySurfaceBrowser(FakeBrowser):
        def eval_json(self, script: str) -> Any:
            if "surfaceMap" in script:
                raise RuntimeError("boom")
            return super().eval_json(script)

    monkeypatch.setattr(recon, "build_bundle", fake_build_bundle)
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)

    manifest = recon.run_recon(
        "https://example.com",
        "fast-smoke",
        "fast-smoke-session",
        ref_root=tmp_path,
        widths=[1440],
        timeout_ms=5000,
        browser_factory=lambda session, timeout_ms=0: FlakySurfaceBrowser(session, timeout_ms=timeout_ms),
    )
    # Independent evidence continues, but missing a required row is not success.
    assert manifest["captureStatus"] == "partial"
    surface_step = next(s for s in manifest["steps"] if s["step"] == "surface-map")
    assert surface_step["ok"] is False
    assert "boom" in surface_step["error"]
    # Downstream steps still ran.
    assert (tmp_path / "fast-smoke" / "tokens-1440.json").exists()


def test_browser_paths_resolve_in_caller_not_daemon_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    caller = tmp_path / "caller"
    daemon = tmp_path / "daemon"
    caller.mkdir()
    daemon.mkdir()
    monkeypatch.chdir(caller)
    (caller / "init.js").write_text("window.probeLoaded = true;", encoding="utf-8")

    def daemon_run(self: recon.AgentBrowser, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if args[0] == "--init-script":
            path = args[1]
            code = "from pathlib import Path; import sys; print(Path(sys.argv[1]).read_text())"
        else:
            assert args[0] == "screenshot"
            path = args[1]
            code = "from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(b'captured')"
        assert Path(path).is_absolute()
        return subprocess.run([sys.executable, "-c", code, path], cwd=daemon,
                              capture_output=True, text=True, check=False)

    monkeypatch.setattr(recon.AgentBrowser, "_run", daemon_run)
    browser = recon.AgentBrowser("path-fixture")
    browser.open("https://example.com", init_script="init.js")
    browser.screenshot(Path("output") / "shot.png")
    assert (caller / "output" / "shot.png").read_bytes() == b"captured"
    assert not (daemon / "output").exists()


# ---------------------------------------------------------------------------
# main() writes recon.json and returns the right exit code
# ---------------------------------------------------------------------------


def test_main_writes_manifest_and_returns_zero_on_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run_recon(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"captureStatus": "ok", "steps": []}

    monkeypatch.setattr(recon, "run_recon", fake_run_recon)
    rc = recon.main(["https://example.com", "fast-smoke", "sess", "--ref-root", str(tmp_path)])
    assert rc == 0
    manifest_path = tmp_path / "fast-smoke" / "recon.json"
    assert manifest_path.exists()
    assert json.loads(manifest_path.read_text())["captureStatus"] == "ok"
    assert json.loads(manifest_path.read_text())["intent"] == "clone"


def test_main_resolves_relative_ref_root_before_capture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    def fake_run_recon(*args: Any, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["ref_root"] == tmp_path / "captures"
        return {"captureStatus": "ok", "steps": []}

    monkeypatch.setattr(recon, "run_recon", fake_run_recon)
    assert recon.main(["https://example.com", "fixture", "sess", "--ref-root", "captures"]) == 0
    assert (tmp_path / "captures" / "fixture" / "recon.json").exists()


def test_main_records_non_clone_intent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recon, "run_recon", lambda *args, **kwargs: {"captureStatus": "ok", "steps": []})
    rc = recon.main(
        ["https://example.com", "capture", "sess", "--ref-root", str(tmp_path), "--intent", "capture"]
    )
    assert rc == 0
    assert json.loads((tmp_path / "capture" / "recon.json").read_text())["intent"] == "capture"


def test_main_rejects_bad_widths(tmp_path: Path) -> None:
    rc = recon.main(["https://example.com", "fast-smoke", "sess", "--ref-root", str(tmp_path), "--widths", "abc"])
    assert rc == 2


def test_main_returns_one_on_error_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run_recon(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"captureStatus": "error", "steps": []}

    monkeypatch.setattr(recon, "run_recon", fake_run_recon)
    rc = recon.main(["https://example.com", "fast-smoke", "sess", "--ref-root", str(tmp_path)])
    assert rc == 1


# ---------------------------------------------------------------------------
# Optional live smoke: only runs when agent-browser + node are on PATH.
# Skipped in ordinary CI; exercised manually via the live-check step.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    shutil.which("agent-browser") is None or shutil.which("node") is None,
    reason="agent-browser/node not available",
)
def test_build_bundle_produces_loadable_js(tmp_path: Path) -> None:
    dest = tmp_path / "probes.bundle.js"
    recon.build_bundle(dest)
    content = dest.read_text(encoding="utf-8")
    assert "function sectionSpec" in content
    export_line = next(line for line in content.splitlines() if "window" in line and "globalThis" in line)
    assert "sectionSpec" in export_line


class _SignatureBrowser:
    def __init__(self, signatures: list[str]) -> None:
        self._signatures = list(signatures)
        self.calls = 0

    def eval_json(self, script: str) -> dict[str, str]:
        self.calls += 1
        value = self._signatures.pop(0) if len(self._signatures) > 1 else self._signatures[0]
        return {"signature": value}


def _fake_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(recon.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(recon.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))


def test_intro_settle_waits_for_fading_overlay_not_for_empty_cover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fixed WebGL stage covers the viewport forever; the backdrop holds for
    ~3s, then fades. Settle 2s after the last change, not at the 15s cap."""
    _fake_clock(monkeypatch)
    stage = "DIV.hero-stage@1.00"
    hold = [f"{stage}|DIV.hero-intro-backdrop@1.00"] * 12
    fading = [f"{stage}|DIV.hero-intro-backdrop@{op:.2f}" for op in (0.8, 0.5, 0.2)]
    result = recon.measure_intro_settle(_SignatureBrowser([*hold, *fading, stage]))  # type: ignore[arg-type]
    last_change_ms = (len(hold) + len(fading)) * recon.INTRO_SETTLE_POLL_MS
    assert last_change_ms + recon.INTRO_SETTLE_STABLE_MS <= result < recon.INTRO_SETTLE_CAP_MS


def test_intro_settle_without_any_change_stops_at_no_change_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_clock(monkeypatch)
    result = recon.measure_intro_settle(_SignatureBrowser(["DIV.hero-stage@1.00"]))  # type: ignore[arg-type]
    assert recon.INTRO_SETTLE_NO_CHANGE_MS <= result < recon.INTRO_SETTLE_NO_CHANGE_MS + 500


class _ThemeBrowser:
    """Each reload switches to the next theme color; screenshots paint it."""

    def __init__(self, colors: list[tuple[int, int, int]]) -> None:
        self.colors = colors
        self.load = 0

    def reload(self) -> None:
        self.load += 1

    def wait_ms(self, ms: int) -> None:
        pass

    def screenshot(self, path: Path) -> None:
        from PIL import Image

        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 40), self.colors[self.load % len(self.colors)]).save(path)


def test_reference_variants_detects_random_per_load_themes(tmp_path: Path) -> None:
    browser = _ThemeBrowser([(255, 161, 34), (255, 103, 107), (255, 161, 34), (52, 146, 255)])
    result = recon.detect_reference_variants(browser, tmp_path, 0)  # type: ignore[arg-type]
    assert result["loads"] == 4
    assert result["distinct"] == 3


def test_reference_variants_single_theme(tmp_path: Path) -> None:
    browser = _ThemeBrowser([(20, 20, 20)])
    result = recon.detect_reference_variants(browser, tmp_path, 0)  # type: ignore[arg-type]
    assert result["distinct"] == 1 and result["imageSets"] == 0


@pytest.mark.parametrize(("height", "found"), [(900, True), (30824, False), (30017, False), (None, False)])
def test_sections_below_the_document_mean_the_page_scrolls_by_its_own_code(height: Any, found: bool) -> None:
    sections: list[dict[str, Any]] = [{"top": 17507}, {"top": 30017}, {"top": None}]
    assert (recon.own_scroll(sections, height) is not None) is found


def test_mostly_missing_pictures_are_a_blocker() -> None:
    browser = _ThemeBrowser([(20, 20, 20)])
    browser.eval_json = lambda _script: {"total": 4, "broken": 3, "hosts": ["cdn.test"]}  # type: ignore[attr-defined]
    media = recon.broken_media(browser)  # type: ignore[arg-type]
    assert media and media["mostlyMissing"] is True
    assert any("blocker" in line and "3 of 4 pictures" in line for line in teardown._clonability_section(None, {"brokenMedia": media}))
    browser.eval_json = lambda _script: {"total": 20, "broken": 3, "hosts": ["cdn.test"]}  # type: ignore[attr-defined]
    few = recon.broken_media(browser)  # type: ignore[arg-type]
    assert few and few["mostlyMissing"] is False


def test_a_random_gallery_with_one_palette_is_noticed(tmp_path: Path) -> None:
    browser = _ThemeBrowser([(20, 20, 20)])
    browser.eval_json = lambda _script: [["a.jpg", "b.jpg"], ["b.jpg", "a.jpg"], ["a.jpg", "b.jpg"], ["c.jpg"]][browser.load]  # type: ignore[attr-defined]
    result = recon.detect_reference_variants(browser, tmp_path, 0)  # type: ignore[arg-type]
    assert (result["distinct"], result["imageSets"]) == (1, 3)
    rows = teardown._clonability_section(None, {"referenceVariants": result})
    assert any("3 sets of images in 4 loads" in line for line in rows)
    width = {"width": 1440, "pass": False, "heightPass": True, "docHeightRef": 900, "docHeightImpl": 900, "checks": [], "sections": [],
             "slices": [{"offset": 0, "pass": False, "diffFraction": 0.5, "ssim": 0.2}], "referenceImageSets": 3}
    report = qa.build_report("page", "https://ref", "http://impl", {"1440": width}, [])
    assert "Add `--same-random`" in qa.build_markdown(report)
    width["referenceImageSets"] = 1
    assert "Add `--same-random`" not in qa.build_markdown(qa.build_report("page", "https://ref", "http://impl", {"1440": width}, []))


def test_nested_clip_does_not_hide_later_siblings() -> None:
    tokens = {"page": {"sections": [
        {"selector": "section.services", "top": 3000, "height": 2000},
        {"selector": "section.later", "top": 9000, "height": 1000},
        {"selector": "footer", "top": 18000, "height": 400},
    ]}}
    ancestry = [
        {"index": 0, "complete": True, "sectionTop": 3000, "sectionBottom": 5000,
         "ancestorClips": []},
        {"index": 1, "complete": True, "sectionTop": 9000, "sectionBottom": 10000,
         "ancestorClips": []},
        {"index": 2, "complete": True, "sectionTop": 18000, "sectionBottom": 18400,
         "ancestorClips": []},
    ]
    sections = recon.build_manifest_sections(tokens, [], ancestry)
    assert [row["visible"] for row in sections] == [True, True, True]
    assert "visible" not in recon.build_manifest_sections(tokens, [])[0]


def test_page_enclosing_clip_hides_only_descendants_outside_bounds() -> None:
    tokens = {"page": {"sections": [
        {"selector": "section.hero", "top": 0, "height": 900},
        {"selector": "footer", "top": 12859, "height": 377},
    ]}}
    wrapper = {"selector": "#page", "top": 0, "bottom": 5219}
    ancestry = [
        {"index": 0, "complete": True, "sectionTop": 0, "sectionBottom": 900,
         "ancestorClips": [wrapper]},
        {"index": 1, "complete": True, "sectionTop": 12859, "sectionBottom": 13236,
         "ancestorClips": [wrapper]},
    ]
    sections = recon.build_manifest_sections(tokens, [], ancestry)
    assert [row["visible"] for row in sections] == [True, False]
    assert sections[1]["clipVisibilityEvidence"]["hiddenBy"] == ["#page"]


def test_nested_ancestor_clips_and_unresolved_ancestry() -> None:
    tokens = {"page": {"sections": [
        {"selector": "section.inner", "top": 4600, "height": 300},
        {"selector": "footer", "top": 18000, "height": 400},
    ]}}
    ancestry: list[dict[str, Any]] = [
        {"index": 0, "complete": True, "sectionTop": 4600, "sectionBottom": 4900,
         "ancestorClips": [
             {"selector": "#page", "top": 0, "bottom": 20000},
             {"selector": ".nested", "top": 3900, "bottom": 4500},
         ]},
        {"index": 1, "complete": False},
    ]
    sections = recon.build_manifest_sections(tokens, [], ancestry)
    assert sections[0]["visible"] is False  # nested ancestor alone hides this section
    assert "visible" not in sections[1]  # missing ancestry is unknown, not a cutoff


def test_disjoint_ancestor_clip_intersection_is_hidden() -> None:
    tokens = {"page": {"sections": [{"selector": "section.inner", "top": 0, "height": 300}]}}
    ancestry = [{
        "index": 0, "complete": True, "sectionTop": 0, "sectionBottom": 300,
        "ancestorClips": [
            {"selector": "#outer", "top": 0, "bottom": 100},
            {"selector": "#inner", "top": 200, "bottom": 300},
        ],
    }]
    sections = recon.build_manifest_sections(tokens, [], ancestry)
    assert sections[0]["visible"] is False
    assert sections[0]["clipVisibilityEvidence"]["hiddenBy"] == ["#outer", "#inner"]


def test_clip_ancestry_probe_uses_dom_containment() -> None:
    class Browser:
        def eval_json(self, script: str) -> list[dict[str, object]]:
            assert "clip.contains(section)" in script
            return [{"index": 0, "complete": True, "ancestorClips": []}]

    rows = recon.probe_section_clip_ancestry(
        cast(Any, Browser()), [{"selector": ".nested"}], [{"selector": "footer"}]
    )
    assert rows[0]["ancestorClips"] == []


def test_clip_ancestry_probe_executes_with_nested_and_sibling_sections() -> None:
    if not shutil.which("node"):
        pytest.skip("node unavailable")

    class Browser:
        def eval_json(self, script: str) -> Any:
            prelude = """
              const inside = { id: 'inside', getBoundingClientRect: () => ({ top: 200, bottom: 300 }) };
              const footer = { id: 'footer', getBoundingClientRect: () => ({ top: 900, bottom: 1000 }) };
              const clip = { contains: (node) => node === inside,
                             getBoundingClientRect: () => ({ top: 0, bottom: 100 }) };
              globalThis.document = { querySelectorAll: (selector) =>
                ({ '.clip': [clip], '.inside': [inside], footer: [footer] }[selector] || []) };
            """
            output = subprocess.check_output(
                ["node", "-e", prelude + "console.log(JSON.stringify(" + script + "));"],
                text=True,
                timeout=10,
            )
            return json.loads(output)

    rows = recon.probe_section_clip_ancestry(
        cast(Any, Browser()), [{"selector": ".clip"}],
        [{"selector": ".inside"}, {"selector": "footer"}],
    )
    assert rows[0]["ancestorClips"] == [{"selector": ".clip", "top": 0, "bottom": 100}]
    assert rows[1]["ancestorClips"] == []


# ---------------------------------------------------------------------------
# Blocked / error reference captures (rate-limit block page, Chrome error page)
# ---------------------------------------------------------------------------

_REAL_STATE = {
    "url": "https://example.com/", "title": "Real site", "status": 200,
    "viewportHeight": 900, "docHeight": 12016, "text": "Conseil et création", "surfaces": 0,
}
_RATE_LIMIT_STATE = {
    "url": "https://example.com/", "title": "HTTP 429", "status": 429,
    "viewportHeight": 900, "docHeight": 900, "text": "Slow down", "surfaces": 0,
}
_CHROME_ERROR_STATE = {
    "url": "chrome-error://chromewebdata/", "title": "example.com", "status": None,
    "viewportHeight": 900, "docHeight": 900, "text": "This page isn't working ERR_HTTP2_PROTOCOL_ERROR",
    "surfaces": 0,
}


class _LoadScriptedBrowser(FakeBrowser):
    """FakeBrowser whose page-state probe follows a per-load script (open = load 0)."""

    states: list[dict[str, Any]] = [_REAL_STATE]
    sections: list[dict[str, Any]] = [{"selector": ".hero", "top": 0, "height": 800}]

    def __init__(self, session: str, timeout_ms: int = 0) -> None:
        super().__init__(session, timeout_ms)
        self.load = -1
        self.waits: list[int] = []

    def open(self, url: str, *, init_script: str | None = None) -> None:
        super().open(url, init_script=init_script)
        if url != "about:blank":
            self.load += 1

    def reload(self) -> None:
        super().reload()
        self.load += 1

    def wait_ms(self, ms: int) -> None:
        self.waits.append(ms)

    def eval_json(self, script: str) -> Any:
        if script == recon.capture_block.PAGE_STATE_SCRIPT:
            return self.states[min(self.load, len(self.states) - 1)]
        if "tokensProbe" in script:
            return {"page": {"sections": self.sections}}
        return super().eval_json(script)


def _run_scripted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, states: list[dict[str, Any]], *,
    variant_reloads: int = 3, sections: list[dict[str, Any]] | None = None, doc_height: int = 2000,
    widths: list[int] | None = None, **kwargs: Any,
) -> tuple[dict[str, Any], _LoadScriptedBrowser]:
    monkeypatch.setattr(recon, "build_bundle", lambda dest: dest.write_text("bundle", encoding="utf-8"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)

    def reload_variants(browser: Any, out_dir: Path, settle_ms: int) -> dict[str, Any]:
        for _ in range(variant_reloads):
            browser.reload()
        return {"loads": variant_reloads + 1, "distinct": 1}

    monkeypatch.setattr(recon, "detect_reference_variants", reload_variants)
    created: list[_LoadScriptedBrowser] = []

    def factory(session: str, timeout_ms: int = 0) -> _LoadScriptedBrowser:
        browser = _LoadScriptedBrowser(session, timeout_ms)
        browser.states = states
        if sections is not None:
            browser.sections = sections
        browser._doc_height = doc_height
        created.append(browser)
        return browser

    manifest = recon.run_recon(
        "https://example.com", "blocked", "sess", ref_root=tmp_path, widths=widths or [1440],
        timeout_ms=5000, browser_factory=factory, **kwargs,
    )
    return manifest, created[0]


def test_rate_limit_block_page_is_blocked_not_ok(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Attempt 1 shape: load 0 is the real site, the first variant reload gets "HTTP 429 / Slow down".
    manifest, browser = _run_scripted(tmp_path, monkeypatch, [_REAL_STATE, _RATE_LIMIT_STATE])

    assert manifest["captureStatus"] == "blocked"
    (row,) = manifest["blockedCaptures"]
    assert (row["width"], row["loadIndex"], row["phase"], row["status"], row["title"]) == (
        1440, 1, "variant", 429, "HTTP 429")
    assert "http-status-429" in row["evidence"]
    assert any(item.startswith("block-title:") for item in row["evidence"]) and "block-text" in row["evidence"]
    blocked_step = next(s for s in manifest["steps"] if s["step"] == "capture-blocked")
    assert blocked_step["ok"] is False and "--load-pause-ms" in blocked_step["error"]
    assert manifest["sections"] == []
    assert browser.reloads == 1  # the remaining variant reloads and every width reload were skipped
    assert browser.closed


def test_chrome_error_page_is_blocked_from_the_fourth_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Attempt 2 shape: loads 0-2 are real, load 3 is chrome-error:// (ERR_HTTP2_PROTOCOL_ERROR).
    states: list[dict[str, Any]] = [_REAL_STATE, _REAL_STATE, _REAL_STATE, _CHROME_ERROR_STATE]
    manifest, browser = _run_scripted(tmp_path, monkeypatch, states, variant_reloads=5)

    assert manifest["captureStatus"] == "blocked"
    (row,) = manifest["blockedCaptures"]
    assert row["loadIndex"] == 3 and row["url"].startswith("chrome-error://")
    assert "chrome-error-url" in row["evidence"] and "chrome-error-text" not in row["evidence"]
    assert browser.reloads == 3


def test_block_on_the_first_load_stops_before_any_other_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, browser = _run_scripted(tmp_path, monkeypatch, [_RATE_LIMIT_STATE])
    assert manifest["captureStatus"] == "blocked"
    assert manifest["blockedCaptures"][0]["phase"] == "open"
    assert browser.reloads == 0
    assert {s["step"] for s in manifest["steps"]} == {"build-bundle", "open", "capture-blocked", "close"}


def test_block_at_a_width_reload_discards_that_width(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # open + 3 variant reloads are real; the 768 width reload (load 4) is the block page.
    states = [_REAL_STATE] * 5 + [_RATE_LIMIT_STATE]
    manifest, _browser = _run_scripted(tmp_path, monkeypatch, states, widths=[1440, 768])
    assert manifest["captureStatus"] == "blocked"
    (row,) = manifest["blockedCaptures"]
    assert (row["phase"], row["width"], row["loadIndex"]) == ("width", 768, 5)
    assert "1440" in manifest["docHeightByWidth"] and "768" not in manifest["docHeightByWidth"]
    assert not (tmp_path / "blocked" / "tokens-768.json").exists()


def test_empty_document_at_viewport_height_is_implausible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # No status, title or chrome-error signal: only "0 sections, 900px document, nothing to render".
    quiet = {**_REAL_STATE, "title": "Loading", "docHeight": 900, "text": "", "surfaces": 0}
    manifest, _browser = _run_scripted(tmp_path, monkeypatch, [quiet], sections=[], doc_height=900)
    assert manifest["captureStatus"] == "blocked"
    (row,) = manifest["blockedCaptures"]
    assert row["phase"] == "width"
    assert row["evidence"] == ["no-sections-at-viewport-height:docHeight=900"]
    assert manifest["sections"] == []


@pytest.mark.parametrize(
    ("sections", "doc_height", "surfaces"),
    [
        ([], 900, 1),  # a canvas-only page legitimately has no sections
        ([], 2400, 0),  # a tall document is real content
        ([{"selector": ".hero", "top": 0, "height": 800}], 900, 0),  # a one-screen page with a section
    ],
)
def test_plausible_pages_are_not_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sections: list[dict[str, Any]], doc_height: int, surfaces: int,
) -> None:
    state = {**_REAL_STATE, "surfaces": surfaces, "docHeight": doc_height}
    manifest, _browser = _run_scripted(tmp_path, monkeypatch, [state], sections=sections, doc_height=doc_height)
    assert manifest["captureStatus"] != "blocked"
    assert "blockedCaptures" not in manifest


def test_load_pause_spaces_loads_and_default_is_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(recon.capture_block.LOAD_PAUSE_ENV, raising=False)
    manifest, browser = _run_scripted(tmp_path / "default", monkeypatch, [_REAL_STATE])
    assert 7000 not in browser.waits and "loadPauseMs" not in manifest

    manifest, browser = _run_scripted(tmp_path / "flag", monkeypatch, [_REAL_STATE], load_pause_ms=7000)
    # 3 variant reloads + 1 width reload after the first load: four pauses, none before load 0.
    assert browser.waits.count(7000) == 4 and manifest["loadPauseMs"] == 7000

    monkeypatch.setenv(recon.capture_block.LOAD_PAUSE_ENV, "1500")
    manifest, browser = _run_scripted(tmp_path / "env", monkeypatch, [_REAL_STATE])
    assert browser.waits.count(1500) == 4 and manifest["loadPauseMs"] == 1500
    manifest, browser = _run_scripted(tmp_path / "flag-wins", monkeypatch, [_REAL_STATE], load_pause_ms=0)
    assert 1500 not in browser.waits


def test_load_pause_rejects_bad_values() -> None:
    resolve = recon.capture_block.resolve_load_pause_ms
    assert resolve(None, {}) == 0
    assert resolve(None, {recon.capture_block.LOAD_PAUSE_ENV: "250"}) == 250
    assert resolve(10**9, {}) == recon.capture_block.MAX_LOAD_PAUSE_MS
    with pytest.raises(ValueError):
        resolve(-1, {})
    with pytest.raises(ValueError):
        resolve(None, {recon.capture_block.LOAD_PAUSE_ENV: "soon"})


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"status": 503}, ["http-status-503"]),
        ({"title": "Access denied"}, ["block-title:Access denied"]),
        ({"title": "Just a moment..."}, ["block-title:Just a moment..."]),
        ({"title": "503 Service Unavailable"}, ["block-title:503 Service Unavailable"]),
        ({"title": "Slow down"}, ["block-title:Slow down"]),
        ({"text": "ERR_CONNECTION_RESET"}, ["chrome-error-text"]),
        ({"text": "Too many requests, slow down"}, ["block-text"]),
        ({"title": "500 Fifth Avenue", "status": 200}, []),
        ({"title": "Ronnsquare - Conseil", "status": 200, "text": "x" * 500 + " slow down"}, []),
        ({"status": 301}, []),
        ({"status": True}, []),
        (None, []),
        ("page", []),
    ],
)
def test_classify_page_state(state: Any, expected: list[str]) -> None:
    assert recon.capture_block.classify_page_state(state) == expected


def test_main_exits_one_and_reports_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = {"captureStatus": "blocked", "blockedCaptures": [{"loadIndex": 1}],
                "steps": [{"step": "capture-blocked", "ok": False, "error": "reference loaded as a blocked/error page (x)"}]}
    monkeypatch.setattr(recon, "run_recon", lambda *args, **kwargs: manifest)
    assert recon.main(["https://example.com", "blocked", "sess", "--ref-root", str(tmp_path), "--load-pause-ms", "900"]) == 1
    assert json.loads((tmp_path / "blocked" / "recon.json").read_text())["captureStatus"] == "blocked"
    assert "blocked/error page" in capsys.readouterr().err


def test_parse_args_load_pause_defaults_to_none() -> None:
    assert recon.parse_args(["https://example.com", "c", "s"]).load_pause_ms is None
    assert recon.parse_args(["https://example.com", "c", "s", "--load-pause-ms", "2000"]).load_pause_ms == 2000


def test_fast_qa_refuses_a_blocked_recon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import qa

    ref = tmp_path / "site"
    ref.mkdir()
    (ref / "recon.json").write_text(json.dumps({"captureStatus": "blocked", "blockedCaptures": [{}]}))
    browser_calls: list[list[str]] = []

    def no_browser(args: list[str]) -> subprocess.CompletedProcess[str]:
        browser_calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(qa, "_run_agent_browser", no_browser)
    rc = qa.run_qa("https://r", "http://i", "site", "s", ref_root=tmp_path, widths_override=None,
                   slice_threshold=0.03, ssim_threshold=0.9)
    assert rc == 1
    report = json.loads((ref / "fast-qa.json").read_text())
    assert report["pass"] is False and report["completion"]["tier"] == "INCOMPLETE"
    (check,) = report["health"]["checks"]
    assert check["name"] == "reference-capture" and "blocked" in check["detail"]
    assert all(call[3:4] == ["close"] for call in browser_calls)  # only session cleanup, no navigation


# ---------------------------------------------------------------------------
# slow loads: agent-browser open fails after its fixed ~25s navigation wait
# ---------------------------------------------------------------------------

_TIMEOUT_STDERR = "Operation timed out. The page may still be loading or the element may not exist."
_COMMITTED = {"url": "https://example.com/", "readyState": "complete", "hasDocument": True}
_BLANK = {"url": "about:blank", "readyState": "complete", "hasDocument": True}


class SlowOpenBrowser(recon.AgentBrowser):
    """Real AgentBrowser open/reload over a scripted CLI; everything else is FakeBrowser."""

    def __init__(self, session: str, timeout_ms: int = 0, *, open_results: list[tuple[int, str]],
                 doc_states: list[dict[str, Any]], page_state: dict[str, Any] | None = None) -> None:
        super().__init__(session, timeout_ms=max(timeout_ms, 1000))
        self._fake = FakeBrowser(session)
        self.open_results = list(open_results)
        self.doc_states = list(doc_states)
        self.page_state = page_state
        self.cli: list[list[str]] = []

    def _run(self, args: list[str], *, input_text: str | None = None,
             timeout_s: float | None = None) -> subprocess.CompletedProcess[str]:
        self.cli.append(args)
        if args[-2:-1] == ["open"] and args[-1] == "about:blank":
            return subprocess.CompletedProcess(args, 0, "", "")
        if "open" in args or args == ["reload"]:
            rc, err = self.open_results.pop(0) if self.open_results else (0, "")
            return subprocess.CompletedProcess(args, rc, "", err)
        raise AssertionError(f"unexpected CLI call {args}")

    def eval_json(self, script: str) -> Any:
        if script == recon.navigation_recovery.DOCUMENT_STATE_SCRIPT:
            state = self.doc_states.pop(0) if len(self.doc_states) > 1 else self.doc_states[0]
            return json.dumps(state)
        if script == recon.capture_block.PAGE_STATE_SCRIPT and self.page_state is not None:
            return self.page_state
        return self._fake.eval_json(script)

    def set_viewport(self, width: int, height: int) -> None:
        self._fake.set_viewport(width, height)

    def wait_ms(self, ms: int) -> None:
        pass

    def screenshot(self, path: Path) -> None:
        self._fake.screenshot(path)

    def scroll(self, direction: str, px: int) -> None:
        pass

    def close(self) -> None:
        pass


def _recon_slow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **browser_kwargs: Any) -> tuple[dict[str, Any], SlowOpenBrowser]:
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 1, "distinct": 1})
    monkeypatch.setattr(recon.navigation_recovery.time, "sleep", lambda _s: None)
    made: list[SlowOpenBrowser] = []

    def factory(session: str, timeout_ms: int = 0) -> SlowOpenBrowser:
        made.append(SlowOpenBrowser(session, timeout_ms, **browser_kwargs))
        return made[0]

    manifest = recon.run_recon("https://example.com", "slow", "slow-session", ref_root=tmp_path,
                               widths=[390], timeout_ms=5000, browser_factory=factory)
    return manifest, made[0]


def _open_attempts(browser: SlowOpenBrowser) -> int:
    return sum(1 for args in browser.cli if args[-2:] == ["open", "https://example.com"])


def test_open_timeout_with_document_continues_and_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, browser = _recon_slow(tmp_path, monkeypatch, open_results=[(1, _TIMEOUT_STDERR)], doc_states=[_COMMITTED])
    assert _open_attempts(browser) == 1  # continued, no retry
    open_step = next(s for s in manifest["steps"] if s["step"] == "open")
    assert open_step["ok"] is True
    event = open_step["detail"]["loadEvents"][0]
    assert event["command"] == "open" and event["recovery"] == "continued-without-retry"
    assert event["documentState"]["readyState"] == "complete" and "timed out" in event["firstError"]
    assert manifest["navigationTimeouts"][0] is event
    assert manifest["captureStatus"] == "ok"


def test_open_timeout_while_loading_waits_for_interactive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    loading = {**_COMMITTED, "readyState": "loading"}
    manifest, _ = _recon_slow(
        tmp_path, monkeypatch, open_results=[(1, _TIMEOUT_STDERR)],
        doc_states=[loading, loading, {**_COMMITTED, "readyState": "interactive"}])
    event = manifest["navigationTimeouts"][0]
    assert event["recovery"] == "continued-without-retry"
    assert event["finalReadyState"] == "interactive" and event["settleWaitedS"] == 2.0


def test_open_timeout_without_document_retries_once_then_incomplete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, browser = _recon_slow(
        tmp_path, monkeypatch, open_results=[(1, _TIMEOUT_STDERR), (1, _TIMEOUT_STDERR)], doc_states=[_BLANK])
    assert _open_attempts(browser) == 2  # one retry, bounded
    assert manifest["captureStatus"] == "incomplete"
    open_step = next(s for s in manifest["steps"] if s["step"] == "open")
    assert open_step["ok"] is False
    assert "timed out twice" in open_step["error"] and "no document exists" in open_step["error"]
    event = open_step["detail"]["loadEvents"][0]
    assert event["recovery"] == "failed" and event["attempts"] == 2 and event["timeouts"] == 2
    assert manifest["navigationTimeouts"] == [event]


def test_open_timeout_then_retry_succeeds_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, browser = _recon_slow(tmp_path, monkeypatch, open_results=[(1, _TIMEOUT_STDERR), (0, "")], doc_states=[_BLANK])
    assert _open_attempts(browser) == 2
    event = manifest["navigationTimeouts"][0]
    assert event["recovery"] == "retry-succeeded" and event["attempts"] == 2
    assert manifest["captureStatus"] == "ok"


def test_non_timeout_open_failure_is_not_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, browser = _recon_slow(
        tmp_path, monkeypatch, open_results=[(1, "net::ERR_NAME_NOT_RESOLVED")], doc_states=[_BLANK])
    assert _open_attempts(browser) == 1
    assert manifest["captureStatus"] == "error"
    assert "ERR_NAME_NOT_RESOLVED" in next(s for s in manifest["steps"] if s["step"] == "open")["error"]
    assert "navigationTimeouts" not in manifest


def test_recovered_open_still_goes_through_blocked_page_detection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blocked = {"url": "https://example.com/", "title": "HTTP 429", "status": 429, "viewportHeight": 900,
               "docHeight": 900, "text": "Slow down", "surfaces": 0}
    manifest, _ = _recon_slow(tmp_path, monkeypatch, open_results=[(1, _TIMEOUT_STDERR)],
                              doc_states=[_COMMITTED], page_state=blocked)
    assert manifest["captureStatus"] == "blocked"
    assert manifest["blockedCaptures"][0]["status"] == 429
    assert manifest["navigationTimeouts"][0]["recovery"] == "continued-without-retry"


def test_reload_timeout_is_recorded_on_the_width_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, _ = _recon_slow(tmp_path, monkeypatch, open_results=[(0, ""), (1, _TIMEOUT_STDERR)], doc_states=[_COMMITTED])
    step = next(s for s in manifest["steps"] if s["step"] == "tokens-sweep-390")
    assert step["ok"] is True
    assert step["detail"]["loadEvents"][0]["command"] == "reload"
    assert step["detail"]["loadEvents"][0]["recovery"] == "continued-without-retry"


def test_one_screen_controls_are_inspectable_only_with_decode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = {**_REAL_STATE, "visibleControl": True, "text": "Open", "surfaces": 0, "docHeight": 900}
    for decode in (True, False):
        report, _ = _run_scripted(tmp_path, monkeypatch, [state], sections=[], doc_height=900, decode=decode)
        assert (report["captureStatus"] == "blocked") is not decode
    blocked = {**state, "status": 429}
    report, _ = _run_scripted(tmp_path, monkeypatch, [blocked], sections=[], doc_height=900, decode=True)
    assert report["captureStatus"] == "blocked"
