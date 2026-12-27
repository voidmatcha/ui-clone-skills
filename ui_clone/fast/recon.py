"""Fast-flow measured recon — Step 1 of the default (non-gated) clone path.

Drives one `agent-browser --session <session>` browser through a live URL and
writes a component-scoped evidence bundle under `<ref-root>/<component>/`:

  probes.bundle.js, init-wrapper.js   generated probe bundle + init script
  surface-map.json, motion.json,
  motion-summary.json                 page-level GPU/motion evidence (1440px)
  tokens-<width>.json                 per-width design tokens
  sweep/<width>/slice-NNN.png         per-width viewport-height screenshots
  sweep/<width>/intersections.json    bounded observer deliveries during each visit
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
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ui_clone import build_stamp
from ui_clone.fast import (
    capture_block,
    entry_survey,
    intro_readiness,
    motion_draft,
    motion_inventory,
    navigation_recovery,
    scroll_driver,
)
from ui_clone.fast.load_lifecycle import summarize_post_exit, summarize_timeline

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
LOAD_SUMMARY_MAX_OVERLAYS = 24
LOAD_SUMMARY_MAX_STRING = 512
SECTION_SPEC_RETRY_MAX_ELEMENTS = 3000
DYNAMIC_SECTION_MIN_GROWTH = 20
DYNAMIC_SECTION_MAX_CAPTURES_PER_WIDTH = 18
DYNAMIC_SECTION_MAX_ELEMENTS_PER_WIDTH = 6 * SECTION_SPEC_RETRY_MAX_ELEMENTS


@dataclass
class _DynamicSectionBudget:
    """Share the previous six full trees across small or nested growth events."""

    attempts: int = 0
    charged: int = 0
    skipped: int = 0
    first_skipped: dict[str, Any] | None = None

    def reserve(self, offset: int, selector: str, index: int) -> int:
        remaining = DYNAMIC_SECTION_MAX_ELEMENTS_PER_WIDTH - self.charged
        if remaining <= 0 or self.attempts >= DYNAMIC_SECTION_MAX_CAPTURES_PER_WIDTH:
            self.skipped += 1
            if self.first_skipped is None:
                self.first_skipped = {
                    "offset": offset, "selector": selector, "index": index,
                    "reason": "element-limit" if remaining <= 0 else "attempt-limit",
                }
            return 0
        # A probe exception or invalid receipt must still consume its reservation.
        limit = min(remaining, SECTION_SPEC_RETRY_MAX_ELEMENTS)
        self.attempts += 1
        self.charged += limit
        return limit

    def account(self, spec: Any, limit: int) -> bool:
        if (not isinstance(spec, dict) or not isinstance(spec.get("tree"), dict)
                or not spec["tree"] or spec.get("error")
                or spec.get("truncated") is not False):
            return False
        if "elementCount" in spec:
            count = spec["elementCount"]
            if type(count) is not int or not 0 < count <= limit:
                return False
            self.charged -= limit - count
        return True

    def summary(self) -> dict[str, Any]:
        return {
            "attemptLimit": DYNAMIC_SECTION_MAX_CAPTURES_PER_WIDTH,
            "elementLimit": DYNAMIC_SECTION_MAX_ELEMENTS_PER_WIDTH,
            "attempts": self.attempts, "chargedElements": self.charged,
            "skipped": self.skipped, "firstSkipped": self.first_skipped,
        }


def probe_section_footprints(browser: Any, selectors: list[str]) -> list[dict[str, Any]]:
    """Return cheap DOM-size receipts during the visual scroll sweep."""
    result = browser.eval_json(
        "(() => { const selectors = " + json.dumps(selectors) + "; return selectors.map((selector, index) => {"
        " try { const root = document.querySelector(selector); return { index, selector,"
        " elementCount: root ? root.getElementsByTagName('*').length : null }; }"
        " catch (error) { return { index, selector, error: String(error) }; }"
        " }); })()"
    )
    if not isinstance(result, list) or len(result) != len(selectors):
        raise ValueError("section footprint probe returned invalid evidence")
    return result


def summarize_load_lifecycle(evidence: dict[str, Any], raw_path: Path) -> dict[str, Any]:
    """Bound the reading surface, not the evidence or its acceptance criteria.

    Missing/invalid metadata and shortened values are explicit. Raw array indices
    remain usable even when a selector is shortened or an entry is malformed.
    """
    if (not isinstance(evidence, dict)
            or evidence.get("schemaVersion") != 1
            or not isinstance(evidence.get("hasTransientOverlay"), bool)
            or not isinstance(evidence.get("overlays"), list)):
        raise RuntimeError("load lifecycle probe returned invalid evidence")

    def project(source: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        missing, invalid, shortened = [], [], []
        for key in keys:
            if key not in source:
                missing.append(key)
                continue
            value = source[key]
            if value is None or isinstance(value, bool | int | float | str):
                if isinstance(value, str) and len(value) > LOAD_SUMMARY_MAX_STRING:
                    result[key] = value[:LOAD_SUMMARY_MAX_STRING]
                    shortened.append(key)
                else:
                    result[key] = value
            else:
                invalid.append(key)
        for label, fields in (("missingFields", missing), ("invalidFields", invalid),
                              ("truncatedFields", shortened)):
            if fields:
                result[label] = fields
        return result

    overlays = evidence["overlays"]
    summary = project(evidence, ("schemaVersion", "observedUntilMs", "scanLimited",
                                  "hasTransientOverlay"))
    for optional in ("stoppedAtMs", "selfStopped"):
        if optional in evidence:
            summary[optional] = evidence[optional]
    summary.update({
        "summarySchemaVersion": 1,
        "status": "partial" if evidence.get("selfStopped") is True else "captured",
        "rawArtifact": str(raw_path),
        "overlayCount": len(overlays),
        "overlaysTruncated": len(overlays) > LOAD_SUMMARY_MAX_OVERLAYS,
        "limits": {"overlays": LOAD_SUMMARY_MAX_OVERLAYS,
                   "stringCharacters": LOAD_SUMMARY_MAX_STRING},
    })
    compact = []
    for index, overlay in enumerate(overlays[:LOAD_SUMMARY_MAX_OVERLAYS]):
        if not isinstance(overlay, dict):
            compact.append({"rawOverlayIndex": index, "invalidEntry": True})
            continue
        row = project(overlay, ("selector", "firstSeenMs", "lastSeenMs", "exitMs",
                                "markupTruncated", "markupSampleMs", "markupSamples",
                                "markupDirty"))
        if "postExit" in overlay:
            row["postExit"] = summarize_post_exit(overlay["postExit"], overlay.get("exitMs"))
        if isinstance(overlay.get("identity"), dict):
            identity = {key: overlay["identity"][key] for key in
                        ("schemaVersion", "tag", "id", "classes", "attributes", "childTags", "truncated")
                        if key in overlay["identity"]}
            # An oversized signature remains explicitly unavailable, never partially matched.
            row["identity"] = identity if len(json.dumps(identity)) <= 8192 else {
                "schemaVersion": 1, "truncated": True,
            }
        row["rawOverlayIndex"] = index
        markup = overlay.get("markup")
        row["markupLength"] = len(markup) if isinstance(markup, str) else None
        if "markup" not in overlay:
            row.setdefault("missingFields", []).append("markup")
        elif not isinstance(markup, str):
            row.setdefault("invalidFields", []).append("markup")
        for key, fields in (("initialStyle", ("opacity", "transform", "zIndex")),
                            ("bbox", ("x", "y", "width", "height"))):
            if isinstance(overlay.get(key), dict):
                row[key] = project(overlay[key], fields)
                if key == "initialStyle" and "pointerEvents" in overlay[key]:
                    row[key]["pointerEvents"] = overlay[key]["pointerEvents"]
            elif key not in overlay:
                row.setdefault("missingFields", []).append(key)
            else:
                row.setdefault("invalidFields", []).append(key)
        compact.append(row)
    summary["overlays"] = compact
    summary["lifecycleTimeline"] = summarize_timeline(evidence.get("lifecycleTimeline"))
    return summary


def gate_suspect(lifecycle: Any, section_count: int) -> dict[str, Any] | None:
    """Notice a persistent, pointer-blocking cover over an unsectioned landing state."""
    if section_count != 0 or not isinstance(lifecycle, dict):
        return None
    for row in lifecycle.get("overlays", []):
        if not isinstance(row, dict) or row.get("exitMs", False) is not None:
            continue
        style, bbox = row.get("initialStyle"), row.get("bbox")
        if not isinstance(style, dict) or style.get("pointerEvents") in (None, "none"):
            continue
        if not isinstance(bbox, dict):
            continue
        width, height = bbox.get("width"), bbox.get("height")
        if (isinstance(width, int | float) and isinstance(height, int | float)
                and width * height >= 0.9 * 1440 * DEFAULT_VIEWPORT_HEIGHT):
            return {"selector": row.get("selector"), "coverage": width * height / (1440 * DEFAULT_VIEWPORT_HEIGHT)}
    return None


class ReconError(RuntimeError):
    """Raised for a fatal recon failure (the page could not be opened at all)."""


class NavigationTimeoutError(ReconError):
    """open/reload timed out twice and no document exists (the page never committed)."""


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
        self.load_events: list[dict[str, Any]] = []

    def _run(self, args: list[str], *, input_text: str | None = None, timeout_s: float | None = None) -> subprocess.CompletedProcess[str]:
        cmd = ["agent-browser", "--session", self.session, *args]
        try:
            return subprocess.run(
                cmd,
                input=input_text,
                text=True,
                capture_output=True,
                timeout=timeout_s if timeout_s is not None else self.timeout_s,
                check=False,
            )
        except OSError as exc:  # FileNotFoundError: agent-browser is not installed
            raise ReconError(f"agent-browser could not be run: {exc}") from exc

    def _attempt(self, args: list[str]) -> navigation_recovery.NavResult:
        try:
            proc = self._run(args, timeout_s=self.timeout_s)
        except subprocess.TimeoutExpired as exc:
            return navigation_recovery.NavResult(False, True, f"{exc}"[:500])
        if proc.returncode == 0:
            return navigation_recovery.NavResult(True)
        text = (proc.stderr or "").strip() or (proc.stdout or "").strip()
        return navigation_recovery.NavResult(
            False, navigation_recovery.is_timeout_text(text), f"rc={proc.returncode}: {text[:2000]}")

    def _document_state(self) -> dict[str, Any] | None:
        try:
            return navigation_recovery.parse_document_state(
                self.eval_json(navigation_recovery.DOCUMENT_STATE_SCRIPT))
        except (RuntimeError, ReconError, subprocess.TimeoutExpired):
            return None

    def _navigate(self, command: str, args: list[str], url: str | None) -> None:
        """Run open/reload; a fixed-wait timeout is recovered and recorded, never hidden.

        agent-browser waits ~25s for navigation and no env var or flag changes
        that, so a slow page fails the command with the document already there.
        """
        try:
            event = navigation_recovery.navigate_with_recovery(
                lambda: self._attempt(args), self._document_state, command=command, url=url)
        except navigation_recovery.NavigationTimeout as exc:
            self.load_events.append(exc.event)
            raise NavigationTimeoutError(str(exc)) from exc
        except RuntimeError as exc:
            raise ReconError(f"agent-browser {command} failed ({exc})") from exc
        if event:
            self.load_events.append(event)

    def drain_load_events(self) -> list[dict[str, Any]]:
        """Navigation timeouts/recoveries since the last drain."""
        events, self.load_events = self.load_events, []
        return events

    def open(self, url: str, *, init_script: str | None = None) -> None:
        args: list[str] = []
        if init_script:
            # The persistent browser daemon may have a different working directory.
            args += ["--init-script", str(Path(init_script).expanduser().resolve())]
        args += ["open", url]
        self._navigate("open", args, url)

    def reload(self) -> None:
        self._navigate("reload", ["reload"], None)

    def set_viewport(self, width: int, height: int) -> None:
        proc = self._run(["set", "viewport", str(width), str(height)])
        if proc.returncode != 0:
            raise RuntimeError(f"set viewport failed: {proc.stderr.strip()[:500]}")

    def wait_ms(self, ms: int) -> None:
        self._run(["wait", str(ms)], timeout_s=(ms / 1000.0) + 10)

    def scroll(self, direction: str, px: int) -> None:
        self._run(["scroll", direction, str(px)])

    def screenshot(self, path: Path) -> None:
        path = path.expanduser().resolve()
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
    lifecycle_code = (PROBES_DIR / "load-lifecycle.js").read_text(encoding="utf-8")
    wrapper = (
        "// GENERATED by ui_clone.fast.recon — do not hand-edit.\n"
        "// Loads the probe bundle, then runs the two pre-navigation instrumenters\n"
        "// so they observe the page's own scripts from the very first tick.\n"
        + bundle_code
        + "\n;(function(){ try { instrumentGetContext(); } catch (_) {} "
        "try { instrumentMotion(); } catch (_) {} })();\n"
        + lifecycle_code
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
GPU_SMALL_POLLS = 16


def _rect_area(rect: Any) -> float:
    if not isinstance(rect, dict):
        return 0.0
    try:
        return float(rect.get("w") or 0) * float(rect.get("h") or 0)
    except (TypeError, ValueError):
        return 0.0


def describe_opaque_frames(surfaces: Any, artifact: Path) -> list[dict[str, Any]]:
    """Retain opaque frame inspection obligations without guessing their renderer.

    Even small frames need classification: area alone cannot distinguish
    content from auxiliary embeds. The parent probe cannot verify their contents.
    """
    if not isinstance(surfaces, list):
        return []
    return [
        {
            "selector": surface.get("selector"),
            "rect": surface.get("rect"),
            "src": surface.get("src"),
            "classification": "unknown",
            "evidenceStatus": "unresolved",
            "evidence": {"artifact": str(artifact), "surfaceIndex": index},
        }
        for index, surface in enumerate(surfaces)
        if isinstance(surface, dict) and surface.get("surface") == "IFRAME_OPAQUE"
    ]


def describe_gpu_surfaces(browser: AgentBrowser, surfaces: Any) -> list[dict[str, Any]]:
    """Normalize surface-map canvases into the QA contract.

    Each entry: id, selector, contextType, driver, bbox {x, y, width, height} in
    1440px document coordinates (viewport coordinates when fixed), `fixed` (the canvas or an ancestor is
    fixed/sticky, so it stays on screen while its section scrolls), and
    `range` {top, bottom}: the document span where a fixed surface is visible: the
    enclosing section, or for a sticky surface the box it sticks inside. Canvases whose area is under GPU_MIN_COVERAGE_PCT
    of a 1440x900 viewport are dropped; they are icons, not effects to mask.
    """
    if not isinstance(surfaces, list):
        return []
    picked = [
        s for s in surfaces
        if isinstance(s, dict)
        and s.get("surface") in GPU_SURFACE_TYPES
        and _rect_area(s.get("rect")) > 0
    ]
    least = GPU_MIN_COVERAGE_PCT / 100.0 * 1440 * DEFAULT_VIEWPORT_HEIGHT
    small = {f"{s.get('id') or 'surface'}" for s in picked if _rect_area(s.get("rect")) < least}
    if not picked:
        return []
    scroll_to_offset(browser, 0)
    identities = [
        {"id": s.get("id") or f"surface-{index}", "selector": s.get("selector")}
        for index, s in enumerate(picked)
    ]
    selectors = json.dumps(identities)
    script = (
        "(() => { const sels = " + selectors + "; return sels.map(({id, selector: sel}) => {"
        " if (typeof sel !== 'string' || !sel.trim()) return { id, selector: sel, found: false };"
        " let el = null; try { const matches = document.querySelectorAll(sel);"
        " if (matches.length === 1) el = matches[0]; } catch (_) {}"
        " if (!el) return { id, selector: sel, found: false };"
        " const r = el.getBoundingClientRect(); let fixed = false; let hold = null;"
        " for (let a = el; a && a !== document.documentElement; a = a.parentElement) {"
        "   const p = getComputedStyle(a).position; if (p === 'fixed' || p === 'sticky') { fixed = true;"
        "   if (p === 'sticky') hold = a.parentElement; break; } }"
        " const sec = el.closest('section, footer, header, main > *') || document.body;"
        " let sr = sec.getBoundingClientRect();"
        " if (hold) { const h = hold.getBoundingClientRect(); if (h.height >= r.height) sr = h; }"
        " return { id, selector: sel, found: true, fixed,"
        "   bbox: { x: r.left + scrollX, y: fixed ? r.top : r.top + scrollY, width: r.width, height: r.height },"
        "   range: { top: sr.top + scrollY, bottom: sr.bottom + scrollY } }; }); })()"
    )
    try:
        measured = browser.eval_json(script)
        # A scrub can lag seconds behind the scroll back to the top and still show the layer shrunk.
        for _ in range(GPU_SMALL_POLLS if small else 0):
            browser.wait_ms(500)
            before, measured = measured, browser.eval_json(script)
            if measured == before:
                break
    except Exception:  # noqa: BLE001 - keep the surface-map rows without geometry
        measured = []
    by_id = {m.get("id"): m for m in measured if isinstance(m, dict)} if isinstance(measured, list) else {}
    out: list[dict[str, Any]] = []
    for s, identity in zip(picked, identities):
        m: dict[str, Any] = by_id.get(identity["id"]) or {}
        rect: dict[str, Any] = s["rect"] if isinstance(s.get("rect"), dict) else {}
        bbox: dict[str, Any] = m["bbox"] if m.get("found") and isinstance(m.get("bbox"), dict) else {
            "x": rect.get("x", 0), "y": rect.get("y", 0), "width": rect.get("w", 0), "height": rect.get("h", 0)
        }
        if max(_rect_area(rect), float(bbox["width"]) * float(bbox["height"])) < least:
            continue
        row = {
            "id": identity["id"],
            "selector": s.get("selector"),
            "contextType": s.get("surface"),
            "driver": s.get("driver"),
            "bbox": bbox,
            "fixed": bool(m.get("fixed")),
            "range": m.get("range"),
        }
        if "semanticAliases" in s:
            row["semanticAliases"] = [alias for alias in s["semanticAliases"] if isinstance(alias, str)]\
                if isinstance(s["semanticAliases"], list) else []
        out.append(row)
    return out


REFERENCE_VARIANT_LOADS = 4
# Two first-viewport palettes farther apart than this are distinct variants.
# Same-theme loads measure 4-6 Lab units apart on 2026.feconf.kr and its
# orange and pink themes ~46, so the section_palette join distance (50) would
# merge two real themes.
REFERENCE_VARIANT_DISTANCE = 20.0


_IMAGES_IN_VIEW_JS = """(() => [...document.images].filter(image => {
  const r = image.getBoundingClientRect();
  return image.currentSrc && r.width > 24 && r.height > 24 && r.right > 0 && r.left < innerWidth && r.bottom > 0 && r.top < innerHeight;
}).slice(0, 64).map(image => image.currentSrc.slice(0, 512)))()"""


_BROKEN_MEDIA_JS = """(() => {
  const images = [...document.images].filter(image => image.currentSrc && image.complete);
  const films = [...document.querySelectorAll('video')].filter(film => film.currentSrc);
  const broken = [...images.filter(image => !image.naturalWidth), ...films.filter(film => film.error)];
  const hosts = [...new Set(broken.map(node => { try { return new URL(node.currentSrc).host; } catch (_) { return ''; } }))].filter(Boolean);
  return {total: images.length + films.length, broken: broken.length, hosts: hosts.slice(0, 8)};
})()"""


def own_scroll(sections: list[dict[str, Any]], doc_height: Any) -> dict[str, Any] | None:
    """Sections far below the end of the document mean that the page moves them by its own code."""
    tops = [float(row["top"]) for row in sections if isinstance(row.get("top"), int | float)]
    if not tops or not isinstance(doc_height, int | float) or doc_height <= 0 or max(tops) < doc_height + DEFAULT_VIEWPORT_HEIGHT:
        return None
    return {"documentHeight": doc_height, "lowestSection": max(tops)}


def broken_media(browser: AgentBrowser) -> dict[str, Any] | None:
    """Count pictures and films that did not arrive. Most of them missing means the clone cannot be right."""
    found = browser.eval_json(_BROKEN_MEDIA_JS)
    if not isinstance(found, dict) or any(type(found.get(key)) is not int for key in ("total", "broken")):
        return None
    return {**found, "mostlyMissing": found["broken"] >= 3 and found["broken"] * 2 > found["total"]}


def _images_in_view(browser: AgentBrowser) -> list[str] | None:
    try:
        found = browser.eval_json(_IMAGES_IN_VIEW_JS)
    except Exception:  # noqa: BLE001 - a hint only; the palettes still decide the variants
        return None
    return [str(source) for source in found] if isinstance(found, list) else None


def detect_reference_variants(browser: AgentBrowser, out_dir: Path, settle_ms: int) -> dict[str, Any]:
    """Reload the page a few times and compare first-viewport palettes.

    Some sites pick a random theme per load (2026.feconf.kr alternates orange,
    pink, and blue heroes). A faithful clone may then show any of them, so QA
    must compare it against the matching variant instead of whatever the
    reference happened to render. Returns {loads, distinct, palettes, shots, imageSets}.
    A gallery drawn at random can keep its palette, so the images in view are listed too.
    """
    from ui_clone.canvas_motion import palette_to_json
    from ui_clone.section_palette import dominant_colors_from_path, palette_distance

    shots: list[Path] = []
    images: list[list[str]] = []
    for i in range(REFERENCE_VARIANT_LOADS):
        if i:
            browser.reload()
            browser.wait_ms(settle_ms)
        shot = out_dir / "variants" / f"load-{i}.png"
        browser.screenshot(shot)
        shots.append(shot)
        in_view = _images_in_view(browser)
        if in_view is not None and in_view not in images:
            images.append(in_view)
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
        "imageSets": len(images),
    }


def _save_intersections(
    browser: AgentBrowser, directory: Path, width: int, truncated: bool,
) -> dict[str, Any]:
    """The initial motion inventory precedes scrolling. Preserve later callbacks separately."""
    try:
        data = browser.eval_json("""(() => {
          const trace = window.__uiCloneMotionTrace;
          if (!trace?.intersectionTrace) return null;
          return {width: innerWidth, height: innerHeight, atMs: performance.now(),
            intersectionTrace: trace.intersectionTrace,
            intersectionObservers: trace.intersectionObservers};
        })()""")
        if not isinstance(data, dict) or data.get("width") != width:
            return {"status": "unavailable"}
        rows = data["intersectionObservers"]
        trace = data["intersectionTrace"]
        dropped = trace["dropped"]
        if (
            not isinstance(rows, list) or len(rows) > 32
            or not isinstance(dropped, dict) or not dropped
            or any(type(n) is not int or n < 0 for n in dropped.values())
            or type(trace["deliveryCount"]) is not int
            or not 0 <= trace["deliveryCount"] <= 128
            or any(not isinstance(row["deliveries"], list) for row in rows)
            or sum(len(row["deliveries"]) for row in rows) != trace["deliveryCount"]
        ):
            return {"status": "unavailable"}
        status = "partial" if truncated or any(dropped.values()) else "recorded"
        result = {**data, "status": status, "sweepTruncated": truncated,
                  "diagnosticOnly": True, "acceptanceEligible": False}
        encoded = json.dumps(result, allow_nan=False).encode()
        if len(encoded) > 8_000_000:
            return {"status": "unavailable", "reason": "size limit"}
        path = directory / "intersections.json"
        path.write_bytes(encoded)
        return {"status": status, "path": str(path), "deliveries": trace["deliveryCount"]}
    except Exception:  # noqa: BLE001 - optional observer evidence must not discard the sweep
        return {"status": "unavailable"}


def page_scroll_height(browser: AgentBrowser) -> int:
    """Return the reachable page height for native and virtual drivers."""
    result = browser.eval_json(scroll_driver.height_script())
    return max(0, int(result or 0))


def scroll_to_offset(browser: AgentBrowser, offset: int) -> None:
    """Move the active browser scroll driver to an exact offset."""
    browser.eval_json(scroll_driver.scroll_script(offset))


def scroll_position(browser: AgentBrowser) -> float:
    """Read the rendered scroll driver's own coordinate for capture gating."""
    try:
        return float(browser.eval_json(scroll_driver.position_script()) or 0)
    except (TypeError, ValueError):
        return 0.0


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


def probe_section_clip_ancestry(
    browser: AgentBrowser, clipped: list[dict[str, Any]], sections: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Record DOM ancestry and live bounds, never infer clipping from page y."""
    clip_selectors = [row.get("selector") for row in clipped]
    section_selectors = [row.get("selector") for row in sections]
    script = f"""(() => {{
      const clipSelectors = {json.dumps(clip_selectors)};
      const sectionSelectors = {json.dumps(section_selectors)};
      const resolve = (selector) => {{
        if (typeof selector !== 'string' || !selector) return null;
        try {{ const nodes = document.querySelectorAll(selector); return nodes.length === 1 ? nodes[0] : null; }}
        catch (_) {{ return null; }}
      }};
      const clips = clipSelectors.map(resolve);
      const complete = clips.every(Boolean);
      return sectionSelectors.map((selector, index) => {{
        const section = resolve(selector);
        if (!section || !complete) return {{ index, complete: false }};
        const sectionRect = section.getBoundingClientRect();
        const ancestors = clips.flatMap((clip, clipIndex) => {{
          if (!clip.contains(section)) return [];
          const rect = clip.getBoundingClientRect();
          return [{{ selector: clipSelectors[clipIndex], top: rect.top,
                    bottom: rect.bottom }}];
        }});
        return {{ index, complete: true, sectionTop: sectionRect.top,
                  sectionBottom: sectionRect.bottom, ancestorClips: ancestors }};
      }});
    }})()"""
    result = browser.eval_json(script)
    return [row for row in result if isinstance(row, dict)] if isinstance(result, list) else []


def build_manifest_sections(
    tokens_1440: dict[str, Any], specs_written: list[dict[str, Any]],
    clip_ancestry: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Merge tokensProbe()'s `page.sections` list with the spec files written
    for them, keyed by index. Only verified ancestor clips can hide a section."""
    page = tokens_1440.get("page") if isinstance(tokens_1440, dict) else None
    raw_sections = page.get("sections") if isinstance(page, dict) else None
    if not isinstance(raw_sections, list):
        return []
    specs_by_index = {s["index"]: s for s in specs_written}
    ancestry_by_index = {
        row.get("index"): row for row in (clip_ancestry or [])
        if isinstance(row.get("index"), int)
    }
    out = []
    for i, sec in enumerate(raw_sections):
        entry = {
            "index": i,
            "selector": sec.get("selector"),
            "top": sec.get("top"),
            "height": sec.get("height"),
        }
        ancestry = ancestry_by_index.get(i)
        if ancestry and ancestry.get("complete") is True:
            section_top = ancestry.get("sectionTop")
            section_bottom = ancestry.get("sectionBottom")
            ancestor_clips = ancestry.get("ancestorClips")
            if (isinstance(section_top, int | float) and isinstance(section_bottom, int | float)
                    and isinstance(ancestor_clips, list)):
                valid_clips = [
                    clip for clip in ancestor_clips
                    if isinstance(clip, dict)
                    and isinstance(clip.get("top"), int | float)
                    and isinstance(clip.get("bottom"), int | float)
                ]
                if len(valid_clips) == len(ancestor_clips):
                    visible_top = max([section_top, *(clip["top"] for clip in valid_clips)])
                    visible_bottom = min([section_bottom, *(clip["bottom"] for clip in valid_clips)])
                    visible = visible_top < visible_bottom
                    entry["visible"] = visible
                    entry["clipVisibilityEvidence"] = {
                        "status": "measured", "ancestorClips": ancestor_clips,
                        "hiddenBy": [clip.get("selector") for clip in valid_clips] if not visible else [],
                    }
        spec = specs_by_index.get(i)
        if spec:
            entry["slug"] = spec["slug"]
            entry["specPath"] = spec["specPath"]
        out.append(entry)
    return out


class _StepLog(list):
    """Step list that attaches navigation timeouts/recoveries to the step that caused them."""

    def __init__(self, browser: Any, sink: list[dict[str, Any]]) -> None:
        super().__init__()
        self._browser = browser
        self._sink = sink

    def append(self, step: StepResult) -> None:
        drain = getattr(self._browser, "drain_load_events", None)
        events = drain() if callable(drain) else []
        if events:
            step.detail["loadEvents"] = events
            self._sink.extend(events)
        super().append(step)


def _run_recon_with_browser(
    url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
    widths: list[int],
    timeout_ms: int,
    browser: Any,
    load_pause_ms: int | None = None,
    decode: bool = False,
    entry_only: bool = False,
) -> dict[str, Any]:
    validate_url(url)
    validate_component(component)

    out_dir = ref_root.expanduser().resolve() / component
    out_dir.mkdir(parents=True, exist_ok=True)
    sweep_dir = out_dir / "sweep"
    specs_dir = out_dir / "specs"
    specs_dir.mkdir(parents=True, exist_ok=True)

    pause_ms = capture_block.resolve_load_pause_ms(load_pause_ms)
    guard = capture_block.LoadGuard(pause_ms)
    browser = capture_block.GuardedBrowser(browser, guard)
    load_events: list[dict[str, Any]] = []
    steps = _StepLog(browser, load_events)
    manifest: dict[str, Any] = {
        "url": url,
        "component": component,
        "session": session,
        "widths": widths,
        "introSettleMs": None,
        "docHeightByWidth": {},
        "sections": [],
        "gpuSurfaces": [],
        "opaqueFrameInspections": [],
        "opaqueFrameInspectionStatus": "unknown",
        "animationStack": [],
        "artifacts": {},
        "steps": [],
    }
    if pause_ms:
        manifest["loadPauseMs"] = pause_ms

    def finish_blocked() -> dict[str, Any]:
        """A load was a block/error page: stop here so nothing downstream reads it as the reference."""
        steps.append(StepResult(
            "capture-blocked", False, guard.summary(),
            detail={"blockedCount": len(guard.blocked_captures)},
        ))
        manifest["blockedCaptures"] = guard.blocked_captures
        manifest["steps"] = [s.to_json() for s in steps]
        if load_events:
            manifest["navigationTimeouts"] = load_events
        manifest["captureStatus"] = "blocked"
        return manifest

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
        # Launch blank first so storage-gated intros are not consumed by a
        # target navigation at the wrong viewport followed by a reload.
        browser.open("about:blank", init_script=str(init_wrapper_path))
        initial_width = widths[0] if entry_only else 1440
        browser.set_viewport(initial_width, DEFAULT_VIEWPORT_HEIGHT)
        browser.open(url)
        steps.append(StepResult("open", True))
    except (ReconError, RuntimeError, subprocess.TimeoutExpired) as exc:
        steps.append(StepResult("open", False, str(exc)))
        manifest["steps"] = [s.to_json() for s in steps]
        if load_events:
            manifest["navigationTimeouts"] = load_events
        # A page that never committed is not a recon error to retry blindly: the evidence is incomplete.
        manifest["captureStatus"] = "incomplete" if isinstance(exc, NavigationTimeoutError) else "error"
        return manifest  # fatal per contract: page could not be opened at all
    if guard.blocked:
        return finish_blocked()
    # Assets and bundles live on the host that answered, not on the one asked for.
    final_url = str((guard.last_state or {}).get("url") or "")
    if final_url and urlparse(final_url).netloc not in ("", urlparse(url).netloc):
        manifest["finalUrl"] = final_url
        steps.append(StepResult("redirect", True, f"{url} redirected to {final_url}"))

    first_observation = entry_survey.sample(browser, initial_width, "open")
    # Step: intro settle.
    try:
        manifest["introSettleMs"] = measure_intro_settle(browser)
        steps.append(StepResult("intro-settle", True, detail={"introSettleMs": manifest["introSettleMs"]}))
    except Exception as exc:  # noqa: BLE001 - evidence-gathering step, never fatal
        steps.append(StepResult("intro-settle", False, str(exc)))

    # Preserve disappearing load states before variant reloads reset the probe.
    load_lifecycle = None
    try:
        load_lifecycle = browser.eval_json("(() => globalThis.__uiCloneLoadLifecycle.stop())()")
        lifecycle_path = out_dir / "load-lifecycle.json"
        summary = summarize_load_lifecycle(load_lifecycle, lifecycle_path)
        with suppress(Exception):  # Without this note a like-named element is only waited for longer.
            intro_readiness.record_remaining(browser.eval_json, summary["overlays"])
        lifecycle_path.write_text(json.dumps(load_lifecycle, indent=2), encoding="utf-8")
        manifest["artifacts"]["loadLifecycle"] = str(lifecycle_path)
        summary_path = out_dir / "load-lifecycle-summary.json"
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        manifest["artifacts"]["loadLifecycleSummary"] = str(summary_path)
        manifest["loadLifecycle"] = {
            "hasTransientOverlay": load_lifecycle.get("hasTransientOverlay") is True,
            "overlayCount": len(load_lifecycle["overlays"]),
        }
        if load_lifecycle.get("selfStopped") is True:
            manifest["loadLifecycle"]["status"] = "partial"
            manifest["loadLifecycle"]["selfStopped"] = True
        steps.append(StepResult("load-lifecycle", True, detail=manifest["loadLifecycle"]))
    except Exception as exc:  # noqa: BLE001 - missing early evidence is not absence
        load_lifecycle = None
        steps.append(StepResult("load-lifecycle", False, str(exc)))

    # Survey the untouched visit before reloads can consume one-time prompts.
    observations = [first_observation, *entry_survey.first_visit(browser, initial_width)]
    survey_path = out_dir / "entry-survey.json"

    def record_survey() -> None:
        survey = entry_survey.plan(observations)
        survey_path.write_text(json.dumps(survey, indent=2), encoding="utf-8")
        manifest["artifacts"]["entrySurvey"] = str(survey_path)
        manifest["entrySurvey"] = {k: v for k, v in survey.items() if k != "observations"}

    record_survey()
    if entry_only:
        manifest["entryOnly"] = True
        steps.append(StepResult("entry-survey", not manifest["entrySurvey"]["limited"], detail=manifest["entrySurvey"]))
        manifest["steps"] = [s.to_json() for s in steps]
        manifest["captureStatus"] = "ok" if all(s.ok for s in steps) else "partial"
        return manifest

    # Step: reference variants (random per-load themes).
    guard.phase = "variant"
    try:
        variants = detect_reference_variants(browser, out_dir, int(manifest.get("introSettleMs") or 0))
        manifest["referenceVariants"] = variants
        steps.append(StepResult("reference-variants", True, detail={"distinct": variants["distinct"], "imageSets": variants.get("imageSets")}))
    except Exception as exc:  # noqa: BLE001 - evidence-gathering step, never fatal
        steps.append(StepResult("reference-variants", False, str(exc)))
    if guard.blocked:
        return finish_blocked()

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
        surfaces = surface_map.get("surfaces") if isinstance(surface_map, dict) else None
        manifest["opaqueFrameInspections"] = describe_opaque_frames(surfaces, out_dir / "surface-map.json")
        if isinstance(surfaces, list):
            manifest["opaqueFrameInspectionStatus"] = "unresolved" if manifest["opaqueFrameInspections"] else "not-required"
        manifest["gpuSurfaces"] = describe_gpu_surfaces(
            browser, surfaces
        )
        steps.append(StepResult("surface-map", True, detail={
            "gpuSurfaceCount": len(manifest["gpuSurfaces"]),
            "gpuRebuild": routing.get("gpuRebuild", []),
            "opaqueFrameInspectionStatus": manifest["opaqueFrameInspectionStatus"],
            "opaqueFrameCount": len(manifest["opaqueFrameInspections"]),
        }))
    except Exception as exc:  # noqa: BLE001
        steps.append(StepResult("surface-map", False, str(exc)))

    motion: Any = None
    try:
        motion = browser.eval_json("(() => motionProbe())()")
        if isinstance(motion, dict):
            motion["loadLifecycle"] = {
                "status": ("partial" if load_lifecycle.get("selfStopped") is True else "captured")
                if isinstance(load_lifecycle, dict) else "unknown",
                "selfStopped": isinstance(load_lifecycle, dict) and load_lifecycle.get("selfStopped") is True,
                "hasTransientOverlay": isinstance(load_lifecycle, dict) and load_lifecycle.get("hasTransientOverlay") is True,
                "artifact": str(out_dir / "load-lifecycle.json"),
            }
        (out_dir / "motion.json").write_text(json.dumps(motion, indent=2), encoding="utf-8")
        manifest["artifacts"]["motion"] = str(out_dir / "motion.json")
        motion_summary = browser.eval_json("(() => motionSummary())()")
        (out_dir / "motion-summary.json").write_text(json.dumps(motion_summary, indent=2), encoding="utf-8")
        manifest["artifacts"]["motionSummary"] = str(out_dir / "motion-summary.json")
        if not isinstance(motion_summary, dict):
            raise ValueError("motionSummary must return an object")
        animation_stack = motion_summary.get("animationStack")
        if not isinstance(animation_stack, list) or not all(isinstance(name, str) for name in animation_stack):
            raise ValueError("motionSummary.animationStack must be a list of strings")
        manifest["animationStack"] = animation_stack
        steps.append(StepResult("motion-probe", True))
    except Exception as exc:  # noqa: BLE001
        steps.append(StepResult("motion-probe", False, str(exc)))

    # Step: per-width tokens + sweep screenshots.
    sweep_starts: dict[str, Any] = {f"sweep-{width}": None for width in widths}
    tokens_by_width: dict[int, Any] = {}
    dynamic_states: list[dict[str, Any]] = []
    dynamic_errors: list[dict[str, Any]] = []
    dynamic_budgets: dict[str, _DynamicSectionBudget] = {}
    guard.phase = "width"
    for width in widths:
        step_name = f"tokens-sweep-{width}"
        try:
            browser.set_viewport(width, DEFAULT_VIEWPORT_HEIGHT)
            # Responsive runtimes often cache viewport-dependent scroll limits
            # during boot. Reload after resizing so Lenis/ScrollTrigger and the
            # CSS layout agree before measuring the reachable height.
            browser.reload()
            if guard.blocked:
                break
            browser.wait_ms(max(300, int(manifest.get("introSettleMs") or 0)))
            observations.append(entry_survey.sample(browser, width, "sweep"))
            record_survey()
            tokens = browser.eval_json("(() => tokensProbe())()")
            tokens_by_width[width] = tokens
            tokens_path = out_dir / f"tokens-{width}.json"
            tokens_path.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
            manifest["artifacts"][f"tokens-{width}"] = str(tokens_path)

            doc_height = page_scroll_height(browser)
            manifest["docHeightByWidth"][str(width)] = doc_height
            page_sections = (tokens.get("page") or {}).get("sections") if isinstance(tokens, dict) else None
            if guard.check_sections(
                len(page_sections) if isinstance(page_sections, list) else 0,
                doc_height, DEFAULT_VIEWPORT_HEIGHT, decode=decode,
            ):
                tokens_by_width.pop(width, None)
                break
            width_sweep_dir = sweep_dir / str(width)
            width_sweep_dir.mkdir(parents=True, exist_ok=True)
            offsets: list[int] = []
            sweep_truncated = False
            observed_counts: dict[int, int] = {}
            budget = dynamic_budgets.setdefault(str(width), _DynamicSectionBudget())
            selectors = [str(section["selector"]) for section in
                         ((tokens.get("page") or {}).get("sections") or [])
                         if isinstance(section, dict) and isinstance(section.get("selector"), str)]
            dynamic_dir = out_dir / "dynamic-states" / str(width)
            offset = 0
            index = 0
            while True:
                scroll_to_offset(browser, offset)
                browser.wait_ms(100)
                expected = min(offset, max(0, doc_height - DEFAULT_VIEWPORT_HEIGHT))
                if expected > 1 and scroll_position(browser) < expected * 0.5:
                    raise RuntimeError(
                        f"scroll driver did not reach {offset}px; sweep is unmeasurable"
                    )
                slice_path = width_sweep_dir / f"slice-{index:03d}.png"
                browser.screenshot(slice_path)
                offsets.append(offset)
                try:
                    footprints = probe_section_footprints(browser, selectors)
                    for footprint in footprints:
                        section_index = footprint.get("index")
                        count = footprint.get("elementCount")
                        if not isinstance(section_index, int) or not isinstance(count, int):
                            continue
                        previous = observed_counts.get(section_index)
                        observed_counts[section_index] = max(previous or 0, count)
                        if previous is None or count - previous < DYNAMIC_SECTION_MIN_GROWTH:
                            continue
                        selector = footprint["selector"]
                        limit = budget.reserve(offset, selector, section_index)
                        if not limit:
                            continue
                        spec = browser.eval_json(
                            "(() => sectionSpec({"
                            f" selector: {json.dumps(selector)}, index: {section_index},"
                            f" maxElements: {limit}"
                            " }))()"
                        )
                        dynamic_dir.mkdir(parents=True, exist_ok=True)
                        path = dynamic_dir / f"{section_index:02d}-{slugify(selector, 'section')}-{offset:06d}.json"
                        path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
                        dynamic_states.append({
                            "width": width, "offset": offset, "selector": selector,
                            "previousElementCount": previous, "elementCount": count,
                            "specPath": str(path),
                            "complete": budget.account(spec, limit),
                        })
                except Exception as exc:  # noqa: BLE001 - retain the sweep and error
                    dynamic_errors.append({"width": width, "offset": offset, "error": str(exc)})
                index += 1
                if offset + DEFAULT_VIEWPORT_HEIGHT >= doc_height:
                    break
                if index > 60:
                    sweep_truncated = True
                    break
                offset += DEFAULT_VIEWPORT_HEIGHT
            manifest["artifacts"][f"sweep-{width}"] = {
                "dir": str(width_sweep_dir), "offsets": offsets, "docHeight": doc_height,
                "truncated": sweep_truncated,
                "intersections": _save_intersections(browser, width_sweep_dir, width, sweep_truncated),
            }
            try:
                window_starts = browser.eval_json(
                    "(() => window.__uiCloneMotionTrace?.starts ?? null)()"
                )
                if isinstance(window_starts, dict):
                    sweep_starts[f"sweep-{width}"] = {**window_starts, "truncated": sweep_truncated}
            except Exception:  # noqa: BLE001 - leave this diagnostic window unavailable
                pass
            steps.append(StepResult(
                step_name,
                not sweep_truncated,
                error="slice cap reached before the document end; sweep is truncated" if sweep_truncated else None,
                detail={"sliceCount": index, "truncated": sweep_truncated},
            ))
        except Exception as exc:  # noqa: BLE001
            steps.append(StepResult(step_name, False, str(exc)))

    if guard.blocked:
        return finish_blocked()

    inventory = motion_inventory.collect(url, motion, sweep_starts)
    inventory_path = out_dir / "motion-inventory.json"
    inventory_path.write_text(json.dumps(inventory, indent=2), encoding="utf-8")
    manifest["artifacts"]["motionInventory"] = str(inventory_path)
    draft_path = out_dir / "motion-targets.draft.json"
    proposal = motion_draft.draft(inventory, motion, manifest.get("gpuSurfaces"), limit=motion_inventory.MAX_TARGETS)
    if not draft_path.is_symlink():
        draft_path.write_text(json.dumps(proposal, indent=2), encoding="utf-8")
        manifest["artifacts"]["motionTargetDraft"] = str(draft_path)
        manifest["motionTargetReview"] = {
            "candidates": len(proposal["candidates"]), "omittedGroups": proposal["omittedGroups"],
            "missingOrLongSelectors": proposal["missingOrLongSelectors"],
        }
    skipped_growth = sum(b.skipped for b in dynamic_budgets.values())
    manifest["dynamicSectionStates"] = {
        "status": "incomplete" if dynamic_errors or skipped_growth
        or any(not state["complete"] for state in dynamic_states) else "complete",
        "captures": dynamic_states,
        "errors": dynamic_errors,
        "scanLimited": bool(skipped_growth),
        "budgets": {key: b.summary() for key, b in dynamic_budgets.items()},
    }
    steps.append(StepResult("dynamic-section-states", manifest["dynamicSectionStates"]["status"] == "complete",
                            detail={"captureCount": len(dynamic_states), "errorCount": len(dynamic_errors),
                                    "skippedCount": skipped_growth}))

    # Step: per-section specs at the canonical width, or the first requested width.
    specs_written: list[dict[str, Any]] = []
    incomplete_specs: list[dict[str, Any]] = []
    spec_retries: list[dict[str, Any]] = []
    available_widths = [width for width in widths if width in tokens_by_width]
    spec_width = 1440 if 1440 in tokens_by_width else (
        available_widths[0] if available_widths else None
    )
    spec_tokens = tokens_by_width.get(spec_width) if spec_width is not None else None
    if isinstance(spec_tokens, dict):
        try:
            browser.set_viewport(spec_width, DEFAULT_VIEWPORT_HEIGHT)
            browser.wait_ms(200)
            sections = ((spec_tokens.get("page") or {}).get("sections")) or []
            for i, sec in enumerate(sections):
                selector = sec.get("selector")
                try:
                    spec = browser.eval_json(f"(() => sectionSpec({{ selector: {json.dumps(selector)}, index: {i} }}))()")
                except Exception as exc:  # noqa: BLE001
                    steps.append(StepResult(f"section-spec-{i}", False, str(exc)))
                    incomplete_specs.append({
                        "index": i,
                        "selector": selector,
                        "reason": "probe-error",
                        "error": str(exc),
                        "action": "Capture this region's structure with a bounded retry before treating extraction as complete",
                    })
                    continue
                slug = slugify(selector or f"section-{i}", f"section-{i}")
                spec_path = specs_dir / f"{i:02d}-{slug}.json"
                if isinstance(spec, dict) and spec.get("truncated") is True:
                    partial_path = specs_dir / f"{i:02d}-{slug}.partial.json"
                    partial_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
                    retry_record: dict[str, Any] = {
                        "index": i, "selector": selector,
                        "partialPath": str(partial_path),
                        "maxElements": SECTION_SPEC_RETRY_MAX_ELEMENTS,
                    }
                    try:
                        retry = browser.eval_json(
                            "(() => sectionSpec({"
                            f" selector: {json.dumps(selector)}, index: {i},"
                            f" maxElements: {SECTION_SPEC_RETRY_MAX_ELEMENTS}"
                            " }))()"
                        )
                        retry_path = specs_dir / f"{i:02d}-{slug}.retry.json"
                        retry_path.write_text(json.dumps(retry, indent=2), encoding="utf-8")
                        retry_record["retryPath"] = str(retry_path)
                        retry_record["complete"] = (
                            isinstance(retry, dict)
                            and retry.get("truncated") is False
                            and bool(retry.get("tree"))
                            and not retry.get("error")
                        )
                        if retry_record["complete"]:
                            spec = retry
                    except Exception as exc:  # noqa: BLE001 - retain the partial spec
                        retry_record["complete"] = False
                        retry_record["error"] = str(exc)
                    spec_retries.append(retry_record)
                spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
                specs_written.append({"index": i, "slug": slug, "specPath": str(spec_path)})
                if not isinstance(spec, dict) or spec.get("error") or not spec.get("tree"):
                    incomplete_specs.append({
                        "index": i,
                        "selector": selector,
                        "specPath": str(spec_path),
                        "reason": "invalid-spec",
                        "error": spec.get("error") if isinstance(spec, dict) else "non-object spec",
                        "action": "Inspect the saved probe result and capture this region's structure before treating extraction as complete",
                    })
                elif spec.get("truncated") is True:
                    incomplete_specs.append({
                        "index": i,
                        "selector": selector,
                        "specPath": str(spec_path),
                        "elementCount": spec.get("elementCount"),
                        "maxElements": spec.get("maxElements"),
                        "rect": spec.get("rect"),
                        "reason": "element-limit-truncated",
                        "action": "Subdivide this region into observed content areas and capture their structure before treating extraction as complete",
                    })
            manifest["sectionSpecCoverage"] = {
                "status": "incomplete" if incomplete_specs else "complete",
                "width": spec_width,
                "incompleteSpecs": incomplete_specs,
                "boundedRetries": spec_retries,
            }
            steps.append(StepResult(
                "section-specs", not incomplete_specs,
                "section specs incomplete; inspect listed probe errors or subdivide truncated regions" if incomplete_specs else None,
                detail={"count": len(specs_written), "incompleteCount": len(incomplete_specs),
                        "retryCount": len(spec_retries), "width": spec_width},
            ))
        except Exception as exc:  # noqa: BLE001
            steps.append(StepResult("section-specs", False, str(exc)))
    else:
        steps.append(StepResult("section-specs", False, "tokens unavailable; no section list to spec"))

    clip_ancestry: list[dict[str, Any]] = []
    clipped_content = manifest.get("clippedContent") or []
    if isinstance(spec_tokens, dict) and clipped_content:
        try:
            sections_for_clip = ((spec_tokens.get("page") or {}).get("sections")) or []
            clip_ancestry = probe_section_clip_ancestry(browser, clipped_content, sections_for_clip)
            steps.append(StepResult("clip-section-ancestry", True, detail={"count": len(clip_ancestry)}))
        except Exception as exc:  # noqa: BLE001 - unknown ancestry cannot hide sections
            steps.append(StepResult("clip-section-ancestry", False, str(exc)))
    manifest["sections"] = build_manifest_sections(spec_tokens or {}, specs_written, clip_ancestry)
    reach = own_scroll(manifest["sections"], (manifest.get("docHeightByWidth") or {}).get(str(spec_width)))
    if reach:
        manifest["ownScroll"] = reach
    try:
        media = broken_media(browser)
    except Exception:  # noqa: BLE001 - a warning only
        media = None
    if media:
        manifest["brokenMedia"] = media
    try:
        found = browser.eval_json("(() => ({title: document.title}))()")
        title = found.get("title") if isinstance(found, dict) else None
    except Exception:  # noqa: BLE001 - a label only
        title = None
    if isinstance(title, str) and title.strip():
        manifest["title"] = title.strip()[:200]
    suspect = gate_suspect(load_lifecycle, len(manifest["sections"]))
    if suspect:
        manifest["gateSuspect"] = suspect

    # A page too large to scan whole still needs review. Only a failed survey makes recon partial.
    steps.append(StepResult("entry-survey", not manifest["entrySurvey"]["failed"], detail=manifest["entrySurvey"]))
    manifest["steps"] = [s.to_json() for s in steps]
    if load_events:
        manifest["navigationTimeouts"] = load_events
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
    load_pause_ms: int | None = None,
    decode: bool = False,
    entry_only: bool = False,
) -> dict[str, Any]:
    """Run recon and close its owned session on every return/exception path."""
    ref_root = ref_root.expanduser().resolve()
    if entry_only:
        validate_url(url)
        if len(widths) != 1 or widths[0] <= 0:
            raise ValueError("--entry-only takes one positive width per fresh session")
        try:
            (ref_root / validate_component(component)).mkdir(parents=True, exist_ok=False)
        except FileExistsError as exc:
            raise ValueError("entry-only requires a fresh component directory") from exc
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
            load_pause_ms=load_pause_ms,
            decode=decode,
            entry_only=entry_only,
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
    parser.add_argument("--widths", default="1440" if "--entry-only" in argv else ",".join(str(w) for w in DEFAULT_WIDTHS))
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    parser.add_argument("--entry-only", action="store_true",
                        help="observe one fresh first visit before any reload, scrolling or implementation")
    parser.add_argument(
        "--load-pause-ms",
        type=int,
        default=None,
        help=f"pause between page loads for a rate-limiting host (default 0; env {capture_block.LOAD_PAUSE_ENV})",
    )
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

    checker = build_stamp.checker_stamp()
    try:
        ref_root = Path(args.ref_root).expanduser().resolve()
        manifest = run_recon(
            args.url,
            args.component,
            args.session,
            ref_root=ref_root,
            widths=widths,
            timeout_ms=args.timeout_ms,
            load_pause_ms=args.load_pause_ms,
            decode=args.intent == "decode",
            entry_only=args.entry_only,
        )
    except ValueError as exc:
        print(f"recon: {exc}", file=sys.stderr)
        return 2
    except (ReconError, OSError) as exc:
        # Persist the failure so a stale ok recon.json cannot survive it.
        print(f"recon: {exc}", file=sys.stderr)
        failed_path = Path(args.ref_root).expanduser().resolve() / args.component / (
            "entry-visit.json" if args.entry_only else "recon.json")
        failed_path.parent.mkdir(parents=True, exist_ok=True)
        failed_path.write_text(
            json.dumps(
                {
                    "url": args.url,
                    "component": args.component,
                    "captureStatus": "error",
                    "error": str(exc),
                    "intent": args.intent,
                    "checker": checker,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return 1

    manifest["intent"] = "capture" if args.entry_only else args.intent
    manifest["checker"] = checker
    manifest_path = ref_root / args.component / ("entry-visit.json" if args.entry_only else "recon.json")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {manifest_path}")
    if manifest.get("entrySurvey", {}).get("reviewRequired"):
        print(f"Entry survey: {manifest['entrySurvey']['action']}. Review entry-survey.json before building.")
        if manifest["entrySurvey"]["action"] == "review-controls" and not manifest["entrySurvey"].get("reviewCandidates"):
            links = entry_survey.decline_links(manifest["entrySurvey"])
            print(f"Entry survey: no decline button, but a control that is not a button says so: {'; '.join(links)}. Check that it does not leave the page."
                  if links else
                  "Entry survey: no decline or entry option was recognized by its label. Read the controls in observations[].findings.")
    media = manifest.get("brokenMedia") or {}
    reach = manifest.get("ownScroll")
    if reach:
        print(f"recon warning: the document is {reach['documentHeight']:.0f}px high but a section starts at {reach['lowestSection']:.0f}px. "
              "The page scrolls by its own code, so the sweep saw only its first screen. Capture it with real wheel input and compare it with `held --wheel`.")
    if media.get("mostlyMissing"):
        print(f"recon warning: {media['broken']} of {media['total']} pictures and films did not load ({', '.join(media['hosts'])}). "
              "The site may refuse this browser. Tell the user before building: a clone can only show what was received.")
    if manifest.get("gateSuspect"):
        print("recon notice: Fast QA covers only the landing state; declare the gate click in transition-spec.json")
    if manifest.get("captureStatus") == "blocked":
        print(f"recon: {capture_block.blocked_message(manifest)}", file=sys.stderr)
    return 0 if manifest.get("captureStatus") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
