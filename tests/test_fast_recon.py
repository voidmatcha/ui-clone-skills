from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from ui_clone.fast import recon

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
            result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)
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
    assert result["distinct"] == 1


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
            )
            return json.loads(output)

    rows = recon.probe_section_clip_ancestry(
        cast(Any, Browser()), [{"selector": ".clip"}],
        [{"selector": ".inside"}, {"selector": "footer"}],
    )
    assert rows[0]["ancestorClips"] == [{"selector": ".clip", "top": 0, "bottom": 100}]
    assert rows[1]["ancestorClips"] == []
