"""Fast-flow measured recon — Step 1 of the default (non-gated) clone path.

Drives one `agent-browser --session <session>` browser through a live URL and
writes a component-scoped evidence bundle under `<ref-root>/<component>/`:

  probes.bundle.js, init-wrapper.js   generated probe bundle + init script
  surface-map.json, motion.json,
  motion-summary.json                 page-level GPU/motion evidence (1440px)
  tokens-<width>.json                 per-width design tokens
  sweep/<width>/slice-NNN.png         per-width viewport-height screenshots
  specs/<nn>-<slug>.json              per-section compact specs (1440px only)
  recon.json                          manifest tying it all together

This module owns only the recon step. ``ui_clone.fast.qa`` and the per-section
builder consume ``recon.json`` downstream.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

PROBES_DIR = Path(__file__).resolve().parents[2] / "skills" / "ui-reverse-engineering" / "scripts" / "probes"
BUILD_BUNDLE_JS = PROBES_DIR / "build-bundle.js"

_COMPONENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ALLOWED_SCHEMES = {"http", "https"}

DEFAULT_WIDTHS = [1440, 768, 390]
DEFAULT_VIEWPORT_HEIGHT = 900
DEFAULT_TIMEOUT_MS = 30_000
INTRO_SETTLE_STABLE_MS = 2_000
INTRO_SETTLE_NO_CHANGE_MS = 4_000
INTRO_SETTLE_POLL_MS = 250
INTRO_SETTLE_CAP_MS = 15_000


class ReconError(RuntimeError):
    """Raised for a fatal recon failure (the page could not be opened at all)."""


@dataclass
class StepResult:
    """One manifest-recorded step outcome. `ok=False` never raises — the
    caller records the error and continues to the next step where possible."""

    name: str
    ok: bool
    error: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"step": self.name, "ok": self.ok}
        if self.error is not None:
            out["error"] = self.error
        if self.detail:
            out["detail"] = self.detail
        return out


def validate_component(component: str) -> str:
    """Reject anything that could path-traverse out of `<ref-root>/<component>`."""
    if not _COMPONENT_RE.match(component) or ".." in component or "/" in component or "\\" in component:
        raise ValueError(f"invalid component slug: {component!r}")
    return component


def validate_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise ValueError(f"unsupported or malformed URL (need http/https): {url!r}")
    return url


def slugify(text: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    slug = slug[:60]
    return slug or fallback


class AgentBrowser:
    """Thin subprocess wrapper around the `agent-browser --session <session>` CLI.

    Isolated behind a class so tests can substitute a fake without a real
    browser. Every JS eval is written as an IIFE by the caller; this wrapper
    only handles the `--stdin` plumbing and JSON result parsing.
    """

    def __init__(self, session: str, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> None:
        self.session = session
        self.timeout_s = max(timeout_ms, 1000) / 1000.0

    def _run(self, args: list[str], *, input_text: str | None = None, timeout_s: float | None = None) -> subprocess.CompletedProcess[str]:
        cmd = ["agent-browser", "--session", self.session, *args]
        return subprocess.run(
            cmd,
            input=input_text,
            text=True,
            capture_output=True,
            timeout=timeout_s if timeout_s is not None else self.timeout_s,
            check=False,
        )

    def open(self, url: str, *, init_script: str | None = None) -> None:
        args: list[str] = []
        if init_script:
            args += ["--init-script", init_script]
        args += ["open", url]
        proc = self._run(args, timeout_s=self.timeout_s)
        if proc.returncode != 0:
            raise ReconError(f"agent-browser open failed (rc={proc.returncode}): {proc.stderr.strip()[:2000]}")

    def reload(self) -> None:
        proc = self._run(["reload"], timeout_s=self.timeout_s)
        if proc.returncode != 0:
            raise ReconError(f"agent-browser reload failed: {proc.stderr.strip()[:500]}")

    def set_viewport(self, width: int, height: int) -> None:
        proc = self._run(["set", "viewport", str(width), str(height)])
        if proc.returncode != 0:
            raise RuntimeError(f"set viewport failed: {proc.stderr.strip()[:500]}")

    def wait_ms(self, ms: int) -> None:
        self._run(["wait", str(ms)], timeout_s=(ms / 1000.0) + 10)

    def scroll(self, direction: str, px: int) -> None:
        self._run(["scroll", direction, str(px)])

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        proc = self._run(["screenshot", str(path)])
        if proc.returncode != 0:
            raise RuntimeError(f"screenshot failed: {proc.stderr.strip()[:500]}")

    def eval_json(self, script: str) -> Any:
        proc = self._run(["eval", "--stdin"], input_text=script)
        if proc.returncode != 0:
            raise RuntimeError(f"eval failed: {proc.stderr.strip()[:2000]}")
        raw = proc.stdout.strip()
        if not raw:
            raise RuntimeError("eval returned empty output")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"eval returned invalid JSON: {raw[:300]}") from exc
        if isinstance(data, str):
            data = json.loads(data)
        return data

    def close(self) -> None:
        proc = self._run(["close"], timeout_s=15)
        if proc.returncode != 0:
            raise RuntimeError(f"agent-browser close failed: {proc.stderr.strip()[:500]}")


def build_bundle(dest: Path) -> None:
    """Run `node build-bundle.js <dest>`. Fails clearly when node is missing."""
    try:
        proc = subprocess.run(
            ["node", str(BUILD_BUNDLE_JS), str(dest)],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except FileNotFoundError as exc:
        raise ReconError("node is required to build the probe bundle but was not found on PATH") from exc
    if proc.returncode != 0:
        raise ReconError(f"build-bundle.js failed (rc={proc.returncode}): {proc.stderr.strip()[:1000]}")


def write_init_wrapper(bundle_path: Path, dest: Path) -> None:
    """Generate the init-script wrapper: the bundle's own code, plus a call to
    the two Mode-1 instrumenters, so GPU-context tagging (instrumentGetContext)
    and IO/rAF/listener recording (instrumentMotion) start BEFORE the page's
    own scripts run. This wrapper is generated output, never an edit to the
    upstream probe files themselves."""
    bundle_code = bundle_path.read_text(encoding="utf-8")
    wrapper = (
        "// GENERATED by ui_clone.fast.recon — do not hand-edit.\n"
        "// Loads the probe bundle, then runs the two pre-navigation instrumenters\n"
        "// so they observe the page's own scripts from the very first tick.\n"
        + bundle_code
        + "\n;(function(){ try { instrumentGetContext(); } catch (_) {} "
        "try { instrumentMotion(); } catch (_) {} })();\n"
    )
    dest.write_text(wrapper, encoding="utf-8")


def measure_intro_settle(browser: AgentBrowser) -> int:
    """Poll the set of elements covering >=90% of the viewport every ~250ms,
    capped at 15s. Once that set (with each element's opacity) has changed,
    intro-settle is INTRO_SETTLE_STABLE_MS after its last change. Intros often
    hold still for seconds before fading (2026.feconf.kr holds ~3s), so a set
    that never changes is only called settled at INTRO_SETTLE_NO_CHANGE_MS.

    Waiting for the set to become EMPTY is wrong: fixed WebGL stages and
    full-bleed hero layers cover the viewport for the page's whole life (on
    2026.feconf.kr the fixed `.hero-stage` never leaves while the real intro
    backdrop fades out by ~6s), so an emptiness test always hits the cap.
    Any eval failure degrades to an empty signature rather than aborting."""
    probe = """(() => {
      const vw = innerWidth, vh = innerHeight;
      const sig = [];
      for (const el of [...document.querySelectorAll('*')].slice(0, 800)) {
        const cs = getComputedStyle(el);
        if (cs.position !== 'fixed' && cs.position !== 'absolute') continue;
        if (cs.display === 'none' || cs.visibility === 'hidden') continue;
        const op = parseFloat(cs.opacity || '1');
        if (op === 0) continue;
        const r = el.getBoundingClientRect();
        const w = Math.max(0, Math.min(r.right, vw) - Math.max(r.left, 0));
        const h = Math.max(0, Math.min(r.bottom, vh) - Math.max(r.top, 0));
        if ((w * h) / (vw * vh) < 0.9) continue;
        sig.push(el.tagName + '.' + String(el.className).slice(0, 60) + '@' + op.toFixed(2));
      }
      return { signature: sig.sort().join('|') };
    })()"""
    start = time.monotonic()
    prev: str | None = None
    last_change_ms: int | None = None
    while True:
        elapsed_ms = int((time.monotonic() - start) * 1000)
        if elapsed_ms >= INTRO_SETTLE_CAP_MS:
            return INTRO_SETTLE_CAP_MS
        try:
            signature = str(browser.eval_json(probe).get("signature", ""))
        except Exception:
            signature = ""
        if prev is not None and signature != prev:
            last_change_ms = elapsed_ms
        prev = signature
        if last_change_ms is not None:
            if elapsed_ms - last_change_ms >= INTRO_SETTLE_STABLE_MS:
                return elapsed_ms
        elif elapsed_ms >= INTRO_SETTLE_NO_CHANGE_MS:
            return elapsed_ms
        time.sleep(INTRO_SETTLE_POLL_MS / 1000.0)


GPU_SURFACE_TYPES = ("WEBGL1", "WEBGL2", "WEBGPU", "CANVAS2D", "CANVAS_UNKNOWN")
GPU_MIN_COVERAGE_PCT = 5.0


def _rect_area(rect: Any) -> float:
    if not isinstance(rect, dict):
        return 0.0
    try:
        return float(rect.get("w") or 0) * float(rect.get("h") or 0)
    except (TypeError, ValueError):
        return 0.0


def describe_gpu_surfaces(browser: AgentBrowser, surfaces: Any) -> list[dict[str, Any]]:
    """Normalize surface-map canvases into the QA contract.

    Each entry: selector, contextType, driver, bbox {x, y, width, height} in
    1440px document coordinates (viewport coordinates when fixed), `fixed` (the canvas or an ancestor is
    fixed/sticky, so it stays on screen while its section scrolls), and
    `range` {top, bottom}: the document span of the enclosing section, where a
    fixed surface is visible. Canvases whose area is under GPU_MIN_COVERAGE_PCT
    of a 1440x900 viewport are dropped; they are icons, not effects to mask.
    """
    if not isinstance(surfaces, list):
        return []
    picked = [
        s for s in surfaces
        if isinstance(s, dict)
        and s.get("surface") in GPU_SURFACE_TYPES
        and isinstance(s.get("selector"), str)
        and _rect_area(s.get("rect")) >= GPU_MIN_COVERAGE_PCT / 100.0 * 1440 * DEFAULT_VIEWPORT_HEIGHT
    ]
    if not picked:
        return []
    scroll_to_offset(browser, 0)
    selectors = json.dumps([s["selector"] for s in picked])
    script = (
        "(() => { const sels = " + selectors + "; return sels.map((sel) => {"
        " let el = null; try { el = document.querySelector(sel); } catch (_) {}"
        " if (!el) return { selector: sel, found: false };"
        " const r = el.getBoundingClientRect(); let fixed = false;"
        " for (let a = el; a && a !== document.documentElement; a = a.parentElement) {"
        "   const p = getComputedStyle(a).position; if (p === 'fixed' || p === 'sticky') { fixed = true; break; } }"
        " const sec = el.closest('section, footer, header, main > *') || document.body;"
        " const sr = sec.getBoundingClientRect();"
        " return { selector: sel, found: true, fixed,"
        "   bbox: { x: r.left + scrollX, y: fixed ? r.top : r.top + scrollY, width: r.width, height: r.height },"
        "   range: { top: sr.top + scrollY, bottom: sr.bottom + scrollY } }; }); })()"
    )
    try:
        measured = browser.eval_json(script)
    except Exception:  # noqa: BLE001 - keep the surface-map rows without geometry
        measured = []
    by_selector = {m.get("selector"): m for m in measured if isinstance(m, dict)} if isinstance(measured, list) else {}
    out: list[dict[str, Any]] = []
    for s in picked:
        m: dict[str, Any] = by_selector.get(s["selector"]) or {}
        rect: dict[str, Any] = s["rect"] if isinstance(s.get("rect"), dict) else {}
        bbox = m.get("bbox") if m.get("found") else {
            "x": rect.get("x", 0), "y": rect.get("y", 0), "width": rect.get("w", 0), "height": rect.get("h", 0)
        }
        out.append({
            "selector": s["selector"],
            "contextType": s.get("surface"),
            "driver": s.get("driver"),
            "bbox": bbox,
            "fixed": bool(m.get("fixed")),
            "range": m.get("range"),
        })
    return out


REFERENCE_VARIANT_LOADS = 4
# Two first-viewport palettes farther apart than this are distinct variants.
# Same-theme loads measure 4-6 Lab units apart on 2026.feconf.kr and its
# orange and pink themes ~46, so the section_palette join distance (50) would
# merge two real themes.
REFERENCE_VARIANT_DISTANCE = 20.0


def detect_reference_variants(browser: AgentBrowser, out_dir: Path, settle_ms: int) -> dict[str, Any]:
    """Reload the page a few times and compare first-viewport palettes.

    Some sites pick a random theme per load (2026.feconf.kr alternates orange,
    pink, and blue heroes). A faithful clone may then show any of them, so QA
    must compare it against the matching variant instead of whatever the
    reference happened to render. Returns {loads, distinct, palettes, shots}.
    """
    from ui_clone.canvas_motion import palette_to_json
    from ui_clone.section_palette import dominant_colors_from_path, palette_distance

    shots: list[Path] = []
    for i in range(REFERENCE_VARIANT_LOADS):
        if i:
            browser.reload()
            browser.wait_ms(settle_ms)
        shot = out_dir / "variants" / f"load-{i}.png"
        browser.screenshot(shot)
        shots.append(shot)
    palettes = [dominant_colors_from_path(shot) for shot in shots]
    representatives: list[int] = []
    for i, palette in enumerate(palettes):
        if all(palette_distance(palette, palettes[j]) > REFERENCE_VARIANT_DISTANCE for j in representatives):
            representatives.append(i)
    return {
        "loads": len(shots),
        "distinct": len(representatives),
        "palettes": [palette_to_json(palettes[i]) for i in representatives],
        "shots": [str(shots[i]) for i in representatives],
    }


def page_scroll_height(browser: AgentBrowser) -> int:
    """Return the reachable page height, including element-backed Lenis roots."""
    result = browser.eval_json(
        "(() => { const nativeHeight = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);"
        " const l = window.lenis; const limit = Number(l && l.limit);"
        " const custom = !!(l && l.options && l.options.wrapper && l.options.wrapper !== window);"
        " return { height: custom && Number.isFinite(limit) ? Math.ceil(limit + innerHeight) : nativeHeight,"
        "   custom }; })()"
    )
    if isinstance(result, dict):
        return max(0, int(result.get("height") or 0))
    return max(0, int(result or 0))


def scroll_to_offset(browser: AgentBrowser, offset: int) -> None:
    """Move native or Lenis scrolling to an exact offset without easing drift."""
    browser.eval_json(
        "(() => { const y = " + str(max(0, offset)) + "; const l = window.lenis;"
        " if (l && typeof l.scrollTo === 'function') { l.scrollTo(y, { immediate: true, force: true }); return true; }"
        " window.scrollTo(0, y); return true; })()"
    )


def settle_scroll(browser: AgentBrowser, viewport_height: int) -> None:
    """Scroll top -> bottom in viewport-height steps, then back to top, to
    trigger lazy content before the page-level probes run."""
    doc_height = page_scroll_height(browser)
    steps = max(1, int(doc_height // viewport_height) + 1)
    for step in range(1, steps + 1):
        scroll_to_offset(browser, min(step * viewport_height, doc_height))
        browser.wait_ms(150)
    scroll_to_offset(browser, 0)
    browser.wait_ms(150)


CLIP_MIN_HIDDEN_PX = 200


def detect_clipped_content(browser: AgentBrowser) -> list[dict[str, Any]]:
    """Large wrappers whose content runs past a clip the page applies.

    2026.feconf.kr lays out 13,236px of content but its script sets
    `overflow: clip; max-height: 5219px` on the wrapper, so visitors never see
    the lower sections or the footer. A clone that renders all of it is
    unfaithful even though every section matches. Each entry records the
    wrapper, its clipped height, the content height, and its inline style
    (a script-set clip shows up there).
    """
    script = (
        "(() => { const out = []; const vh = innerHeight;"
        " const path = (el) => { const parts = []; for (let e = el; e && e !== document.body && parts.length < 5; e = e.parentElement) {"
        "   let p = e.tagName.toLowerCase(); if (e.id) { parts.unshift(p + '#' + e.id); break; }"
        "   const sib = [...(e.parentElement ? e.parentElement.children : [])].filter((c) => c.tagName === e.tagName);"
        "   if (sib.length > 1) p += ':nth-of-type(' + (sib.indexOf(e) + 1) + ')'; parts.unshift(p); }"
        "   return 'body > ' + parts.join(' > '); };"
        " const l = window.lenis; const scrollRoot = l && l.options && l.options.wrapper;"
        " const scrollContent = l && l.options && l.options.content;"
        " for (const el of [...document.querySelectorAll('body *')].slice(0, 4000)) {"
        "   if (el === scrollRoot || el === scrollContent) continue;"
        "   const cs = getComputedStyle(el); if (!/clip|hidden/.test(cs.overflowY)) continue;"
        "   const r = el.getBoundingClientRect(); if (r.height < vh) continue;"
        "   let bottom = r.top; for (const c of el.children) bottom = Math.max(bottom, c.getBoundingClientRect().bottom);"
        "   const hidden = bottom - r.bottom; if (hidden < " + str(CLIP_MIN_HIDDEN_PX) + ") continue;"
        "   out.push({ selector: path(el), clipTop: Math.round(r.top + scrollY), clipHeight: Math.round(r.height),"
        "     contentHeight: Math.round(bottom - r.top), overflowY: cs.overflowY, maxHeight: cs.maxHeight,"
        "     inlineStyle: el.getAttribute('style') || '' }); }"
        " return out; })()"
    )
    result = browser.eval_json(script)
    return [row for row in result if isinstance(row, dict)] if isinstance(result, list) else []


def visible_limit(clipped: list[dict[str, Any]]) -> float | None:
    """Document y past which nothing renders (the outermost clip's bottom)."""
    bottoms = [
        float(row.get("clipTop", 0)) + float(row.get("clipHeight", 0))
        for row in clipped
        if isinstance(row.get("clipHeight"), int | float)
    ]
    return min(bottoms) if bottoms else None


def build_manifest_sections(
    tokens_1440: dict[str, Any], specs_written: list[dict[str, Any]], limit: float | None = None
) -> list[dict[str, Any]]:
    """Merge tokensProbe()'s `page.sections` list with the spec files written
    for them, keyed by index (the same order both were generated in). With a
    clip `limit`, sections starting at or below it are marked visible=False."""
    page = tokens_1440.get("page") if isinstance(tokens_1440, dict) else None
    raw_sections = page.get("sections") if isinstance(page, dict) else None
    if not isinstance(raw_sections, list):
        return []
    specs_by_index = {s["index"]: s for s in specs_written}
    out = []
    for i, sec in enumerate(raw_sections):
        entry = {
            "index": i,
            "selector": sec.get("selector"),
            "top": sec.get("top"),
            "height": sec.get("height"),
        }
        top = sec.get("top")
        if limit is not None and isinstance(top, int | float):
            entry["visible"] = top < limit
        spec = specs_by_index.get(i)
        if spec:
            entry["slug"] = spec["slug"]
            entry["specPath"] = spec["specPath"]
        out.append(entry)
    return out


def _run_recon_with_browser(
    url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
    widths: list[int],
    timeout_ms: int,
    browser: Any,
) -> dict[str, Any]:
    validate_url(url)
    validate_component(component)

    out_dir = ref_root / component
    out_dir.mkdir(parents=True, exist_ok=True)
    sweep_dir = out_dir / "sweep"
    specs_dir = out_dir / "specs"
    specs_dir.mkdir(parents=True, exist_ok=True)

    steps: list[StepResult] = []
    manifest: dict[str, Any] = {
        "url": url,
        "component": component,
        "session": session,
        "widths": widths,
        "introSettleMs": None,
        "docHeightByWidth": {},
        "sections": [],
        "gpuSurfaces": [],
        "animationStack": [],
        "artifacts": {},
        "steps": [],
    }

    # Step: build bundle + init wrapper.
    bundle_path = out_dir / "probes.bundle.js"
    init_wrapper_path = out_dir / "init-wrapper.js"
    try:
        build_bundle(bundle_path)
        write_init_wrapper(bundle_path, init_wrapper_path)
        steps.append(StepResult("build-bundle", True))
        manifest["artifacts"]["bundle"] = str(bundle_path)
        manifest["artifacts"]["initWrapper"] = str(init_wrapper_path)
    except (ReconError, RuntimeError, subprocess.TimeoutExpired) as exc:
        steps.append(StepResult("build-bundle", False, str(exc)))
        manifest["steps"] = [s.to_json() for s in steps]
        manifest["captureStatus"] = "error"
        return manifest  # fatal: nothing downstream can run without the bundle

    # Step: open page with the init script (instrumenters run before page JS).
    try:
        # The session's browser launches on `open`, so a viewport set before it
        # is lost; set it afterwards and reload (init scripts rerun on reload).
        browser.open(url, init_script=str(init_wrapper_path))
        browser.set_viewport(1440, DEFAULT_VIEWPORT_HEIGHT)
        browser.reload()
        steps.append(StepResult("open", True))
    except (ReconError, RuntimeError, subprocess.TimeoutExpired) as exc:
        steps.append(StepResult("open", False, str(exc)))
        manifest["steps"] = [s.to_json() for s in steps]
        manifest["captureStatus"] = "error"
        return manifest  # fatal per contract: page could not be opened at all

    # Step: intro settle.
    try:
        manifest["introSettleMs"] = measure_intro_settle(browser)
        steps.append(StepResult("intro-settle", True, detail={"introSettleMs": manifest["introSettleMs"]}))
    except Exception as exc:  # noqa: BLE001 - evidence-gathering step, never fatal
        steps.append(StepResult("intro-settle", False, str(exc)))

    # Step: reference variants (random per-load themes).
    try:
        variants = detect_reference_variants(browser, out_dir, int(manifest.get("introSettleMs") or 0))
        manifest["referenceVariants"] = variants
        steps.append(StepResult("reference-variants", True, detail={"distinct": variants["distinct"]}))
    except Exception as exc:  # noqa: BLE001 - evidence-gathering step, never fatal
        steps.append(StepResult("reference-variants", False, str(exc)))

    # Step: settle scroll (lazy content) + page-level probes at 1440.
    try:
        settle_scroll(browser, DEFAULT_VIEWPORT_HEIGHT)
        steps.append(StepResult("settle-scroll", True))
    except Exception as exc:  # noqa: BLE001
        steps.append(StepResult("settle-scroll", False, str(exc)))

    try:
        manifest["clippedContent"] = detect_clipped_content(browser)
        steps.append(StepResult("clipped-content", True, detail={"count": len(manifest["clippedContent"])}))
    except Exception as exc:  # noqa: BLE001 - evidence-gathering step, never fatal
        steps.append(StepResult("clipped-content", False, str(exc)))

    surface_map = None
    try:
        surface_map = browser.eval_json("(() => surfaceMap())()")
        (out_dir / "surface-map.json").write_text(json.dumps(surface_map, indent=2), encoding="utf-8")
        manifest["artifacts"]["surfaceMap"] = str(out_dir / "surface-map.json")
        routing = surface_map.get("routingSummary", {}) if isinstance(surface_map, dict) else {}
        manifest["gpuSurfaces"] = describe_gpu_surfaces(
            browser, surface_map.get("surfaces") if isinstance(surface_map, dict) else None
        )
        steps.append(StepResult("surface-map", True, detail={"gpuSurfaceCount": len(manifest["gpuSurfaces"]), "gpuRebuild": routing.get("gpuRebuild", [])}))
    except Exception as exc:  # noqa: BLE001
        steps.append(StepResult("surface-map", False, str(exc)))

    try:
        motion = browser.eval_json("(() => motionProbe())()")
        (out_dir / "motion.json").write_text(json.dumps(motion, indent=2), encoding="utf-8")
        manifest["artifacts"]["motion"] = str(out_dir / "motion.json")
        motion_summary = browser.eval_json("(() => motionSummary())()")
        (out_dir / "motion-summary.json").write_text(json.dumps(motion_summary, indent=2), encoding="utf-8")
        manifest["artifacts"]["motionSummary"] = str(out_dir / "motion-summary.json")
        manifest["animationStack"] = motion_summary.get("summary", {}).get("animationStack", []) if isinstance(motion_summary, dict) else []
        steps.append(StepResult("motion-probe", True))
    except Exception as exc:  # noqa: BLE001
        steps.append(StepResult("motion-probe", False, str(exc)))

    # Step: per-width tokens + sweep screenshots.
    tokens_by_width: dict[int, Any] = {}
    for width in widths:
        step_name = f"tokens-sweep-{width}"
        try:
            browser.set_viewport(width, DEFAULT_VIEWPORT_HEIGHT)
            # Responsive runtimes often cache viewport-dependent scroll limits
            # during boot. Reload after resizing so Lenis/ScrollTrigger and the
            # CSS layout agree before measuring the reachable height.
            browser.reload()
            browser.wait_ms(max(300, int(manifest.get("introSettleMs") or 0)))
            tokens = browser.eval_json("(() => tokensProbe())()")
            tokens_by_width[width] = tokens
            tokens_path = out_dir / f"tokens-{width}.json"
            tokens_path.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
            manifest["artifacts"][f"tokens-{width}"] = str(tokens_path)

            doc_height = page_scroll_height(browser)
            manifest["docHeightByWidth"][str(width)] = doc_height
            width_sweep_dir = sweep_dir / str(width)
            width_sweep_dir.mkdir(parents=True, exist_ok=True)
            offsets: list[int] = []
            offset = 0
            index = 0
            while True:
                scroll_to_offset(browser, offset)
                browser.wait_ms(100)
                slice_path = width_sweep_dir / f"slice-{index:03d}.png"
                browser.screenshot(slice_path)
                offsets.append(offset)
                index += 1
                if offset + DEFAULT_VIEWPORT_HEIGHT >= doc_height or index > 60:
                    break
                offset += DEFAULT_VIEWPORT_HEIGHT
            manifest["artifacts"][f"sweep-{width}"] = {"dir": str(width_sweep_dir), "offsets": offsets, "docHeight": doc_height}
            steps.append(StepResult(step_name, True, detail={"sliceCount": index}))
        except Exception as exc:  # noqa: BLE001
            steps.append(StepResult(step_name, False, str(exc)))

    # Step: per-section specs at 1440.
    specs_written: list[dict[str, Any]] = []
    tokens_1440 = tokens_by_width.get(1440)
    if isinstance(tokens_1440, dict):
        try:
            browser.set_viewport(1440, DEFAULT_VIEWPORT_HEIGHT)
            browser.wait_ms(200)
            sections = ((tokens_1440.get("page") or {}).get("sections")) or []
            for i, sec in enumerate(sections):
                selector = sec.get("selector")
                try:
                    spec = browser.eval_json(f"(() => sectionSpec({{ selector: {json.dumps(selector)}, index: {i} }}))()")
                except Exception as exc:  # noqa: BLE001
                    steps.append(StepResult(f"section-spec-{i}", False, str(exc)))
                    continue
                slug = slugify(selector or f"section-{i}", f"section-{i}")
                spec_path = specs_dir / f"{i:02d}-{slug}.json"
                spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
                specs_written.append({"index": i, "slug": slug, "specPath": str(spec_path)})
            steps.append(StepResult("section-specs", True, detail={"count": len(specs_written)}))
        except Exception as exc:  # noqa: BLE001
            steps.append(StepResult("section-specs", False, str(exc)))
    else:
        steps.append(StepResult("section-specs", False, "tokens-1440 unavailable; no section list to spec"))

    manifest["sections"] = build_manifest_sections(
        tokens_1440 or {}, specs_written, visible_limit(manifest.get("clippedContent") or [])
    )

    manifest["steps"] = [s.to_json() for s in steps]
    manifest["captureStatus"] = "ok" if all(s.ok for s in steps) else "partial"
    return manifest


def run_recon(
    url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
    widths: list[int],
    timeout_ms: int,
    browser_factory: Any = AgentBrowser,
) -> dict[str, Any]:
    """Run recon and close its owned session on every return/exception path."""
    browser = browser_factory(session, timeout_ms=timeout_ms)
    manifest: dict[str, Any] | None = None
    close_error: Exception | None = None
    try:
        manifest = _run_recon_with_browser(
            url,
            component,
            session,
            ref_root=ref_root,
            widths=widths,
            timeout_ms=timeout_ms,
            browser=browser,
        )
        return manifest
    finally:
        try:
            browser.close()
        except Exception as exc:  # noqa: BLE001 - cleanup must not mask capture failure
            close_error = exc
        if manifest is not None:
            manifest.setdefault("steps", []).append(
                StepResult("close", close_error is None, str(close_error) if close_error else None).to_json()
            )
            if close_error is not None:
                manifest["captureStatus"] = "error"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m ui_clone.fast recon")
    parser.add_argument("url")
    parser.add_argument("component")
    parser.add_argument("session")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--widths", default=",".join(str(w) for w in DEFAULT_WIDTHS))
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    parser.add_argument(
        "--intent",
        choices=("clone", "capture", "decode"),
        default="clone",
        help="consumer intent; clone participates in completion enforcement",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        widths = [int(w.strip()) for w in args.widths.split(",") if w.strip()]
        if not widths:
            raise ValueError("no widths given")
    except ValueError as exc:
        print(f"invalid --widths: {exc}", file=sys.stderr)
        return 2

    try:
        manifest = run_recon(
            args.url,
            args.component,
            args.session,
            ref_root=Path(args.ref_root),
            widths=widths,
            timeout_ms=args.timeout_ms,
        )
    except ValueError as exc:
        print(f"recon: {exc}", file=sys.stderr)
        return 2

    manifest["intent"] = args.intent
    manifest_path = Path(args.ref_root) / args.component / "recon.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {manifest_path}")
    return 0 if manifest.get("captureStatus") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
